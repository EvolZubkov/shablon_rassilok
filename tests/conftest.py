"""Общие настройки тестов.

Запомненный ключ пользователя (``user_key.json`` рядом с кодом в dev-режиме)
подставляется, когда заголовка ``X-User-Key`` нет. Чтобы чей-то реальный файл не
менял папку личных шаблонов в тестах, ключ по умолчанию пуст. Тесты самой
функции помечаются ``@pytest.mark.real_user_key``.
"""

import sys

import pytest


def pytest_configure(config):
    config.addinivalue_line('markers', 'real_user_key: не подменять запомненный ключ пользователя')


@pytest.fixture(autouse=True)
def _no_remembered_user_key(request, monkeypatch):
    templates_routes = sys.modules.get('routes.templates')
    if templates_routes is None or request.node.get_closest_marker('real_user_key'):
        return
    monkeypatch.setattr(templates_routes, 'load_last_user_key', lambda _base: '')
    monkeypatch.setattr(templates_routes, 'remember_user_key', lambda _base, _key: None)
