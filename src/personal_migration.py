"""Перенос личных шаблонов из папки ``default`` в папку пользователя.

Пока ключ пользователя (почта из настроек Exchange) неизвестен, личные шаблоны
сохраняются в ``templates/default``. Когда ключ появляется, приложение смотрит в
``templates/<слаг>``, и шаблоны выглядят пропавшими. Здесь они переносятся.
Существующие файлы пользователя не перезаписываются.
"""

import logging
import os
import shutil
from typing import List

_logger = logging.getLogger(__name__)

DEFAULT_SLUG = 'default'


def migrate_default_templates(templates_root: str, slug: str) -> List[str]:
    """Move files from ``<root>/default`` to ``<root>/<slug>``; return moved relative paths.

    Does nothing for the ``default`` slug or a missing folder. A file whose name is
    already taken in the target stays in ``default``; a failed move is logged and
    does not stop the others.
    """
    if not slug or slug == DEFAULT_SLUG:
        return []
    source = os.path.join(templates_root, DEFAULT_SLUG)
    if not os.path.isdir(source):
        return []
    target = os.path.join(templates_root, slug)

    moved: List[str] = []
    for current, _dirs, files in os.walk(source):
        for name in sorted(files):
            src_path = os.path.join(current, name)
            relative = os.path.relpath(src_path, source)
            dst_path = os.path.join(target, relative)
            if os.path.exists(dst_path):
                continue
            try:
                os.makedirs(os.path.dirname(dst_path), exist_ok=True)
                shutil.move(src_path, dst_path)
            except OSError as exc:
                _logger.warning('Не удалось перенести %s в папку пользователя: %s', relative, exc)
                continue
            moved.append(relative)
    if moved:
        _logger.info('Личные шаблоны перенесены из default в %s: %s', slug, ', '.join(moved))
    return moved
