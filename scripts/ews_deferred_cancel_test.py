"""Эксперимент: можно ли отменить отложенное письмо, удалив его из «Исходящих».

Отправляет 3 тестовых письма самому себе с доставкой через 5 минут
(время считается по UTC+3 независимо от часов компьютера):

  CANCEL-NOSAVE  — отправка без копии; затем ищем письмо в «Исходящих» и удаляем.
  CANCEL-SAVED   — обычная отправка (копия в «Отправленных»); ищем в «Исходящих»
                   и удаляем письмо из «Исходящих». Копию в «Отправленных» не трогаем.
  CONTROL        — отправка без копии, ничего не трогаем (должно прийти).

Ожидание, если отмена работает: через 5 минут придёт ТОЛЬКО CONTROL.
Если придут все три — отмена удалением из «Исходящих» не работает.

Запуск:
    python scripts/ews_deferred_cancel_test.py --email me@rt.ru --auth ntlm \\
        --user DOMAIN\\login --insecure
После проверки удалите тестовые письма вручную.
"""
import argparse
import datetime
import getpass
import os
import sys
import time

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), '..', 'src'))

import exchange_sender as ex  # noqa: E402
from exchangelib import HTMLBody, Message  # noqa: E402

SERVER = 'cas-pr.pr.rt.ru'
DELAY_MINUTES = 5
MSK_OFFSET_HOURS = 3.0
SUBJECT_PREFIX = '[TEST2'
SETTLE_SECONDS = 3


def _msk_now() -> datetime.datetime:
    """Текущее московское время (naive), не зависит от часового пояса ПК."""
    utc_now = datetime.datetime.now(datetime.timezone.utc).replace(tzinfo=None)
    return utc_now + datetime.timedelta(hours=MSK_OFFSET_HOURS)


def _build_message(account, label: str, send_at: datetime.datetime) -> Message:
    msg = Message(
        account=account,
        subject=f'{SUBJECT_PREFIX} {label}] {send_at:%H:%M} МСК',
        body=HTMLBody(f'<p>Тест отмены отложенной отправки: {label}</p>'),
        to_recipients=[ex.Mailbox(email_address=account.primary_smtp_address)],
    )
    msg.deferred_delivery_time = ex._to_ews_datetime(send_at, MSK_OFFSET_HOURS)
    return msg


def _find(folder, label: str):
    try:
        return list(folder.filter(subject__startswith=f'{SUBJECT_PREFIX} {label}]'))
    except Exception as exc:  # noqa: BLE001 — диагностический скрипт
        print(f'   не удалось прочитать папку «{folder.name}»: {type(exc).__name__}: {exc}')
        return []


def _report_locations(account, label: str) -> None:
    for folder in (account.outbox, account.sent, account.drafts):
        found = _find(folder, label)
        print(f'   {folder.name}: {len(found)} шт.')


def _try_cancel(account, label: str) -> None:
    found = _find(account.outbox, label)
    if not found:
        print('   ОТМЕНА: в «Исходящих» письма нет — удалять нечего')
        return
    for item in found:
        try:
            item.move_to_trash()
            print('   ОТМЕНА: письмо из «Исходящих» удалено (проверьте, не придёт ли оно)')
        except Exception as exc:  # noqa: BLE001
            print(f'   ОТМЕНА не удалась: {type(exc).__name__}: {exc}')


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.split('\n')[0])
    parser.add_argument('--email', required=True)
    parser.add_argument('--auth', choices=('kerberos', 'ntlm'), default='ntlm')
    parser.add_argument('--user', default='')
    parser.add_argument('--insecure', action='store_true',
                        help='не проверять TLS-сертификат (корпоративный/ГОСТ-сертификат)')
    args = parser.parse_args()

    if args.insecure:
        from exchangelib.protocol import BaseProtocol, NoVerifyHTTPAdapter
        BaseProtocol.HTTP_ADAPTER_CLS = NoVerifyHTTPAdapter

    password = '' if args.auth == 'kerberos' else getpass.getpass('Пароль: ')
    account = ex.connect_exchange(SERVER, args.user, password, args.email,
                                  auth_type=args.auth)
    send_at = _msk_now() + datetime.timedelta(minutes=DELAY_MINUTES)
    print(f'Сейчас по МСК: {_msk_now():%H:%M:%S}; доставка в {send_at:%H:%M} МСК')

    _build_message(account, 'CANCEL-NOSAVE', send_at).send(save_copy=False)
    print('CANCEL-NOSAVE отправлено без копии')

    _build_message(account, 'CANCEL-SAVED', send_at).send()
    print('CANCEL-SAVED отправлено с копией в «Отправленные»')

    _build_message(account, 'CONTROL', send_at).send(save_copy=False)
    print('CONTROL отправлено без копии (его не трогаем)')

    time.sleep(SETTLE_SECONDS)
    for label in ('CANCEL-NOSAVE', 'CANCEL-SAVED'):
        print(f'\n{label}: где письмо сейчас')
        _report_locations(account, label)
        _try_cancel(account, label)

    print(f'\nГотово. В {send_at:%H:%M} МСК должно прийти только CONTROL, '
          'если отмена работает. Сообщите, какие письма пришли.')
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
