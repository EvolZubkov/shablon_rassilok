"""
tests/test_exchange_sender.py

Тесты для exchange_sender.py:
- parse_datetime
- parse_recipients
- validate_recipients
- _convert_data_images_to_cid
- exchange_send_email (mock)
- exchange_send_meeting (mock)
- вложения (attachments)

Запуск:
    pytest tests/test_exchange_sender.py -v
"""

import base64
import datetime
import pytest
from unittest.mock import MagicMock, patch, call

# Патчим exchangelib до импорта модуля
import sys
from unittest.mock import MagicMock

# Мокаем exchangelib если не установлен
exchangelib_mock = MagicMock()
sys.modules.setdefault('exchangelib', exchangelib_mock)
sys.modules.setdefault('exchangelib.errors', MagicMock())
sys.modules.setdefault('pytz', MagicMock())

from exchange_sender import (
    parse_datetime,
    parse_recipients,
    validate_recipients,
    _convert_data_images_to_cid,
    exchange_send_email,
    exchange_send_meeting,
    exchange_save_draft,
    _to_ews_datetime,
    _to_mailboxes,
    _to_attendees,
    suggest_recipients,
)


# ─── parse_datetime ────────────────────────────────────────────────────────

class TestParseDatetime:

    def test_valid_iso(self):
        dt = parse_datetime('2025-06-01T10:00:00')
        assert dt == datetime.datetime(2025, 6, 1, 10, 0, 0)

    def test_valid_with_minutes(self):
        dt = parse_datetime('2025-12-31T23:59:00')
        assert dt.hour == 23
        assert dt.minute == 59

    def test_empty_raises(self):
        with pytest.raises(ValueError, match='Пустая строка'):
            parse_datetime('')

    def test_none_raises(self):
        with pytest.raises(ValueError):
            parse_datetime(None)

    def test_date_only_raises(self):
        with pytest.raises(ValueError, match='Некорректный формат'):
            parse_datetime('2025-06-01')

    def test_invalid_format_raises(self):
        with pytest.raises(ValueError):
            parse_datetime('not-a-date')

    def test_string_coercion(self):
        # Должен принимать строку
        dt = parse_datetime('2025-01-15T08:30:00')
        assert dt.year == 2025


# ─── parse_recipients ──────────────────────────────────────────────────────

class TestParseRecipients:

    def test_list_input(self):
        result = parse_recipients(['a@rt.ru', 'b@rt.ru'])
        assert result == ['a@rt.ru', 'b@rt.ru']

    def test_string_input(self):
        result = parse_recipients('a@rt.ru, b@rt.ru')
        assert result == ['a@rt.ru', 'b@rt.ru']

    def test_string_with_spaces(self):
        result = parse_recipients('  a@rt.ru ,  b@rt.ru  ')
        assert result == ['a@rt.ru', 'b@rt.ru']

    def test_empty_string(self):
        assert parse_recipients('') == []

    def test_none(self):
        assert parse_recipients(None) == []

    def test_filters_empty_entries(self):
        result = parse_recipients(['a@rt.ru', '', '  '])
        assert result == ['a@rt.ru']

    def test_single_email(self):
        assert parse_recipients('a@rt.ru') == ['a@rt.ru']


# ─── validate_recipients ──────────────────────────────────────────────────

class TestValidateRecipients:

    def test_valid_emails(self):
        # Не должно бросать исключение
        validate_recipients(['a@rt.ru', 'b@company.com'])

    def test_invalid_email_raises(self):
        with pytest.raises(ValueError, match='Некорректные адреса'):
            validate_recipients(['not-an-email'])

    def test_empty_list_ok(self):
        validate_recipients([])

    def test_mixed_valid_invalid_raises(self):
        with pytest.raises(ValueError):
            validate_recipients(['a@rt.ru', 'bad-email'])


# ─── _convert_data_images_to_cid ──────────────────────────────────────────

class TestConvertDataImages:

    def _make_data_uri(self, content=b'fake-image-data', mime='image/png'):
        b64 = base64.b64encode(content).decode()
        return f'src="data:{mime};base64,{b64}"'

    def test_replaces_data_uri_with_cid(self):
        src = self._make_data_uri()
        html = f'<img {src}>'
        result_html, attachments = _convert_data_images_to_cid(html)
        assert 'src="cid:' in result_html
        assert 'data:' not in result_html
        assert len(attachments) == 1

    def test_multiple_images(self):
        src1 = self._make_data_uri(b'img1')
        src2 = self._make_data_uri(b'img2')
        html = f'<img {src1}><img {src2}>'
        result_html, attachments = _convert_data_images_to_cid(html)
        assert len(attachments) == 2
        assert result_html.count('src="cid:') == 2

    def test_no_images(self):
        html = '<p>текст без картинок</p>'
        result_html, attachments = _convert_data_images_to_cid(html)
        assert result_html == html
        assert attachments == []

    def test_attachment_has_correct_content(self):
        content = b'real-image-bytes'
        src = self._make_data_uri(content)
        html = f'<img {src}>'
        _, attachments = _convert_data_images_to_cid(html)
        assert attachments[0].content == content

    def test_attachment_content_type(self):
        src = self._make_data_uri(mime='image/jpeg')
        html = f'<img {src}>'
        _, attachments = _convert_data_images_to_cid(html)
        assert attachments[0].content_type == 'image/jpeg'

    def test_non_image_data_uri_ignored(self):
        # data: без image — не трогаем (не должно быть в письмах)
        html = '<p>текст</p>'
        result, atts = _convert_data_images_to_cid(html)
        assert atts == []

    def test_invalid_base64_skipped(self):
        html = 'src="data:image/png;base64,NOT_VALID_BASE64!!!"'
        # Не должно крашиться
        result, atts = _convert_data_images_to_cid(html)
        assert len(atts) == 0


