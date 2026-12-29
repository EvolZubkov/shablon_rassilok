"""Какие названия ящиков надо перепроверить и как они обновляются в фоне."""

import threading
import time

import pytest

from src import sender_names as sn

DAY = 86400.0


class TestPendingAddresses:
    def test_missing_address_is_pending(self):
        assert sn.pending_addresses(['a@rt.ru'], {}, now=10) == ['a@rt.ru']

    def test_fresh_found_name_is_not_pending(self):
        names = {'a@rt.ru': {'name': 'Имя', 'checked': 100}}
        assert sn.pending_addresses(['a@rt.ru'], names, now=100 + 6 * DAY) == []

    def test_found_name_expires_after_a_week(self):
        names = {'a@rt.ru': {'name': 'Имя', 'checked': 100}}
        assert sn.pending_addresses(['a@rt.ru'], names, now=100 + 7 * DAY + 1) == ['a@rt.ru']

    def test_not_found_expires_after_a_day(self):
        names = {'a@rt.ru': {'name': '', 'checked': 100}}
        assert sn.pending_addresses(['a@rt.ru'], names, now=100 + DAY - 1) == []
        assert sn.pending_addresses(['a@rt.ru'], names, now=100 + DAY + 1) == ['a@rt.ru']

    def test_stale_marker_forces_refresh(self):
        names = {'a@rt.ru': {'name': 'Имя', 'checked': 0}}
        assert sn.pending_addresses(['a@rt.ru'], names, now=50) == ['a@rt.ru']

    def test_order_follows_the_input_list(self):
        assert sn.pending_addresses(['b@rt.ru', 'a@rt.ru'], {}, now=1) == ['b@rt.ru', 'a@rt.ru']


class TestFoundNames:
    def test_only_non_empty_names_are_returned(self):
        names = {'a@rt.ru': {'name': 'Имя', 'checked': 1}, 'b@rt.ru': {'name': '', 'checked': 1}}
        assert sn.found_names(names) == {'a@rt.ru': 'Имя'}


def _wait(refresher, timeout=5.0):
    deadline = time.time() + timeout
    while refresher.running and time.time() < deadline:
        time.sleep(0.005)
    assert not refresher.running


