"""Отказ записи в сетевую папку: администратор не должен видеть «успех».

Раньше ошибка репликации (например, Errno 13: нет прав на запись) только писалась
в журнал, а маршруты отвечали 200. Категория или шаблон жили лишь в локальном
кеше и исчезали при следующей синхронизации с сетью.
"""

import json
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

DENIED = PermissionError(13, 'Отказано в доступе')
UNREACHABLE = OSError(5, 'Ошибка ввода/вывода')


@pytest.fixture
def env(tmp_path):
    """Локальный кеш и «сеть» в разных папках; запись в сеть можно ломать."""
    cache = tmp_path / 'cache'
    network = tmp_path / 'net'
    (cache / 'templates' / 'shared').mkdir(parents=True)
    (network / 'templates' / 'shared').mkdir(parents=True)
    real_write = email_app._write_json_atomic
    state = {'error': None}

    def write(path, data):
        if state['error'] and str(path).startswith(str(network)):
            raise state['error']
        return real_write(path, data)

    patches = [
        mock.patch.object(email_app, 'CACHE_DIR', str(cache)),
        mock.patch.object(email_app, 'NETWORK_RESOURCES_PATH', str(network)),
        mock.patch.object(email_app, 'NETWORK_VERSION_FILE', str(network / 'version.txt')),
        mock.patch.object(email_app, '_write_json_atomic', side_effect=write),
        mock.patch.object(email_app, 'get_categories_file',
                          return_value=str(cache / 'templates' / 'categories.json')),
    ]
    for p in patches:
        p.start()
    email_app._invalidate_categories_cache()
    email_app._invalidate_template_cache('shared')
    email_app.app.config['TESTING'] = True
    yield {'cache': cache, 'network': network, 'state': state,
           'client': email_app.app.test_client()}
    for p in patches:
        p.stop()
    email_app._invalidate_categories_cache()


def _cache_files(env):
    return list((env['cache'] / 'templates' / 'shared').glob('*.json'))


def test_error_message_depends_on_cause():
    assert email_app.NetworkWriteError('x', DENIED).denied is True
    assert 'Нет прав' in email_app.NetworkWriteError('x', DENIED).user_message
    unreachable = email_app.NetworkWriteError('x', UNREACHABLE)
    assert unreachable.denied is False
    assert 'недоступна' in unreachable.user_message


def test_category_is_not_saved_when_network_denies_write(env):
    env['state']['error'] = DENIED
    resp = env['client'].post('/api/templates/categories', json={'name': 'Омничат'})
    assert resp.status_code == 403
    assert resp.get_json()['success'] is False
    assert 'Нет прав' in resp.get_json()['error']
    assert not (env['cache'] / 'templates' / 'categories.json').exists()


def test_category_is_saved_in_both_places_when_network_works(env):
    resp = env['client'].post('/api/templates/categories', json={'name': 'Омничат'})
    assert resp.status_code == 200
    for root in (env['cache'], env['network']):
        saved = json.loads((root / 'templates' / 'categories.json').read_text(encoding='utf-8'))
        assert saved['categories'] == ['Омничат']


def test_shared_template_is_not_saved_locally_when_network_denies_write(env):
    env['state']['error'] = DENIED
    resp = env['client'].post('/api/templates/save', json={
        'name': 'Новый', 'blocks': [], 'type': 'shared', 'category': ''})
    assert resp.status_code == 403
    assert _cache_files(env) == []


def test_unreachable_network_returns_503(env):
    env['state']['error'] = UNREACHABLE
    resp = env['client'].post('/api/templates/save', json={
        'name': 'Новый', 'blocks': [], 'type': 'shared', 'category': ''})
    assert resp.status_code == 503


def test_shared_template_reaches_network_and_cache(env):
    resp = env['client'].post('/api/templates/save', json={
        'name': 'Новый', 'blocks': [], 'type': 'shared', 'category': ''})
    assert resp.status_code == 200
    assert len(_cache_files(env)) == 1
    assert len(list((env['network'] / 'templates' / 'shared').glob('*.json'))) == 1


def test_rename_keeps_old_name_when_network_denies_write(env):
    created = env['client'].post('/api/templates/save', json={
        'name': 'Старое', 'blocks': [], 'type': 'shared', 'category': ''}).get_json()
    env['state']['error'] = DENIED
    resp = env['client'].put('/api/templates/rename', json={
        'id': created['id'], 'newName': 'Новое', 'type': 'shared'})
    assert resp.status_code == 403
    local = json.loads(_cache_files(env)[0].read_text(encoding='utf-8'))
    assert local['name'] == 'Старое'


def test_delete_keeps_template_when_network_cannot_remove_it(env):
    created = env['client'].post('/api/templates/save', json={
        'name': 'Нужный', 'blocks': [], 'type': 'shared', 'category': ''}).get_json()
    with mock.patch('os.remove', side_effect=DENIED) as remove:
        resp = env['client'].delete(f"/api/templates/delete?id={created['id']}&type=shared")
    assert resp.status_code == 403
    assert len(_cache_files(env)) == 1
    assert remove.call_count == 1  # локальный файл не трогали