# ─── exchange_send_email ──────────────────────────────────────────────────

class TestExchangeSendEmail:

    def _make_account(self):
        account = MagicMock()
        return account

    def _make_message_cls(self):
        """Патч для exchangelib.Message"""
        msg = MagicMock()
        return msg

    def test_sends_basic_email(self):
        account = self._make_account()
        with patch('exchange_sender.Message') as MockMsg, \
             patch('exchange_sender.HTMLBody') as MockBody, \
             patch('exchange_sender._convert_data_images_to_cid',
                   return_value=('<p>html</p>', [])):
            instance = MagicMock()
            MockMsg.return_value = instance
            exchange_send_email(
                account, 'Тема', '<p>html</p>',
                to=['a@rt.ru']
            )
            instance.send.assert_called_once()

    def test_raises_if_no_recipients(self):
        account = self._make_account()
        with pytest.raises(ValueError, match='Не указаны получатели'):
            exchange_send_email(account, 'Тема', '<p>html</p>',
                                to=[], cc=[], bcc=[])

    def test_raises_on_invalid_to(self):
        account = self._make_account()
        with pytest.raises(ValueError, match='Некорректные адреса'):
            exchange_send_email(account, 'Тема', '<p>html</p>',
                                to=['not-email'])

    def test_attaches_user_files(self):
        account = self._make_account()
        content = base64.b64encode(b'file-content').decode()
        attachments = [
            {'name': 'test.pdf', 'content': content,
             'mime_type': 'application/pdf'}
        ]
        with patch('exchange_sender.Message') as MockMsg, \
             patch('exchange_sender.HTMLBody'), \
             patch('exchange_sender.FileAttachment') as MockFileAtt, \
             patch('exchange_sender._convert_data_images_to_cid',
                   return_value=('<p>html</p>', [])):
            instance = MagicMock()
            MockMsg.return_value = instance
            exchange_send_email(
                account, 'Тема', '<p>html</p>',
                to=['a@rt.ru'],
                attachments=attachments
            )
            # FileAttachment должен был создаться
            MockFileAtt.assert_called_once()
            call_kwargs = MockFileAtt.call_args[1]
            assert call_kwargs['name'] == 'test.pdf'
            assert call_kwargs['content'] == b'file-content'
            # attach должен был вызваться
            instance.attach.assert_called()

    def test_multiple_attachments(self):
        account = self._make_account()
        def make_att(name):
            return {
                'name': name,
                'content': base64.b64encode(b'data').decode(),
                'mime_type': 'application/octet-stream'
            }
        attachments = [make_att('a.pdf'), make_att('b.docx'), make_att('c.xlsx')]
        with patch('exchange_sender.Message') as MockMsg, \
             patch('exchange_sender.HTMLBody'), \
             patch('exchange_sender.FileAttachment'), \
             patch('exchange_sender._convert_data_images_to_cid',
                   return_value=('<p>html</p>', [])):
            instance = MagicMock()
            MockMsg.return_value = instance
            exchange_send_email(
                account, 'Тема', '<p>html</p>',
                to=['a@rt.ru'],
                attachments=attachments
            )
            assert instance.attach.call_count == 3

    def test_no_attachments_works(self):
        account = self._make_account()
        with patch('exchange_sender.Message') as MockMsg, \
             patch('exchange_sender.HTMLBody'), \
             patch('exchange_sender._convert_data_images_to_cid',
                   return_value=('<p>html</p>', [])):
            instance = MagicMock()
            MockMsg.return_value = instance
            exchange_send_email(
                account, 'Тема', '<p>html</p>',
                to=['a@rt.ru'],
                attachments=None
            )
            instance.send.assert_called_once()

    def test_cc_and_bcc(self):
        account = self._make_account()
        with patch('exchange_sender.Message') as MockMsg, \
             patch('exchange_sender.HTMLBody'), \
             patch('exchange_sender._convert_data_images_to_cid',
                   return_value=('<p>html</p>', [])):
            instance = MagicMock()
            MockMsg.return_value = instance
            exchange_send_email(
                account, 'Тема', '<p>html</p>',
                to=['a@rt.ru'],
                cc=['cc@rt.ru'],
                bcc=['bcc@rt.ru']
            )
            call_kwargs = MockMsg.call_args[1]
            assert call_kwargs['cc_recipients'] is not None
            assert call_kwargs['bcc_recipients'] is not None


