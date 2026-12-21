"""
Flask blueprint: templates API.

.. module:: routes.templates
   :synopsis: CRUD endpoints for shared and personal email templates,
              plus category management.

Routes:
    - GET    /api/templates/list           — list all templates (shared + personal)
    - GET    /api/templates/load           — load a template by id
    - POST   /api/templates/save           — save a new template
    - PUT    /api/templates/update         — update blocks of an existing template
    - PATCH  /api/templates/preview        — update only the preview thumbnail
    - DELETE /api/templates/delete         — delete a template by id
    - PUT    /api/templates/rename         — rename a template in-place
    - PUT    /api/templates/move           — move a shared template to another category
    - GET    /api/templates/categories     — get category list
    - POST   /api/templates/categories     — add a new category
    - DELETE /api/templates/categories     — remove an empty category
"""

import hashlib
import json
import os
import time
from datetime import datetime, timezone

from flask import Blueprint, current_app, jsonify, request

from src.category_visibility import filter_shared_templates, is_category_allowed
from src.user_key_store import load_last_user_key, remember_user_key

import app as _m  # module reference — gives live access to all app.py globals

bp = Blueprint('templates', __name__)


def _get_user_key() -> str:
    """Extract the user identifier from the ``X-User-Key`` request header.

    The header is set by the user-facing frontend so that each user's
    personal templates are stored in a separate subdirectory.  When the header
    is absent, returns the last key remembered in ``user_key.json`` (or an
    empty string, which falls back to the 'default' slug in
    :func:`app.get_personal_templates_dir`).
    """
    key = (request.headers.get('X-User-Key') or '').strip()[:200]
    if key:
        try:
            remember_user_key(_m.CACHE_BASE, key)
        except OSError as exc:
            current_app.logger.warning('user_key: не удалось сохранить ключ: %s', exc)
        return key
    # Ключ неизвестен (после переустановки нет credentials.json): берём последний
    # известный, чтобы не открывать пустую папку default вместо личных шаблонов.
    return load_last_user_key(_m.CACHE_BASE)


@bp.route('/api/templates/list', methods=['GET'])
def templates_list():
    """
    Return lightweight metadata for all templates (shared + personal).

    ``blocks`` is intentionally excluded — it is large and only needed when
    a specific template is opened for editing.  ``preview`` (base64 PNG) IS
    included so the user start screen can render card thumbnails from this
    single response without issuing N per-template load requests.
    The in-memory index cache avoids re-reading files on every panel open.
    """
    try:
        shared_dir = os.path.join(_m.get_templates_dir(), 'shared')
        user_dir = _m.get_personal_templates_dir(_get_user_key())

        shared_meta, _, shared_fp = _m._get_template_index('shared', shared_dir)
        personal_meta, _, personal_fp = _m._get_template_index('personal', user_dir)

        etag = f'"{shared_fp}-{personal_fp}"'

        # Conditional GET — return 304 when the client already has a fresh copy
        if request.headers.get('If-None-Match') == etag:
            return '', 304

        # Пользователь видит общие шаблоны только разрешённых в config.ini категорий.
        # Админу доступно всё — иначе он не сможет ими управлять.
        if _m.get_app_mode() == 'user':
            shared_meta = filter_shared_templates(shared_meta, _m.get_visible_categories())

        current_user = _m.get_user_from_system()
        personal_out = [dict(m, author=current_user) for m in personal_meta]

        resp = jsonify({'success': True, 'templates': {
            'shared': sorted(shared_meta, key=lambda x: x['name']),
            'personal': sorted(personal_out, key=lambda x: x['name']),
        }})
        resp.headers['ETag'] = etag
        resp.headers['Cache-Control'] = 'no-cache'
        return resp

    except Exception as e:
        current_app.logger.error("templates_list error: %s", e, exc_info=True)
        return jsonify({'success': False, 'error': 'Внутренняя ошибка сервера'}), 500


@bp.route('/api/templates/load', methods=['GET'])
def templates_load():
    """Load a template by id."""
    try:
        template_id = (request.args.get('id') or '').strip()
        template_type = (request.args.get('type') or 'personal').strip().lower()

        if not _m._validate_template_id(template_id):
            return jsonify({'success': False, 'error': 'Не указан id шаблона'}), 400

        if _m.get_app_mode() == 'user' and template_type == 'shared':
            pass  # reading shared is allowed in user mode

        base_dir = _m._template_base_dir(template_type, _get_user_key())
        filepath, template = _m._find_template_by_id(base_dir, template_id, template_type)

        if filepath is None:
            return jsonify({'success': False, 'error': 'Шаблон не найден'}), 404

        if (_m.get_app_mode() == 'user' and template_type == 'shared'
                and not template.get('isPreset')
                and not is_category_allowed(template.get('category', ''), _m.get_visible_categories())):
            return jsonify({'success': False, 'error': 'Шаблон не найден'}), 404

        return jsonify({'success': True, 'template': template})

    except Exception as e:
        current_app.logger.error("templates_load error: %s", e, exc_info=True)
        return jsonify({'success': False, 'error': 'Внутренняя ошибка сервера'}), 500


