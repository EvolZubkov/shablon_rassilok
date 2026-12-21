"""
Flask blueprint: utility endpoints.

.. module:: routes.utility
   :synopsis: Heartbeat, JS console log forwarding, and external URL opener.

Routes:
    - POST /api/heartbeat   — reset watchdog timer
    - POST /api/jslog       — forward JS console messages to protocol.log
    - POST /api/open-url    — open an external URL in the system browser
    - GET  /api/version     — application version for the on-screen badge
    - POST /api/support/log-export — save last 100 masked log lines to Downloads
"""

import os
import webbrowser

from flask import Blueprint, current_app, jsonify, request

from src.support_log import export_log

import app as _m  # module reference — gives live access to all app.py globals

bp = Blueprint('utility', __name__)


@bp.route('/api/heartbeat', methods=['POST'])
def api_heartbeat():
    _m.update_heartbeat()
    return jsonify({'ok': True})


@bp.route('/api/version', methods=['GET'])
def api_version():
    """Returns the application version (single source: pyproject.toml via _version.py)."""
    return jsonify({'version': _m.__version__})


@bp.route('/api/support/log-export', methods=['POST'])
def api_support_log_export():
    """Save the last 100 masked lines of protocol.log to the user's Downloads folder."""
    log_path = _m._ACTIVE_LOG_FILE
    if not log_path or not os.path.isfile(log_path):
        return jsonify({'success': False, 'error': 'Файл протокола не найден'}), 404
    try:
        path = export_log(log_path, header=f'Почтелье {_m.__version__}')
    except OSError as exc:
        current_app.logger.warning('support log-export: %s', exc)
        return jsonify({'success': False, 'error': 'Не удалось сохранить файл лога'}), 500
    return jsonify({'success': True, 'path': path})


@bp.route('/api/jslog', methods=['POST'])
def api_jslog():
    """Receives console.log messages from the embedded browser and prints them to protocol.log."""
    data = request.get_json(silent=True) or {}
    level = str(data.get('level', 'log'))[:16].upper()
    msg   = str(data.get('msg', ''))[:2000]
    current_app.logger.info('[JS:%s] %s', level, msg)
    return jsonify({'ok': True})


@bp.route('/api/open-url', methods=['POST'])
def api_open_url():
    """Open an external URL in the system browser.

    QWebEngineView blocks ``window.open()`` by default because ``createWindow``
    is not overridden.  JS code calls this endpoint instead so the system
    browser handles the URL.
    """
    data = request.get_json(silent=True) or {}
    url = str(data.get('url', '')).strip()
    if not url.startswith(('http://', 'https://')):
        return jsonify({'ok': False, 'error': 'Invalid URL'}), 400
    try:
        webbrowser.open(url)
    except Exception as exc:
        return jsonify({'ok': False, 'error': str(exc)}), 500
    return jsonify({'ok': True})
