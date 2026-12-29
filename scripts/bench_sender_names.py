"""Замеры (в миллисекундах): названия ящиков из Exchange против файлового кеша.

Читает адресную книгу (EWS ResolveNames) и пишет только во временную папку.
Ничего не отправляет и не меняет в приложении. Пароль не выводится.

Запуск (из папки проекта, под тем же пользователем, что и приложение):

    python scripts/bench_sender_names.py                    # адреса из настроек приложения
    python scripts/bench_sender_names.py --file addresses.txt   # по одному адресу в строке
    python scripts/bench_sender_names.py --limit 40         # взять только первые 40 адресов
    python scripts/bench_sender_names.py --no-exchange      # только замер файлового кеша

Что измеряется:
  1. Файловый кеш: запись (атомарная) и чтение+разбор файла на 50/150/300 записей.
  2. Exchange: первый запрос (с подключением), затем по одному адресу в запросе:
     последовательно и параллельно в 2, 4 и 8 потоков. Результат каждого способа
     сверяется с последовательным. Пачки адресов в одном запросе не измеряются:
     сервер (проверено) отвечает только на первый адрес из пачки.
"""

import argparse
import json
import os
import statistics
import sys
import tempfile
import threading
import time
from concurrent.futures import ThreadPoolExecutor

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

SCOPE = 'ContactsActiveDirectory'  # как в подсказках получателей приложения
WORKERS = (2, 4, 8)
FILE_SIZES = (50, 150, 300)
FILE_RUNS = 200


def _ms(seconds):
    return seconds * 1000.0


def _fmt(value):
    return f'{value:,.1f}'.replace(',', ' ')


# ───────────────────────────── файловый кеш ─────────────────────────────

def _fake_cache(size):
    return {
        f'user{i:03d}@region.rt.ru': {
            'name': f'Иванов Иван Иванович {i:03d}', 'checked': '2026-12-29', 'found': True}
        for i in range(size)
    }


def _write_atomic(path, data):
    temp = path + '.tmp'
    with open(temp, 'w', encoding='utf-8') as handle:
        json.dump(data, handle, ensure_ascii=False)
    os.replace(temp, path)


def bench_file():
    print('\n== Файловый кеш (ваш диск, %d запусков, медиана / худший) ==' % FILE_RUNS)
    print(f"{'записей':>8} {'размер':>9} {'запись, мс':>14} {'чтение+разбор, мс':>22}")
    with tempfile.TemporaryDirectory() as folder:
        path = os.path.join(folder, 'sender_names.json')
        for size in FILE_SIZES:
            data = _fake_cache(size)
            writes, reads = [], []
            for _ in range(FILE_RUNS):
                start = time.perf_counter()
                _write_atomic(path, data)
                writes.append(_ms(time.perf_counter() - start))
                start = time.perf_counter()
                with open(path, 'r', encoding='utf-8') as handle:
                    json.load(handle)
                reads.append(_ms(time.perf_counter() - start))
            kb = os.path.getsize(path) / 1024
            print(f'{size:>8} {kb:>7.1f}КБ {statistics.median(writes):>7.2f} / {max(writes):>5.1f}'
                  f' {statistics.median(reads):>12.3f} / {max(reads):>5.2f}')


# ──────────────────────────────── Exchange ────────────────────────────────

def _load_credentials():
    from src.credentials_manager import credentials_exist, get_credentials_path, load_credentials
    path = get_credentials_path()
    if not credentials_exist(path):
        sys.exit('Учётные данные Exchange не найдены. Сначала настройте Exchange в приложении.')
    creds = load_credentials(path)
    if not creds:
        sys.exit('Не удалось прочитать учётные данные (другой пользователь или компьютер?).')
    return creds


def _connect(creds):
    from src.exchange_sender import connect_exchange
    return connect_exchange(
        creds['server'], creds['username'], creds['password'],
        creds.get('from_email') or creds['username'],
        auth_type=creds.get('auth_type', 'ntlm'),
        krb_realm=creds.get('krb_realm', ''),
    )


