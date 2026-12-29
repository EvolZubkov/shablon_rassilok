"""Названия ящиков отправителя: что перепроверять и как обновлять в фоне.

Названия берутся из адресной книги Exchange и хранятся в credentials.json
(``credentials_manager.update_sender_names``). Запрос к Exchange идёт по одному
адресу (пачки сервер не поддерживает, измерено: отвечает только на первый адрес),
около 100 мс на адрес, поэтому для списка из 150 ящиков запросы идут параллельно,
а результаты записываются порциями, чтобы закрытие приложения ничего не стоило.
"""

import logging
import threading
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from typing import Callable, Dict, Iterable, List, Optional

_logger = logging.getLogger(__name__)

DAY_SEC = 86400.0
FOUND_TTL_SEC = 7 * DAY_SEC      # найденное название перепроверяем раз в неделю
MISSING_TTL_SEC = 1 * DAY_SEC    # «не найдено» (скрыт или удалён) перепроверяем раз в сутки
FAILURE_BACKOFF_SEC = 60.0       # пауза после сбоя Exchange или записи файла
DEFAULT_WORKERS = 4              # параллельных запросов к Exchange
FLUSH_EVERY = 5                  # сколько результатов копить перед записью в файл


def pending_addresses(addresses: Iterable[str], names: Dict[str, dict], now: float) -> List[str]:
    """Адреса без названия в файле или с устаревшей проверкой, в порядке списка."""
    pending = []
    for address in addresses:
        entry = names.get(address)
        if not entry:
            pending.append(address)
            continue
        ttl = FOUND_TTL_SEC if entry.get('name') else MISSING_TTL_SEC
        if now - entry.get('checked', 0) > ttl or not entry.get('checked'):
            pending.append(address)
    return pending


def found_names(names: Dict[str, dict]) -> Dict[str, str]:
    """{адрес: название} только для найденных (название не пустое)."""
    return {address: entry['name'] for address, entry in names.items() if entry.get('name')}


class SenderNamesRefresher:
    """Фоновое определение названий: один поток-координатор и несколько запросов.

    ``resolve(address) -> str`` возвращает название или пустую строку (не найдено) и
    поднимает исключение при сбое сети или авторизации. ``store({адрес: название})``
    записывает порцию результатов. Сбой останавливает работу и включает паузу;
    уже полученное остаётся записанным.
    """

    def __init__(self, resolve: Optional[Callable[[str], str]],
                 store: Callable[[Dict[str, str]], object],
                 workers: int = DEFAULT_WORKERS, flush_every: int = FLUSH_EVERY,
                 clock: Callable[[], float] = time.time):
        self._resolve = resolve
        self._active_resolve = resolve
        self._store = store
        self._workers = max(1, workers)
        self._flush_every = max(1, flush_every)
        self._clock = clock
        self._lock = threading.Lock()
        self._running = False
        self._remaining = 0
        self._backoff_until = 0.0
        self.last_error = ''

    @property
    def running(self) -> bool:
        with self._lock:
            return self._running

    @property
    def remaining(self) -> int:
        with self._lock:
            return self._remaining

    def in_backoff(self) -> bool:
        with self._lock:
            return self._clock() < self._backoff_until

    def start(self, addresses: List[str],
              resolve: Optional[Callable[[str], str]] = None) -> bool:
        """Запустить определение; False, если уже идёт, идёт пауза или адресов нет.

        ``resolve`` на этот запуск (например, с актуальным подключением) заменяет
        переданный в конструктор.
        """
        addresses = list(addresses or [])
        with self._lock:
            if self._running or not addresses or self._clock() < self._backoff_until:
                return False
            self._active_resolve = resolve or self._resolve
            self._running = True
            self._remaining = len(addresses)
        threading.Thread(target=self._run, args=(addresses,), daemon=True,
                         name='sender-names-refresh').start()
        return True

    def _flush(self, buffer: Dict[str, str]) -> None:
        if buffer:
            self._store(dict(buffer))
            buffer.clear()

    def report_error(self, message: str) -> None:
        """Сообщить о сбое, возникшем до запуска (например, не создалось подключение)."""
        self._fail(message)

    def _fail(self, message: str) -> None:
        with self._lock:
            self.last_error = message
            self._backoff_until = self._clock() + FAILURE_BACKOFF_SEC

    def _run(self, addresses: List[str]) -> None:
        failed = False
        buffer: Dict[str, str] = {}
        pool = ThreadPoolExecutor(max_workers=self._workers)
        try:
            # Первый запрос один: он устанавливает соединение и определяет версию сервера.
            # Если запустить сразу несколько потоков, они делят одно соединение с NTLM-входом
            # и сервер отвечает «Invalid credentials» (подтверждено журналом приложения).
            first = addresses[0]
            try:
                buffer[first] = self._active_resolve(first) or ''
            except Exception as exc:  # noqa: BLE001 — любой сбой Exchange останавливает работу
                _logger.warning('Названия ящиков: запрос не удался: %s', exc)
                self._fail(str(exc) or type(exc).__name__)
                failed = True
                return
            with self._lock:
                self._remaining -= 1
            if len(buffer) >= self._flush_every:
                self._flush(buffer)
            futures = {pool.submit(self._active_resolve, address): address for address in addresses[1:]}
            for future in as_completed(futures):
                try:
                    buffer[futures[future]] = future.result() or ''
                except Exception as exc:  # noqa: BLE001 — любой сбой Exchange останавливает работу
                    _logger.warning('Названия ящиков: запрос не удался: %s', exc)
                    self._fail(str(exc) or type(exc).__name__)
                    failed = True
                    break
                with self._lock:
                    self._remaining -= 1
                if len(buffer) >= self._flush_every:
                    self._flush(buffer)
            for pending in futures:
                pending.cancel()
            self._flush(buffer)
        except Exception as exc:  # noqa: BLE001 — например, файл только для чтения
            _logger.warning('Названия ящиков: не удалось записать результат: %s', exc)
            self._fail(str(exc) or type(exc).__name__)
            failed = True
        finally:
            pool.shutdown(wait=True)
            with self._lock:
                self._running = False
                self._remaining = 0
                if not failed:
                    self.last_error = ''
