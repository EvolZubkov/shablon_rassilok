"""Только чтение: как устроены встречи в календаре — картинки и вложения.

Ничего не отправляет, не меняет и не удаляет. Для встреч, в теме которых есть
заданный текст, печатает: дату создания, как картинки указаны в HTML (cid:,
http, data:), свойства вложений, служебные свойства (ответы, формат хранения)
и как картинки указаны в RTF, по которому рисует Outlook 2013.
С --dump сохраняет RTF в файлы (в нём есть текст встречи).
Нужен, чтобы сравнить старое приглашение, которое в Outlook 2013 выглядело
правильно, с новым.

Запуск из папки проекта (пароль спросит, для Kerberos не нужен):

    python scripts/ews_inspect_meetings.py --email me@rt.ru --user DOMAIN\\login \\
        --insecure --subject "Добрый портфель" --subject "Тест вёрстки" --dump rtf_dump
"""
import argparse
import getpass
import os
import re
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), '..', 'src'))

import exchange_sender as ex  # noqa: E402
from compressed_rtf import decompress  # noqa: E402
from exchangelib import CalendarItem, ExtendedProperty  # noqa: E402
from exchangelib.items import MeetingRequest  # noqa: E402


class _ResponseRequestedTag(ExtendedProperty):
    property_tag = 0x0063          # PidTagResponseRequested
    property_type = 'Boolean'


class _NotAllowProposeLid(ExtendedProperty):
    distinguished_property_set_id = 'Appointment'
    property_id = 0x825A           # PidLidAppointmentNotAllowPropose
    property_type = 'Boolean'


class _NativeBodyTag(ExtendedProperty):
    property_tag = 0x1016          # PidTagNativeBody: 1 текст, 2 RTF, 3 HTML
    property_type = 'Integer'


class _RtfCompressedTag(ExtendedProperty):
    property_tag = 0x1009          # PidTagRtfCompressed — текст, по которому рисует Outlook 2013
    property_type = 'Binary'


class _RtfInSyncTag(ExtendedProperty):
    property_tag = 0x0E1F          # PidTagRtfInSync
    property_type = 'Boolean'


_EXTRA = (
    ('x_response_requested', _ResponseRequestedTag),
    ('x_not_allow_propose', _NotAllowProposeLid),
    ('x_native_body', _NativeBodyTag),
    ('x_rtf_in_sync', _RtfInSyncTag),
    ('x_rtf_compressed', _RtfCompressedTag),
)
for _cls in (CalendarItem, MeetingRequest):
    for _name, _prop in _EXTRA:
        try:
            _cls.register(_name, _prop)
        except ValueError:
            pass
_NATIVE_BODY = {1: 'текст', 2: 'RTF', 3: 'HTML'}

SERVER = 'cas-pr.pr.rt.ru'
MAX_ITEMS_PER_SUBJECT = 5
_IMG_SRC = re.compile(r'<img[^>]+src=["\']?([a-z]+):', re.I)
def _image_sources(html: str) -> dict:
    counts = {}
    for scheme in _IMG_SRC.findall(html or ''):
        counts[scheme.lower()] = counts.get(scheme.lower(), 0) + 1
    return counts


_RTF_MARKERS = (
    (r'\objattph', 'место вложения (значок)'),
    (r'\pict', 'картинка внутри RTF'),
    (r'\fromhtml', 'RTF из HTML'),
    (r'\htmltag', 'HTML-теги внутри RTF'),
    ('cid:', 'ссылки cid:'),
)


def _rtf_report(item, dump_dir: str, number: int) -> None:
    """Как картинки указаны в RTF; RTF сохраняется в файл для сравнения."""
    raw = getattr(item, 'x_rtf_compressed', None)
    if not raw:
        print('  RTF: нет')
        return
    try:
        rtf = decompress(raw)
    except ValueError as e:
        print(f'  RTF не распакован: {e}')
        return
    text = rtf.decode('latin-1')
    counts = ', '.join(f'{label}: {text.count(marker)}' for marker, label in _RTF_MARKERS)
    print(f'  RTF: {len(rtf)} байт; {counts}')
    if dump_dir:
        os.makedirs(dump_dir, exist_ok=True)
        path = os.path.join(dump_dir, f'meeting_{number:02d}.rtf')
        with open(path, 'wb') as f:
            f.write(rtf)
        print(f'  RTF сохранён: {path}')


def _report(item, dump_dir: str = '', number: int = 0) -> None:
    print(f'\n=== {item.subject}')
    print(f'  создана: {item.datetime_created}   начало: {item.start}')
    body = item.body or ''
    print(f'  тело: {type(body).__name__}, {len(body)} символов, картинки в HTML: '
          f'{_image_sources(body) or "нет"}')
    print(f'  conditional comments: {"да" if "[if mso]" in body else "нет"}')
    native = getattr(item, 'x_native_body', None)
    print(f'  хранится как: {_NATIVE_BODY.get(native, native)}, RTF в синхронизации: '
          f'{getattr(item, "x_rtf_in_sync", None)}')
    print(f'  запросить ответы: EWS={getattr(item, "is_response_requested", None)} '
          f'MAPI={getattr(item, "x_response_requested", None)}; '
          f'предлагать время: EWS={getattr(item, "allow_new_time_proposal", None)} '
          f'запрет MAPI={getattr(item, "x_not_allow_propose", None)}')
    for attachment in item.attachments or []:
        print(f'  вложение: {attachment.name!r} type={getattr(attachment, "content_type", None)} '
              f'inline={getattr(attachment, "is_inline", None)} '
              f'cid={getattr(attachment, "content_id", None)!r} '
              f'location={getattr(attachment, "content_location", None)!r} '
              f'size={getattr(attachment, "size", None)}')
    _rtf_report(item, dump_dir, number)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.split('\n')[0])
    parser.add_argument('--email', required=True)
    parser.add_argument('--auth', choices=('kerberos', 'ntlm'), default='ntlm')
    parser.add_argument('--user', default='')
    parser.add_argument('--subject', action='append', required=True,
                        help='часть темы встречи (можно несколько раз)')
    parser.add_argument('--dump', default='',
                        help='папка, куда сохранить RTF найденных встреч')
    parser.add_argument('--inbox', action='store_true',
                        help='смотреть приглашения во «Входящих», а не встречи в календаре')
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
    folder = account.inbox if args.inbox else account.calendar
    number = 0
    for text in args.subject:
        items = (folder.filter(subject__contains=text)
                 .order_by('-datetime_created')[:MAX_ITEMS_PER_SUBJECT])
        found = [i for i in items if isinstance(i, (CalendarItem, MeetingRequest))]
        if not found:
            print(f'\nВстреч с «{text}» в теме не найдено')
        for item in found:
            number += 1
            _report(item, args.dump, number)
    return 0


if __name__ == '__main__':
    sys.exit(main())
