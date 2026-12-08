"""Эксперимент: почему приглашение ломает вёрстку в Outlook 2013.

Берёт HTML письма, сохранённый из Почтелья (Ctrl+Alt+S), и отправляет
участнику несколько приглашений с разными вариантами одного и того же HTML.
Ответы не запрашиваются, встречи — завтра, по одной в час начиная с 10:00.

  A — как сейчас (обе версии блоков с подложкой, для Outlook — в комментарии);
  B — для всех версия «для Outlook» (углы подложки — картинками);
  C — для всех обычная версия (в Outlook углы подложки станут прямыми);
  D — тот же HTML, что в A, обычным письмом (для сравнения);
  E — как до версии 1.7.2: встреча создаётся без приглашений, картинки
      прикрепляются отдельно, затем приглашения рассылаются повторным сохранением.

  F — как A, но картинки названы как у Outlook: image001.png и
      cid вида image001.png@01DD0000.1A2B3C4D.

  G — как A, но в RTF встречи (по нему рисует Outlook 2013) вместо значков
      вложений вшиты сами картинки. Только PNG.

  --only E — отправить только указанные варианты (через запятую: A,E).

Запуск из папки проекта (пароль спросит, для Kerberos не нужен):

    python scripts/ews_meeting_layout_test.py --html "письмо.html" \\
        --email me@rt.ru --to colleague@rt.ru --user DOMAIN\\login --insecure

Откройте приглашения у участника в Outlook 2013 и в Outlook 2016 и сравните.
После проверки удалите встречи из календаря организатора.
"""
import argparse
import datetime
import getpass
import logging
import os
import sys
import uuid

_ROOT = os.path.join(os.path.dirname(os.path.abspath(__file__)), '..')
sys.path.insert(0, _ROOT)
sys.path.insert(0, os.path.join(_ROOT, 'src'))

import exchange_sender as ex  # noqa: E402
from exchangelib import CalendarItem, ExtendedProperty, HTMLBody  # noqa: E402
from compressed_rtf import decompress  # noqa: E402
from meeting_rtf import display_widths, embed_pictures, pack_uncompressed  # noqa: E402
from meeting_rtf_layout import fix_layout  # noqa: E402
from mso_conditionals import keep_outlook_version, keep_plain_version  # noqa: E402

SERVER = 'cas-pr.pr.rt.ru'
FIRST_HOUR = 10


class _RtfCompressed(ExtendedProperty):
    property_tag = 0x1009          # PidTagRtfCompressed
    property_type = 'Binary'


try:
    CalendarItem.register('x_rtf_compressed', _RtfCompressed)
except ValueError:
    pass

VARIANTS = (
    ('A', 'как сейчас', lambda html: html),
    ('B', 'версия для Outlook для всех', keep_outlook_version),
    ('C', 'обычная версия для всех', keep_plain_version),
)


def _prepare(path: str) -> str:
    """HTML из файла с картинками, вшитыми так же, как при отправке из приложения."""
    with open(path, 'r', encoding='utf-8') as f:
        html = f.read()
    import app  # prepare_html_for_email ищет картинки в кеше и сетевой папке
    _quiet_logging()
    return app.prepare_html_for_email(html)


def _quiet_logging() -> None:
    """Отключает DEBUG-лог в protocol.log, который подключает импорт app.

    Его держит запущенное Почтелье: ротация падает, и каждая запись
    выводит в консоль весь XML запроса вместе с картинками.
    """
    root = logging.getLogger()
    for handler in list(root.handlers):
        root.removeHandler(handler)
    root.setLevel(logging.WARNING)
    logging.getLogger('exchangelib').setLevel(logging.WARNING)
    sys.stdout = getattr(sys.stdout, '_orig', sys.stdout)  # app дублирует вывод в лог
    sys.stderr = getattr(sys.stderr, '_orig', sys.stderr)


def _send_old_flow(account, subject: str, html: str, to: str,
                   start: datetime.datetime, end: datetime.datetime) -> None:
    """Встреча «по-старому»: картинки прикрепляются к уже созданной встрече."""
    html_with_cid, pictures = ex._convert_data_images_to_cid(html)
    item = CalendarItem(
        account=account, folder=account.calendar, subject=subject,
        body=HTMLBody(html_with_cid),
        start=ex._to_ews_datetime(start), end=ex._to_ews_datetime(end),
        required_attendees=ex._to_attendees([to], account),
        is_response_requested=False, allow_new_time_proposal=False,
    )
    item.save(send_meeting_invitations='SendToNone')
    for picture in pictures:
        item.attach(picture)
    item.save(send_meeting_invitations='SendToAllAndSaveCopy')


def _outlook_style_pictures(html: str):
    """HTML и картинки с именами и cid в формате самого Outlook."""
    html_with_cid, pictures = ex._convert_data_images_to_cid(html)
    stamp = uuid.uuid4().hex[:8].upper()
    for number, picture in enumerate(pictures, start=1):
        ext = 'jpg' if 'jpeg' in (picture.content_type or '') else 'png'
        name = f'image{number:03d}.{ext}'
        cid = f'{name}@01DD0000.{stamp}{number:02d}'
        html_with_cid = html_with_cid.replace(f'cid:{picture.content_id}', f'cid:{cid}')
        picture.name = name
        picture.content_id = cid
    return html_with_cid, pictures


