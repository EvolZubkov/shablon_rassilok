r"""meeting_rtf_layout.py — размеры текста и таблиц встречи для Outlook 2013.

Exchange, собирая RTF встречи из HTML (``\fromhtml1``), считает пиксель
равным 12 twips (а не 15, как Outlook для HTML), поэтому в Outlook 2013 всё
выходит на 20% мельче: шрифт 14px становится 8pt вместо 10.5pt. Кроме того,
он теряет line-height, а правую границу каждой вложенной таблицы ставит на
всю ширину страницы, и текст в ней обрезается.

``fix_layout`` проходит RTF один раз, по HTML-тегам из ``{\*\htmltag}``
восстанавливает размеры элементов и переписывает:

- ``\fsN`` — из font-size текущего элемента;
- ``\pard`` — добавляет точный межстрочный интервал из line-height;
- ``\cellxN`` и ``\clpad*N`` — из ширин ячеек письма в масштабе 15 twips/px;
- ``\trowd`` — центрирует таблицы, стоящие по центру в письме;
- убирает ``{\nonesttables\tab}``, из-за которых текст ячеек сдвигается.

HTML-часть встречи не меняется: Outlook 2016 и OWA рисуют по ней.
"""
import re
from dataclasses import dataclass, field
from typing import List, Optional

EMAIL_WIDTH_PX = 600
_TWIPS_PER_PX = 15
_EXCHANGE_TWIPS_PER_PX = 12
_HALF_POINTS_PER_PX = 1.5

_TOKEN = re.compile(
    rb'(?P<tag>\{\\\*\\htmltag\d+ ?(?P<html>(?:\\.|[^\\}])*)\})'
    rb'|(?P<esc>\\\\)'
    rb'|\\fs(?P<fs>\d+) ?'
    rb'|(?P<pard>\\pard)(?![a-z])'
    rb'|(?P<trowd>\\trowd)(?![a-z])'
    rb'|\\cellx(?P<cellx>-?\d+) ?'
    rb'|\\clpad(?P<side>[lrtb])(?P<pad>\d+) ?'
)
_ROW_END = re.compile(rb'\\(?:nest)?row(?![a-z])')
_CELLX = re.compile(rb'\\cellx-?\d+')
_PARAGRAPH_END = re.compile(rb'\\(?:pard|nestcell|cell|par)(?![a-z])')
_PICTURE = re.compile(rb'\\(?:objattph|pict)(?![a-z])')
# Замена ячейки для читалок без вложенных таблиц; Word всё равно вставляет
# этот \tab в начало следующей ячейки, и текст в ней сдвигается вправо.
_NO_NESTED_TAB = rb'{\nonesttables\tab}'

_HTML_TAG = re.compile(r'<(/?)([a-zA-Z][a-zA-Z0-9]*)([^>]*)>')
_STYLE = re.compile(r'style\s*=\s*"([^"]*)"', re.I)
_FONT_SIZE = re.compile(r'(?:^|;)\s*font-size\s*:\s*([\d.]+)px', re.I)
_LINE_HEIGHT = re.compile(r'(?:^|;)\s*line-height\s*:\s*([\d.]+)(px|%)?', re.I)
_WIDTH_ATTR = re.compile(r'(?<![-\w])width\s*=\s*["\']?([\d.]+)(%?)', re.I)
_WIDTH_CSS = re.compile(r'(?:^|;)\s*width\s*:\s*([\d.]+)(px|%)', re.I)
_PADDING = re.compile(r'(?:^|;)\s*padding\s*:\s*([^;]+)', re.I)
_PADDING_SIDE = re.compile(r'(?:^|;)\s*padding-(left|right)\s*:\s*([\d.]+)', re.I)
_PX = re.compile(r'([\d.]+)(?:px)?$')
_ALIGN_ATTR = re.compile(r'(?<![-\w])align\s*=\s*["\']?center', re.I)
_TEXT_ALIGN = re.compile(r'(?:^|;)\s*text-align\s*:\s*center', re.I)
_MARGIN_AUTO = re.compile(r'(?:^|;)\s*margin\s*:[^;]*\bauto\b', re.I)
_VOID_TAGS = {'img', 'br', 'meta', 'hr', 'input', 'col', 'link', 'base', 'area'}
_CELL_TAGS = {'td', 'th'}


