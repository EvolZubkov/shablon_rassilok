"""Эксперимент: куда попадает копия письма при отложенной отправке.

Проверяет варианты из пункта 5 (дубли при правке копии из «Отправленных»).
Отправляет НЕСКОЛЬКО тестовых писем самому себе с задержкой 15 минут.

Запуск (пароль не передаётся в аргументах — спросит интерактивно, для
Kerberos не нужен):

    python scripts/ews_deferred_experiment.py --email me@rt.ru --auth kerberos
    python scripts/ews_deferred_experiment.py --email me@rt.ru --auth ntlm --user DOMAIN\\login

Что смотреть после запуска (Outlook / OWA), для каждого варианта A/B/C:
  1. В какой папке лежит копия: «Отправленные», «Исходящие» или нигде.
  2. Меняется ли что-то у письма, если открыть копию и закрыть без отправки.
  3. Через 15 минут — пришло ли письмо адресату и сколько экземпляров.
После проверки удалите тестовые письма и копии вручную.

Варианты:
  A  — send_at + SendAndSaveCopy (как сейчас): копия в «Отправленных».
  B  — send_at + копия в Outbox (copy_to_folder=account.outbox).
  C  — send_at + без копии (save_copy=False).
"""
import argparse
import datetime
import getpass
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), '..', 'src'))

import exchange_sender as ex  # noqa: E402
from exchangelib import HTMLBody, Message  # noqa: E402

SERVER = 'cas-pr.pr.rt.ru'
DELAY_MINUTES = 15
TIMEZONE = 3.0


def _build_message(account, label: str, send_at: datetime.datetime) -> Message:
    msg = Message(
        account=account,
        subject=f'[TEST deferred {label}] {send_at:%H:%M}',
        body=HTMLBody(f'<p>Эксперимент отложенной отправки, вариант {label}</p>'),
        to_recipients=[ex.Mailbox(email_address=account.primary_smtp_address)],
    )
    msg.deferred_delivery_time = ex._to_ews_datetime(send_at, TIMEZONE)
    return msg


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.split('\n')[0])
    parser.add_argument('--email', required=True, help='свой ящик (получатель тестов)')
    parser.add_argument('--auth', choices=('kerberos', 'ntlm'), default='kerberos')
    parser.add_argument('--user', default='', help='логин для NTLM')
    parser.add_argument('--insecure', action='store_true',
                        help='не проверять TLS-сертификат сервера (корпоративный/ГОСТ-сертификат, '
                             'которому не доверяет Python; приложение делает то же для Kerberos)')
    args = parser.parse_args()

    if args.insecure:
        from exchangelib.protocol import BaseProtocol, NoVerifyHTTPAdapter
        BaseProtocol.HTTP_ADAPTER_CLS = NoVerifyHTTPAdapter

    password = '' if args.auth == 'kerberos' else getpass.getpass('Пароль: ')
    account = ex.connect_exchange(SERVER, args.user, password, args.email,
                                  auth_type=args.auth)
    send_at = datetime.datetime.now() + datetime.timedelta(minutes=DELAY_MINUTES)

    msg_a = _build_message(account, 'A', send_at)
    msg_a.send()
    print('A: отправлено (копия в Отправленные)')

    msg_b = _build_message(account, 'B', send_at)
    msg_b.send(save_copy=True, copy_to_folder=account.outbox)
    print('B: отправлено (копия в Outbox)')

    msg_c = _build_message(account, 'C', send_at)
    msg_c.send(save_copy=False)
    print('C: отправлено (без копии)')

    print(f'Доставка запланирована на {send_at:%H:%M} (UTC+{TIMEZONE:g}). '
          'Проверьте папки в Outlook/OWA и итоговое число писем.')
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
