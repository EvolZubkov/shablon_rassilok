"""Резервные копии личных шаблонов.

При запуске папка личных шаблонов упаковывается в zip, чтобы после сбоя,
переустановки или смены ключа пользователя шаблоны можно было вернуть вручную.
Ничего не удаляется и не перезаписывается, кроме самых старых копий.
"""

import os
import time
import zipfile
from typing import Optional

PREFIX = 'templates-'
KEEP_BACKUPS = 5
MIN_INTERVAL_SECONDS = 3600


def _existing_backups(backup_dir: str) -> list:
    if not os.path.isdir(backup_dir):
        return []
    names = [n for n in os.listdir(backup_dir) if n.startswith(PREFIX) and n.endswith('.zip')]
    return sorted(os.path.join(backup_dir, n) for n in names)


def _personal_files(templates_dir: str) -> list:
    """Файлы личных шаблонов: все подпапки пользователей, без общей папки."""
    found = []
    for root, _dirs, files in os.walk(templates_dir):
        found.extend(os.path.join(root, name) for name in files)
    return found


def backup_personal_templates(templates_dir: str, backup_dir: str,
                              keep: int = KEEP_BACKUPS,
                              min_interval: int = MIN_INTERVAL_SECONDS,
                              now: Optional[float] = None) -> Optional[str]:
    """Create a zip of *templates_dir* in *backup_dir*; return its path or None.

    Skipped when there are no templates or the latest backup is younger than
    *min_interval* seconds. Only the oldest backups beyond *keep* are removed.
    """
    if not os.path.isdir(templates_dir):
        return None
    files = _personal_files(templates_dir)
    if not files:
        return None

    moment = time.time() if now is None else now
    backups = _existing_backups(backup_dir)
    if backups and 0 <= moment - os.path.getmtime(backups[-1]) < min_interval:
        return None

    os.makedirs(backup_dir, exist_ok=True)
    stamp = time.strftime('%Y%m%d-%H%M%S', time.localtime(moment))
    target = os.path.join(backup_dir, f'{PREFIX}{stamp}.zip')
    temp = target + '.tmp'
    with zipfile.ZipFile(temp, 'w', zipfile.ZIP_DEFLATED) as archive:
        for path in files:
            archive.write(path, os.path.relpath(path, templates_dir))
    os.replace(temp, target)

    for old in _existing_backups(backup_dir)[:-keep]:
        os.remove(old)
    return target
