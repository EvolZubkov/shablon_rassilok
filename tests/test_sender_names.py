"""Названия дополнительных ящиков: запрос в Exchange, чтение из файла и фоновое обновление."""

import os
import sys
import time
import types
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

from src import exchange_sender
from routes import exchange as exchange_routes


def _entry(name, email):
    return (types.SimpleNamespace(name=name, email_address=email), None)


@pytest.fixture
def patch_service(monkeypatch):
    def install(answer):
        class Service:
            calls = []

            def __init__(self, protocol):
                pass

            def call(self, unresolved_entries, **kwargs):
                Service.calls.append((list(unresolved_entries), kwargs))
                if isinstance(answer, Exception):
                    raise answer
                return answer
        module = types.ModuleType('exchangelib.services')
        module.ResolveNames = Service
        monkeypatch.setitem(sys.modules, 'exchangelib.services', module)
        return Service
    return install


class TestResolveDisplayName:
    def test_returns_name_for_the_address(self, patch_service):
        patch_service([_entry('Отчеты Робот', 'a@rt.ru')])
        assert exchange_sender.resolve_display_name(MagicMock(), 'A@rt.ru') == 'Отчеты Робот'

    def test_sends_one_address_per_request(self, patch_service):
        service = patch_service([_entry('Имя', 'a@rt.ru')])
        exchange_sender.resolve_display_name(MagicMock(), 'a@rt.ru')
        assert service.calls[0][0] == ['a@rt.ru']
        assert service.calls[0][1]['search_scope'] == 'ContactsActiveDirectory'

    def test_ignores_records_for_other_addresses(self, patch_service):
        patch_service([_entry('Чужой Ящик', 'other@rt.ru')])
        assert exchange_sender.resolve_display_name(MagicMock(), 'a@rt.ru') == ''

    def test_takes_the_matching_record_among_several(self, patch_service):
        patch_service([_entry('Другой', 'a2@rt.ru'), _entry('Нужный', 'A@rt.ru')])
        assert exchange_sender.resolve_display_name(MagicMock(), 'a@rt.ru') == 'Нужный'

    @pytest.mark.parametrize('records', [
        [], [_entry('  ', 'a@rt.ru')], [_entry('a@rt.ru', 'a@rt.ru')],
        [(RuntimeError('x'), None)],
    ])
    def test_empty_for_not_found_blank_or_address_like_name(self, patch_service, records):
        patch_service(records)
        assert exchange_sender.resolve_display_name(MagicMock(), 'a@rt.ru') == ''

    def test_not_an_address_does_not_call_exchange(self, patch_service):
        service = patch_service([])
        assert exchange_sender.resolve_display_name(MagicMock(), 'без-собаки') == ''
        assert service.calls == []

    def test_connection_errors_are_not_swallowed(self, patch_service):
        patch_service(ConnectionError('нет связи'))
        with pytest.raises(ConnectionError):
            exchange_sender.resolve_display_name(MagicMock(), 'a@rt.ru')


SENDERS = ['a@rt.ru', 'b@rt.ru']


@pytest.fixture
def env(tmp_path):
    """Настоящий credentials.json во временной папке, подставной Exchange."""
    path = str(tmp_path / 'credentials.json')
    email_app.save_credentials(path, 'cas.rt.ru', 'u', '', 'main@rt.ru', SENDERS,
                               auth_type='kerberos', krb_realm='PR.RT.RU')
    email_app.app.config['TESTING'] = True
    exchange_routes.reset_suggest_account_cache()
    resolver = MagicMock(side_effect=lambda account, address: {
        'main@rt.ru': 'Основной', 'a@rt.ru': 'Отчеты Робот', 'b@rt.ru': ''}[address])
    with patch.object(email_app, 'get_credentials_path', return_value=path, create=True), \
         patch.object(email_app, 'connect_exchange', MagicMock(return_value=MagicMock()), create=True), \
         patch.object(email_app, 'resolve_display_name', resolver, create=True):
        yield types.SimpleNamespace(path=path, resolver=resolver, client=email_app.app.test_client())
    exchange_routes.reset_suggest_account_cache()


