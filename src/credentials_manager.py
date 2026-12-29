"""
credentials_manager.py — хранение учётных данных Exchange.

Пароль шифруется через Fernet с ключом из username+hostname.
Файл credentials.json хранится рядом с .exe (или app.py).
"""

from __future__ import annotations

import logging
import os
import sys
import re
import json
import hashlib
import base64
import socket
import threading
from typing import Optional, Tuple, Dict

_EMAIL_RE = re.compile(r'^[^@\s]+@[^@\s]+\.[^@\s]+$')
from cryptography.fernet import Fernet, InvalidToken

_logger = logging.getLogger(__name__)

# Один замок на все записи credentials.json: настройки из формы и фоновое обновление
# названий ящиков не должны затирать друг друга.
_file_lock = threading.RLock()
SENDER_NAMES_KEY = 'sender_names'
MAX_SENDERS = 300


def _write_json_atomic(path: str, payload: dict) -> None:
    """Пишет JSON через временный файл и замену: сбой не оставляет битый файл."""
    temp = path + '.tmp'
    try:
        with open(temp, 'w', encoding='utf-8') as handle:
            json.dump(payload, handle, ensure_ascii=False, indent=2)
        os.replace(temp, path)
    except OSError:
        try:
            os.remove(temp)
        except OSError:
            pass
        raise


def _read_json_dict(path: str) -> dict:
    try:
        with open(path, encoding='utf-8') as handle:
            data = json.load(handle)
    except (OSError, ValueError):
        return {}
    return data if isinstance(data, dict) else {}


def _normalized_addresses(*groups) -> list:
    """Адреса в нижнем регистре без дублей и пустых значений, порядок сохраняется."""
    result = []
    for group in groups:
        for item in ([group] if isinstance(group, str) else (group or [])):
            address = str(item or '').strip().lower()
            if '@' in address and address not in result:
                result.append(address)
    return result


def _kept_names(existing: dict, from_email: str, senders) -> dict:
    """Названия только для адресов, которые остались в списке."""
    names = existing.get(SENDER_NAMES_KEY)
    if not isinstance(names, dict):
        return {}
    allowed = set(_normalized_addresses(from_email, senders))
    return {a: v for a, v in names.items() if a in allowed}


# ─── Путь к файлу ────────────────────────────────────────────────────────────


def get_credentials_path() -> str:
    """Return absolute path to credentials.json next to the executable (frozen)
    or the project root (dev mode).

    After the module was relocated to ``src/``, ``__file__`` resolves to
    ``src/credentials_manager.py``, so we must climb one level to reach the
    project root where credentials.json lives in dev mode.
    """
    if getattr(sys, "frozen", False):
        base = os.path.dirname(sys.executable)
    else:
        # src/credentials_manager.py → go up to project root
        base = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    return os.path.join(base, "credentials.json")


# ─── Ключ шифрования ─────────────────────────────────────────────────────────


_PBKDF2_ITERATIONS = 100_000


def make_key(username: str, hostname: str = None) -> bytes:
    """Derive a deterministic Fernet key from *username* and *hostname*.

    Uses PBKDF2-HMAC-SHA256 (100 000 iterations) so that offline brute-force
    against a stolen credentials.json is computationally expensive.  The key
    is never stored on disk — it is re-derived on every load.

    :param username: Exchange account username; used as PBKDF2 password.
    :param hostname: Machine hostname used as the PBKDF2 salt.  Defaults to
        the local machine hostname so the credentials file is tied to the
        machine it was created on.
    :returns: URL-safe base64-encoded 32-byte key suitable for :class:`Fernet`.
    """
    if hostname is None:
        hostname = socket.gethostname()
    key_bytes = hashlib.pbkdf2_hmac(
        'sha256',
        username.encode('utf-8'),
        hostname.encode('utf-8'),
        _PBKDF2_ITERATIONS,
    )
    return base64.urlsafe_b64encode(key_bytes)


# ─── Шифрование ──────────────────────────────────────────────────────────────


def encrypt_password(password: str, key: bytes) -> str:
    """Шифрует пароль, возвращает base64-строку."""
    return Fernet(key).encrypt(password.encode("utf-8")).decode("utf-8")


def decrypt_password(encrypted: str, key: bytes) -> str:
    """Расшифровывает пароль. Raises InvalidToken при неверном ключе."""
    return Fernet(key).decrypt(encrypted.encode("utf-8")).decode("utf-8")


# ─── Валидация ───────────────────────────────────────────────────────────────


