"""Выгрузка лога для поддержки: хвост файла, маскирование секретов, эндпоинт."""

import os
import sys
import unittest.mock as mock
from unittest.mock import MagicMock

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

from src import support_log


@pytest.fixture
def log_file(tmp_path):
    path = tmp_path / 'protocol.log'
    path.write_text('\n'.join(f'line {i}' for i in range(250)) + '\n', encoding='utf-8')
    return str(path)


def test_tail_returns_last_lines_in_order(log_file):
    lines = support_log.tail_lines(log_file, 100)
    assert len(lines) == 100
    assert lines[0] == 'line 150'
    assert lines[-1] == 'line 249'


def test_tail_of_short_file_returns_everything(tmp_path):
    path = tmp_path / 'short.log'
    path.write_text('a\nb\n', encoding='utf-8')
    assert support_log.tail_lines(str(path), 100) == ['a', 'b']


@pytest.mark.parametrize('raw', [
    'Authorization: Basic dXNlcjpwYXNz',
    'Authorization: Negotiate YIIabc123456',
    'password=Hunter2!',
    '"password": "Hunter2!"',
    '<t:Password>Hunter2!</t:Password>',
    'Cookie: sid=abcdef; other=1',
    'token: abc.def.ghi',
])
def test_mask_secrets_hides_values(raw):
    masked = support_log.mask_secrets(raw)
    assert '***' in masked
    for leaked in ('dXNlcjpwYXNz', 'YIIabc123456', 'Hunter2', 'sid=abcdef', 'abc.def.ghi'):
        assert leaked not in masked


def test_mask_secrets_keeps_ordinary_text():
    text = 'Exchange error [ConnectionError]: Сервер недоступен'
    assert support_log.mask_secrets(text) == text


def test_export_writes_masked_tail_with_header(log_file, tmp_path):
    with open(log_file, 'a', encoding='utf-8') as handle:
        handle.write('password=Hunter2!\n')
    dest = tmp_path / 'out'
    path = support_log.export_log(log_file, str(dest), 100, header='Почтелье 9.9.9')
    content = open(path, encoding='utf-8').read()
    assert os.path.dirname(path) == str(dest)
    assert content.startswith('Почтелье 9.9.9')
    assert 'Hunter2' not in content
    assert 'line 249' in content


def test_endpoint_saves_file_and_returns_path(log_file, tmp_path):
    email_app.app.config['TESTING'] = True
    client = email_app.app.test_client()
    with mock.patch.object(email_app, '_ACTIVE_LOG_FILE', log_file), \
            mock.patch.object(support_log, 'default_export_dir', return_value=str(tmp_path)):
        resp = client.post('/api/support/log-export')
    data = resp.get_json()
    assert resp.status_code == 200
    assert data['success'] is True
    assert os.path.isfile(data['path'])


def test_endpoint_without_log_returns_404(tmp_path):
    email_app.app.config['TESTING'] = True
    client = email_app.app.test_client()
    with mock.patch.object(email_app, '_ACTIVE_LOG_FILE', str(tmp_path / 'missing.log')):
        resp = client.post('/api/support/log-export')
    assert resp.status_code == 404