def _wait_idle():
    deadline = time.time() + 5
    while exchange_routes._names_refresher.running and time.time() < deadline:
        time.sleep(0.005)
    assert not exchange_routes._names_refresher.running


class TestSenderNamesRoute:
    def test_fresh_names_come_from_file_without_exchange(self, env):
        now = time.time()
        email_app.update_sender_names(env.path, {'a@rt.ru': 'Имя А', 'b@rt.ru': '', 'main@rt.ru': 'Я'}, now)
        data = env.client.get('/api/exchange/sender-names').get_json()
        assert data == {'success': True, 'names': {'a@rt.ru': 'Имя А', 'main@rt.ru': 'Я'},
                        'running': False, 'pending': 0, 'error': ''}
        env.resolver.assert_not_called()

    def test_missing_names_are_resolved_in_background_and_saved(self, env):
        first = env.client.get('/api/exchange/sender-names').get_json()
        assert first['names'] == {}
        _wait_idle()
        again = env.client.get('/api/exchange/sender-names').get_json()
        assert again['names'] == {'a@rt.ru': 'Отчеты Робот', 'main@rt.ru': 'Основной'}
        assert again['pending'] == 0
        stored = email_app.load_sender_names(env.path)
        assert stored['b@rt.ru']['name'] == '' and stored['a@rt.ru']['name'] == 'Отчеты Робот'
        assert env.resolver.call_count == 3

    def test_up_to_date_names_are_not_requested_again(self, env):
        env.client.get('/api/exchange/sender-names')
        _wait_idle()
        env.resolver.reset_mock()
        env.client.get('/api/exchange/sender-names')
        env.client.get('/api/exchange/sender-names')
        env.resolver.assert_not_called()

    def test_exchange_failure_keeps_stored_names_and_pauses(self, env):
        env.resolver.side_effect = ConnectionError('нет связи')
        env.client.get('/api/exchange/sender-names')
        _wait_idle()
        first_calls = env.resolver.call_count
        data = env.client.get('/api/exchange/sender-names').get_json()
        assert data['names'] == {} and 'нет связи' in data['error'] and data['pending'] == 3
        assert env.resolver.call_count == first_calls

    def test_refresh_resolves_everything_again(self, env):
        env.client.get('/api/exchange/sender-names')
        _wait_idle()
        env.resolver.reset_mock()
        env.client.post('/api/exchange/sender-names/refresh')
        _wait_idle()
        assert env.resolver.call_count == 3

    def test_no_credentials_returns_empty_result(self, env, tmp_path):
        with patch.object(email_app, 'get_credentials_path',
                          return_value=str(tmp_path / 'none.json'), create=True):
            data = env.client.get('/api/exchange/sender-names').get_json()
        assert data['names'] == {} and data['running'] is False

    def test_saving_settings_drops_names_of_removed_addresses_and_requests_new_ones(self, env):
        env.client.get('/api/exchange/sender-names')
        _wait_idle()
        env.resolver.reset_mock()
        resp = env.client.post('/api/credentials/save', json={
            'server': 'cas.rt.ru', 'username': 'u', 'from_email': 'main@rt.ru',
            'auth_type': 'kerberos', 'krb_realm': 'PR.RT.RU',
            'default_senders': ['a@rt.ru', 'new@rt.ru']})
        assert resp.status_code == 200
        _wait_idle()
        assert set(email_app.load_sender_names(env.path)) >= {'a@rt.ru', 'main@rt.ru'}
        assert 'b@rt.ru' not in email_app.load_sender_names(env.path)
        asked = sorted(call.args[1] for call in env.resolver.call_args_list)
        assert asked == ['new@rt.ru']