# ─── exchange_send_meeting ────────────────────────────────────────────────

class TestExchangeSendMeeting:

    def _dates(self, offset_hours=1):
        start = datetime.datetime(2025, 6, 1, 10, 0, 0)
        end = start + datetime.timedelta(hours=offset_hours)
        return start, end

    def test_raises_if_no_attendees(self):
        account = MagicMock()
        start, end = self._dates()
        with pytest.raises(ValueError, match='Не указаны участники'):
            exchange_send_meeting(
                account, 'Встреча', '<p>html</p>',
                to=[], bcc=[],
                start_dt=start, end_dt=end
            )

    def test_raises_if_end_before_start(self):
        account = MagicMock()
        start = datetime.datetime(2025, 6, 1, 10, 0, 0)
        end = datetime.datetime(2025, 6, 1, 9, 0, 0)
        with pytest.raises(ValueError, match='позже начала'):
            exchange_send_meeting(
                account, 'Встреча', '<p>html</p>',
                to=['a@rt.ru'],
                start_dt=start, end_dt=end
            )

    def test_raises_if_no_dates(self):
        account = MagicMock()
        with pytest.raises(ValueError, match='обязательны'):
            exchange_send_meeting(
                account, 'Встреча', '<p>html</p>',
                to=['a@rt.ru'],
                start_dt=None, end_dt=None
            )

    def test_raises_on_invalid_attendee(self):
        account = MagicMock()
        start, end = self._dates()
        with pytest.raises(ValueError):
            exchange_send_meeting(
                account, 'Встреча', '<p>html</p>',
                to=['not-email'],
                start_dt=start, end_dt=end
            )

    def test_attaches_user_files(self):
        account = MagicMock()
        account.calendar = MagicMock()
        start, end = self._dates()
        content = base64.b64encode(b'file').decode()
        attachments = [
            {'name': 'agenda.pdf', 'content': content,
             'mime_type': 'application/pdf'}
        ]
        with patch('exchange_sender.CalendarItem') as MockCal, \
             patch('exchange_sender.HTMLBody'), \
             patch('exchange_sender.EWSDateTime'), \
             patch('exchange_sender.EWSTimeZone') as MockTZ, \
             patch('exchange_sender.FileAttachment') as MockFileAtt, \
             patch('exchange_sender.send_with_fixed_rtf'), \
             patch('exchange_sender._convert_data_images_to_cid',
                   return_value=('<p>html</p>', [])):
            MockTZ.from_pytz.return_value = MagicMock()
            item = MagicMock()
            MockCal.return_value = item
            exchange_send_meeting(
                account, 'Встреча', '<p>html</p>',
                to=['a@rt.ru'],
                start_dt=start, end_dt=end,
                attachments=attachments
            )
            MockFileAtt.assert_called_once()
            call_kwargs = MockFileAtt.call_args[1]
            assert call_kwargs['name'] == 'agenda.pdf'
            assert call_kwargs['content'] == b'file'

    def test_no_attachments_works(self):
        account = MagicMock()
        account.calendar = MagicMock()
        start, end = self._dates()
        with patch('exchange_sender.CalendarItem') as MockCal, \
             patch('exchange_sender.HTMLBody'), \
             patch('exchange_sender.EWSDateTime'), \
             patch('exchange_sender.EWSTimeZone') as MockTZ, \
             patch('exchange_sender.send_with_fixed_rtf') as fix_rtf, \
             patch('exchange_sender._convert_data_images_to_cid',
                   return_value=('<p>html</p>', [])):
            MockTZ.from_pytz.return_value = MagicMock()
            item = MagicMock()
            MockCal.return_value = item
            exchange_send_meeting(
                account, 'Встреча', '<p>html</p>',
                to=['a@rt.ru'],
                start_dt=start, end_dt=end,
                attachments=None
            )
            # Сохранение без рассылки, приглашения уходят вместе с исправленным RTF.
            item.save.assert_called_once_with(send_meeting_invitations='SendToNone')
            fix_rtf.assert_called_once()

    def test_equal_start_end_raises(self):
        account = MagicMock()
        dt = datetime.datetime(2025, 6, 1, 10, 0, 0)
        with pytest.raises(ValueError, match='позже начала'):
            exchange_send_meeting(
                account, 'Встреча', '<p>html</p>',
                to=['a@rt.ru'],
                start_dt=dt, end_dt=dt
            )

