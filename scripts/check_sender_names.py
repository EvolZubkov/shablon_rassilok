"""Проверка: какие названия Exchange отдаёт для дополнительных ящиков.

Запуск (из папки проекта, под тем же пользователем, что и приложение,
после того как в приложении настроен Exchange):

    python scripts/check_sender_names.py                 # адреса из настроек приложения
    python scripts/check_sender_names.py aas@nw.rt.ru other@rt.ru

Скрипт только читает адресную книгу (EWS ResolveNames), ничего не отправляет и не
меняет. Пароль и учётные данные не выводятся. Результат можно целиком копировать.
"""

import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

# Области поиска EWS. Приложение для подсказок получателей использует первую.
SCOPES = ('ContactsActiveDirectory', 'ActiveDirectory', 'ActiveDirectoryContacts')
FIELDS = ('name', 'email_address', 'mailbox_type', 'routing_type')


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


def _resolve(account, text, scope):
    """Возвращает список словарей по записям ответа или строку с ошибкой."""
    from exchangelib.services import ResolveNames
    try:
        items = list(ResolveNames(protocol=account.protocol).call(
            unresolved_entries=[text],
            return_full_contact_data=False,
            search_scope=scope,
        ))
    except Exception as exc:  # noqa: BLE001 — для диагностики показываем любую ошибку
        return f'ошибка: {type(exc).__name__}: {exc}'
    rows = []
    for item in items:
        mailbox = item[0] if isinstance(item, tuple) else item
        if isinstance(mailbox, Exception):
            rows.append({'name': f'ошибка записи: {mailbox}'})
            continue
        rows.append({field: getattr(mailbox, field, None) for field in FIELDS})
    return rows


def _print_result(label, result):
    if isinstance(result, str):
        print(f'    {label}: {result}')
    elif not result:
        print(f'    {label}: не найдено')
    else:
        for row in result:
            print(f'    {label}: {row}')


def main(argv):
    creds = _load_credentials()
    addresses = [a.strip() for a in argv if a.strip()] or [
        a for a in (creds.get('default_senders') or []) if a]
    if creds.get('from_email'):
        addresses = [creds['from_email'], *[a for a in addresses if a != creds['from_email']]]
    if not addresses:
        sys.exit('Нет адресов: укажите их аргументами или заполните «Дополнительные ящики».')

    print(f"Сервер: {creds['server']}  вход: {creds.get('auth_type', 'ntlm')}")
    account = _connect(creds)
    for address in addresses:
        print(f'\n{address}')
        for scope in SCOPES:
            _print_result(f'по адресу, {scope}', _resolve(account, address, scope))
        local_part = address.split('@')[0]
        _print_result('по части до @, ContactsActiveDirectory',
                      _resolve(account, local_part, SCOPES[0]))


if __name__ == '__main__':
    main(sys.argv[1:])
