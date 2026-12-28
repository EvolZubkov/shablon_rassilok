"""Перенос личных шаблонов из папки default в папку пользователя."""

import os

from src.personal_migration import migrate_default_templates


def _write(path, text='{}'):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, 'w', encoding='utf-8') as handle:
        handle.write(text)


def test_moves_files_from_default_to_user_folder(tmp_path):
    root = str(tmp_path)
    _write(os.path.join(root, 'default', 'a.json'), 'A')
    moved = migrate_default_templates(root, 'ivanov')
    assert moved == ['a.json']
    assert not os.path.exists(os.path.join(root, 'default', 'a.json'))
    with open(os.path.join(root, 'ivanov', 'a.json'), encoding='utf-8') as handle:
        assert handle.read() == 'A'


def test_does_not_overwrite_existing_user_file(tmp_path):
    root = str(tmp_path)
    _write(os.path.join(root, 'default', 'a.json'), 'OLD')
    _write(os.path.join(root, 'ivanov', 'a.json'), 'MINE')
    moved = migrate_default_templates(root, 'ivanov')
    assert moved == []
    with open(os.path.join(root, 'ivanov', 'a.json'), encoding='utf-8') as handle:
        assert handle.read() == 'MINE'
    assert os.path.exists(os.path.join(root, 'default', 'a.json'))


def test_noop_for_default_slug_or_missing_folder(tmp_path):
    root = str(tmp_path)
    assert migrate_default_templates(root, 'default') == []
    assert migrate_default_templates(root, 'ivanov') == []
    assert not os.path.exists(os.path.join(root, 'ivanov'))


def test_moves_nested_files_keeping_structure(tmp_path):
    root = str(tmp_path)
    _write(os.path.join(root, 'default', 'sub', 'b.json'), 'B')
    moved = migrate_default_templates(root, 'ivanov')
    assert moved == [os.path.join('sub', 'b.json')]
    assert os.path.exists(os.path.join(root, 'ivanov', 'sub', 'b.json'))


def test_error_on_one_file_does_not_stop_others(tmp_path, monkeypatch):
    root = str(tmp_path)
    _write(os.path.join(root, 'default', 'a.json'), 'A')
    _write(os.path.join(root, 'default', 'b.json'), 'B')
    import src.personal_migration as mod
    real = mod.shutil.move

    def flaky(src, dst):
        if src.endswith('a.json'):
            raise OSError('locked')
        return real(src, dst)

    monkeypatch.setattr(mod.shutil, 'move', flaky)
    assert migrate_default_templates(root, 'ivanov') == ['b.json']
    assert os.path.exists(os.path.join(root, 'default', 'a.json'))


def test_get_personal_templates_dir_migrates_once(tmp_path, monkeypatch):
    import app
    root = str(tmp_path)
    monkeypatch.setattr(app, 'CACHE_BASE', root)
    monkeypatch.setattr(app, '_migrated_personal', set())
    _write(os.path.join(root, 'templates', 'default', 'a.json'), 'A')
    folder = app.get_personal_templates_dir('Ivanov@rt.ru')
    assert os.path.isfile(os.path.join(folder, 'a.json'))
    assert not os.path.exists(os.path.join(root, 'templates', 'default', 'a.json'))