class TestInlineAndUserAttachmentsTogether:

    def test_inline_images_and_user_files_both_attached(self):
        """Inline картинки из письма + пользовательские файлы — оба типа должны быть прикреплены"""
        account = MagicMock()
        img_data = b'\x89PNG\r\n'
        b64_img = base64.b64encode(img_data).decode()
        html = f'<img src="data:image/png;base64,{b64_img}">'

        user_file_content = base64.b64encode(b'pdf-content').decode()
        user_attachments = [
            {'name': 'report.pdf', 'content': user_file_content,
             'mime_type': 'application/pdf'}
        ]

        with patch('exchange_sender.Message') as MockMsg, \
             patch('exchange_sender.HTMLBody'), \
             patch('exchange_sender.FileAttachment') as MockFileAtt:
            instance = MagicMock()
            MockMsg.return_value = instance

            exchange_send_email(
                account, 'Тема', html,
                to=['a@rt.ru'],
                attachments=user_attachments
            )

            # attach должен вызваться минимум 2 раза:
            # 1 — inline картинка, 1 — пользовательский файл
            assert instance.attach.call_count >= 2

    def test_invalid_base64_in_user_attachment_skipped(self):
        """Невалидный base64 в вложении не должен крашить отправку"""
        account = MagicMock()
        bad_attachments = [
            {'name': 'bad.pdf', 'content': 'NOT_VALID_BASE64!!!',
             'mime_type': 'application/pdf'}
        ]

        with patch('exchange_sender.Message') as MockMsg, \
             patch('exchange_sender.HTMLBody'), \
             patch('exchange_sender._convert_data_images_to_cid',
                   return_value=('<p>html</p>', [])):
            instance = MagicMock()
            MockMsg.return_value = instance

            # Не должно падать
            exchange_send_email(
                account, 'Тема', '<p>html</p>',
                to=['a@rt.ru'],
                attachments=bad_attachments
            )
            instance.send.assert_called_once()

    def test_attachment_mime_type_defaults_to_octet_stream(self):
        """Если mime_type не указан — используется application/octet-stream"""
        account = MagicMock()
        content = base64.b64encode(b'data').decode()
        attachments = [{'name': 'file.bin', 'content': content}]  # без mime_type

        with patch('exchange_sender.Message') as MockMsg, \
             patch('exchange_sender.HTMLBody'), \
             patch('exchange_sender.FileAttachment') as MockFileAtt, \
             patch('exchange_sender._convert_data_images_to_cid',
                   return_value=('<p>html</p>', [])):
            instance = MagicMock()
            MockMsg.return_value = instance

            exchange_send_email(
                account, 'Тема', '<p>html</p>',
                to=['a@rt.ru'],
                attachments=attachments
            )

            call_kwargs = MockFileAtt.call_args[1]
            assert call_kwargs['content_type'] == 'application/octet-stream'


# ─── exchange_save_draft ──────────────────────────────────────────────────────

