"""
Flask blueprint: Exchange / EWS credentials and mail/meeting sending.

.. module:: routes.exchange
   :synopsis: Endpoints for managing Exchange credentials and sending
              HTML emails and calendar meeting invitations via EWS.

Routes:
    - GET  /api/credentials/status  — check saved Exchange credentials
    - POST /api/credentials/save    — save (encrypted) Exchange credentials
    - POST /api/credentials/test    — test Exchange connection (real EWS call)
    - POST /api/send/email          — send an HTML email via Exchange
    - POST /api/send/meeting        — create a calendar meeting via Exchange
"""

import datetime
import hashlib
import subprocess
import sys
import threading
import time
import uuid

from flask import Blueprint, current_app, jsonify, request

import app as _m  # module reference — gives live access to all app.py globals
import scheduled_store
from src.exchange_sender import ExchangeAuthError
from src import sender_names as sender_names_lib

bp = Blueprint('exchange', __name__)


@bp.route('/api/credentials/detect-realm', methods=['GET'])
def api_detect_realm():
    """Определяет Kerberos-realm для Exchange-сервера по выводу klist.

    Парсит klist: ищет строку 'HTTP/<server>@' и читает realm из
    'Ticket server: HTTP/<server>@REALM'. Если не находит — возвращает
    realm, вычисленный из имени хоста (uppercase домена).
    """
    server = request.args.get('server', '').strip().lower()
    if not server:
        return jsonify({'realm': ''}), 400
    try:
        result = subprocess.run(
            ['klist'], capture_output=True, text=True, timeout=5,
        )
        output = result.stdout + result.stderr
        # Ищем строку вида: Ticket server: HTTP/<server>@REALM
        import re
        pattern = re.compile(
            rf'Ticket server:\s+HTTP/{re.escape(server)}@(\S+)', re.IGNORECASE
        )
        m = pattern.search(output)
        if m:
            realm = m.group(1).strip().upper()
            return jsonify({'realm': realm, 'source': 'klist'})
    except Exception:
        pass
    # Fallback: uppercase домена (cas.rt.ru → RT.RU)
    parts = server.rsplit('.', 2)
    realm = '.'.join(parts[-2:]).upper() if len(parts) >= 2 else server.upper()
    return jsonify({'realm': realm, 'source': 'hostname'})


@bp.route('/api/credentials/detect-auth', methods=['GET'])
def api_detect_auth():
    """Проверяет доступность Kerberos на текущей машине.

    1. Проверяет, установлен ли requests-kerberos (ImportError → NTLM).
    2. На Linux дополнительно проверяет пакет gssapi — он обязателен для
       requests-kerberos на Linux (на Windows используется встроенный SSPI).
    3. Запускает klist — если тикет есть, возвращает kerberos: true.
    """
    try:
        import importlib.util

        kerberos_pkg = importlib.util.find_spec('requests_kerberos')
        if kerberos_pkg is None:
            return jsonify({'kerberos': False, 'reason': 'requests-kerberos not installed'})

        # On Linux requests-kerberos delegates to the gssapi Python package.
        # On Windows it uses SSPI directly and gssapi is not required.
        # Use actual import (not find_spec) — find_spec returns non-None even
        # for partially-bundled packages where Cython extensions are missing.
        if sys.platform != 'win32':
            try:
                import gssapi  # noqa: F401
            except Exception:
                return jsonify({'kerberos': False, 'reason': 'gssapi not functional'})

        result = subprocess.run(
            ['klist'],
            capture_output=True, text=True, timeout=5,
        )
        if result.returncode == 0:
            return jsonify({'kerberos': True})
        return jsonify({'kerberos': False, 'reason': 'no active Kerberos ticket'})
    except FileNotFoundError:
        return jsonify({'kerberos': False, 'reason': 'klist not found'})
    except subprocess.TimeoutExpired:
        return jsonify({'kerberos': False, 'reason': 'klist timed out'})
    except Exception as e:
        current_app.logger.warning('detect-auth error: %s', e)
        return jsonify({'kerberos': False, 'reason': str(e)})