@dataclass
class _Frame:
    """Открытый HTML-элемент: унаследованные размеры и ширина содержимого."""
    name: str
    font_px: Optional[float]
    line_px: Optional[float]
    avail_px: float
    row: List[float] = field(default_factory=list)  # только у <table>
    center: bool = False  # у <td>: содержимое по центру; у <table>: сама по центру


def _html_of(raw: bytes) -> str:
    text = raw.decode('latin-1')
    text = re.sub(r'\\par\b ?', '', text)
    return re.sub(r'\\([{}\\])', r'\1', text)


def _css(attrs: str) -> str:
    style = _STYLE.search(attrs)
    return style.group(1) if style else ''


def _text_metrics(css: str, font_px, line_px) -> tuple:
    size = _FONT_SIZE.search(css)
    if size:
        font_px = float(size.group(1))
    height = _LINE_HEIGHT.search(css)
    if height:
        value, unit = float(height.group(1)), (height.group(2) or '').lower()
        if unit == 'px':
            line_px = value
        elif font_px:
            line_px = font_px * (value / 100 if unit == '%' else value)
    return font_px, line_px


def _width(attrs: str, css: str, avail_px: float) -> Optional[float]:
    """Ширина элемента в px из style или атрибута width; None — не задана."""
    match = _WIDTH_CSS.search(css) or _WIDTH_ATTR.search(attrs)
    if not match:
        return None
    value, unit = float(match.group(1)), match.group(2)
    return avail_px * value / 100 if unit == '%' else value


def _horizontal_padding(css: str) -> float:
    left = right = 0.0
    shorthand = _PADDING.search(css)
    if shorthand:
        values = [_PX.match(v) for v in shorthand.group(1).replace('!important', '').split()]
        sizes = [float(v.group(1)) if v else 0.0 for v in values][:4]
        if sizes:
            # CSS: 1 значение — все стороны, 2–3 — второе по горизонтали, 4 — t r b l
            right = sizes[1] if len(sizes) > 1 else sizes[0]
            left = sizes[3] if len(sizes) == 4 else right
    for side, value in _PADDING_SIDE.findall(css):
        if side.lower() == 'left':
            left = float(value)
        else:
            right = float(value)
    return left + right