class TestExchangeSaveDraft:
    """exchange_save_draft() — сохранение письма в папку Черновики без отправки."""

    def _make_account(self):
        account = MagicMock()
        account.drafts = MagicMock()
        return account

    def test_saves_to_drafts_folder(self):
        account = self._make_account()
        with patch('exchange_sender.Message') as MockMsg, \
             patch('exchange_sender.HTMLBody'), \
             patch('exchange_sender._convert_data_images_to_cid',
                   return_value=('<p>html</p>', [])):
            instance = MagicMock()
            MockMsg.return_value = instance
            exchange_save_draft(account, 'Тема черновика', '<p>html</p>', to=['a@rt.ru'])

            call_kwargs = MockMsg.call_args[1]
            assert call_kwargs['folder'] is account.drafts

    def test_calls_save_not_send(self):
        account = self._make_account()
        with patch('exchange_sender.Message') as MockMsg, \
             patch('exchange_sender.HTMLBody'), \
             patch('exchange_sender._convert_data_images_to_cid',
                   return_value=('<p>html</p>', [])):
            instance = MagicMock()
            MockMsg.return_value = instance
            exchange_save_draft(account, 'Тема', '<p>html</p>', to=['a@rt.ru'])

            instance.save.assert_called_once()
            instance.send.assert_not_called()

    def test_invalid_recipient_raises(self):
        account = self._make_account()
        with pytest.raises(ValueError, match='Некорректные адреса'):
            exchange_save_draft(account, 'Тема', '<p>html</p>', to=['not-email'])

    def test_cc_and_bcc_passed(self):
        account = self._make_account()
        with patch('exchange_sender.Message') as MockMsg, \
             patch('exchange_sender.HTMLBody'), \
             patch('exchange_sender._convert_data_images_to_cid',
                   return_value=('<p>html</p>', [])):
            instance = MagicMock()
            MockMsg.return_value = instance
            exchange_save_draft(
                account, 'Тема', '<p>html</p>',
                to=['a@rt.ru'], cc=['cc@rt.ru'], bcc=['bcc@rt.ru']
            )
            call_kwargs = MockMsg.call_args[1]
            assert call_kwargs['cc_recipients'] is not None
            assert call_kwargs['bcc_recipients'] is not None

    def test_no_recipients_saves_ok(self):
        account = self._make_account()
        with patch('exchange_sender.Message') as MockMsg, \
             patch('exchange_sender.HTMLBody'), \
             patch('exchange_sender._convert_data_images_to_cid',
                   return_value=('<p>html</p>', [])):
            instance = MagicMock()
            MockMsg.return_value = instance
            # Черновик можно сохранить без получателей — to=[]
            exchange_save_draft(account, 'Тема', '<p>html</p>', to=[])
            instance.save.assert_called_once()

    def test_user_attachments_attached(self):
        account = self._make_account()
        content = base64.b64encode(b'pdf-content').decode()
        attachments = [{'name': 'doc.pdf', 'content': content, 'mime_type': 'application/pdf'}]
        with patch('exchange_sender.Message') as MockMsg, \
             patch('exchange_sender.HTMLBody'), \
             patch('exchange_sender.FileAttachment') as MockFileAtt, \
             patch('exchange_sender._convert_data_images_to_cid',
                   return_value=('<p>html</p>', [])):
            instance = MagicMock()
            MockMsg.return_value = instance
            exchange_save_draft(
                account, 'Тема', '<p>html</p>',
                to=['a@rt.ru'], attachments=attachments
            )
            MockFileAtt.assert_called_once()
            instance.attach.assert_called()

    def test_inline_images_converted_to_cid(self):
        account = self._make_account()
        img_data = b'\x89PNG\r\n'
        b64_img = base64.b64encode(img_data).decode()
        html = f'<img src="data:image/png;base64,{b64_img}">'
        with patch('exchange_sender.Message') as MockMsg, \
             patch('exchange_sender.HTMLBody'), \
             patch('exchange_sender.FileAttachment'):
            instance = MagicMock()
            MockMsg.return_value = instance
            exchange_save_draft(account, 'Тема', html, to=['a@rt.ru'])
            instance.attach.assert_called()

    def test_exchange_error_wrapped(self):
        account = self._make_account()
        with patch('exchange_sender.Message') as MockMsg, \
             patch('exchange_sender.HTMLBody'), \
             patch('exchange_sender._convert_data_images_to_cid',
                   return_value=('<p>html</p>', [])):
            instance = MagicMock()
            instance.save.side_effect = RuntimeError('EWS 503')
            MockMsg.return_value = instance
            with pytest.raises((RuntimeError, ConnectionError)):
                exchange_save_draft(account, 'Тема', '<p>html</p>', to=['a@rt.ru'])


# ─── Отложенная отправка (send_at / DeferredDeliveryTime) ─────────────────────

class TestDeferredDelivery:

    def _make_account(self):
        account = MagicMock()
        return account

    def test_send_at_sets_deferred_delivery_time(self):
        account = self._make_account()
        send_at = datetime.datetime(2026, 9, 1, 10, 0, 0)
        with patch('exchange_sender.Message') as MockMsg, \
             patch('exchange_sender.HTMLBody'), \
             patch('exchange_sender.EWSDateTime'), \
             patch('exchange_sender.EWSTimeZone') as MockTZ, \
             patch('exchange_sender._convert_data_images_to_cid',
                   return_value=('<p>html</p>', [])):
            MockTZ.from_pytz.return_value = MagicMock()
            instance = MagicMock()
            MockMsg.return_value = instance
            exchange_send_email(
                account, 'Тема', '<p>html</p>',
                to=['a@rt.ru'], send_at=send_at
            )
            # deferred_delivery_time был явно присвоен через instance.attr = value
            assert 'deferred_delivery_time' in instance.__dict__

    def test_without_send_at_no_deferred_time(self):
        account = self._make_account()
        with patch('exchange_sender.Message') as MockMsg, \
             patch('exchange_sender.HTMLBody'), \
             patch('exchange_sender._convert_data_images_to_cid',
                   return_value=('<p>html</p>', [])):
            instance = MagicMock()
            MockMsg.return_value = instance
            exchange_send_email(
                account, 'Тема', '<p>html</p>',
                to=['a@rt.ru'], send_at=None
            )
            # deferred_delivery_time НЕ должен быть присвоен явно
            assert 'deferred_delivery_time' not in instance.__dict__

    def test_send_at_still_calls_send(self):
        account = self._make_account()
        send_at = datetime.datetime(2026, 9, 1, 10, 0, 0)
        with patch('exchange_sender.Message') as MockMsg, \
             patch('exchange_sender.HTMLBody'), \
             patch('exchange_sender.EWSDateTime'), \
             patch('exchange_sender.EWSTimeZone') as MockTZ, \
             patch('exchange_sender._convert_data_images_to_cid',
                   return_value=('<p>html</p>', [])):
            MockTZ.from_pytz.return_value = MagicMock()
            instance = MagicMock()
            MockMsg.return_value = instance
            exchange_send_email(
                account, 'Тема', '<p>html</p>',
                to=['a@rt.ru'], send_at=send_at
            )
            instance.send.assert_called_once()

    def _send_deferred(self, account, instance, **kwargs):
        send_at = datetime.datetime(2026, 9, 1, 10, 0, 0)
        sentinel = object()
        instance.account = account
        with patch('exchange_sender.Message', return_value=instance),              patch('exchange_sender.HTMLBody'),              patch('exchange_sender.Mailbox'),              patch('exchange_sender._to_ews_datetime', return_value=sentinel) as to_ews,              patch('exchange_sender._convert_data_images_to_cid',
                   return_value=('<p>html</p>', [])):
            result = exchange_send_email(account, 'Тема', '<p>html</p>',
                                         to=['a@rt.ru'], send_at=send_at,
                                         timezone=4.0, **kwargs)
        to_ews.assert_any_call(send_at, 4.0)
        return result, sentinel

    def test_deferred_is_saved_to_outbox_then_submitted(self):
        """Как у Outlook: один объект в «Исходящих», после доставки копия в «Отправленных»."""
        account = self._make_account()
        instance = MagicMock()
        order = []
        instance.save.side_effect = lambda *a, **k: order.append(('save', instance.folder))
        instance.send.side_effect = lambda *a, **k: order.append(('send', k))

        copy_skipped, sentinel = self._send_deferred(account, instance)

        assert copy_skipped is False
        assert order == [
            ('save', account.outbox),
            ('send', {'save_copy': True, 'copy_to_folder': account.sent}),
        ]
        assert instance.__dict__['deferred_delivery_time'] is sentinel
        assert instance.__dict__['client_deferred_delivery_time'] is sentinel

    def test_deferred_submit_failure_removes_saved_item(self):
        """Если отправка не удалась, в «Исходящих» не должен остаться неотправленный черновик."""
        account = self._make_account()
        instance = MagicMock()
        instance.send.side_effect = RuntimeError('boom')

        with pytest.raises(RuntimeError):
            self._send_deferred(account, instance)

        instance.delete.assert_called_once()

    def test_deferred_send_as_mailbox_falls_back_without_copy(self):
        """Ящик только с SendAs: «Исходящих» нет, отправляем без копии."""
        account = self._make_account()
        instance = MagicMock()
        instance.save.side_effect = Exception('ErrorFolderNotFound')
        instance.send.side_effect = [Exception('ErrorFolderNotFound'), None]

        copy_skipped, _ = self._send_deferred(account, instance)

        assert copy_skipped is True
        assert instance.send.call_args_list[-1] == call(save_copy=False)