@bp.route('/api/credentials/status', methods=['GET'])
def api_credentials_status():
    """Проверяет наличие сохранённых учётных данных Exchange."""
    try:
        path = _m.get_credentials_path()
        exists = _m.credentials_exist(path)
        if exists:
            creds = _m.load_credentials(path)
            return jsonify({
                'exists':          True,
                'has_password':    bool(creds and creds.get('password')),
                'username':        creds.get('username') if creds else None,
                'server':          creds.get('server') if creds else None,
                'from_email':      creds.get('from_email') if creds else None,
                'default_senders': creds.get('default_senders') if creds else [],
                'auth_type':       (creds.get('auth_type') or 'ntlm') if creds else 'ntlm',
                # SMTP
                'smtp_host':             (creds.get('smtp_host') or '') if creds else '',
                'smtp_port':             (creds.get('smtp_port') or 587) if creds else 587,
                'smtp_username':         (creds.get('smtp_username') or '') if creds else '',
                'smtp_has_password':     bool(creds and creds.get('smtp_password')),
                'smtp_from_email':       (creds.get('smtp_from_email') or '') if creds else '',
                'smtp_default_senders':  (creds.get('smtp_default_senders') or []) if creds else [],
                'smtp_imap_enabled':     bool(creds.get('smtp_imap_enabled')) if creds else False,
                'smtp_imap_host':        (creds.get('smtp_imap_host') or '') if creds else '',
                'smtp_imap_port':        (creds.get('smtp_imap_port') or 993) if creds else 993,
                'smtp_delay_enabled':    bool(creds.get('smtp_delay_enabled')) if creds else False,
                'smtp_delay_seconds':    (creds.get('smtp_delay_seconds') or 1) if creds else 1,
            })
        return jsonify({'exists': False, 'has_password': False,
                        'username': None, 'server': None,
                        'from_email': None, 'default_senders': [],
                        'default_server': _m._DEFAULT_EXCHANGE_SERVER or None})
    except Exception as e:
        current_app.logger.error('credentials_status error: %s', e, exc_info=True)
        return jsonify({'success': False, 'error': 'Внутренняя ошибка сервера'}), 500


@bp.route('/api/credentials/save', methods=['POST'])
def api_credentials_save():
    """Сохраняет учётные данные Exchange (пароль шифруется)."""
    try:
        data = request.json or {}
        server = str(data.get('server') or '').strip()
        username = str(data.get('username') or '').strip()
        password = str(data.get('password') or '').strip()
        from_email = str(data.get('from_email') or '').strip()
        default_senders = data.get('default_senders') or []
        auth_type = str(data.get('auth_type') or 'ntlm').lower()
        krb_realm = str(data.get('krb_realm') or '').strip().upper()

        # SMTP fields
        smtp_data = None
        if any(k in data for k in ('smtp_host', 'smtp_username', 'smtp_password')):
            smtp_data = {
                'host':           str(data.get('smtp_host') or '').strip(),
                'port':           int(data.get('smtp_port') or 587),
                'username':       str(data.get('smtp_username') or '').strip(),
                'password':       str(data.get('smtp_password') or '').strip(),
                'from_email':     str(data.get('smtp_from_email') or '').strip(),
                'default_senders': data.get('smtp_default_senders') or [],
                'imap_enabled':   bool(data.get('smtp_imap_enabled')),
                'imap_host':      str(data.get('smtp_imap_host') or '').strip(),
                'imap_port':      int(data.get('smtp_imap_port') or 993),
                'delay_enabled':  bool(data.get('smtp_delay_enabled')),
                'delay_seconds':  float(data.get('smtp_delay_seconds') or 1),
            }

        path = _m.get_credentials_path()

        # Opening the settings form does not repopulate the password field.
        # Reuse the existing secret when the username stays unchanged and the
        # user saved other settings without entering a new password.
        if auth_type != 'kerberos' and not password and _m.credentials_exist(path):
            try:
                existing_creds = _m.load_credentials(path)
                if (existing_creds and existing_creds.get('password')
                        and existing_creds.get('username') == username):
                    password = existing_creds['password']
            except RuntimeError:
                pass  # corrupted / foreign-machine credentials — user must re-enter password

        ok, err = _m.validate_credentials_data({
            'server': server, 'username': username,
            'password': password, 'from_email': from_email,
            'auth_type': auth_type,
        })
        if not ok:
            return jsonify({'success': False, 'error': err}), 400

        _m.save_credentials(path, server, username, password,
                            from_email, default_senders,
                            auth_type=auth_type, krb_realm=krb_realm,
                            smtp=smtp_data)
        try:
            _kick_sender_names_refresh(path, sender_names_lib.pending_addresses(
                _m.load_sender_addresses(path), _m.load_sender_names(path), time.time()))
        except Exception as e:  # названия не должны ломать сохранение настроек
            current_app.logger.warning('sender_names: не удалось запустить обновление: %s', e)
        return jsonify({'success': True})
    except Exception as e:
        current_app.logger.error('credentials_save error: %s', e, exc_info=True)
        return jsonify({'success': False, 'error': 'Внутренняя ошибка сервера'}), 500


