"""Категория без шаблонов исчезает из справочника сама.

Переименования категорий нет: категория живёт, пока в ней есть общие шаблоны.
Когда последний шаблон удалён или перенесён в другую категорию, категория
убирается из categories.json.
"""
import json
import os
import sys

import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
sys.path.insert(0, os.path.join(ROOT, 'src'))

import app as email_app  # noqa: E402


def _write_template(shared_dir, template_id, category):
    path = os.path.join(shared_dir, f'{template_id}.json')
    with open(path, 'w', encoding='utf-8') as f:
        json.dump({'id': template_id, 'name': template_id, 'category': category,
                   'type': 'shared', 'blocks': []}, f)


@pytest.fixture()
def admin(tmp_path, monkeypatch):
    """Админ-режим, шаблоны и справочник во временной папке, сеть выключена."""
    shared = tmp_path / 'shared'
    shared.mkdir()
    categories_file = tmp_path / 'categories.json'
    categories_file.write_text(
        json.dumps({'categories': ['HR', 'Новости']}, ensure_ascii=False), encoding='utf-8')

    monkeypatch.setattr(email_app, 'NETWORK_RESOURCES_PATH', str(tmp_path / 'network'))
    monkeypatch.setattr(email_app, 'CACHE_DIR', str(tmp_path / 'cache'))
    monkeypatch.setattr(email_app, 'get_templates_dir', lambda: str(tmp_path))
    monkeypatch.setattr(email_app, 'get_categories_file', lambda: str(categories_file))
    monkeypatch.setattr(email_app, 'get_app_mode', lambda: 'admin')
    monkeypatch.setattr(email_app, '_bump_network_version', lambda: None)
    monkeypatch.setattr(email_app, '_mirror_template_to_network', lambda *a, **k: None)
    monkeypatch.setattr(email_app, '_delete_template_from_network', lambda *a, **k: None)
    monkeypatch.setattr(email_app, '_template_base_dir', lambda *a, **k: str(shared))
    email_app._invalidate_categories_cache()

    _write_template(str(shared), 'a', 'HR')
    _write_template(str(shared), 'b', 'HR')
    _write_template(str(shared), 'c', 'Новости')
    client = email_app.app.test_client()

    def categories():
        email_app._invalidate_categories_cache()
        return email_app.load_categories()

    yield client, categories
    email_app._invalidate_categories_cache()


def test_category_stays_while_it_has_templates(admin):
    client, categories = admin

    client.delete('/api/templates/delete?id=a&type=shared')

    assert categories() == ['HR', 'Новости']


def test_category_is_removed_after_its_last_template_is_deleted(admin):
    client, categories = admin

    client.delete('/api/templates/delete?id=c&type=shared')

    assert categories() == ['HR']


def test_category_is_removed_after_its_last_template_is_moved_away(admin):
    client, categories = admin

    response = client.put('/api/templates/move',
                          json={'id': 'c', 'type': 'shared', 'category': 'HR'})

    assert response.get_json()['success'] is True
    assert categories() == ['HR']


def test_moving_to_no_category_keeps_the_target_and_prunes_the_source(admin):
    client, categories = admin

    client.put('/api/templates/move', json={'id': 'c', 'type': 'shared', 'category': ''})

    assert categories() == ['HR']


def test_list_hides_a_stored_category_that_has_no_templates(admin, tmp_path):
    client, _ = admin
    stored = tmp_path / 'categories.json'
    stored.write_text(json.dumps({'categories': ['HR', 'Новости', 'Тестовая']},
                                 ensure_ascii=False), encoding='utf-8')
    email_app._invalidate_categories_cache()

    response = client.get('/api/templates/categories')

    assert response.get_json()['categories'] == ['HR', 'Новости']
