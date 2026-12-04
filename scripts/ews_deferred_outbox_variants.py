"""Эксперимент: создать через EWS отложенное письмо «как у Outlook».

Отправляет 3 тестовых письма самому себе с задержкой (по умолчанию 3 минуты),
затем печатает, где каждое лежит и с какими флагами. Цель — письмо в
«Исходящих» с флагом «отправляется» (0x4), как при задержке из самого Outlook.

  V1 — сохранить в «Исходящие», затем SendItem с сохранением в «Исходящие».
  V2 — сохранить в «Черновики», затем SendItem с сохранением в «Исходящие».
  V3 — сохранить в «Исходящие», затем SendItem с сохранением в «Отправленные».

Все варианты задают оба свойства времени: 0x3FEF и 0x000F.

Запуск:
    python scripts/ews_deferred_outbox_variants.py --email me@rt.ru \\
        --user DOMAIN\\login --insecure
"""
import argparse
import datetime
import getpass
import os
import sys
import time

_SCRIPTS_DIR = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, _SCRIPTS_DIR)
sys.path.insert(0, os.path.join(_SCRIPTS_DIR, '..', 'src'))

import exchange_sender as ex  # noqa: E402
import ews_inspect_outbox as inspect_tool  # noqa: E402
from exchangelib import HTMLBody, Message  # noqa: E402

DEFAULT_DELAY_MINUTES = 3
MSK_OFFSET_HOURS = 3.0
SUBJECT_PREFIX = 'TEST3'
SETTLE_SECONDS = 5


def _msk_now() -> datetime.datetime:
    """Текущее московское время (naive), не зависит от часового пояса ПК."""
    utc_now = datetime.datetime.now(datetime.timezone.utc).replace(tzinfo=None)
    return utc_now + datetime.timedelta(hours=MSK_OFFSET_HOURS)


def _send_variant(account, label: str, save_folder, copy_folder, send_at) -> None:
    when = ex._to_ews_datetime(send_at, MSK_OFFSET_HOURS)
    msg = Message(
        account=account,
        folder=save_folder,
        subject=f'{SUBJECT_PREFIX} {label} {send_at:%H:%M}',
        body=HTMLBody(f'<p>Вариант {label}</p>'),
        to_recipients=[ex.Mailbox(email_address=account.primary_smtp_address)],
    )
    msg.deferred_delivery_time = when
    msg.x_deferred_delivery = when
    try:
        msg.save()
        msg.send(save_copy=True, copy_to_folder=copy_folder)
        print(f'{label}: принято сервером')
    except Exception as exc:  # noqa: BLE001 — диагностический скрипт
        print(f'{label}: ОШИБКА {type(exc).__name__}: {exc}')


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.split('\n')[0])
    parser.add_argument('--email', required=True)
    parser.add_argument('--auth', choices=('kerberos', 'ntlm'), default='ntlm')
    parser.add_argument('--user', default='')
    parser.add_argument('--minutes', type=int, default=DEFAULT_DELAY_MINUTES)
    parser.add_argument('--insecure', action='store_true',
                        help='не проверять TLS-сертификат (корпоративный/ГОСТ-сертификат)')
    args = parser.parse_args()

    if args.insecure:
        import urllib3
        from exchangelib.protocol import BaseProtocol, NoVerifyHTTPAdapter
        BaseProtocol.HTTP_ADAPTER_CLS = NoVerifyHTTPAdapter
        urllib3.disable_warnings(urllib3.exceptions.InsecureRequestWarning)

    password = '' if args.auth == 'kerberos' else getpass.getpass('Пароль: ')
    account = ex.connect_exchange(inspect_tool.SERVER, args.user, password, args.email,
                                  auth_type=args.auth)
    inspect_tool._register_props()

    send_at = _msk_now() + datetime.timedelta(minutes=args.minutes)
    print(f'Доставка в {send_at:%H:%M} МСК')

    _send_variant(account, 'V1', account.outbox, account.outbox, send_at)
    _send_variant(account, 'V2', account.drafts, account.outbox, send_at)
    _send_variant(account, 'V3', account.outbox, account.sent, send_at)

    time.sleep(SETTLE_SECONDS)
    for folder in (account.outbox, account.sent, account.drafts):
        inspect_tool._show(folder, SUBJECT_PREFIX)
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