@bp.route('/api/credentials/test', methods=['POST'])
def api_credentials_test():
    """Проверяет подключение к Exchange или SMTP."""
    try:
        path = _m.get_credentials_path()
        data = request.json or {}
        channel = str(data.get('channel') or 'exchange').lower()

        # ── SMTP test ──────────────────────────────────────────────────────
        if channel == 'smtp':
            smtp_host     = str(data.get('smtp_host')     or '').strip()
            smtp_port     = int(data.get('smtp_port')     or 587)
            smtp_username = str(data.get('smtp_username') or '').strip()
            smtp_password = str(data.get('smtp_password') or '').strip()
            smtp_from     = str(data.get('smtp_from_email') or '').strip()

            if not smtp_password and _m.credentials_exist(path):
                try:
                    existing = _m.load_credentials(path)
                    if existing and existing.get('smtp_password') and \
                            existing.get('smtp_username') == smtp_username:
                        smtp_password = existing['smtp_password']
                except RuntimeError:
                    pass

            if not smtp_host or not smtp_username or not smtp_from:
                return jsonify({'success': False,
                                'error': 'Заполните хост, логин и email отправителя'}), 400

            _m.test_smtp_connection(smtp_host, smtp_port, smtp_username, smtp_password, smtp_from)
            current_app.logger.info('credentials_test smtp: OK host=%s', smtp_host)
            return jsonify({'success': True})

        # ── Exchange test ──────────────────────────────────────────────────
        server     = str(data.get('server')     or '').strip()
        username   = str(data.get('username')   or '').strip()
        password   = str(data.get('password')   or '').strip()
        from_email = str(data.get('from_email') or '').strip()
        auth_type  = str(data.get('auth_type')  or 'ntlm').lower()

        if auth_type != 'kerberos' and not password and _m.credentials_exist(path):
            try:
                existing = _m.load_credentials(path)
                if existing and existing.get('username') == username:
                    password = existing['password']
            except RuntimeError:
                pass

        if not server or not from_email:
            return jsonify({'success': False, 'error': 'Заполните поля: сервер и email отправителя'}), 400
        if auth_type != 'kerberos' and (not username or not password):
            return jsonify({'success': False, 'error': 'Заполните поля: логин и пароль'}), 400

        account = _m.connect_exchange(server, username, password, from_email, auth_type=auth_type)
        try:
            account.inbox.refresh()  # первый реальный EWS-запрос — проверяет аутентификацию
        except (ValueError, ConnectionError, RuntimeError):
            raise
        except Exception as e:
            _m._wrap_exchange_error(e)  # конвертирует в ValueError/ConnectionError/RuntimeError
        current_app.logger.info('credentials_test: OK server=%s username=%s', server, username)
        return jsonify({'success': True})

    except ValueError as e:
        current_app.logger.warning('credentials_test auth error: %s', e)
        return jsonify({'success': False, 'error': str(e)}), 401
    except ConnectionError as e:
        current_app.logger.warning('credentials_test connection error: %s', e)
        return jsonify({'success': False, 'error': str(e)}), 503
    except RuntimeError as e:
        current_app.logger.error('credentials_test exchange error: %s', e, exc_info=True)
        return jsonify({'success': False, 'error': str(e)}), 500
    except Exception as e:
        current_app.logger.error('credentials_test unexpected error: %s', e, exc_info=True)
        return jsonify({'success': False,
                        'error': f'Внутренняя ошибка: {type(e).__name__}'}), 500


# ── Подсказки получателей (адресная книга Exchange) ──────────────────────────

SUGGEST_MIN_QUERY_LEN = 2
SUGGEST_MAX_QUERY_LEN = 64
SUGGEST_ACCOUNT_TTL_SEC = 600
SUGGEST_FAILURE_BACKOFF_SEC = 60

