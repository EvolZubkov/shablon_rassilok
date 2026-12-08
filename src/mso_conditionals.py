"""mso_conditionals.py — условные комментарии Outlook в HTML письма.

Блок с подложкой и скруглением пишется в письмо дважды (см.
static/js/capabilities/background.js):

    <!--[if !mso]><!--> обычная версия <!--<![endif]-->
    <!--[if mso]> версия для Outlook <![endif]-->

Функции оставляют одну из версий без условных комментариев. Вложенные
блоки обрабатываются по стеку, а не регулярным выражением «от и до».
"""
import re

NOT_MSO_OPEN = '<!--[if !mso]><!-->'
NOT_MSO_CLOSE = '<!--<![endif]-->'
MSO_OPEN = '<!--[if mso]>'
MSO_CLOSE = '<![endif]-->'

_MARKERS = re.compile('|'.join(re.escape(m) for m in (
    NOT_MSO_OPEN, NOT_MSO_CLOSE, MSO_OPEN, MSO_CLOSE)))


def _keep_branch(html: str, keep: str) -> str:
    """Оставляет ветку ``keep`` ('mso' или 'plain'), вторую выбрасывает."""
    out = []
    stack = []
    pos = 0
    for marker in _MARKERS.finditer(html):
        if all(branch == keep for branch in stack):
            out.append(html[pos:marker.start()])
        token = marker.group(0)
        if token == NOT_MSO_OPEN:
            stack.append('plain')
        elif token == MSO_OPEN:
            stack.append('mso')
        elif stack:
            stack.pop()
        pos = marker.end()
    if all(branch == keep for branch in stack):
        out.append(html[pos:])
    return ''.join(out)


def keep_outlook_version(html: str) -> str:
    """Версия для Outlook (углы — картинками) для всех почтовых программ."""
    return _keep_branch(html, 'mso')


def keep_plain_version(html: str) -> str:
    """Обычная версия для всех: в Outlook углы подложки будут прямыми."""
    return _keep_branch(html, 'plain')