class TestToEwsDatetime:
    """_to_ews_datetime: конвертация datetime в EWSDateTime."""

    def test_local_time_converted_to_utc_by_user_offset(self):
        dt = datetime.datetime(2026, 9, 1, 10, 30, 0)
        with patch('exchange_sender.EWSDateTime') as MockEWSDT:
            _to_ews_datetime(dt, 4.0)
            args = MockEWSDT.call_args[0]
            # 10:30 в UTC+4 — это 06:30 UTC
            assert args[:6] == (2026, 9, 1, 6, 30, 0)

    def test_date_rolls_over_when_converting_to_utc(self):
        dt = datetime.datetime(2026, 1, 1, 1, 0, 0)
        with patch('exchange_sender.EWSDateTime') as MockEWSDT:
            _to_ews_datetime(dt, 3.0)
            args = MockEWSDT.call_args[0]
            # 01:00 1 января в UTC+3 — это 22:00 31 декабря UTC
            assert args[:6] == (2025, 12, 31, 22, 0, 0)

    def test_invalid_offset_falls_back_to_default(self):
        dt = datetime.datetime(2026, 9, 1, 10, 0, 0)
        with patch('exchange_sender.EWSDateTime') as MockEWSDT:
            _to_ews_datetime(dt, 'abc')
            assert MockEWSDT.call_args[0][3] == 7   # по умолчанию UTC+3


# ─── exchange_send_email: importance + read_receipt ──────────────────────────