_suggest_lock = threading.Lock()
# Только один запрос к адресной книге за раз: очередь запросов после сбоя
# не должна по очереди долбиться в Exchange с теми же (отклонёнными) данными.
_suggest_call_lock = threading.Lock()
_suggest_account_cache: dict = {'key': None, 'account': None, 'expires': 0.0}
_suggest_failure: dict = {'until': 0.0, 'status': 0, 'error': ''}


def reset_suggest_account_cache() -> None:
    """Сбрасывает кеш Exchange-подключения и паузу после сбоя (смена данных, тесты)."""
    global _suggest_account_cache, _suggest_failure, _names_refresher
    _names_refresher = sender_names_lib.SenderNamesRefresher(None, _store_sender_names)
    with _suggest_lock:
        _suggest_account_cache = {'key': None, 'account': None, 'expires': 0.0}
        _suggest_failure = {'until': 0.0, 'status': 0, 'error': ''}


def _suggest_recent_failure():
    """Возвращает (status, message) недавнего сбоя или None, если паузы нет."""
    with _suggest_lock:
        if _suggest_failure['until'] > time.monotonic():
            return _suggest_failure['status'], _suggest_failure['error']
    return None


def _remember_suggest_failure(status: int, message: str) -> None:
    global _suggest_failure
    with _suggest_lock:
        _suggest_failure = {
            'until': time.monotonic() + SUGGEST_FAILURE_BACKOFF_SEC,
            'status': status, 'error': message,
        }


def _is_auth_error(exc: Exception) -> bool:
    # По имени класса: app.py и routes/ импортируют exchange_sender под разными
    # путями (exchange_sender / src.exchange_sender), и классы исключений разные.
    return type(exc).__name__ == 'ExchangeAuthError'


def _classify_suggest_error(exc: Exception) -> tuple:
    """Переводит исключение Exchange в (HTTP-статус, текст для пользователя)."""
    if not (_is_auth_error(exc) or isinstance(exc, ConnectionError)):
        try:
            _m._wrap_exchange_error(exc)
        except ConnectionError as wrapped:
            exc = wrapped
        except Exception as wrapped:
            exc = wrapped
    if _is_auth_error(exc):
        return 401, 'Exchange отклонил учётные данные при поиске в адресной книге'
    if isinstance(exc, ConnectionError):
        return 503, 'Exchange недоступен'
    return 500, 'Не удалось получить подсказки'


def _suggest_cache_key(creds: dict) -> tuple:
    """Ключ кеша; пароль участвует только в виде хеша."""
    password_digest = hashlib.sha256(str(creds.get('password') or '').encode()).hexdigest()
    return (creds.get('server'), creds.get('username'), creds.get('from_email'),
            creds.get('auth_type', 'ntlm'), creds.get('krb_realm', ''), password_digest)


def _suggest_account(creds: dict):
    """Возвращает Exchange Account из кеша или создаёт новый.

    connect_exchange при Kerberos каждый раз оборачивает BaseProtocol.create_session,
    поэтому вызывать его на каждый ввод символа нельзя.
    """
    global _suggest_account_cache
    key = _suggest_cache_key(creds)
    now = time.monotonic()
    with _suggest_lock:
        cached = _suggest_account_cache
        if cached['key'] == key and cached['expires'] > now:
            return cached['account']
    account = _m.connect_exchange(
        creds['server'], creds['username'], creds['password'],
        creds.get('from_email') or creds['username'],
        auth_type=creds.get('auth_type', 'ntlm'),
        krb_realm=creds.get('krb_realm', ''),
    )
    with _suggest_lock:
        _suggest_account_cache = {
            'key': key, 'account': account, 'expires': now + SUGGEST_ACCOUNT_TTL_SEC,
        }
    return account


def _suggest_error(status: int, message: str):
    return jsonify({'success': False, 'suggestions': [], 'error': message}), status