@bp.route('/api/templates/save', methods=['POST'])
def templates_save():
    """Сохранить новый шаблон"""
    try:
        data = request.json or {}
        name = (data.get('name') or '').strip()
        blocks = data.get('blocks')
        template_type = data.get('type', 'personal')
        template_type = str(template_type).strip().lower()
        category = data.get('category', '')
        preview = data.get('preview', None)
        is_preset = bool(data.get('isPreset', False))

        if _m.get_app_mode() == 'user' and template_type == 'shared':
            return jsonify({'success': False, 'error': 'Недостаточно прав'}), 403

        if not name or blocks is None:
            return jsonify({'success': False, 'error': 'Нет данных'}), 400

        current_user = _m.get_user_from_system()
        templates_dir = _m.get_templates_dir()

        if template_type == 'shared':
            save_dir = os.path.join(templates_dir, 'shared')
        else:
            save_dir = _m.get_personal_templates_dir(_get_user_key())

        os.makedirs(save_dir, exist_ok=True)

        # Generate unique filename with timestamp + hash
        timestamp = int(time.time() * 1000)
        name_hash = hashlib.md5(name.encode('utf-8')).hexdigest()[:8]
        filename = f'template_{timestamp}_{name_hash}.json'
        filepath = os.path.join(save_dir, filename)

        template = {
            'id': f'tpl_{int(time.time())}',
            'name': name,
            'category': category,
            'preview': preview,
            'previewVersion': data.get('previewVersion'),
            'created': datetime.now(timezone.utc).isoformat(),
            'author': current_user,
            'type': template_type,
            'isPreset': is_preset,
            'blocks': blocks
        }

        _m._write_template_atomic(filepath, template)
        if template_type == 'shared':
            _m._mirror_template_to_network(filepath, template)

        _m._invalidate_template_cache(template_type)
        if template_type == 'shared':
            _m._bump_network_version()
        current_app.logger.info(
            'Шаблон сохранён: %s (%s, isPreset=%s, категория: %s, путь: %s)',
            filename, template_type, is_preset, category or 'без категории', filepath)

        return jsonify({'success': True, 'filename': filename, 'id': template['id']})

    except Exception as e:
        current_app.logger.error("templates_save error: %s", e, exc_info=True)
        return jsonify({'success': False, 'error': 'Внутренняя ошибка сервера'}), 500


@bp.route('/api/templates/update', methods=['PUT'])
def templates_update():
    """Update blocks (and optionally preview) of an existing template, located by id."""
    try:
        data = request.json or {}
        template_id = (data.get('id') or '').strip()
        template_type = str(data.get('type', 'personal')).strip().lower()
        blocks = data.get('blocks')
        preview = data.get('preview', None)

        if not _m._validate_template_id(template_id) or blocks is None:
            return jsonify({'success': False, 'error': 'Нет данных'}), 400

        if _m.get_app_mode() == 'user' and template_type == 'shared':
            return jsonify({'success': False, 'error': 'Недостаточно прав'}), 403

        base_dir = _m._template_base_dir(template_type, _get_user_key())
        filepath, template = _m._find_template_by_id(base_dir, template_id, template_type)
        if filepath is None:
            return jsonify({'success': False, 'error': 'Шаблон не найден'}), 404

        template['blocks'] = blocks
        template['updated'] = datetime.now(timezone.utc).isoformat()
        if preview is not None:
            template['preview'] = preview
            template['previewVersion'] = data.get('previewVersion')

        _m._write_template_atomic(filepath, template)
        if template_type == 'shared':
            _m._mirror_template_to_network(filepath, template)

        _m._invalidate_template_cache(template_type)
        if template_type == 'shared':
            _m._bump_network_version()
        current_app.logger.info('Шаблон обновлён: %s', os.path.basename(filepath))
        return jsonify({'success': True})

    except Exception as e:
        current_app.logger.error("templates_update error: %s", e, exc_info=True)
        return jsonify({'success': False, 'error': 'Внутренняя ошибка сервера'}), 500


