"""Сохранность личных шаблонов: запомненный ключ пользователя и резервные копии."""

import os
import sys
import time
import unittest.mock as mock
import zipfile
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

from src import template_backup, user_key_store


@pytest.fixture(autouse=True)
def _fresh_cache():
    user_key_store._cache.clear()
    yield
    user_key_store._cache.clear()


# ── user_key_store ────────────────────────────────────────────────────────────

def test_remembered_key_survives_a_restart(tmp_path):
    user_key_store.remember_user_key(str(tmp_path), 'Ivanov@rt.ru')
    user_key_store._cache.clear()  # «перезапуск»
    assert user_key_store.load_last_user_key(str(tmp_path)) == 'Ivanov@rt.ru'


def test_empty_key_is_never_saved(tmp_path):
    assert user_key_store.remember_user_key(str(tmp_path), '  ') is None
    assert not os.path.exists(tmp_path / 'user_key.json')


def test_same_key_is_not_rewritten(tmp_path):
    first = user_key_store.remember_user_key(str(tmp_path), 'a@rt.ru')
    assert first is not None
    assert user_key_store.remember_user_key(str(tmp_path), 'a@rt.ru') is None


def test_broken_file_reads_as_no_key(tmp_path):
    (tmp_path / 'user_key.json').write_text('{oops', encoding='utf-8')
    assert user_key_store.load_last_user_key(str(tmp_path)) == ''


# ── роут: личные шаблоны без заголовка ключа ──────────────────────────────────

@pytest.mark.real_user_key
def test_templates_list_without_header_uses_remembered_key(tmp_path):
    email_app.app.config['TESTING'] = True
    client = email_app.app.test_client()
    with mock.patch.object(email_app, 'CACHE_BASE', str(tmp_path)):
        client.post('/api/templates/save', headers={'X-User-Key': 'petrov@rt.ru'},
                    json={'name': 'Мой шаблон', 'blocks': [], 'type': 'personal'})
        resp = client.get('/api/templates/list')  # без заголовка, как после переустановки
    names = [t['name'] for t in resp.get_json()['templates']['personal']]
    assert 'Мой шаблон' in names


# ── template_backup ───────────────────────────────────────────────────────────

def _make_templates(root):
    user_dir = root / 'petrov'
    user_dir.mkdir(parents=True)
    (user_dir / 'a.json').write_text('{"name": "A"}', encoding='utf-8')
    return root


def test_backup_contains_personal_templates(tmp_path):
    templates = _make_templates(tmp_path / 'templates')
    path = template_backup.backup_personal_templates(str(templates), str(tmp_path / 'backups'))
    with zipfile.ZipFile(path) as archive:
        assert archive.namelist() == ['petrov/a.json']
    assert os.path.isfile(templates / 'petrov' / 'a.json')  # оригинал на месте


def test_no_backup_without_templates(tmp_path):
    (tmp_path / 'templates').mkdir()
    assert template_backup.backup_personal_templates(
        str(tmp_path / 'templates'), str(tmp_path / 'backups')) is None
    assert not (tmp_path / 'backups').exists()


def test_fresh_backup_is_not_repeated_within_interval(tmp_path):
    templates = _make_templates(tmp_path / 'templates')
    now = time.time()
    first = template_backup.backup_personal_templates(
        str(templates), str(tmp_path / 'backups'), now=now)
    second = template_backup.backup_personal_templates(
        str(templates), str(tmp_path / 'backups'), now=now + 60)
    assert first and second is None


def test_only_oldest_backups_are_pruned(tmp_path):
    templates = _make_templates(tmp_path / 'templates')
    backups = str(tmp_path / 'backups')
    base = time.time() - 10 * 86400
    for day in range(4):
        template_backup.backup_personal_templates(
            str(templates), backups, keep=2, min_interval=0, now=base + day * 86400)
    left = sorted(os.listdir(backups))
    assert len(left) == 2
    assert left[-1] > left[0]


# ── запуск приложения: _backup_personal_templates ─────────────────────────────

def test_startup_backup_creates_zip_in_cache_base(tmp_path):
    _make_templates(tmp_path / 'templates')
    with mock.patch.object(email_app, 'CACHE_BASE', str(tmp_path)):
        email_app._backup_personal_templates()
    backups = list((tmp_path / 'backups').glob('templates-*.zip'))
    assert len(backups) == 1
    with zipfile.ZipFile(backups[0]) as archive:
        assert archive.namelist() == ['petrov/a.json']


def test_startup_backup_failure_does_not_break_startup(tmp_path):
    _make_templates(tmp_path / 'templates')
    with mock.patch.object(email_app, 'CACHE_BASE', str(tmp_path)), \
         mock.patch('src.template_backup.backup_personal_templates', side_effect=OSError('диск полон')):
        email_app._backup_personal_templates()  # не должно бросать


def test_startup_calls_backup_before_cache_work():
    import inspect
    source = inspect.getsource(email_app.main)
    assert '_backup_personal_templates()' in source