@bp.route('/api/recipients/suggest', methods=['GET'])
def api_recipients_suggest():
    """Подсказки получателей по фрагменту имени/адреса (EWS ResolveNames)."""
    query = (request.args.get('q') or '').strip()
    if len(query) > SUGGEST_MAX_QUERY_LEN:
        return _suggest_error(400, 'Слишком длинный запрос')
    if len(query) < SUGGEST_MIN_QUERY_LEN:
        return jsonify({'success': True, 'suggestions': []})

    path = _m.get_credentials_path()
    if not _m.credentials_exist(path):
        return _suggest_error(401, 'Учётные данные не настроены')
    creds = _m.load_credentials(path)
    if not creds:
        return _suggest_error(401, 'Не удалось загрузить учётные данные')

    with _suggest_call_lock:
        recent = _suggest_recent_failure()
        if recent:
            return _suggest_error(*recent)
        try:
            suggestions = _m.suggest_recipients(_suggest_account(creds), query)
        except Exception as e:
            current_app.logger.error('recipients_suggest error: %s', e, exc_info=True)
            status, message = _classify_suggest_error(e)
            _remember_suggest_failure(status, message)
            return _suggest_error(status, message)
    return jsonify({'success': True, 'suggestions': suggestions})


def _store_sender_names(results: dict) -> None:
    """Записать порцию названий в credentials.json (вызывается из фонового потока)."""
    _m.update_sender_names(_m.get_credentials_path(), results, time.time())


# Один обработчик на процесс: пауза после сбоя и «уже идёт» общие для всех запросов.
_names_refresher = sender_names_lib.SenderNamesRefresher(None, _store_sender_names)


def _kick_sender_names_refresh(path: str, pending: list) -> None:
    """Запустить определение названий в фоне; сбои только в журнал, запрос не ломают."""
    if not pending or _names_refresher.running or _names_refresher.in_backoff():
        return
    if _suggest_recent_failure():
        return
    try:
        creds = _m.load_credentials(path)
        if not creds or not creds.get('server'):
            return
        account = _suggest_account(creds)
    except Exception as e:
        current_app.logger.warning('sender_names: нет подключения к Exchange: %s', e)
        _names_refresher.report_error(str(e) or type(e).__name__)
        return
    _names_refresher.start(pending, lambda address: _m.resolve_display_name(account, address))


def _sender_names_response(path: str, refresh: bool):
    addresses = _m.load_sender_addresses(path)
    stored = _m.load_sender_names(path)
    pending = sender_names_lib.pending_addresses(addresses, stored, time.time())
    if refresh:
        _kick_sender_names_refresh(path, pending)
    running = _names_refresher.running
    return jsonify({
        'success': True,
        'names': sender_names_lib.found_names(stored),
        'running': running,
        'pending': _names_refresher.remaining if running else len(pending),
        'error': '' if running else _names_refresher.last_error,
    })


@bp.route('/api/exchange/sender-names', methods=['GET'])
def api_sender_names():
    """Названия ящиков из credentials.json мгновенно; устаревшие и новые обновляются в фоне."""
    path = _m.get_credentials_path()
    if not _m.credentials_exist(path):
        return jsonify({'success': True, 'names': {}, 'running': False, 'pending': 0, 'error': ''})
    return _sender_names_response(path, refresh=True)


@bp.route('/api/exchange/sender-names/refresh', methods=['POST'])
def api_sender_names_refresh():
    """Кнопка «Обновить названия»: все названия считаются устаревшими и определяются заново."""
    path = _m.get_credentials_path()
    if not _m.credentials_exist(path):
        return jsonify({'success': True, 'names': {}, 'running': False, 'pending': 0, 'error': ''})
    _m.mark_sender_names_stale(path)
    return _sender_names_response(path, refresh=True)


def _save_scheduled_letter(schedule_id: str, source: dict, from_email: str,
                           send_at_utc: datetime.datetime) -> None:
    """Копия блоков для правки в панели. Письмо уже принято — сбой не критичен."""
    try:
        scheduled_store.save_letter(_m.CACHE_BASE, schedule_id, {
            'blocks': source.get('blocks') or [],
            'comment': str(source.get('comment') or ''),
            'review': bool(source.get('review')),
            'from_email': from_email,
            'send_at': send_at_utc.replace(tzinfo=datetime.timezone.utc).isoformat(),
        })
    except OSError:
        current_app.logger.warning('scheduled: копия письма не сохранена', exc_info=True)


def _auth_failure_response(label: str, exc: Exception, creds):
    """Ответ 401 на отказ Exchange в доступе (неверный или устаревший пароль)."""
    current_app.logger.warning('%s auth error: %s', label, exc)
    msg = str(exc)
    if creds and creds.get('auth_type') == 'kerberos':
        msg = ('Kerberos-аутентификация не удалась. '
               'Убедитесь, что вы в домене и тикет действителен (kinit). '
               'Или переключитесь на NTLM в настройках.')
    return jsonify({'success': False, 'error': msg}), 401


