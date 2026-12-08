r"""meeting_rtf_body.py — RTF-тело встречи для Outlook 2013 через EWS.

Outlook 2013 рисует встречу не по HTML, а по RTF, который Exchange собирает
из HTML сам — с ошибками: картинки становятся значками вложений, шрифты
мельчают, таблицы разъезжаются. Поэтому встреча сохраняется без рассылки,
её RTF переписывается (``meeting_rtf_layout`` + ``meeting_rtf``), и только
потом приглашения уходят участникам вместе с исправленным RTF.
"""
import logging

try:
    from compressed_rtf import decompress
    from meeting_rtf import display_widths, embed_pictures, pack_uncompressed
    from meeting_rtf_layout import fix_layout
except ImportError:  # импорт как src.meeting_rtf_body без src в sys.path
    from src.compressed_rtf import decompress
    from src.meeting_rtf import display_widths, embed_pictures, pack_uncompressed
    from src.meeting_rtf_layout import fix_layout

try:
    from exchangelib import CalendarItem, ExtendedProperty
except ImportError:  # pragma: no cover - exchangelib есть во всех сборках
    CalendarItem = ExtendedProperty = None

_logger = logging.getLogger(__name__)

RTF_FIELD = 'x_rtf_compressed'


if ExtendedProperty is not None:
    class _RtfCompressed(ExtendedProperty):
        property_tag = 0x1009  # PidTagRtfCompressed
        property_type = 'Binary'

    try:
        CalendarItem.register(RTF_FIELD, _RtfCompressed)
    except ValueError:  # уже зарегистрировано (повторный импорт)
        pass


def rebuild_rtf(rtf: bytes, html_with_cid: str, pictures: dict) -> tuple:
    """Исправляет размеры и вшивает картинки.

    :param pictures: ``{cid: байты картинки}``
    :returns: (новый RTF, правок размеров, вшито картинок)
    """
    rtf, layout_changes = fix_layout(rtf)
    rtf, embedded = embed_pictures(rtf, pictures, display_widths(html_with_cid))
    return rtf, layout_changes, embedded


def send_with_fixed_rtf(account, item, html_with_cid: str, inline_attachments: list) -> None:
    """Переписывает RTF уже сохранённой (не разосланной) встречи и рассылает её.

    :raises ValueError: у встречи нет RTF-тела
    :raises Exception: ошибки EWS — вызывающий решает, как отправить иначе
    """
    stored = account.calendar.get(id=item.id)
    compressed = getattr(stored, RTF_FIELD, None)
    if not compressed:
        raise ValueError('у встречи нет RTF-тела')
    pictures = {a.content_id: a.content for a in inline_attachments if a.content_id}
    rtf, layout_changes, embedded = rebuild_rtf(decompress(compressed), html_with_cid, pictures)
    setattr(stored, RTF_FIELD, pack_uncompressed(rtf))
    stored.save(update_fields=[RTF_FIELD], send_meeting_invitations='SendToAllAndSaveCopy')
    _logger.info('send_meeting: RTF fixed (layout=%d, pictures=%d/%d), invitations sent',
                 layout_changes, embedded, len(pictures))