def validate_credentials_data(data: dict) -> Tuple[bool, Optional[str]]:
    """Проверяет обязательные поля Exchange."""
    is_kerberos = str(data.get('auth_type') or 'ntlm').lower() == 'kerberos'
    required = ["server", "from_email"] if is_kerberos else ["server", "username", "password", "from_email"]
    for field in required:
        if not str(data.get(field) or "").strip():
            return False, f"Поле {field} обязательно"
    if not _EMAIL_RE.match(str(data.get("from_email", ""))):
        return False, "Некорректный email отправителя"
    return True, None


def validate_smtp_credentials_data(data: dict) -> Tuple[bool, Optional[str]]:
    """Проверяет обязательные поля SMTP."""
    for field in ("smtp_host", "smtp_username", "smtp_password", "smtp_from_email"):
        if not str(data.get(field) or "").strip():
            return False, f"Поле {field} обязательно"
    if not _EMAIL_RE.match(str(data.get("smtp_from_email", ""))):
        return False, "Некорректный SMTP email отправителя"
    return True, None


# ─── Сохранение / загрузка ───────────────────────────────────────────────────


def save_credentials(
    path: str,
    server: str,
    username: str,
    password: str,
    from_email: str,
    default_senders: list = None,
    hostname: str = None,
    auth_type: str = 'ntlm',
    krb_realm: str = '',
    smtp: dict = None,
) -> None:
    """Шифрует пароль (для NTLM) и сохраняет credentials.json.

    smtp — словарь с SMTP-настройками (опционально):
        host, port, username, password, from_email, default_senders,
        imap_enabled, imap_host, imap_port,
        delay_enabled, delay_seconds
    """
    with _file_lock:
        _save_credentials_locked(path, server, username, password, from_email,
                                 default_senders, hostname, auth_type, krb_realm, smtp)


def _save_credentials_locked(path, server, username, password, from_email,
                             default_senders, hostname, auth_type, krb_realm, smtp) -> None:
    is_kerberos = str(auth_type or 'ntlm').lower() == 'kerberos'
    default_senders = _normalized_addresses(default_senders)[:MAX_SENDERS]

    # Читаем существующий файл чтобы сохранить поля которые не обновляются
    existing = _read_json_dict(path)

    payload = {
        "server": server.strip(),
        "username": (username or '').strip(),
        "from_email": from_email.strip(),
        "default_senders": default_senders or [],
        "auth_type": 'kerberos' if is_kerberos else 'ntlm',
    }
    if is_kerberos and krb_realm:
        payload["krb_realm"] = krb_realm.strip().upper()
    if not is_kerberos:
        key = make_key(username, hostname)
        payload["password"] = encrypt_password(password, key)

    # SMTP — сохраняем если переданы, иначе сохраняем существующие
    if smtp is not None:
        smtp_user = (smtp.get('username') or '').strip()
        smtp_pass = (smtp.get('password') or '').strip()
        payload['smtp_host']             = (smtp.get('host') or '').strip()
        payload['smtp_port']             = int(smtp.get('port') or 587)
        payload['smtp_username']         = smtp_user
        payload['smtp_from_email']       = (smtp.get('from_email') or '').strip()
        payload['smtp_default_senders']  = _normalized_addresses(smtp.get('default_senders'))[:MAX_SENDERS]
        payload['smtp_imap_enabled']     = bool(smtp.get('imap_enabled'))
        payload['smtp_imap_host']        = (smtp.get('imap_host') or '').strip()
        payload['smtp_imap_port']        = int(smtp.get('imap_port') or 993)
        payload['smtp_delay_enabled']    = bool(smtp.get('delay_enabled'))
        payload['smtp_delay_seconds']    = float(smtp.get('delay_seconds') or 1)
        if smtp_pass:
            smtp_key = make_key(smtp_user or username, hostname)
            payload['smtp_password'] = encrypt_password(smtp_pass, smtp_key)
        elif existing.get('smtp_password'):
            payload['smtp_password'] = existing['smtp_password']
    else:
        # Перенести SMTP-поля из существующего файла без изменений
        for k in ('smtp_host', 'smtp_port', 'smtp_username', 'smtp_password',
                  'smtp_from_email', 'smtp_default_senders',
                  'smtp_imap_enabled', 'smtp_imap_host', 'smtp_imap_port',
                  'smtp_delay_enabled', 'smtp_delay_seconds'):
            if k in existing:
                payload[k] = existing[k]

    kept = _kept_names(existing, from_email, default_senders)
    if kept:
        payload[SENDER_NAMES_KEY] = kept
    _write_json_atomic(path, payload)


