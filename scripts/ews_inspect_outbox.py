"""Только чтение: свойства отложенного письма, ждущего в «Исходящих».

Ничего не отправляет, не меняет и не удаляет. Печатает служебные MAPI-свойства
писем из «Исходящих» (и совпадающих по теме из «Отправленных»/«Черновиков»),
чтобы сравнить письмо, отложенное самим Outlook, с письмом из Почтелья.
Тело письма и получатели не выводятся.

Запуск:
    python scripts/ews_inspect_outbox.py --email me@rt.ru --user DOMAIN\\login \\
        --insecure --subject "тест отложки"
"""
import argparse
import getpass
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), '..', 'src'))

import exchange_sender as ex  # noqa: E402
from exchangelib import ExtendedProperty, Message  # noqa: E402

SERVER = 'cas-pr.pr.rt.ru'
MAX_ITEMS = 5

# (имя поля, MAPI-тег, тип)
_PROPS = (
    ('x_message_flags', 0x0E07, 'Integer'),        # 0x4 SUBMIT, 0x8 UNSENT
    ('x_submit_flags', 0x0E14, 'Integer'),         # 0x1 LOCKED
    ('x_delete_after_submit', 0x0E01, 'Boolean'),
    ('x_client_submit_time', 0x0039, 'SystemTime'),
    ('x_deferred_delivery', 0x000F, 'SystemTime'),
    ('x_deferred_number', 0x3FEB, 'Integer'),
    ('x_deferred_units', 0x3FEC, 'Integer'),
    ('x_sentmail_entryid', 0x0E0A, 'Binary'),
)


def _register_props() -> None:
    for name, tag, prop_type in _PROPS:
        cls = type(name, (ExtendedProperty,), {'property_tag': tag, 'property_type': prop_type})
        Message.register(name, cls)


def _describe(item) -> None:
    print(f'   тема: {item.subject!r}')
    print(f'   класс: {item.item_class}; черновик (is_draft): {item.is_draft}')
    print(f'   0x3FEF deferred_send_time: {getattr(item, "deferred_delivery_time", None)}')
    for name, tag, _ in _PROPS:
        value = getattr(item, name, None)
        if tag == 0x0E0A:
            value = 'задано' if value else None
        elif name in ('x_message_flags', 'x_submit_flags') and value is not None:
            value = f'{value} (0x{value:X})'
        print(f'   0x{tag:04X} {name[2:]}: {value}')


def _show(folder, subject: str) -> None:
    print(f'\n=== {folder.name} ===')
    try:
        query = folder.filter(subject__contains=subject) if subject else folder.all()
        items = list(query.order_by('-datetime_created')[:MAX_ITEMS])
    except Exception as exc:  # noqa: BLE001 — диагностический скрипт
        print(f'   не удалось прочитать: {type(exc).__name__}: {exc}')
        return
    if not items:
        print('   пусто')
    for item in items:
        _describe(item)
        print('   ---')


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.split('\n')[0])
    parser.add_argument('--email', required=True)
    parser.add_argument('--auth', choices=('kerberos', 'ntlm'), default='ntlm')
    parser.add_argument('--user', default='')
    parser.add_argument('--subject', required=True, help='часть темы тестового письма')
    parser.add_argument('--insecure', action='store_true',
                        help='не проверять TLS-сертификат (корпоративный/ГОСТ-сертификат)')
    args = parser.parse_args()

    if args.insecure:
        import urllib3
        from exchangelib.protocol import BaseProtocol, NoVerifyHTTPAdapter
        BaseProtocol.HTTP_ADAPTER_CLS = NoVerifyHTTPAdapter
        urllib3.disable_warnings(urllib3.exceptions.InsecureRequestWarning)

    password = '' if args.auth == 'kerberos' else getpass.getpass('Пароль: ')
    account = ex.connect_exchange(SERVER, args.user, password, args.email,
                                  auth_type=args.auth)
    _register_props()
    for folder in (account.outbox, account.sent, account.drafts):
        _show(folder, args.subject)
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
