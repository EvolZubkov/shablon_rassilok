"""Последний ключ пользователя (почта из настроек Exchange), хранится вне папки с exe.

Личные шаблоны лежат в папке, имя которой берётся из ключа. Ключ приходит от
страницы по настройкам Exchange (``credentials.json`` рядом с exe). После
переустановки файла нет, ключ пуст, и приложение смотрело бы в папку ``default``:
шаблоны «пропадали». Запомненный здесь ключ подставляется, пока настоящий не известен.
"""

import json
import os
import threading
from typing import Optional

FILE_NAME = 'user_key.json'
_lock = threading.Lock()
_cache: dict = {}


def _path(base_dir: str) -> str:
    return os.path.join(base_dir, FILE_NAME)


def load_last_user_key(base_dir: str) -> str:
    """Return the remembered key, or an empty string if none was saved."""
    with _lock:
        if base_dir in _cache:
            return _cache[base_dir]
        key = ''
        try:
            with open(_path(base_dir), 'r', encoding='utf-8') as handle:
                key = str(json.load(handle).get('key') or '').strip()
        except (OSError, ValueError, AttributeError):
            key = ''
        _cache[base_dir] = key
        return key


def remember_user_key(base_dir: str, key: str) -> Optional[str]:
    """Save *key* as the last known one. Returns the file path when written.

    Does nothing when the key is empty or already saved, so it is cheap to call
    on every request.
    """
    key = (key or '').strip()
    if not key or load_last_user_key(base_dir) == key:
        return None
    target = _path(base_dir)
    temp = target + '.tmp'
    with _lock:
        os.makedirs(base_dir, exist_ok=True)
        with open(temp, 'w', encoding='utf-8') as handle:
            json.dump({'key': key}, handle, ensure_ascii=False)
        os.replace(temp, target)
        _cache[base_dir] = key
    return target