class TestRefresher:
    def _make(self, resolve, saved=None, workers=4, flush_every=3, clock=lambda: 1000.0):
        saved = saved if saved is not None else []

        def store(results):
            saved.append(dict(results))

        return sn.SenderNamesRefresher(resolve, store, workers=workers,
                                       flush_every=flush_every, clock=clock), saved

    def test_resolves_all_addresses_and_stores_them(self):
        addresses = [f'u{i}@rt.ru' for i in range(10)]
        refresher, saved = self._make(lambda a: f'Имя {a}')
        assert refresher.start(addresses) is True
        _wait(refresher)
        merged = {k: v for chunk in saved for k, v in chunk.items()}
        assert merged == {a: f'Имя {a}' for a in addresses}

    def test_results_are_written_in_portions_not_once_at_the_end(self):
        refresher, saved = self._make(lambda a: 'Имя', flush_every=3, workers=1)
        refresher.start([f'u{i}@rt.ru' for i in range(10)])
        _wait(refresher)
        assert len(saved) == 4 and [len(c) for c in saved] == [3, 3, 3, 1]

    def test_not_found_is_stored_as_empty_name(self):
        refresher, saved = self._make(lambda a: '')
        refresher.start(['a@rt.ru'])
        _wait(refresher)
        assert saved == [{'a@rt.ru': ''}]

    def test_second_start_while_running_does_nothing(self):
        gate = threading.Event()
        refresher, _ = self._make(lambda a: gate.wait(5) and 'Имя')
        assert refresher.start(['a@rt.ru']) is True
        assert refresher.running
        assert refresher.start(['b@rt.ru']) is False
        gate.set()
        _wait(refresher)

    def test_pending_count_goes_down(self):
        gate = threading.Event()
        refresher, _ = self._make(lambda a: gate.wait(5) and 'Имя', workers=1, flush_every=1)
        refresher.start(['a@rt.ru', 'b@rt.ru'])
        assert refresher.remaining == 2
        gate.set()
        _wait(refresher)
        assert refresher.remaining == 0

    def test_error_stops_the_job_keeps_finished_results_and_backs_off(self):
        def resolve(address):
            if address == 'bad@rt.ru':
                raise ConnectionError('нет связи')
            return 'Имя'

        now = [1000.0]
        refresher, saved = self._make(resolve, workers=1, flush_every=1, clock=lambda: now[0])
        refresher.start(['a@rt.ru', 'bad@rt.ru', 'c@rt.ru'])
        _wait(refresher)
        assert saved == [{'a@rt.ru': 'Имя'}]
        assert 'нет связи' in refresher.last_error
        assert refresher.in_backoff() is True
        assert refresher.start(['c@rt.ru']) is False
        now[0] += sn.FAILURE_BACKOFF_SEC + 1
        assert refresher.in_backoff() is False
        assert refresher.start(['c@rt.ru']) is True
        _wait(refresher)

    def test_success_clears_previous_error(self):
        calls = {'n': 0}

        def resolve(address):
            calls['n'] += 1
            if calls['n'] == 1:
                raise ConnectionError('x')
            return 'Имя'

        now = [1000.0]
        refresher, _ = self._make(resolve, clock=lambda: now[0])
        refresher.start(['a@rt.ru'])
        _wait(refresher)
        now[0] += sn.FAILURE_BACKOFF_SEC + 1
        refresher.start(['a@rt.ru'])
        _wait(refresher)
        assert refresher.last_error == ''

    def test_storage_failure_does_not_crash_and_is_reported(self):
        def store(results):
            raise OSError('диск только для чтения')

        refresher = sn.SenderNamesRefresher(lambda a: 'Имя', store, workers=2, flush_every=1)
        refresher.start(['a@rt.ru', 'b@rt.ru'])
        _wait(refresher)
        assert 'диск' in refresher.last_error

    def test_empty_list_does_not_start(self):
        refresher, _ = self._make(lambda a: 'Имя')
        assert refresher.start([]) is False
        assert not refresher.running

    def test_runs_requests_in_parallel(self):
        active, peak, lock = [0], [0], threading.Lock()

        def resolve(address):
            with lock:
                active[0] += 1
                peak[0] = max(peak[0], active[0])
            time.sleep(0.05)
            with lock:
                active[0] -= 1
            return 'Имя'

        refresher, _ = self._make(resolve, workers=4)
        refresher.start([f'u{i}@rt.ru' for i in range(8)])
        _wait(refresher)
        assert 1 < peak[0] <= 4

    def test_first_request_runs_alone_before_parallel_ones(self):
        """Первый запрос устанавливает соединение: параллельные до него дают «Invalid credentials»."""
        active, log, lock = [0], [], threading.Lock()

        def resolve(address):
            with lock:
                active[0] += 1
                log.append((address, active[0]))
            time.sleep(0.05)
            with lock:
                active[0] -= 1
            return 'Имя'

        refresher, _ = self._make(resolve, workers=4)
        refresher.start([f'u{i}@rt.ru' for i in range(6)])
        _wait(refresher)
        assert log[0] == ('u0@rt.ru', 1)
        assert max(n for _, n in log[1:]) > 1          # дальше идут параллельно
        started_with_first = [a for a, n in log[1:2]]
        assert started_with_first and log[1][0] != 'u0@rt.ru'

    def test_failure_of_the_first_request_does_not_start_the_others(self):
        calls = []

        def resolve(address):
            calls.append(address)
            raise PermissionError('Invalid credentials')

        refresher, saved = self._make(resolve, workers=4)
        refresher.start(['a@rt.ru', 'b@rt.ru', 'c@rt.ru'])
        _wait(refresher)
        assert calls == ['a@rt.ru']
        assert saved == [] and 'Invalid credentials' in refresher.last_error
        assert refresher.in_backoff()