class TestExchangeSendEmailImportance:
    """exchange_send_email должен устанавливать важность и read_receipt на объекте Message."""

    def _make_account(self):
        acc = MagicMock()
        acc.primary_smtp_address = 'sender@test.ru'
        return acc

    def _send(self, account, importance='normal', read_receipt=False):
        msg_mock = MagicMock()
        with patch('exchange_sender.Message', return_value=msg_mock), \
             patch('exchange_sender._convert_data_images_to_cid',
                   return_value=('<p/>', [])), \
             patch('exchange_sender._to_mailboxes', return_value=[]):
            exchange_send_email(
                account, 'Subject', '<p/>', ['to@test.ru'],
                importance=importance, read_receipt=read_receipt,
            )
        return msg_mock

    def test_importance_high_sets_attribute(self):
        msg = self._send(self._make_account(), importance='high')
        assert msg.importance == 'High'

    def test_importance_low_sets_attribute(self):
        msg = self._send(self._make_account(), importance='low')
        assert msg.importance == 'Low'

    def test_importance_normal_not_set(self):
        msg = self._send(self._make_account(), importance='normal')
        # importance не должен быть установлен вообще
        assert not hasattr(msg, 'importance') or msg.importance != 'Normal'

    def test_importance_default_not_set(self):
        msg = self._send(self._make_account())
        # При дефолтном значении 'normal' атрибут не устанавливается
        try:
            val = msg.importance
            assert val != 'High' and val != 'Low'
        except AttributeError:
            pass  # тоже ок — атрибут не задан

    def test_read_receipt_true_sets_flag(self):
        msg = self._send(self._make_account(), read_receipt=True)
        assert msg.is_read_receipt_requested is True

    def test_read_receipt_false_not_set(self):
        msg = self._send(self._make_account(), read_receipt=False)
        # Не должен быть установлен в True
        try:
            assert msg.is_read_receipt_requested is not True
        except AttributeError:
            pass  # атрибут не установлен — тоже ок

    def test_importance_map_covers_all_levels(self):
        from exchange_sender import _IMPORTANCE_MAP
        assert _IMPORTANCE_MAP['low']    == 'Low'
        assert _IMPORTANCE_MAP['normal'] == 'Normal'
        assert _IMPORTANCE_MAP['high']   == 'High'

    def test_unknown_importance_defaults_to_normal(self):
        msg = self._send(self._make_account(), importance='unknown')
        # Не должен упасть; устанавливает Normal или ничего
        msg.send.assert_called_once()

    def test_send_called_once(self):
        msg = self._send(self._make_account(), importance='high', read_receipt=True)
        msg.send.assert_called_once()


# ─── /api/send/email: importance + read_receipt ──────────────────────────────

class TestSendEmailApiImportance:
    """Flask-эндпоинт /api/send/email должен передавать importance и read_receipt."""

    def _mock_creds(self):
        return {
            'server': 'cas.test.ru', 'username': 'u', 'password': 'p',
            'from_email': 'u@test.ru', 'auth_type': 'ntlm', 'krb_realm': '',
        }

    def test_high_importance_passed_to_sender(self, client):
        captured = {}
        def capture(*args, **kwargs):
            captured.update(kwargs)

        with patch.object(email_app, 'credentials_exist', return_value=True), \
             patch.object(email_app, 'load_credentials', return_value=self._mock_creds()), \
             patch.object(email_app, 'connect_exchange', return_value=MagicMock()), \
             patch.object(email_app, 'exchange_send_email', side_effect=capture), \
             patch.object(email_app, 'prepare_html_for_email', return_value='<p/>'), \
             patch.object(email_app, 'parse_recipients', return_value=['to@test.ru']):
            client.post('/api/send/email', json={
                'subject':    'Test',
                'to':         ['to@test.ru'],
                'html_body':  '<p>Hi</p>',
                'importance': 'high',
            })
        assert captured.get('importance') == 'high'

    def test_read_receipt_passed_to_sender(self, client):
        captured = {}
        def capture(*args, **kwargs):
            captured.update(kwargs)

        with patch.object(email_app, 'credentials_exist', return_value=True), \
             patch.object(email_app, 'load_credentials', return_value=self._mock_creds()), \
             patch.object(email_app, 'connect_exchange', return_value=MagicMock()), \
             patch.object(email_app, 'exchange_send_email', side_effect=capture), \
             patch.object(email_app, 'prepare_html_for_email', return_value='<p/>'), \
             patch.object(email_app, 'parse_recipients', return_value=['to@test.ru']):
            client.post('/api/send/email', json={
                'subject':      'Test',
                'to':           ['to@test.ru'],
                'html_body':    '<p>Hi</p>',
                'read_receipt': True,
            })
        assert captured.get('read_receipt') is True

    def test_default_importance_normal(self, client):
        captured = {}
        def capture(*args, **kwargs):
            captured.update(kwargs)

        with patch.object(email_app, 'credentials_exist', return_value=True), \
             patch.object(email_app, 'load_credentials', return_value=self._mock_creds()), \
             patch.object(email_app, 'connect_exchange', return_value=MagicMock()), \
             patch.object(email_app, 'exchange_send_email', side_effect=capture), \
             patch.object(email_app, 'prepare_html_for_email', return_value='<p/>'), \
             patch.object(email_app, 'parse_recipients', return_value=['to@test.ru']):
            client.post('/api/send/email', json={
                'subject': 'Test', 'to': ['to@test.ru'], 'html_body': '<p/>',
            })
        assert captured.get('importance') == 'normal'

    def test_default_read_receipt_false(self, client):
        captured = {}
        def capture(*args, **kwargs):
            captured.update(kwargs)

        with patch.object(email_app, 'credentials_exist', return_value=True), \
             patch.object(email_app, 'load_credentials', return_value=self._mock_creds()), \
             patch.object(email_app, 'connect_exchange', return_value=MagicMock()), \
             patch.object(email_app, 'exchange_send_email', side_effect=capture), \
             patch.object(email_app, 'prepare_html_for_email', return_value='<p/>'), \
             patch.object(email_app, 'parse_recipients', return_value=['to@test.ru']):
            client.post('/api/send/email', json={
                'subject': 'Test', 'to': ['to@test.ru'], 'html_body': '<p/>',
            })
        assert captured.get('read_receipt') is False

