"""Встреча: переключатель «Запросить ответы» (is_response_requested в Exchange)."""
import datetime
import os
import sys
from unittest.mock import MagicMock, patch

import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
sys.path.insert(0, os.path.join(ROOT, 'src'))

import app as email_app  # noqa: E402
from exchange_sender import exchange_send_meeting  # noqa: E402

START = datetime.datetime(2026, 6, 1, 10, 0)
END = datetime.datetime(2026, 6, 1, 11, 0)


def _send_meeting(**kwargs):
    """Встреча с подменённым CalendarItem; возвращает аргументы его создания."""
    with patch('exchange_sender.CalendarItem') as calendar_item, \
         patch('exchange_sender.HTMLBody'), \
         patch('exchange_sender._to_ews_datetime'), \
         patch('exchange_sender._to_attendees', return_value=[]), \
         patch('exchange_sender._convert_data_images_to_cid', return_value=('<p>x</p>', [])):
        exchange_send_meeting(MagicMock(), 'Встреча', '<p>x</p>', to=['a@rt.ru'],
                              start_dt=START, end_dt=END, **kwargs)
    return calendar_item.call_args.kwargs


def test_responses_are_requested_by_default():
    assert _send_meeting()['is_response_requested'] is True


def test_responses_can_be_turned_off():
    assert _send_meeting(request_responses=False)['is_response_requested'] is False


def test_new_time_proposals_follow_the_switch():
    assert _send_meeting()['allow_new_time_proposal'] is True
    assert _send_meeting(request_responses=False)['allow_new_time_proposal'] is False


BODY = {
    'subject': 'Планёрка', 'to': ['a@rt.ru'], 'from_email': 'u@rt.ru',
    'start_dt': '2026-06-01T10:00:00', 'end_dt': '2026-06-01T11:00:00',
}


@pytest.fixture()
def post_meeting():
    creds = {'server': 'mail.rt.ru', 'username': 'u', 'password': 'p', 'from_email': 'u@rt.ru'}
    client = email_app.app.test_client()

    def post(body):
        with patch.object(email_app, 'credentials_exist', return_value=True, create=True), \
             patch.object(email_app, 'load_credentials', return_value=creds, create=True), \
             patch.object(email_app, 'connect_exchange', return_value=MagicMock(), create=True), \
             patch.object(email_app, 'exchange_send_meeting', create=True) as send:
            response = client.post('/api/send/meeting', json=body)
        assert response.status_code == 200
        return send.call_args.kwargs

    return post


def test_api_requests_responses_when_flag_is_absent(post_meeting):
    assert post_meeting(BODY)['request_responses'] is True


def test_api_passes_switched_off_flag(post_meeting):
    assert post_meeting({**BODY, 'request_responses': False})['request_responses'] is False