@bp.route('/api/templates/preview', methods=['PATCH'])
def templates_update_preview():
    """Update only the preview thumbnail of an existing template (blocks unchanged)."""
    try:
        data = request.json or {}
        template_id = (data.get('id') or '').strip()
        template_type = str(data.get('type', 'personal')).strip().lower()
        preview = data.get('preview')

        if not _m._validate_template_id(template_id):
            return jsonify({'success': False, 'error': 'Нет данных'}), 400

        if _m.get_app_mode() == 'user' and template_type == 'shared':
            return jsonify({'success': False, 'error': 'Недостаточно прав'}), 403

        base_dir = _m._template_base_dir(template_type, _get_user_key())
        filepath, template = _m._find_template_by_id(base_dir, template_id, template_type)
        if filepath is None:
            return jsonify({'success': False, 'error': 'Шаблон не найден'}), 404

        template['preview'] = preview
        template['previewVersion'] = data.get('previewVersion')
        template['updated'] = datetime.now(timezone.utc).isoformat()

        _m._write_template_atomic(filepath, template)
        if template_type == 'shared':
            _m._mirror_template_to_network(filepath, template)

        _m._invalidate_template_cache(template_type)
        if template_type == 'shared':
            _m._bump_network_version()
        return jsonify({'success': True})

    except Exception as e:
        current_app.logger.error("templates_update_preview error: %s", e, exc_info=True)
        return jsonify({'success': False, 'error': 'Внутренняя ошибка сервера'}), 500


@bp.route('/api/templates/delete', methods=['DELETE'])
def templates_delete():
    """Delete a template located by id."""
    try:
        template_id = (request.args.get('id') or '').strip()
        template_type = (request.args.get('type') or 'personal').strip().lower()

        if not _m._validate_template_id(template_id):
            return jsonify({'success': False, 'error': 'Не указан id шаблона'}), 400

        if _m.get_app_mode() == 'user' and template_type == 'shared':
            return jsonify({'success': False, 'error': 'Недостаточно прав'}), 403

        base_dir = _m._template_base_dir(template_type, _get_user_key())
        filepath, template = _m._find_template_by_id(base_dir, template_id, template_type)
        if filepath is None:
            return jsonify({'success': False, 'error': 'Шаблон не найден'}), 404

        os.remove(filepath)
        if template_type == 'shared':
            _m._delete_template_from_network(filepath)
        _m._invalidate_template_cache(template_type)
        if template_type == 'shared':
            _m._bump_network_version()
            _prune_empty_category((template or {}).get('category', ''))
        current_app.logger.info('Шаблон удалён: %s', os.path.basename(filepath))
        return jsonify({'success': True})

    except Exception as e:
        current_app.logger.error("templates_delete error: %s", e, exc_info=True)
        return jsonify({'success': False, 'error': 'Внутренняя ошибка сервера'}), 500


@bp.route('/api/templates/rename', methods=['PUT'])
def templates_rename():
    """Rename a template in-place (updates the name field, file stays at the same path)."""
    try:
        data = request.json or {}
        template_id = (data.get('id') or '').strip()
        new_name = (data.get('newName') or '').strip()
        template_type = str(data.get('type', 'personal')).strip().lower()

        if not _m._validate_template_id(template_id):
            return jsonify({'success': False, 'error': 'Не указан id шаблона'}), 400
        if not new_name:
            return jsonify({'success': False, 'error': 'Название не может быть пустым'}), 400
        if len(new_name) > 200:
            return jsonify({'success': False, 'error': 'Название слишком длинное (макс. 200 символов)'}), 400

        if _m.get_app_mode() == 'user' and template_type == 'shared':
            return jsonify({'success': False, 'error': 'Недостаточно прав'}), 403

        base_dir = _m._template_base_dir(template_type, _get_user_key())
        filepath, template = _m._find_template_by_id(base_dir, template_id, template_type)
        if filepath is None:
            return jsonify({'success': False, 'error': 'Шаблон не найден'}), 404

        template['name'] = new_name

        _m._write_template_atomic(filepath, template)
        if template_type == 'shared':
            _m._mirror_template_to_network(filepath, template)

        _m._invalidate_template_cache(template_type)
        if template_type == 'shared':
            _m._bump_network_version()
        current_app.logger.info('Шаблон переименован: %s -> %s', os.path.basename(filepath), new_name)
        return jsonify({'success': True})

    except Exception as e:
        current_app.logger.error("templates_rename error: %s", e, exc_info=True)
        return jsonify({'success': False, 'error': 'Внутренняя ошибка сервера'}), 500