# ─── suggest_recipients ────────────────────────────────────────────────────

def _mb(name, email):
    m = MagicMock()
    m.name = name
    m.email_address = email
    return m


class TestSuggestRecipients:
    """Подсказки адресов через EWS ResolveNames (адресная книга)."""

    def _run(self, results, query='зубк', limit=8):
        account = MagicMock()
        rn = MagicMock()
        rn.return_value.call.return_value = iter(results)
        services = MagicMock(ResolveNames=rn)
        with patch.dict(sys.modules, {'exchangelib.services': services}):
            out = suggest_recipients(account, query, limit)
        return out, rn

    def test_returns_name_and_email(self):
        out, _ = self._run([(_mb('Зубков Евгений', 'Zubkov.E@rt.ru'), None)])
        assert out == [{'name': 'Зубков Евгений', 'email': 'zubkov.e@rt.ru'}]

    def test_accepts_bare_mailbox_without_tuple(self):
        out, _ = self._run([_mb('Иванов', 'ivanov@rt.ru')])
        assert out == [{'name': 'Иванов', 'email': 'ivanov@rt.ru'}]

    def test_skips_entries_without_smtp_address(self):
        out, _ = self._run([(_mb('Группа', None), None), (_mb('Без', 'нет-собаки'), None)])
        assert out == []

    def test_skips_error_objects_from_response(self):
        out, _ = self._run([Exception('NoResults'), (_mb('Иванов', 'i@rt.ru'), None)])
        assert [s['email'] for s in out] == ['i@rt.ru']

    def test_deduplicates_by_email(self):
        out, _ = self._run([(_mb('A', 'a@rt.ru'), None), (_mb('A2', 'A@rt.ru'), None)])
        assert len(out) == 1

    def test_respects_limit(self):
        results = [(_mb(f'N{i}', f'n{i}@rt.ru'), None) for i in range(20)]
        out, _ = self._run(results, limit=5)
        assert len(out) == 5

    def test_short_query_does_not_call_exchange(self):
        out, rn = self._run([(_mb('A', 'a@rt.ru'), None)], query=' з ')
        assert out == []
        rn.assert_not_called()

    def test_passes_query_to_resolve_names(self):
        _, rn = self._run([], query='  зубков ')
        kwargs = rn.return_value.call.call_args.kwargs
        assert kwargs['unresolved_entries'] == ['зубков']
        assert kwargs['return_full_contact_data'] is False

    def test_name_falls_back_to_email_when_missing(self):
        out, _ = self._run([(_mb(None, 'x@rt.ru'), None)])
        assert out[0]['name'] == ''


# ─── SendAs: ящик без доступа к папкам ─────────────────────────────────────

class TestSendAsFallback:

    def _account(self):
        acc = MagicMock()
        acc.primary_smtp_address = 'benefit@rt.ru'
        return acc

    def test_full_access_sends_with_copy_and_returns_false(self):
        with patch('exchange_sender.Message') as MsgCls:
            msg = MsgCls.return_value
            msg.account = self._account()
            result = exchange_send_email(msg.account, 'Тема', '<p>x</p>', ['a@rt.ru'])
        assert result is False
        msg.send.assert_called_once_with()

    def test_folder_not_found_falls_back_to_send_as_without_copy(self):
        err = Exception("[ErrorFolderNotFound]: No usable default SentItems folders")
        with patch('exchange_sender.Message') as MsgCls, \
             patch('exchange_sender.Mailbox') as MailboxCls:
            msg = MsgCls.return_value
            msg.account = self._account()
            msg.send.side_effect = [err, None]
            result = exchange_send_email(msg.account, 'Тема', '<p>x</p>', ['a@rt.ru'])
        assert result is True
        assert msg.send.call_args_list[1] == call(save_copy=False)
        MailboxCls.assert_called_with(email_address='benefit@rt.ru')
        assert msg.author is MailboxCls.return_value

    def test_other_errors_are_not_swallowed(self):
        with patch('exchange_sender.Message') as MsgCls:
            msg = MsgCls.return_value
            msg.account = self._account()
            msg.send.side_effect = Exception('boom')
            with pytest.raises(RuntimeError):
                exchange_send_email(msg.account, 'Тема', '<p>x</p>', ['a@rt.ru'])
        assert msg.send.call_count == 1

    def test_draft_on_send_as_mailbox_gives_clear_error(self):
        acc = self._account()
        with patch('exchange_sender.Message') as MsgCls:
            MsgCls.return_value.save.side_effect = Exception('ErrorFolderNotFound')
            with pytest.raises(RuntimeError, match='SendAs'):
                exchange_save_draft(acc, 'Тема', '<p>x</p>', ['a@rt.ru'])
