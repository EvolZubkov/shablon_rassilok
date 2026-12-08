"""Встреча с исправленным RTF для Outlook 2013 и запасная обычная отправка."""
import datetime
import os
import struct
import sys
import zlib
from unittest.mock import MagicMock, patch

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
sys.path.insert(0, os.path.join(ROOT, 'src'))

import exchange_sender  # noqa: E402
from compressed_rtf import decompress  # noqa: E402
from meeting_rtf import pack_uncompressed  # noqa: E402
from meeting_rtf_body import RTF_FIELD, rebuild_rtf, send_with_fixed_rtf  # noqa: E402

START = datetime.datetime(2026, 6, 1, 10, 0)
END = datetime.datetime(2026, 6, 1, 11, 0)
HTML = '<td style="font-size:14px;"><img src="cid:pic" width="40"></td>'
RTF = (b'{\\rtf1\\fromhtml1{\\*\\htmltag0 <td style="font-size:14px;"><img src="cid:pic" width="40">}'
       b'\\pard\\plain\\objattph {\\f2\\fs16 text}}')


def _png(width: int, height: int) -> bytes:
    def chunk(kind, body):
        return (struct.pack('>I', len(body)) + kind + body
                + struct.pack('>I', zlib.crc32(kind + body) & 0xFFFFFFFF))
    ihdr = struct.pack('>IIBBBBB', width, height, 8, 2, 0, 0, 0)
    return b'\x89PNG\r\n\x1a\n' + chunk(b'IHDR', ihdr) + chunk(b'IEND', b'')


def _send(fixed_rtf_side_effect=None, first_save_error=None):
    """Отправка встречи с подменённым EWS; возвращает созданные CalendarItem."""
    items = []

    def make_item(**kwargs):
        item = MagicMock(name=f'item{len(items)}')
        if first_save_error and not items:
            item.save.side_effect = first_save_error
        items.append(item)
        return item

    with patch('exchange_sender.CalendarItem', side_effect=make_item), \
         patch('exchange_sender.HTMLBody'), \
         patch('exchange_sender._to_ews_datetime'), \
         patch('exchange_sender._to_attendees', return_value=[]), \
         patch('exchange_sender._convert_data_images_to_cid', return_value=(HTML, [])), \
         patch('exchange_sender.send_with_fixed_rtf', side_effect=fixed_rtf_side_effect) as fix:
        exchange_sender.exchange_send_meeting(MagicMock(), 'Встреча', HTML, to=['a@rt.ru'],
                                              start_dt=START, end_dt=END)
    return items, fix


def test_meeting_saved_unsent_then_sent_with_fixed_rtf():
    items, fix = _send()
    assert len(items) == 1
    items[0].save.assert_called_once_with(send_meeting_invitations='SendToNone')
    fix.assert_called_once()
    items[0].delete.assert_not_called()


def test_failed_rtf_fix_deletes_draft_and_sends_plain_meeting():
    items, _ = _send(fixed_rtf_side_effect=RuntimeError('EWS refused'))
    assert len(items) == 2
    items[0].delete.assert_called_once_with(send_meeting_cancellations='SendToNone')
    items[1].save.assert_called_once_with(send_meeting_invitations='SendToAllAndSaveCopy')


def test_failed_unsent_save_falls_back_to_plain_meeting():
    items, fix = _send(first_save_error=RuntimeError('no calendar access'))
    fix.assert_not_called()
    items[0].delete.assert_not_called()
    items[1].save.assert_called_once_with(send_meeting_invitations='SendToAllAndSaveCopy')


def test_rebuild_rtf_fixes_font_and_embeds_picture():
    rtf, layout_changes, embedded = rebuild_rtf(RTF, HTML, {'pic': _png(80, 80)})
    assert b'\\fs21 ' in rtf
    assert b'\\pict\\pngblip' in rtf and b'\\objattph' not in rtf
    assert b'\\picwgoal600' in rtf  # 40px в письме
    assert layout_changes >= 1 and embedded == 1


def test_send_with_fixed_rtf_updates_rtf_and_sends_invitations():
    stored = MagicMock()
    setattr(stored, RTF_FIELD, pack_uncompressed(RTF))
    account = MagicMock()
    account.calendar.get.return_value = stored
    picture = MagicMock(content_id='pic', content=_png(80, 80))

    send_with_fixed_rtf(account, MagicMock(id='ID'), HTML, [picture])

    account.calendar.get.assert_called_once_with(id='ID')
    stored.save.assert_called_once_with(update_fields=[RTF_FIELD],
                                        send_meeting_invitations='SendToAllAndSaveCopy')
    assert b'\\pngblip' in decompress(getattr(stored, RTF_FIELD))


def test_send_with_fixed_rtf_without_rtf_body_raises():
    stored = MagicMock()
    setattr(stored, RTF_FIELD, None)
    account = MagicMock()
    account.calendar.get.return_value = stored
    try:
        send_with_fixed_rtf(account, MagicMock(id='ID'), HTML, [])
    except ValueError:
        stored.save.assert_not_called()
    else:
        raise AssertionError('ValueError expected')