@bp.route('/api/templates/move', methods=['PUT'])
def templates_move():
    """Move a shared template to another category (empty string = no category)."""
    try:
        data = request.json or {}
        template_id = (data.get('id') or '').strip()
        template_type = str(data.get('type', 'shared')).strip().lower()
        category = (data.get('category') or '').strip()

        if not _m._validate_template_id(template_id):
            return jsonify({'success': False, 'error': 'Не указан id шаблона'}), 400
        if template_type != 'shared':
            return jsonify({'success': False, 'error': 'Категории есть только у общих шаблонов'}), 400
        if _m.get_app_mode() == 'user':
            return jsonify({'success': False, 'error': 'Недостаточно прав'}), 403
        if category and category not in _m.load_categories():
            return jsonify({'success': False, 'error': 'Такой категории нет'}), 400

        base_dir = _m._template_base_dir(template_type, _get_user_key())
        filepath, template = _m._find_template_by_id(base_dir, template_id, template_type)
        if filepath is None:
            return jsonify({'success': False, 'error': 'Шаблон не найден'}), 404

        previous_category = template.get('category', '')
        template['category'] = category
        _m._write_template_atomic(filepath, template)
        _m._mirror_template_to_network(filepath, template)

        _m._invalidate_template_cache(template_type)
        _m._bump_network_version()
        _prune_empty_category(previous_category)
        current_app.logger.info('Шаблон перемещён: %s -> %s',
                                os.path.basename(filepath), category or 'без категории')
        return jsonify({'success': True})

    except Exception as e:
        current_app.logger.error("templates_move error: %s", e, exc_info=True)
        return jsonify({'success': False, 'error': 'Внутренняя ошибка сервера'}), 500


@bp.route('/api/templates/categories', methods=['GET'])
def templates_get_categories():
    """Получить список категорий, в которых есть общие шаблоны."""
    try:
        used = {data.get('category') for _, data in _shared_templates()}
        categories = [c for c in _m.load_categories() if c in used]
        if _m.get_app_mode() == 'user':
            allowed = _m.get_visible_categories()
            if allowed:
                categories = [c for c in categories if c in allowed]
        return jsonify({'success': True, 'categories': categories})
    except Exception as e:
        current_app.logger.error("templates_get_categories error: %s", e, exc_info=True)
        return jsonify({'success': False, 'error': 'Внутренняя ошибка сервера'}), 500


@bp.route('/api/templates/categories', methods=['POST'])
def templates_add_category():
    """Добавить новую категорию"""
    try:
        data = request.json
        name = data.get('name', '').strip()

        if not name:
            return jsonify({'success': False, 'error': 'Название категории не указано'}), 400

        categories = _m.load_categories()

        if name not in categories:
            categories.append(name)
            categories.sort()
            _m.save_categories(categories)
            _m._bump_network_version()
            current_app.logger.info('Категория добавлена: %s', name)

        return jsonify({'success': True, 'categories': categories})

    except Exception as e:
        current_app.logger.error("templates_add_category error: %s", e, exc_info=True)
        return jsonify({'success': False, 'error': 'Внутренняя ошибка сервера'}), 500


def _shared_templates():
    """Общие шаблоны из локального кеша: ``(путь, данные)``. Битые файлы пропускаются."""
    shared_dir = os.path.join(_m.get_templates_dir(), 'shared')
    try:
        names = sorted(os.listdir(shared_dir))
    except OSError:
        return
    for name in names:
        if not name.endswith('.json'):
            continue
        path = os.path.join(shared_dir, name)
        try:
            with open(path, 'r', encoding='utf-8') as f:
                data = json.load(f)
        except (OSError, ValueError) as e:
            current_app.logger.warning('Шаблон %s не прочитан: %s', name, e)
            continue
        if isinstance(data, dict):
            yield path, data


def _templates_in_category(category: str) -> list:
    return [(path, data) for path, data in _shared_templates()
            if data.get('category') == category]


def _prune_empty_category(category: str) -> None:
    """Убирает категорию из справочника, если в ней не осталось общих шаблонов."""
    if not category:
        return
    categories = _m.load_categories()
    if category not in categories or _templates_in_category(category):
        return
    _m.save_categories([c for c in categories if c != category])
    _m._bump_network_version()
    current_app.logger.info('Категория без шаблонов удалена: %s', category)


@bp.route('/api/templates/categories', methods=['DELETE'])
def templates_delete_category():
    """Удалить категорию"""
    try:
        name = request.args.get('name', '').strip()

        if not name:
            return jsonify({'success': False, 'error': 'Название категории не указано'}), 400

        categories = _m.load_categories()

        in_use = len(_templates_in_category(name)) if name in categories else 0
        if in_use:
            return jsonify({'success': False, 'error': (
                f'В категории есть шаблоны ({in_use}). '
                'Сначала перенесите или удалите их.')}), 409

        if name in categories:
            categories.remove(name)
            _m.save_categories(categories)
            _m._bump_network_version()
            current_app.logger.info('Категория удалена: %s', name)

        return jsonify({'success': True, 'categories': categories})

    except Exception as e:
        current_app.logger.error(
            "templates_delete_category error: %s", e, exc_info=True)
        return jsonify({'success': False, 'error': 'Внутренняя ошибка сервера'}), 500