class _LayoutFixer:
    def __init__(self, rtf: bytes):
        self.rtf = rtf
        self.stack = [_Frame('', None, None, EMAIL_WIDTH_PX)]
        self.pending_row: Optional[List[int]] = None
        self.row_cellx: Optional[List[int]] = None
        self.cellx_index = 0
        self.changes = 0

    # --- HTML ---------------------------------------------------------------
    def _table(self) -> Optional[_Frame]:
        for frame in reversed(self.stack):
            if frame.name == 'table':
                return frame
        return None

    @staticmethod
    def _centered(name: str, attrs: str, css: str, parent: _Frame) -> bool:
        own = bool(_ALIGN_ATTR.search(attrs))
        if name == 'table':
            return own or parent.center or bool(_MARGIN_AUTO.search(css))
        if name in _CELL_TAGS:
            return own or bool(_TEXT_ALIGN.search(css))
        return parent.center

    def _open(self, name: str, attrs: str) -> None:
        parent, css = self.stack[-1], _css(attrs)
        font_px, line_px = _text_metrics(css, parent.font_px, parent.line_px)
        avail = parent.avail_px
        table = self._table()
        center = self._centered(name, attrs, css, parent)
        if name == 'table':
            avail = _width(attrs, css, parent.avail_px) or parent.avail_px
        elif name == 'tr' and table:
            table.row = []
        elif name in _CELL_TAGS and table:
            free = max(table.avail_px - sum(table.row), 0)
            width = _width(attrs, css, table.avail_px) or free
            table.row.append(width)
            avail = max(width - _horizontal_padding(css), 0)
        self.stack.append(_Frame(name, font_px, line_px, avail, center=center))

    def _close(self, name: str) -> None:
        if name == 'tr':
            table = self._table()
            if table and table.row:
                self.pending_row = self._boundaries(table.row)
        for depth in range(len(self.stack) - 1, 0, -1):
            if self.stack[depth].name == name:
                del self.stack[depth:]
                return

    def html(self, html: str) -> None:
        for closing, name, attrs in _HTML_TAG.findall(html):
            name = name.lower()
            if closing:
                self._close(name)
            elif name not in _VOID_TAGS and not attrs.rstrip().endswith('/'):
                self._open(name, attrs)

    @staticmethod
    def _boundaries(widths: List[float]) -> List[int]:
        out, total = [], 0.0
        for width in widths:
            total += width
            out.append(round(total * _TWIPS_PER_PX))
        return out

    # --- RTF ----------------------------------------------------------------
    def _start_row(self, pos: int) -> None:
        end = _ROW_END.search(self.rtf, pos)
        count = len(_CELLX.findall(self.rtf, pos, end.start() if end else len(self.rtf)))
        row, self.pending_row = self.pending_row, None
        self.row_cellx = row if row and len(row) == count else None
        self.cellx_index = 0

    def _cellx(self, value: int) -> int:
        index, self.cellx_index = self.cellx_index, self.cellx_index + 1
        if self.row_cellx:
            return self.row_cellx[index]
        table = self._table()
        limit = round((table.avail_px if table else EMAIL_WIDTH_PX) * _TWIPS_PER_PX)
        return min(round(value * _TWIPS_PER_PX / _EXCHANGE_TWIPS_PER_PX), limit)

    def _has_picture(self, pos: int) -> bool:
        end = _PARAGRAPH_END.search(self.rtf, pos)
        return bool(_PICTURE.search(self.rtf, pos, end.start() if end else len(self.rtf)))

    def replacement(self, match) -> Optional[bytes]:
        frame = self.stack[-1]
        if match.group('fs') is not None:
            if not frame.font_px or frame.font_px <= 1:
                return None
            return f'\\fs{round(frame.font_px * _HALF_POINTS_PER_PX)} '.encode('ascii')
        if match.group('pard'):
            if not frame.line_px or self._has_picture(match.end()):
                return None
            twips = round(frame.line_px * _TWIPS_PER_PX)
            return f'\\pard\\sl-{twips}\\slmult0'.encode('ascii')
        if match.group('trowd'):
            self._start_row(match.end())
            table = self._table()
            return rb'\trowd\trqc' if table and table.center else None
        if match.group('cellx') is not None:
            return f'\\cellx{self._cellx(int(match.group("cellx")))} '.encode('ascii')
        if match.group('pad') is not None:
            twips = round(int(match.group('pad')) * _TWIPS_PER_PX / _EXCHANGE_TWIPS_PER_PX)
            return f'\\clpad{match.group("side").decode()}{twips} '.encode('ascii')
        return None

    def run(self) -> bytes:
        out, pos = [], 0
        for match in _TOKEN.finditer(self.rtf):
            if match.group('tag'):
                self.html(_html_of(match.group('html')))
                continue
            new = self.replacement(match)
            if new is None or new == match.group(0):
                continue
            out.append(self.rtf[pos:match.start()])
            out.append(new)
            pos = match.end()
            self.changes += 1
        out.append(self.rtf[pos:])
        return b''.join(out)


def fix_layout(rtf: bytes) -> tuple:
    """Возвращает тексту и таблицам размеры из HTML.

    Вызывать до ``embed_pictures``: абзацы с картинками определяются по
    ``\\objattph`` и не получают точного межстрочного интервала.

    :returns: (новый RTF, сколько правок сделано)
    """
    tabs = rtf.count(_NO_NESTED_TAB)
    fixer = _LayoutFixer(rtf.replace(_NO_NESTED_TAB, b''))
    return fixer.run(), fixer.changes + tabs