def load_credentials(path: str, hostname: Optional[str] = None) -> Optional[Dict]:
    """Load and decrypt credentials.json.

    Returns a dict with a plaintext password, or ``None`` when the file is
    absent.  Raises :exc:`RuntimeError` (logged) when the file exists but
    cannot be parsed or decrypted so callers can surface a meaningful error
    instead of silently operating without credentials.
    """
    if not os.path.exists(path):
        _logger.debug('credentials file not found: %s', path)
        return None
    try:
        with open(path, encoding="utf-8") as f:
            data = json.load(f)
        is_kerberos = str(data.get('auth_type') or 'ntlm').lower() == 'kerberos'
        if is_kerberos:
            data['password'] = ''
        else:
            key = make_key(data["username"], hostname)
            data["password"] = decrypt_password(data["password"], key)
        data.setdefault('auth_type', 'ntlm')

        # Расшифровать SMTP-пароль если он есть
        smtp_user = data.get('smtp_username', '')
        smtp_enc  = data.get('smtp_password', '')
        if smtp_enc and smtp_user:
            try:
                smtp_key = make_key(smtp_user, hostname)
                data['smtp_password'] = decrypt_password(smtp_enc, smtp_key)
            except InvalidToken:
                _logger.warning('smtp_password decryption failed — skipping')
                data['smtp_password'] = ''
        else:
            data.setdefault('smtp_password', '')

        _logger.debug('credentials loaded for user=%s server=%s auth_type=%s',
                      data.get('username'), data.get('server'), data.get('auth_type'))
        return data
    except InvalidToken:
        _logger.error(
            'credentials decryption failed for %s — file may have been '
            'created on a different machine (hostname mismatch in PBKDF2 key). '
            'Re-enter credentials in the settings dialog.', path)
        raise RuntimeError(
            'Не удалось расшифровать учётные данные. '
            'Возможно, файл был создан на другом компьютере. '
            'Введите данные заново в настройках.')
    except (KeyError, json.JSONDecodeError) as e:
        _logger.error('credentials file corrupted (%s): %s', path, e)
        raise RuntimeError(f'Файл учётных данных повреждён: {e}')
    except OSError as e:
        _logger.error('cannot read credentials file %s: %s', path, e)
        raise RuntimeError(f'Не удалось прочитать файл учётных данных: {e}')


def credentials_exist(path: str) -> bool:
    """Проверяет наличие файла учётных данных."""
    return os.path.isfile(path)


# ─── Названия ящиков отправителя ─────────────────────────────────────────────
# Хранятся в credentials.json в поле sender_names: {адрес: {name, checked}}.
# Пароль при этом не читается и не расшифровывается: файл читается как обычный JSON.


def load_sender_addresses(path: str) -> list:
    """Основной и дополнительные ящики из файла: нижний регистр, без дублей."""
    data = _read_json_dict(path)
    return _normalized_addresses(data.get('from_email'), data.get('default_senders'))


def load_sender_names(path: str) -> dict:
    """{адрес: {'name': str, 'checked': число}}; битые записи пропускаются."""
    names = _read_json_dict(path).get(SENDER_NAMES_KEY)
    if not isinstance(names, dict):
        return {}
    result = {}
    for address, entry in names.items():
        if (isinstance(entry, dict) and isinstance(entry.get('name'), str)
                and isinstance(entry.get('checked'), (int, float))):
            result[str(address).lower()] = {'name': entry['name'], 'checked': entry['checked']}
    return result


def update_sender_names(path: str, results: dict, now: float) -> bool:
    """Записать названия ({адрес: название или ''}); меняет только поле sender_names.

    Адреса, которых нет в списке ящиков файла, игнорируются. Возвращает False,
    если файла нет или в нём нечего менять.
    """
    with _file_lock:
        data = _read_json_dict(path)
        if not data:
            return False
        allowed = set(_normalized_addresses(data.get('from_email'), data.get('default_senders')))
        updates = {str(a).strip().lower(): str(n or '').strip() for a, n in (results or {}).items()}
        updates = {a: n for a, n in updates.items() if a in allowed}
        if not updates:
            return False
        names = data.get(SENDER_NAMES_KEY)
        names = dict(names) if isinstance(names, dict) else {}
        for address, name in updates.items():
            names[address] = {'name': name, 'checked': now}
        data[SENDER_NAMES_KEY] = names
        _write_json_atomic(path, data)
        return True


def mark_sender_names_stale(path: str) -> bool:
    """Сбросить время проверки всех названий (кнопка «Обновить названия»)."""
    with _file_lock:
        data = _read_json_dict(path)
        names = data.get(SENDER_NAMES_KEY)
        if not isinstance(names, dict) or not names:
            return False
        data[SENDER_NAMES_KEY] = {
            a: {**v, 'checked': 0} if isinstance(v, dict) else v for a, v in names.items()}
        _write_json_atomic(path, data)
        return True
