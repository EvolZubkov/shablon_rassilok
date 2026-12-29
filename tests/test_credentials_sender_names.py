"""Названия ящиков в credentials.json: атомарная запись, перенос и очистка при сохранении."""

import json
import os
import threading

import pytest

from src import credentials_manager as cm


def _save(path, senders=('a@rt.ru', 'b@rt.ru'), **kwargs):
    cm.save_credentials(path, 'srv.rt.ru', 'user', 'secret', 'main@rt.ru', list(senders),
                        hostname='pc1', **kwargs)


def _raw(path):
    with open(path, encoding='utf-8') as handle:
        return json.load(handle)


@pytest.fixture
def path(tmp_path):
    return str(tmp_path / 'credentials.json')


class TestAtomicSave:
    def test_no_temp_file_left_after_save(self, path, tmp_path):
        _save(path)
        assert sorted(os.listdir(tmp_path)) == ['credentials.json']

    def test_failed_write_keeps_previous_file(self, path, monkeypatch):
        _save(path)
        before = _raw(path)

        def broken_replace(src, dst):
            raise OSError('disk full')

        monkeypatch.setattr(cm.os, 'replace', broken_replace)
        with pytest.raises(OSError):
            _save(path, senders=('x@rt.ru',))
        assert _raw(path) == before

    def test_password_still_roundtrips(self, path):
        _save(path)
        assert cm.load_credentials(path, hostname='pc1')['password'] == 'secret'


class TestSenderNamesStorage:
    def test_update_stores_name_and_check_time(self, path):
        _save(path)
        assert cm.update_sender_names(path, {'a@rt.ru': 'Отчеты Робот'}, now=1000)
        assert cm.load_sender_names(path) == {'a@rt.ru': {'name': 'Отчеты Робот', 'checked': 1000}}

    def test_not_found_is_stored_with_empty_name(self, path):
        _save(path)
        cm.update_sender_names(path, {'b@rt.ru': ''}, now=5)
        assert cm.load_sender_names(path)['b@rt.ru'] == {'name': '', 'checked': 5}

    def test_update_keeps_password_and_other_fields_untouched(self, path):
        _save(path)
        before = _raw(path)
        cm.update_sender_names(path, {'a@rt.ru': 'Имя'}, now=1)
        after = _raw(path)
        after.pop('sender_names')
        assert after == before

    def test_update_ignores_addresses_not_in_the_list(self, path):
        _save(path)
        cm.update_sender_names(path, {'stranger@rt.ru': 'Чужой'}, now=1)
        assert cm.load_sender_names(path) == {}

    def test_primary_mailbox_name_is_kept_too(self, path):
        _save(path)
        cm.update_sender_names(path, {'main@rt.ru': 'Основной'}, now=1)
        assert 'main@rt.ru' in cm.load_sender_names(path)

    def test_address_case_is_ignored(self, path):
        _save(path, senders=('Ivanov@rt.ru',))
        cm.update_sender_names(path, {'ivanov@rt.ru': 'Иванов'}, now=1)
        assert cm.load_sender_names(path)['ivanov@rt.ru']['name'] == 'Иванов'

    def test_update_without_file_returns_false(self, path):
        assert cm.update_sender_names(path, {'a@rt.ru': 'Имя'}, now=1) is False

    def test_corrupt_file_gives_empty_names(self, path):
        with open(path, 'w', encoding='utf-8') as handle:
            handle.write('{not json')
        assert cm.load_sender_names(path) == {}

    def test_malformed_entries_are_skipped(self, path):
        _save(path)
        data = _raw(path)
        data['sender_names'] = {'a@rt.ru': 'строка', 'b@rt.ru': {'name': 'Ок', 'checked': 3}}
        with open(path, 'w', encoding='utf-8') as handle:
            json.dump(data, handle)
        assert cm.load_sender_names(path) == {'b@rt.ru': {'name': 'Ок', 'checked': 3}}

    def test_mark_stale_resets_check_time(self, path):
        _save(path)
        cm.update_sender_names(path, {'a@rt.ru': 'Имя'}, now=1000)
        assert cm.mark_sender_names_stale(path)
        assert cm.load_sender_names(path)['a@rt.ru'] == {'name': 'Имя', 'checked': 0}


class TestSaveKeepsAndPrunesNames:
    def test_normal_save_keeps_names_of_remaining_addresses(self, path):
        _save(path)
        cm.update_sender_names(path, {'a@rt.ru': 'А', 'b@rt.ru': 'Б'}, now=1)
        _save(path, senders=('a@rt.ru', 'b@rt.ru'))
        assert set(cm.load_sender_names(path)) == {'a@rt.ru', 'b@rt.ru'}

    def test_save_drops_names_of_removed_addresses(self, path):
        _save(path)
        cm.update_sender_names(path, {'a@rt.ru': 'А', 'b@rt.ru': 'Б'}, now=1)
        _save(path, senders=('a@rt.ru',))
        assert set(cm.load_sender_names(path)) == {'a@rt.ru'}

    def test_save_keeps_name_of_primary_mailbox(self, path):
        _save(path)
        cm.update_sender_names(path, {'main@rt.ru': 'Основной'}, now=1)
        _save(path, senders=())
        assert 'main@rt.ru' in cm.load_sender_names(path)


class TestSenderAddresses:
    def test_lists_primary_and_extra_unique_lowercase(self, path):
        _save(path, senders=('A@rt.ru', 'a@rt.ru', 'b@rt.ru', ' '))
        assert cm.load_sender_addresses(path) == ['main@rt.ru', 'a@rt.ru', 'b@rt.ru']

    def test_missing_file_gives_empty_list(self, path):
        assert cm.load_sender_addresses(path) == []


def test_concurrent_updates_do_not_lose_names(path):
    senders = tuple(f'u{i}@rt.ru' for i in range(40))
    _save(path, senders=senders)

    def worker(start):
        for i in range(start, 40, 4):
            cm.update_sender_names(path, {f'u{i}@rt.ru': f'Имя {i}'}, now=1)

    threads = [threading.Thread(target=worker, args=(n,)) for n in range(4)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert len(cm.load_sender_names(path)) == 40


def test_save_during_updates_keeps_file_valid(path):
    _save(path)
    stop = threading.Event()

    def updater():
        while not stop.is_set():
            cm.update_sender_names(path, {'a@rt.ru': 'Имя'}, now=1)

    thread = threading.Thread(target=updater)
    thread.start()
    try:
        for _ in range(30):
            _save(path)
            _raw(path)
    finally:
        stop.set()
        thread.join()
    assert cm.load_credentials(path, hostname='pc1')['password'] == 'secret'


class TestSaveNormalizesSenders:
    def test_lowercase_dedupe_and_garbage_are_cleaned(self, path):
        _save(path, senders=(' A@rt.ru', 'a@rt.ru', 'мусор', '', 'b@RT.ru'))
        assert _raw(path)['default_senders'] == ['a@rt.ru', 'b@rt.ru']

    def test_list_is_capped(self, path):
        _save(path, senders=[f'u{i}@rt.ru' for i in range(cm.MAX_SENDERS + 50)])
        assert len(_raw(path)['default_senders']) == cm.MAX_SENDERS

    def test_smtp_senders_are_cleaned_too(self, path):
        _save(path, smtp={'host': 'smtp.rt.ru', 'username': 'u', 'password': 'p',
                          'default_senders': ['X@rt.ru', 'x@rt.ru', 'bad']})
        assert _raw(path)['smtp_default_senders'] == ['x@rt.ru']