def resolve_chunk(account, chunk):
    """Один запрос ResolveNames на пачку адресов → {адрес: имя}. Сопоставление по адресу."""
    from exchangelib.services import ResolveNames
    wanted = {a.lower() for a in chunk}
    found = {}
    for item in ResolveNames(protocol=account.protocol).call(
            unresolved_entries=list(chunk), return_full_contact_data=False, search_scope=SCOPE):
        mailbox = item[0] if isinstance(item, tuple) else item
        if isinstance(mailbox, Exception):
            continue
        address = (getattr(mailbox, 'email_address', None) or '').strip().lower()
        name = (getattr(mailbox, 'name', None) or '').strip()
        if address in wanted and name and address not in found:
            found[address] = name
    return found


def _timed(function, *args):
    start = time.perf_counter()
    result = function(*args)
    return result, _ms(time.perf_counter() - start)


def _chunks(items, size):
    return [items[i:i + size] for i in range(0, len(items), size)]


def _report(label, total_ms, count, names, reference):
    per = total_ms / max(count, 1)
    wrong = [a for a in reference if names.get(a) != reference[a]]
    extra = [a for a in names if a not in reference]
    verdict = 'совпало' if not wrong and not extra else f'РАСХОЖДЕНИЙ: {len(wrong) + len(extra)}'
    print(f'{label:<22} {_fmt(total_ms):>11} {_fmt(per):>11} {len(names):>8}   {verdict}')
    return per


def bench_exchange(addresses):
    creds = _load_credentials()
    print(f"\nСервер: {creds['server']}  вход: {creds.get('auth_type', 'ntlm')}  адресов: {len(addresses)}")
    account = _connect(creds)

    _, first_ms = _timed(resolve_chunk, account, addresses[:1])
    print(f'\nПервый запрос (с подключением и входом): {_fmt(first_ms)} мс')

    print('\n== Exchange (мс) ==')
    print(f"{'способ':<22} {'всего':>11} {'на адрес':>11} {'найдено':>8}   проверка")
    reference, single_ms = {}, 0.0
    for address in addresses:
        found, spent = _timed(resolve_chunk, account, [address])
        reference.update(found)
        single_ms += spent
    per_single = _report('по одному', single_ms, len(addresses), reference, reference)

    per_parallel = {}
    for workers in WORKERS:
        names, lock = {}, threading.Lock()

        def worker(address):
            found = resolve_chunk(account, [address])
            with lock:
                names.update(found)

        start = time.perf_counter()
        with ThreadPoolExecutor(max_workers=workers) as pool:
            list(pool.map(worker, addresses))
        per_parallel[workers] = _report(f'{workers} потока(ов)', _ms(time.perf_counter() - start),
                                        len(addresses), names, reference)

    print('\n== Прогноз для списка из N ящиков (мс, по вашим замерам) ==')
    header = f"{'N':>5} {'последовательно':>16}" + ''.join(f"{str(w) + ' потока':>12}" for w in WORKERS)
    print(header)
    for count in (15, 50, 150, 300):
        row = f"{count:>5} {_fmt(per_single * count):>16}"
        row += ''.join(f"{_fmt(per_parallel[w] * count):>12}" for w in WORKERS)
        print(row)
    print('\nПримечание: «найдено» может быть меньше числа адресов: часть ящиков скрыта из адресной книги.')


def _read_addresses(args, creds_loader):
    if args.file:
        with open(args.file, 'r', encoding='utf-8') as handle:
            raw = handle.read().replace(';', '\n').replace(',', '\n').split()
    else:
        creds = creds_loader()
        raw = list(creds.get('default_senders') or [])
    unique = []
    for item in raw:
        address = item.strip().lower()
        if '@' in address and address not in unique:
            unique.append(address)
    return unique[:args.limit] if args.limit else unique


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawTextHelpFormatter)
    parser.add_argument('--file', help='файл с адресами (по одному в строке или через запятую)')
    parser.add_argument('--limit', type=int, default=0, help='взять только первые N адресов')
    parser.add_argument('--no-exchange', action='store_true', help='замерить только файловый кеш')
    args = parser.parse_args()

    bench_file()
    if args.no_exchange:
        return
    addresses = _read_addresses(args, _load_credentials)
    if not addresses:
        sys.exit('Нет адресов: укажите --file или заполните «Дополнительные ящики» в настройках.')
    bench_exchange(addresses)


if __name__ == '__main__':
    main()