@bp.route('/api/send/email', methods=['POST'])
def api_send_email():
    """Отправляет HTML-письмо через Exchange."""
    creds = None
    try:
        path = _m.get_credentials_path()
        if not _m.credentials_exist(path):
            return jsonify({'success': False, 'error': 'Учётные данные не настроены'}), 401

        data = request.json or {}
        subject = str(data.get('subject') or '').strip()
        to = _m.parse_recipients(data.get('to',  []))
        cc = _m.parse_recipients(data.get('cc',  []))
        bcc = _m.parse_recipients(data.get('bcc', []))
        from_email = str(data.get('from_email') or '').strip()

        if not subject:
            return jsonify({'success': False, 'error': 'Тема обязательна'}), 400
        if not to and not cc and not bcc:
            return jsonify({'success': False, 'error': 'Укажите хотя бы одного получателя'}), 400

        creds = _m.load_credentials(path)
        if not creds:
            current_app.logger.error('send_email: load_credentials returned None for %s', path)
            return jsonify({'success': False,
                            'error': 'Не удалось загрузить учётные данные'}), 401
        account = _m.connect_exchange(
            creds['server'], creds['username'], creds['password'],
            from_email or creds['from_email'],
            auth_type=creds.get('auth_type', 'ntlm'),
            krb_realm=creds.get('krb_realm', ''),
        )
        html_body = _m.prepare_html_for_email(data.get('html_body', ''))
        attachments = data.get('attachments', [])

        timezone = float(data.get('timezone') if data.get('timezone') is not None else 3.0)

        send_at = None
        send_at_raw = str(data.get('send_at') or '').strip()
        if send_at_raw:
            send_at = _m.parse_datetime(send_at_raw)
            send_at_utc = send_at - datetime.timedelta(hours=timezone)
            if send_at_utc <= datetime.datetime.now(datetime.timezone.utc).replace(tzinfo=None):
                return jsonify({'success': False,
                                'error': 'Дата отложенной отправки должна быть в будущем'}), 400

        importance   = str(data.get('importance')   or 'normal').lower()
        read_receipt = bool(data.get('read_receipt'))

        # Блоки сохраняем только там, где есть панель «Запланированные».
        source = data.get('source') if send_at and _m.get_app_mode() == 'admin' else None
        schedule_id = uuid.uuid4().hex if isinstance(source, dict) else None

        copy_skipped = _m.exchange_send_email(
            account, subject, html_body, to, cc, bcc,
            attachments=attachments,
            send_at=send_at,
            timezone=timezone,
            importance=importance,
            read_receipt=read_receipt,
            schedule_id=schedule_id,
        )
        if schedule_id and copy_skipped is not True:
            _save_scheduled_letter(
                schedule_id, source, from_email or creds['from_email'],
                send_at - datetime.timedelta(hours=timezone))
        try:
            _m.log_send(len(to) + len(cc) + len(bcc))
        except Exception:
            current_app.logger.warning('analytics log_send failed', exc_info=True)
        if send_at:
            try:
                scheduled_store.remember_mailbox(
                    _m.CACHE_BASE, from_email or creds['from_email'])
            except OSError:
                current_app.logger.warning('scheduled: ящик не запомнен', exc_info=True)
            send_at_utc = send_at - datetime.timedelta(hours=timezone)
            current_app.logger.info(
                'send scheduled: local=%s tz=UTC+%s utc=%s',
                send_at.strftime('%H:%M'), timezone, send_at_utc.strftime('%H:%M'),
            )
            msg = (f'Письмо запланировано на {send_at.strftime("%d.%m.%Y %H:%M")}'
                   f' (tz=UTC+{timezone:.0f}, UTC: {send_at_utc.strftime("%H:%M")})')
            if copy_skipped is not True:
                msg += ('. До этого времени оно лежит в «Исходящих»: чтобы изменить, '
                        'откройте его там и отправьте снова')
        else:
            msg = 'Письмо отправлено'
        if copy_skipped is True:
            msg += (' от имени ящика (SendAs). Копия в «Отправленные» '
                    'не сохранена: доступа к папкам ящика нет')
        return jsonify({'success': True, 'message': msg})

    except ExchangeAuthError as e:
        return _auth_failure_response('send_email', e, creds)
    except ValueError as e:
        current_app.logger.warning('send_email validation error: %s', e)
        return jsonify({'success': False, 'error': str(e)}), 400
    except ConnectionError as e:
        current_app.logger.warning('send_email connection error: %s', e)
        return jsonify({'success': False, 'error': str(e)}), 503
    except RuntimeError as e:
        current_app.logger.error('send_email exchange error: %s', e, exc_info=True)
        return jsonify({'success': False, 'error': str(e)}), 500
    except Exception as e:
        if _is_auth_error(e):
            # Тот же отказ, но класс пришёл из другого пути импорта (см. _is_auth_error).
            return _auth_failure_response('send_email', e, creds)
        current_app.logger.error('send_email unexpected error: %s', e, exc_info=True)
        return jsonify({'success': False, 'error': f'Внутренняя ошибка: {type(e).__name__}'}), 500


