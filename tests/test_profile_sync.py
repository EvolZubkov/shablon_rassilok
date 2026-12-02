"""Профили аудиторий доезжают из сети в кеш при любом обновлении кеша.

Баг: профиль (размеры шрифта баннера и др.) копировался только в
initialize_cache. Фоновое обновление кеша его пропускало, но записывало кешу
«актуальную» версию — и после перезапуска приложение оставалось со старым
профилем, пока версия репозитория не менялась снова.
"""
import json
import os
import sys
import time
from unittest.mock import patch

import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
sys.path.insert(0, os.path.join(ROOT, 'src'))

import app as email_app  # noqa: E402


def _write_profile(folder, name, title_font_size, hours_ago=0):
    """Файл профиля; hours_ago — насколько давно он изменён."""
    os.makedirs(folder, exist_ok=True)
    path = os.path.join(folder, f'{name}.json')
    with open(path, 'w', encoding='utf-8') as f:
        json.dump({'blocks': {'banner': {'defaults': {'titleFontSize': title_font_size}}}}, f)
    changed = time.time() - hours_ago * 3600
    os.utime(path, (changed, changed))
    return path


def _cached_font_size(cache, name='hr'):
    with open(os.path.join(cache, 'profiles', f'{name}.json'), encoding='utf-8') as f:
        return json.load(f)['blocks']['banner']['defaults']['titleFontSize']


@pytest.fixture()
def repo(tmp_path):
    network, cache = tmp_path / 'network', tmp_path / 'cache'
    (network / 'static').mkdir(parents=True)
    cache.mkdir()
    with patch.object(email_app, 'NETWORK_RESOURCES_PATH', str(network)), \
         patch.object(email_app, 'CACHE_DIR', str(cache)):
        yield str(network), str(cache)


class TestSyncProfiles:

    def test_copies_new_and_changed_profiles(self, repo):
        network, cache = repo
        _write_profile(os.path.join(network, 'profiles'), 'hr', 27)
        _write_profile(os.path.join(network, 'profiles'), 'b2c', 30)
        _write_profile(os.path.join(cache, 'profiles'), 'hr', 20, hours_ago=5)

        updated = email_app._sync_profiles()

        assert _cached_font_size(cache) == 27
        assert _cached_font_size(cache, 'b2c') == 30
        assert updated == 2

    def test_ignores_non_profile_files(self, repo):
        network, cache = repo
        _write_profile(os.path.join(network, 'profiles'), 'hr', 27)
        with open(os.path.join(network, 'profiles', 'PROFILES.md'), 'w') as f:
            f.write('doc')

        email_app._sync_profiles()

        assert os.listdir(os.path.join(cache, 'profiles')) == ['hr.json']

    def test_missing_network_folder_is_not_an_error(self, repo):
        assert email_app._sync_profiles() == 0

    def test_same_folder_is_skipped(self, repo):
        """В dev-режиме сеть и кеш могут быть одной папкой."""
        network, _ = repo
        with patch.object(email_app, 'CACHE_DIR', network):
            _write_profile(os.path.join(network, 'profiles'), 'hr', 27)

            assert email_app._sync_profiles() == 0


class TestProfilesReachCacheEverywhere:

    def test_background_sync_updates_profiles(self, repo):
        network, cache = repo
        _write_profile(os.path.join(network, 'profiles'), 'hr', 27)
        _write_profile(os.path.join(cache, 'profiles'), 'hr', 20, hours_ago=5)

        with patch.object(email_app, 'check_network_access', return_value=True):
            assert email_app._sync_cache_quiet() is True

        assert _cached_font_size(cache) == 27

    def test_actual_version_does_not_hide_a_changed_profile(self, repo):
        """Версия кеша совпала с сетевой, но профиль в сети новее."""
        network, cache = repo
        _write_profile(os.path.join(network, 'profiles'), 'hr', 27)
        _write_profile(os.path.join(cache, 'profiles'), 'hr', 20, hours_ago=5)
        with open(os.path.join(cache, 'config.json'), 'w') as f:
            f.write('{}')

        with patch.object(email_app, 'get_cache_version', return_value='1'), \
             patch.object(email_app, 'get_network_version', return_value='1'), \
             patch.object(email_app, 'check_network_access', return_value=True):
            assert email_app.check_for_updates() is True

        assert _cached_font_size(cache) == 27

    def test_offline_start_keeps_cached_profile(self, repo):
        network, cache = repo
        _write_profile(os.path.join(cache, 'profiles'), 'hr', 20, hours_ago=5)
        with open(os.path.join(cache, 'config.json'), 'w') as f:
            f.write('{}')

        with patch.object(email_app, 'get_cache_version', return_value='1'), \
             patch.object(email_app, 'check_network_access', return_value=False), \
             patch.object(email_app, 'show_error_dialog'):
            email_app.check_for_updates()

        assert _cached_font_size(cache) == 20
