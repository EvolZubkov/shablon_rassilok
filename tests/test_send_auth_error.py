"""Неверный пароль Exchange: ответ 401 даже если класс ошибки пришёл из другого пути импорта.

app.py импортирует ``exchange_sender``, routes/ — ``src.exchange_sender``: классы
``ExchangeAuthError`` получаются разными, и ``except ExchangeAuthError`` в роуте
не срабатывал, пользователь видел «Внутренняя ошибка» (HTTP 500).
"""

import os
import sys
import unittest.mock as mock
from unittest.mock import MagicMock, patch

import pytest

for _mod in ('win32com', 'win32com.client', 'pythoncom', 'pywin32_runtime'):
    sys.modules.setdefault(_mod, MagicMock())
sys.modules.setdefault('exchangelib', MagicMock())
sys.modules.setdefault('exchangelib.errors', MagicMock())

with mock.patch.dict(os.environ, {'APP_MODE': 'admin'}):
    sys.modules.setdefault('app_admin', MagicMock())
    sys.modules.setdefault('app_user', MagicMock())
    sys.path.insert(0, os.path.join(os.path.dirname(__file__), '..'))
    import app as email_app


class ExchangeAuthError(Exception):
    """Двойник класса из другого пути импорта: совпадает только имя."""


EMAIL_BODY = {
    'subject': 'Тест', 'to': ['recipient@rt.ru'], 'cc': [], 'bcc': [],
    'from_email': 'sender@rt.ru', 'html_body': '<p>x</p>',
}
MEETING_BODY = {
    'subject': 'Тест', 'to': ['a@rt.ru'], 'cc': [], 'bcc': [],
    'from_email': 'sender@rt.ru',
    'start_dt': '2030-01-01T10:00', 'end_dt': '2030-01-01T11:00',
}
CREDS = {'server': 'mail.rt.ru', 'username': 'u@rt.ru', 'password': 'p',
         'from_email': 'u@rt.ru', 'auth_type': 'ntlm'}


@pytest.fixture
def client():
    email_app.app.config['TESTING'] = True
    return email_app.app.test_client()


def _post(client, url, body, sender):
    with patch.object(email_app, 'credentials_exist', return_value=True, create=True), \
         patch.object(email_app, 'load_credentials', return_value=CREDS, create=True), \
         patch.object(email_app, 'connect_exchange', return_value=MagicMock(), create=True), \
         patch.object(email_app, sender, side_effect=ExchangeAuthError('Неверный логин или пароль'),
                      create=True):
        return client.post(url, json=body)


def test_email_auth_error_from_other_import_path_returns_401(client):
    resp = _post(client, '/api/send/email', EMAIL_BODY, 'exchange_send_email')
    assert resp.status_code == 401
    assert 'пароль' in resp.get_json()['error']


def test_meeting_auth_error_from_other_import_path_returns_401(client):
    resp = _post(client, '/api/send/meeting', MEETING_BODY, 'exchange_send_meeting')
    assert resp.status_code == 401