@bp.route('/api/send/meeting', methods=['POST'])
def api_send_meeting():
    """Создаёт встречу в Exchange Calendar."""
    creds = None
    try:
        path = _m.get_credentials_path()
        if not _m.credentials_exist(path):
            return jsonify({'success': False, 'error': 'Учётные данные не настроены'}), 401

        data = request.json or {}
        subject = str(data.get('subject') or '').strip()
        to = _m.parse_recipients(data.get('to',  []))
        cc = _m.parse_recipients(data.get('cc',  []))
        bcc = _m.parse_recipients(data.get('bcc', []))
        from_email = str(data.get('from_email') or '').strip()
        location = str(data.get('location') or '').strip()
        start_raw = str(data.get('start_dt') or '').strip()
        end_raw = str(data.get('end_dt') or '').strip()

        if not subject:
            return jsonify({'success': False, 'error': 'Тема обязательна'}), 400
        if not to and not bcc:
            return jsonify({'success': False, 'error': 'Укажите хотя бы одного участника'}), 400
        if not start_raw or not end_raw:
            return jsonify({'success': False, 'error': 'Дата и время обязательны'}), 400

        try:
            start_dt = _m.parse_datetime(start_raw)
            end_dt = _m.parse_datetime(end_raw)
        except ValueError as e:
            return jsonify({'success': False, 'error': str(e)}), 400

        if end_dt <= start_dt:
            return jsonify({
                'success': False,
                'error': 'Время окончания должно быть позже начала'
            }), 400

        creds = _m.load_credentials(path)
        if not creds:
            current_app.logger.error('send_meeting: load_credentials returned None for %s', path)
            return jsonify({'success': False,
                            'error': 'Не удалось загрузить учётные данные'}), 401
        account = _m.connect_exchange(
            creds['server'], creds['username'], creds['password'],
            from_email or creds['from_email'],
            auth_type=creds.get('auth_type', 'ntlm'),
            krb_realm=creds.get('krb_realm', ''),
        )
        timezone  = str(data.get('timezone') or 'Europe/Moscow').strip()
        html_body = _m.prepare_html_for_email(data.get('html_body', ''))
        attachments = data.get('attachments', [])
        # Без флага (старые окна) ответы запрашиваются, как в Outlook.
        request_responses = data.get('request_responses') is not False
        _m.exchange_send_meeting(
            account, subject, html_body, to, cc, bcc,
            location, start_dt, end_dt,
            attachments=attachments,
            timezone=timezone,
            request_responses=request_responses,
        )
        return jsonify({'success': True})

    except ExchangeAuthError as e:
        return _auth_failure_response('send_meeting', e, creds)
    except ValueError as e:
        current_app.logger.warning('send_meeting validation error: %s', e)
        return jsonify({'success': False, 'error': str(e)}), 400
    except ConnectionError as e:
        current_app.logger.warning('send_meeting connection error: %s', e)
        return jsonify({'success': False, 'error': str(e)}), 503
    except RuntimeError as e:
        current_app.logger.error('send_meeting exchange error: %s', e, exc_info=True)
        return jsonify({'success': False, 'error': str(e)}), 500
    except Exception as e:
        if _is_auth_error(e):
            # Тот же отказ, но класс пришёл из другого пути импорта (см. _is_auth_error).
            return _auth_failure_response('send_meeting', e, creds)
        current_app.logger.error('send_meeting unexpected error: %s', e, exc_info=True)
        return jsonify({'success': False, 'error': f'Внутренняя ошибка: {type(e).__name__}'}), 500
