"""Выгрузка последних строк protocol.log для обращения в поддержку.

Лог содержит XML-обмен с Exchange, поэтому перед сохранением из строк
вырезаются пароли, токены, заголовки Authorization и cookie. Маскирование
best-effort: пользователь сам решает, отправлять ли файл.
"""

import os
import re
import sys
from collections import deque
from datetime import datetime
from typing import Iterable, Optional

DEFAULT_LINES = 100
MAX_LINES = 1000

_MASK = '***'

_SECRET_PATTERNS = (
    # Authorization: Basic xxx / Bearer xxx / Negotiate xxx
    (re.compile(r'(?i)(authorization["\']?\s*[:=]\s*["\']?)'
                r'(?:(?:basic|bearer|negotiate|ntlm)\s+)?[^\s"\',;]+'),
     r'\1' + _MASK),
    # Cookie / Set-Cookie: целая строка
    (re.compile(r'(?i)((?:set-)?cookie["\']?\s*[:=]\s*)[^\r\n]+'),
     r'\1' + _MASK),
    # password=..., "token": "...", api_key=...
    (re.compile(r'(?i)((?:pass(?:word)?|pwd|passwd|token|secret|api[_-]?key)'
                r'["\']?\s*[:=]\s*["\']?)[^\s"\',;&<]+'),
     r'\1' + _MASK),
    # <t:Password>...</t:Password>
    (re.compile(r'(?i)(<(?:\w+:)?(?:password|token|secret)[^>]*>)[^<]*(</)'),
     r'\1' + _MASK + r'\2'),
)


def mask_secrets(text: str) -> str:
    """Return *text* with passwords, tokens and auth headers replaced by ``***``."""
    for pattern, replacement in _SECRET_PATTERNS:
        text = pattern.sub(replacement, text)
    return text


def tail_lines(path: str, count: int = DEFAULT_LINES) -> list:
    """Return the last *count* lines of the file at *path* (newest last)."""
    count = max(1, min(int(count), MAX_LINES))
    buffer: deque = deque(maxlen=count)
    with open(path, 'r', encoding='utf-8', errors='replace') as handle:
        for line in handle:
            buffer.append(line.rstrip('\r\n'))
    return list(buffer)


def build_report(lines: Iterable[str], header: str = '') -> str:
    """Join *lines* into a masked report, optionally prefixed with *header*."""
    body = mask_secrets('\n'.join(lines))
    return f'{header}\n{"-" * 60}\n{body}\n' if header else f'{body}\n'


def default_export_dir() -> str:
    """Downloads folder of the current user, or the home directory as a fallback."""
    home = os.path.expanduser('~')
    downloads = os.path.join(home, 'Downloads')
    return downloads if os.path.isdir(downloads) else home


def export_log(log_path: str, dest_dir: Optional[str] = None,
               count: int = DEFAULT_LINES, header: str = '') -> str:
    """Write the masked tail of *log_path* to a new file and return its path.

    Raises :class:`OSError` when the log cannot be read or the file cannot be
    written.
    """
    target_dir = dest_dir or default_export_dir()
    os.makedirs(target_dir, exist_ok=True)
    stamp = datetime.now().strftime('%Y%m%d-%H%M%S')
    target = os.path.join(target_dir, f'pochtelye-log-{stamp}.txt')
    platform_line = f'{header}\nОС: {sys.platform}\nСформировано: {datetime.now():%Y-%m-%d %H:%M:%S}'
    report = build_report(tail_lines(log_path, count), platform_line)
    with open(target, 'w', encoding='utf-8') as handle:
        handle.write(report)
    return target