def _send_outlook_style(account, subject: str, html: str, to: str,
                        start: datetime.datetime, end: datetime.datetime) -> None:
    html_with_cid, pictures = _outlook_style_pictures(html)
    item = CalendarItem(
        account=account, folder=account.calendar, subject=subject,
        body=HTMLBody(html_with_cid),
        start=ex._to_ews_datetime(start), end=ex._to_ews_datetime(end),
        required_attendees=ex._to_attendees([to], account),
        is_response_requested=False, allow_new_time_proposal=False,
        attachments=pictures,
    )
    item.save(send_meeting_invitations='SendToAllAndSaveCopy')


def _send_with_rtf_pictures(account, subject: str, html: str, to: str,
                            start: datetime.datetime, end: datetime.datetime) -> int:
    """Встреча без приглашений → картинки вшиваются в RTF → приглашения."""
    html_with_cid, pictures = ex._convert_data_images_to_cid(html)
    item = CalendarItem(
        account=account, folder=account.calendar, subject=subject,
        body=HTMLBody(html_with_cid),
        start=ex._to_ews_datetime(start), end=ex._to_ews_datetime(end),
        required_attendees=ex._to_attendees([to], account),
        is_response_requested=False, allow_new_time_proposal=False,
        attachments=pictures,
    )
    item.save(send_meeting_invitations='SendToNone')
    stored = account.calendar.get(id=item.id)
    rtf = decompress(stored.x_rtf_compressed)
    rtf, _ = fix_layout(rtf)
    by_cid = {p.content_id: p.content for p in pictures}
    rtf, replaced = embed_pictures(rtf, by_cid, display_widths(html_with_cid))
    stored.x_rtf_compressed = pack_uncompressed(rtf)
    stored.save(update_fields=['x_rtf_compressed'],
                send_meeting_invitations='SendToAllAndSaveCopy')
    return replaced


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.split('\n')[0])
    parser.add_argument('--html', required=True, help='HTML письма из Почтелья (Ctrl+Alt+S)')
    parser.add_argument('--email', required=True, help='ящик-организатор')
    parser.add_argument('--to', required=True, help='участник, у которого Outlook 2013')
    parser.add_argument('--auth', choices=('kerberos', 'ntlm'), default='ntlm')
    parser.add_argument('--user', default='')
    parser.add_argument('--only', default='A,B,C,D,E,F,G',
                        help='какие варианты отправить, через запятую')
    parser.add_argument('--insecure', action='store_true',
                        help='не проверять TLS-сертификат (корпоративный/ГОСТ-сертификат)')
    args = parser.parse_args()

    if args.insecure:
        import urllib3
        from exchangelib.protocol import BaseProtocol, NoVerifyHTTPAdapter
        BaseProtocol.HTTP_ADAPTER_CLS = NoVerifyHTTPAdapter
        urllib3.disable_warnings(urllib3.exceptions.InsecureRequestWarning)

    html = _prepare(args.html)
    password = '' if args.auth == 'kerberos' else getpass.getpass('Пароль: ')
    account = ex.connect_exchange(SERVER, args.user, password, args.email,
                                  auth_type=args.auth)

    only = {v.strip().upper() for v in args.only.split(',') if v.strip()}
    day = datetime.date.today() + datetime.timedelta(days=1)
    for hour, (label, title, transform) in enumerate(VARIANTS, start=FIRST_HOUR):
        if label not in only:
            continue
        start = datetime.datetime.combine(day, datetime.time(hour))
        ex.exchange_send_meeting(
            account, f'[{label}] Тест вёрстки приглашения: {title}', transform(html),
            to=[args.to], start_dt=start, end_dt=start + datetime.timedelta(minutes=30),
            request_responses=False)
        print(f'{label}: приглашение отправлено ({title}), {start:%d.%m %H:%M}')

    if 'D' in only:
        ex.exchange_send_email(account, '[D] Тест вёрстки: то же письмо, не приглашение',
                               html, to=[args.to])
        print('D: письмо отправлено')

    if 'E' in only:
        start = datetime.datetime.combine(day, datetime.time(FIRST_HOUR + len(VARIANTS)))
        _send_old_flow(account, '[E] Тест вёрстки приглашения: как до версии 1.7.2',
                       html, args.to, start, start + datetime.timedelta(minutes=30))
        print(f'E: приглашение отправлено (картинки прикреплены отдельно), {start:%d.%m %H:%M}')

    if 'F' in only:
        start = datetime.datetime.combine(day, datetime.time(FIRST_HOUR + len(VARIANTS) + 1))
        _send_outlook_style(account, '[F] Тест вёрстки приглашения: картинки как у Outlook',
                            html, args.to, start, start + datetime.timedelta(minutes=30))
        print(f'F: приглашение отправлено (картинки как у Outlook), {start:%d.%m %H:%M}')

    if 'G' in only:
        start = datetime.datetime.combine(day, datetime.time(FIRST_HOUR + len(VARIANTS) + 2))
        replaced = _send_with_rtf_pictures(
            account, f'[G3 {datetime.datetime.now():%H:%M}] Вёрстка RTF: центр, шрифты, картинки',
            html, args.to, start, start + datetime.timedelta(minutes=30))
        print(f'G: приглашение отправлено, картинок вшито в RTF: {replaced}, {start:%d.%m %H:%M}')
    return 0


if __name__ == '__main__':
    sys.exit(main())
