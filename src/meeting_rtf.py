r"""meeting_rtf.py — картинки встречи для Outlook 2013.

Встречу, созданную через EWS, Exchange хранит в RTF, собранном из HTML
(``\fromhtml1``). На месте картинок в нём стоит ``\objattph`` — «здесь
вложение», и Outlook 2013, который рисует встречи по RTF, показывает значки
вложений. Здесь эти места заменяются картинками, вшитыми прямо в RTF
(``\pict``). HTML-часть не меняется: Outlook 2016 и OWA рисуют по ней.
"""
import re
import struct

_OBJATTPH = re.compile(rb'\\objattph')
_CID = re.compile(rb'cid:([^"\'\s>]+)')
_IMG_TAG = re.compile(r'<img\b[^>]*>', re.I)
_IMG_CID = re.compile(r'src=["\']cid:([^"\']+)["\']', re.I)
_IMG_WIDTH = re.compile(r'\bwidth=["\']?(\d+)', re.I)
_PNG_SIGNATURE = b'\x89PNG\r\n\x1a\n'
_JPEG_SIGNATURE = b'\xff\xd8'
_JPEG_STANDALONE = {0x01, 0xD0, 0xD1, 0xD2, 0xD3, 0xD4, 0xD5, 0xD6, 0xD7, 0xD8}
_JPEG_NOT_FRAME = {0xC4, 0xC8, 0xCC}  # DHT, JPG, DAC — не кадры с размерами
_TWIPS_PER_PX = 15
_UNCOMPRESSED = 0x414C454D  # 'MELA'
_HEX_LINE = 128
_CRLF = b'\r\n'


def png_size(data: bytes):
    """(ширина, высота) PNG в пикселях или None, если это не PNG."""
    if len(data) < 24 or not data.startswith(_PNG_SIGNATURE):
        return None
    return struct.unpack('>II', data[16:24])


def jpeg_size(data: bytes):
    """(ширина, высота) JPEG в пикселях или None, если это не JPEG."""
    if not data.startswith(_JPEG_SIGNATURE):
        return None
    pos = 2
    while pos + 9 <= len(data):
        if data[pos] != 0xFF:
            return None
        marker = data[pos + 1]
        if marker in _JPEG_STANDALONE:
            pos += 2
            continue
        length = struct.unpack('>H', data[pos + 2:pos + 4])[0]
        if 0xC0 <= marker <= 0xCF and marker not in _JPEG_NOT_FRAME:
            height, width = struct.unpack('>HH', data[pos + 5:pos + 9])
            return width, height
        pos += 2 + length
    return None


def _picture_kind(data: bytes):
    """('pngblip' | 'jpegblip', ширина, высота) или None для других форматов."""
    for blip, size_of in (('pngblip', png_size), ('jpegblip', jpeg_size)):
        size = size_of(data)
        if size and size[0] and size[1]:
            return (blip,) + tuple(size)
    return None


def display_widths(html: str) -> dict:
    """Ширина картинок в письме по cid (атрибут width тега <img>)."""
    widths = {}
    for tag in _IMG_TAG.findall(html or ''):
        cid, width = _IMG_CID.search(tag), _IMG_WIDTH.search(tag)
        if cid and width:
            widths[cid.group(1)] = int(width.group(1))
    return widths


def _pict(data: bytes, display_width) -> bytes:
    blip, width, height = _picture_kind(data)
    shown_w = display_width or width
    shown_h = round(height * shown_w / width)
    hex_data = data.hex().encode('ascii')
    lines = _CRLF.join(hex_data[i:i + _HEX_LINE] for i in range(0, len(hex_data), _HEX_LINE))
    header = (b'{\\pict\\' + blip.encode('ascii')
              + f'\\picw{width}\\pich{height}'.encode('ascii')
              + f'\\picwgoal{shown_w * _TWIPS_PER_PX}\\pichgoal{shown_h * _TWIPS_PER_PX}'.encode('ascii')
              + _CRLF)
    return header + lines + b'}'


def embed_pictures(rtf: bytes, pictures: dict, widths: dict = None) -> tuple:
    r"""Заменяет ``\objattph`` картинками PNG и JPEG (другие форматы RTF не знает).

    Картинка для места берётся по последнему ``cid:`` перед ним — Exchange
    пишет тег ``<img src="cid:…">`` прямо перед своим ``\objattph``.

    :param pictures: ``{cid: байты картинки}``
    :param widths: ``{cid: ширина в письме, px}``; без неё — исходная ширина
    :returns: (новый RTF, сколько мест заменено)
    """
    widths = widths or {}
    out, pos, replaced = [], 0, 0
    for match in _OBJATTPH.finditer(rtf):
        cids = _CID.findall(rtf, 0, match.start())
        cid = cids[-1].decode('ascii', 'replace') if cids else None
        data = pictures.get(cid)
        out.append(rtf[pos:match.start()])
        if data is not None and _picture_kind(data):
            out.append(_pict(data, widths.get(cid)))
            replaced += 1
        else:
            out.append(match.group(0))
        pos = match.end()
    out.append(rtf[pos:])
    return b''.join(out), replaced


def pack_uncompressed(rtf: bytes) -> bytes:
    """Значение PidTagRtfCompressed без сжатия (формат 'MELA')."""
    return struct.pack('<IIII', len(rtf) + 12, len(rtf), _UNCOMPRESSED, 0) + rtf
