"""Проверка операций с отложенными письмами (фаза 0 панели «Запланированные»).

Отправляет 5 тестовых писем самому себе с задержкой (по умолчанию 6 минут):

  T1 — удалить из «Исходящих» насовсем            → письмо НЕ должно прийти
  T2 — переместить в «Удалённые»                   → письмо НЕ должно прийти
  T3 — заменить: сохранить новое, удалить старое,
       отправить новое                             → придёт только «T3-NEW»
  T4 — изменить тему прямо в письме (без замены)   → смотрим, разрешит ли сервер
  T5 — письмо со скрытой меткой; ОТКРОЙТЕ его в Outlook, допишите в тему
       «правка» и нажмите «Отправить», затем запустите с --check

Запуск:
    python scripts/ews_scheduled_ops_test.py --email me@rt.ru \\
        --user DOMAIN\\login --insecure
Повторный запуск с --check только читает «Исходящие» (ничего не отправляет).
"""
import argparse
import datetime
import getpass
import os
import sys
import time
import uuid

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), '..', 'src'))

import exchange_sender as ex  # noqa: E402
from exchangelib import ExtendedProperty, HTMLBody, Message  # noqa: E402

SERVER = 'cas-pr.pr.rt.ru'
DEFAULT_DELAY_MINUTES = 6
MSK_OFFSET_HOURS = 3.0
PREFIX = 'TEST4'
SETTLE_SECONDS = 5


class _ScheduleTag(ExtendedProperty):
    distinguished_property_set_id = 'PublicStrings'
    property_name = 'PochtelyeScheduleId'
    property_type = 'String'


class _MessageFlags(ExtendedProperty):
    property_tag = 0x0E07
    property_type = 'Integer'


def _msk_now() -> datetime.datetime:
    utc_now = datetime.datetime.now(datetime.timezone.utc).replace(tzinfo=None)
    return utc_now + datetime.timedelta(hours=MSK_OFFSET_HOURS)


def _build(account, label: str, send_at, tag: str = None) -> Message:
    when = ex._to_ews_datetime(send_at, MSK_OFFSET_HOURS)
    msg = Message(
        account=account,
        subject=f'{PREFIX} {label} {send_at:%H:%M}',
        body=HTMLBody(f'<p>Проверка {label}</p>'),
        to_recipients=[ex.Mailbox(email_address=account.primary_smtp_address)],
    )
    msg.deferred_delivery_time = when
    msg.client_deferred_delivery_time = when
    if tag:
        msg.schedule_tag = tag
    return msg


def _find(folder, label: str) -> list:
    return list(folder.filter(subject__startswith=f'{PREFIX} {label} '))


def _waiting(account, label: str):
    found = _find(account.outbox, label)
    if not found:
        raise LookupError(f'{label}: письма нет в «Исходящих»')
    return found[0]


def _step(name: str, action) -> None:
    """Выполняет проверку и печатает ошибку, не прерывая остальные."""
    try:
        action()
    except Exception as exc:  # noqa: BLE001 — диагностический скрипт
        print(f'{name}: ОШИБКА {type(exc).__name__}: {exc}')


def _delete_hard(account) -> None:
    _waiting(account, 'T1').delete()
    print(f'T1: удалено насовсем; осталось в «Исходящих»: {len(_find(account.outbox, "T1"))}')


def _delete_to_trash(account) -> None:
    _waiting(account, 'T2').move_to_trash()
    print(f'T2: перемещено в «Удалённые»; осталось в «Исходящих»: '
          f'{len(_find(account.outbox, "T2"))}')


def _replace(account, send_at) -> None:
    old = _waiting(account, 'T3')
    new = _build(account, 'T3-NEW', send_at)
    new.folder = account.outbox
    new.save()
    old.delete()
    if _find(account.outbox, 'T3'):
        raise RuntimeError('старое письмо не удалилось, новое не отправляю')
    new.send(save_copy=True, copy_to_folder=account.sent)
    print('T3: старое удалено, новое отправлено')


def _update_in_place(account) -> None:
    item = _waiting(account, 'T4')
    item.subject = f'{item.subject} ИЗМЕНЕНО'
    item.save(update_fields=['subject'])
    print('T4: сервер разрешил изменить тему на месте')


def _report(account) -> None:
    print('\n=== «Исходящие» сейчас ===')
    items = list(account.outbox.filter(subject__startswith=PREFIX))
    if not items:
        print('   пусто')
    for item in items:
        flags = item.message_flags
        print(f'   {item.subject!r}\n'
              f'      время: {item.deferred_delivery_time}; '
              f'флаги: {hex(flags) if flags is not None else None}; '
              f'метка: {item.schedule_tag}')


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.split('\n')[0])
    parser.add_argument('--email', required=True)
    parser.add_argument('--auth', choices=('kerberos', 'ntlm'), default='ntlm')
    parser.add_argument('--user', default='')
    parser.add_argument('--minutes', type=int, default=DEFAULT_DELAY_MINUTES)
    parser.add_argument('--check', action='store_true', help='только прочитать «Исходящие»')
    parser.add_argument('--insecure', action='store_true',
                        help='не проверять TLS-сертификат (корпоративный/ГОСТ-сертификат)')
    args = parser.parse_args()

    if args.insecure:
        import urllib3
        from exchangelib.protocol import BaseProtocol, NoVerifyHTTPAdapter
        BaseProtocol.HTTP_ADAPTER_CLS = NoVerifyHTTPAdapter
        urllib3.disable_warnings(urllib3.exceptions.InsecureRequestWarning)

    Message.register('schedule_tag', _ScheduleTag)
    Message.register('message_flags', _MessageFlags)

    password = '' if args.auth == 'kerberos' else getpass.getpass('Пароль: ')
    account = ex.connect_exchange(SERVER, args.user, password, args.email,
                                  auth_type=args.auth)
    if args.check:
        _report(account)
        return 0

    send_at = _msk_now() + datetime.timedelta(minutes=args.minutes)
    print(f'Доставка в {send_at:%H:%M} МСК')
    for label in ('T1', 'T2', 'T3', 'T4', 'T5'):
        tag = uuid.uuid4().hex if label == 'T5' else None
        ex._submit_deferred(_build(account, label, send_at, tag))
        print(f'{label}: отправлено с задержкой' + (f', метка {tag}' if tag else ''))

    time.sleep(SETTLE_SECONDS)
    _step('T1', lambda: _delete_hard(account))
    _step('T2', lambda: _delete_to_trash(account))
    _step('T3', lambda: _replace(account, send_at))
    _step('T4', lambda: _update_in_place(account))
    time.sleep(SETTLE_SECONDS)
    _report(account)
    print('\nТеперь откройте в Outlook письмо T5 из «Исходящих», допишите в тему '
          '«правка», нажмите «Отправить» и запустите скрипт ещё раз с --check.')
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
