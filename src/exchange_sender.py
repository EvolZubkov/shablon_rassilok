"""
exchange_sender.py — отправка писем и встреч через MS Exchange (EWS).

Использует exchangelib. Не требует установленного Outlook.
"""

import datetime
import logging
import re
import uuid
import base64
import mimetypes

try:
    from exchangelib import (
        Account, Configuration, Credentials, DELEGATE,
        HTMLBody, Mailbox, EWSDateTime, EWSTimeZone,
        CalendarItem, Message, Attendee, FileAttachment,
        ExtendedProperty,
    )
    from exchangelib.errors import UnauthorizedError, TransportError
    EXCHANGELIB_AVAILABLE = True
except ImportError:
    EXCHANGELIB_AVAILABLE = False

try:
    from meeting_rtf_body import send_with_fixed_rtf
except ImportError:  # импорт как src.exchange_sender без src в sys.path
    from src.meeting_rtf_body import send_with_fixed_rtf

_logger = logging.getLogger(__name__)

# PidTagDeferredSendTime — тег, который Exchange transport использует для
# серверной очереди отложенной доставки. Exchange удерживает письмо и
# отправляет в указанное время без участия клиента.
# Тег 0x3FEF (PidTagDeferredSendTime), тип PT_SYSTIME (0x0040).
# Рядом ставим и 0x000F (PR_DEFERRED_DELIVERY_TIME): Outlook заполняет оба, по
# нему он показывает и сохраняет задержку, когда пользователь правит письмо.
if EXCHANGELIB_AVAILABLE:
    class _DeferredDeliveryTimeProp(ExtendedProperty):
        property_tag  = 0x3FEF
        property_type = 'SystemTime'

    class _ClientDeferredDeliveryTimeProp(ExtendedProperty):
        property_tag  = 0x000F
        property_type = 'SystemTime'

    class _ScheduleIdProp(ExtendedProperty):
        # Именованное свойство: связывает письмо в «Исходящих» с локальными
        # блоками. Переживает правку письма в Outlook.
        distinguished_property_set_id = 'PublicStrings'
        property_name = 'PochtelyeScheduleId'
        property_type = 'String'

    for _name, _prop in (
        ('deferred_delivery_time', _DeferredDeliveryTimeProp),
        ('client_deferred_delivery_time', _ClientDeferredDeliveryTimeProp),
        ('pochtelye_schedule_id', _ScheduleIdProp),
    ):
        try:
            Message.register(_name, _prop)
        except ValueError:
            pass  # свойство уже зарегистрировано (повторный импорт модуля)


# ─── Утилиты ─────────────────────────────────────────────────────────────────

def parse_datetime(s: str) -> datetime.datetime:
    """
    Парсит ISO 8601 строку в datetime.
    Принимает только формат с датой И временем: '2025-06-01T10:00:00'
    Строки без времени ('2025-06-01') отклоняются.
    """
    if not s:
        raise ValueError('Пустая строка datetime')
    s = str(s)
    if 'T' not in s:
        raise ValueError(f'Некорректный формат даты: {s}')
    try:
        return datetime.datetime.fromisoformat(s)
    except (ValueError, TypeError):
        raise ValueError(f'Некорректный формат даты: {s}')


def parse_recipients(raw) -> list:
    """
    Принимает список или строку 'a@rt.ru, b@rt.ru'.
    Возвращает список stripped строк без пустых.
    """
    if isinstance(raw, list):
        return [e.strip() for e in raw if str(e).strip()]
    if not raw:
        return []
    return [e.strip() for e in str(raw).split(',') if e.strip()]


def validate_recipients(emails: list) -> None:
    """No-op: recipient resolution is delegated to Exchange."""
    pass


def _resolve_to_mailbox(account: 'Account', name: str) -> 'Mailbox':
    """Resolves a name or address to a proper Mailbox object.

    - SMTP address  → Mailbox(email_address=...)
    - Private DL    → Mailbox(item_id=..., routing_type='MAPIPDL') so Exchange expands it
    - Public DL     → Mailbox(email_address=smtp_addr)
    Raises ValueError if resolution fails.
    """
    if '@' in name:
        return Mailbox(email_address=name)
    try:
        from exchangelib.services import ResolveNames
        service = ResolveNames(protocol=account.protocol)
        resolutions = list(service.call(
            unresolved_entries=[name],
            return_full_contact_data=False,
            search_scope='ContactsActiveDirectory',
        ))
        if resolutions:
            item = resolutions[0]
            mb = item[0] if isinstance(item, tuple) else item
            addr          = getattr(mb, 'email_address', None)
            routing_type  = getattr(mb, 'routing_type',  None)
            mailbox_type  = getattr(mb, 'mailbox_type',  None)
            item_id       = getattr(mb, 'item_id',       None)
            mb_name       = getattr(mb, 'name', name)

            # Regular SMTP address (Mailbox, Contact, PublicDL with smtp)
            if addr and '@' in addr:
                _logger.info('resolve_to_mailbox %r -> SMTP %r', name, addr)
                return Mailbox(email_address=addr)

            # PrivateDL — MAPI personal contact group: no smtp, use ItemId
            if item_id and (mailbox_type == 'PrivateDL' or routing_type == 'MAPIPDL'):
                _logger.info('resolve_to_mailbox %r -> PrivateDL item_id=%r', name, item_id.id)
                return Mailbox(
                    name=mb_name,
                    routing_type='MAPIPDL',
                    mailbox_type='PrivateDL',
                    item_id=item_id,
                )
    except Exception as exc:
        _logger.warning('resolve_to_mailbox failed for %r: %s', name, exc)

    raise ValueError(
        f'Не удалось найти получателя «{name}» в адресной книге Exchange. '
        f'Укажите email-адрес или точное имя группы контактов.'
    )


SUGGEST_MIN_QUERY_LEN = 2
SUGGEST_DEFAULT_LIMIT = 8


def suggest_recipients(account: 'Account', query: str,
                       limit: int = SUGGEST_DEFAULT_LIMIT) -> list:
    """Подсказки получателей из адресной книги Exchange (EWS ResolveNames).

    Возвращает список ``{'name': str, 'email': str}`` — только записи с SMTP-адресом
    (личные группы без адреса пропускаются), без дублей, не более ``limit``.
    Для запроса короче ``SUGGEST_MIN_QUERY_LEN`` символов Exchange не вызывается.

    Ошибки сети/авторизации не подавляются — их обрабатывает вызывающий код.
    """
    text = (query or '').strip()
    if len(text) < SUGGEST_MIN_QUERY_LEN or limit <= 0:
        return []

    from exchangelib.services import ResolveNames
    service = ResolveNames(protocol=account.protocol)
    resolutions = service.call(
        unresolved_entries=[text],
        return_full_contact_data=False,
        search_scope='ContactsActiveDirectory',
    )

    suggestions = []
    seen = set()
    for item in resolutions:
        mailbox = item[0] if isinstance(item, tuple) else item
        if isinstance(mailbox, Exception):
            continue
        address = (getattr(mailbox, 'email_address', None) or '').strip().lower()
        if '@' not in address or address in seen:
            continue
        seen.add(address)
        suggestions.append({
            'name': (getattr(mailbox, 'name', None) or '').strip(),
            'email': address,
        })
        if len(suggestions) >= limit:
            break
    return suggestions


def resolve_display_name(account: 'Account', address: str) -> str:
    """Отображаемое имя ящика из адресной книги Exchange (EWS ResolveNames).

    Пустая строка, если ящика нет в адресной книге (скрыт, удалён), имя пустое или
    совпадает с адресом. Один адрес на запрос: сервер при нескольких адресах в одном
    запросе отвечает только на первый. Записи с другим адресом игнорируются.
    Ошибки сети и авторизации не подавляются, их обрабатывает вызывающий код.
    """
    wanted = str(address or '').strip().lower()
    if '@' not in wanted:
        return ''
    from exchangelib.services import ResolveNames
    resolutions = ResolveNames(protocol=account.protocol).call(
        unresolved_entries=[wanted],
        return_full_contact_data=False,
        search_scope='ContactsActiveDirectory',
    )
    for item in resolutions:
        mailbox = item[0] if isinstance(item, tuple) else item
        if isinstance(mailbox, Exception):
            continue
        found = (getattr(mailbox, 'email_address', None) or '').strip().lower()
        name = (getattr(mailbox, 'name', None) or '').strip()
        if found == wanted and name and name.lower() != wanted:
            return name
    return ''


def _to_mailboxes(emails: list, account: 'Account' = None) -> list:
    """Конвертирует список строк в список Mailbox.
    Строки без @ разрешаются через EWS ResolveNames (включая личные группы).
    """
    if account:
        return [_resolve_to_mailbox(account, e) for e in emails]
    return [Mailbox(email_address=e) for e in emails]


def _to_attendees(emails: list, account: 'Account' = None) -> list:
    """Конвертирует список строк в список Attendee (для встреч)."""
    if account:
        return [Attendee(mailbox=_resolve_to_mailbox(account, e)) for e in emails]
    return [Attendee(mailbox=Mailbox(email_address=e)) for e in emails]


# ─── Подключение ─────────────────────────────────────────────────────────────

def connect_exchange(server: str, username: str, password: str,
                     from_email: str, auth_type: str = 'ntlm',
                     krb_realm: str = '') -> 'Account':
    """Build an Exchange ``Account`` object (no network I/O at this stage).

    ``Account(autodiscover=False)`` does **not** open a connection — the real
    network handshake happens on the first EWS call (``msg.send()``, etc.).

    Args:
        auth_type: 'ntlm' (default) or 'kerberos' (uses system GSSAPI ticket,
                   no password required — needs requests-kerberos installed).

    Raises:
        ValueError       — неверный логин/пароль (при первом сетевом вызове)
        ConnectionError  — сервер недоступен
        RuntimeError     — любая другая ошибка Exchange
    """
    if not EXCHANGELIB_AVAILABLE:
        raise RuntimeError(
            'exchangelib не установлен: pip install exchangelib')

    # Guard against empty from_email coming from the frontend "default" option.
    effective_from = (from_email or '').strip() or (username or '').strip()

    _logger.info('exchange connect: server=%s username=%s from=%s auth_type=%s',
                 server, username, effective_from, auth_type)
    try:
        if auth_type == 'kerberos':
            try:
                import gssapi  # noqa: F401
                from requests_kerberos import HTTPKerberosAuth, OPTIONAL
                import urllib3 as _urllib3
                _urllib3.disable_warnings(_urllib3.exceptions.InsecureRequestWarning)
            except ImportError as _kerb_err:
                raise RuntimeError(
                    'Для Kerberos-аутентификации требуется gssapi: '
                    f'{_kerb_err}')
            # This server returns 401 without WWW-Authenticate: Negotiate,
            # so requests_kerberos never retries with a token unless we send
            # it proactively on the first request (opportunistic/preemptive).
            # opportunistic_auth=True was added in requests_kerberos 0.12.0;
            # for compatibility we subclass and inject the token via gssapi.
            import base64 as _b64, urllib.parse as _up
            import os as _os, tempfile as _tf

            # Resolve realm: from credentials or guess from server hostname
            _realm = (krb_realm or '').strip().upper()
            if not _realm:
                _parts = server.rsplit('.', 2)
                _realm = '.'.join(_parts[-2:]).upper() if len(_parts) >= 2 else server.upper()

            def _tmp_krb5(realm, hostname):
                """Write a temp krb5.conf with [domain_realm] for this realm
                and set KRB5_CONFIG so gssapi picks it up.
                Returns (tmp_path, old_env_value)."""
                domain = realm.lower()
                # Also map the exact hostname
                cfg = (
                    'includedir /etc/krb5.conf.d/\n'
                    '[libdefaults]\n'
                    f'default_realm = {realm}\n'
                    'dns_lookup_kdc = true\n'
                    '[domain_realm]\n'
                    f'.{domain} = {realm}\n'
                    f'{domain} = {realm}\n'
                    f'{hostname} = {realm}\n'
                )
                tmp = _tf.NamedTemporaryFile(
                    mode='w', suffix='.conf',
                    prefix='pochtelye_krb5_', delete=False,
                )
                tmp.write(cfg)
                tmp.close()
                old = _os.environ.get('KRB5_CONFIG')
                _os.environ['KRB5_CONFIG'] = tmp.name
                return tmp.name, old

            def _restore_krb5(tmp_path, old_value):
                try:
                    if tmp_path:
                        _os.unlink(tmp_path)
                except OSError:
                    pass
                if old_value is not None:
                    _os.environ['KRB5_CONFIG'] = old_value
                else:
                    _os.environ.pop('KRB5_CONFIG', None)

            class _PreemptiveKerberosAuth(HTTPKerberosAuth):
                """Send Kerberos Negotiate token on the first request without
                waiting for a 401 challenge — works on all requests_kerberos.
                Uses a temp krb5.conf with explicit [domain_realm] so gssapi
                produces a properly-realmified ticket (e.g. HTTP/cas.rt.ru@RT.RU)."""
                def __call__(self, r):
                    r = super().__call__(r)   # registers 401 retry hook
                    if 'Authorization' not in r.headers:
                        host = _up.urlparse(r.url).hostname
                        tmp_path, old_cfg = _tmp_krb5(_realm, host)
                        try:
                            sn = gssapi.Name(
                                f'HTTP@{host}',
                                gssapi.NameType.hostbased_service,
                            )
                            ctx = gssapi.SecurityContext(name=sn, usage='initiate')
                            token = ctx.step()
                            if token:
                                r.headers['Authorization'] = (
                                    'Negotiate ' + _b64.b64encode(token).decode()
                                )
                        except Exception as _ge:
                            _logger.warning('gssapi preemptive token: %s', _ge)
                        finally:
                            _restore_krb5(tmp_path, old_cfg)
                    return r

            from exchangelib.transport import NOAUTH
            from exchangelib.protocol import BaseProtocol
            _orig_create_session = BaseProtocol.create_session
            def _kerberos_create_session(self):
                s = _orig_create_session(self)
                s.auth = _PreemptiveKerberosAuth(mutual_authentication=OPTIONAL)
                s.verify = False  # GOST cert — skip SSL verification
                return s
            BaseProtocol.create_session = _kerberos_create_session
            from exchangelib import Version, Build
            config = Configuration(server=server, auth_type=NOAUTH,
                                   version=Version(build=Build(15, 1)))
        else:
            credentials = Credentials(username=username, password=password)
            # Specify NTLM explicitly to bypass exchangelib's auth-type
            # auto-detection, which fails on some corporate Exchange setups
            # ("Failed to get auth type from service").
            from exchangelib import NTLM, Version, Build
            config = Configuration(
                server=server,
                credentials=credentials,
                auth_type=NTLM,
                version=Version(build=Build(15, 1)),  # Exchange 2016 — avoids ConvertId round-trip
            )

        account = Account(
            primary_smtp_address=effective_from,
            config=config,
            autodiscover=False,
            access_type=DELEGATE,
        )
        _logger.debug('Account object created (no network call yet)')
        return account
    except Exception as e:
        _logger.error('connect_exchange failed: %s: %s', type(e).__name__, e,
                      exc_info=True)
        _wrap_exchange_error(e)


class ExchangeAuthError(Exception):
    """Raised for authentication / authorisation failures (→ HTTP 401)."""


def _wrap_exchange_error(exc: Exception) -> None:
    """Translate exchangelib / network exceptions into standard Python types.

    Logs the original exception class and message so the protocol.log always
    contains the raw error regardless of how the caller surfaces it to the UI.
    """
    name = type(exc).__name__
    msg  = str(exc)
    _logger.error('Exchange error [%s]: %s', name, msg)

    # Kerberos / GSSAPI ticket errors
    if any(k in name for k in ('GSSError', 'KerberosError', 'MutualAuthenticationError')):
        raise ConnectionError(
            f'Ошибка Kerberos — нет действующего тикета (выполните kinit): {msg}')
    if 'gss' in msg.lower() or 'kerberos' in msg.lower() or 'negotiate' in msg.lower():
        raise ConnectionError(f'Ошибка Kerberos-аутентификации: {msg}')

    # Authentication / authorisation
    if any(k in name for k in ('Unauthorized', 'AuthenticationFailed',
                                'ErrorAccessDenied')):
        raise ExchangeAuthError('Неверный логин или пароль / нет доступа к ящику')

    # Ящик только с правом SendAs: папок («Отправленные», «Календарь») нет
    if _is_mailbox_folders_unavailable(exc):
        raise RuntimeError(
            'Нет доступа к папкам этого ящика (у вас, вероятно, только право '
            'SendAs). Письмо можно отправить от его имени; черновики и встречи '
            'в нём создавать нельзя — выберите свой ящик.')

    # Non-existent mailbox
    if 'NonExistentMailbox' in name or 'ErrorNonExistentMailbox' in name:
        raise ValueError('Почтовый ящик не найден на сервере Exchange')

    # Network / transport
    if any(k in name for k in ('Transport', 'Connection', 'Connect')):
        raise ConnectionError(f'Сервер Exchange недоступен: {msg}')

    # Timeout (requests.exceptions.Timeout, socket.timeout, etc.)
    if 'Timeout' in name or 'timeout' in msg.lower():
        raise ConnectionError(f'Превышено время ожидания ответа от Exchange: {msg}')

    # SSL / TLS
    if 'SSL' in name or 'ssl' in msg.lower() or 'certificate' in msg.lower():
        raise ConnectionError(
            f'Ошибка SSL/TLS при подключении к Exchange — возможно, '
            f'сервер использует самоподписанный сертификат: {msg}')

    # DNS resolution failure
    if 'gaierror' in name or 'Name or service not known' in msg:
        raise ConnectionError(f'Не удалось разрешить имя сервера Exchange: {msg}')

    raise RuntimeError(f'Ошибка Exchange [{name}]: {msg}')


# ─── Отправка письма ─────────────────────────────────────────────────────────

def _is_mailbox_folders_unavailable(exc: Exception) -> bool:
    """True, если ошибка значит «нет доступа к папкам ящика».

    Так выглядит ящик с правом только SendAs: exchangelib не находит у него
    «Отправленные»/«Черновики» (ErrorFolderNotFound / «No usable default …
    folders»), хотя отправлять от его имени разрешено.
    """
    return ('ErrorFolderNotFound' in type(exc).__name__
            or 'ErrorFolderNotFound' in str(exc)
            or 'No usable default' in str(exc))


def _send_message(msg: 'Message') -> bool:
    """Отправляет письмо; возвращает True, если копия НЕ сохранена (SendAs).

    Сначала обычная отправка с копией в «Отправленные» (ящик подключён
    полностью). Если папок ящика нет — ящик доступен только по SendAs:
    шлём от его имени, не сохраняя копию (писать в чужие папки нельзя).
    """
    try:
        msg.send()
        return False
    except Exception as e:
        if not _is_mailbox_folders_unavailable(e):
            raise
        sender = msg.account.primary_smtp_address
        _logger.info('send_email: нет доступа к папкам %s — отправка как SendAs '
                     'без копии в «Отправленные»', sender)
        msg.author = Mailbox(email_address=sender)
        msg.send(save_copy=False)
        return True


def _submit_deferred(msg: 'Message') -> bool:
    """Отправляет отложенное письмо так же, как это делает Outlook.

    Письмо сохраняется в «Исходящие» и оттуда отправляется (SendItem) с копией
    в «Отправленные». До времени доставки на сервере есть ОДИН объект в
    «Исходящих»: его можно открыть, поправить и отправить снова — получатель
    получит только исправленную версию. Прямой send() сразу клал отдельную
    копию в «Отправленные», и её повторная отправка давала два письма.

    :returns: True, если копия НЕ сохраняется (ящик только с SendAs), иначе False.
    """
    try:
        msg.folder = msg.account.outbox
        sent_folder = msg.account.sent
        msg.save()
    except Exception as e:
        if not _is_mailbox_folders_unavailable(e):
            raise
        msg.folder = None
        return _send_message(msg)
    try:
        msg.send(save_copy=True, copy_to_folder=sent_folder)
    except Exception:
        _discard_unsent(msg)
        raise
    return False


def _discard_unsent(msg: 'Message') -> None:
    """Удаляет сохранённое, но не отправленное письмо из «Исходящих»."""
    try:
        msg.delete()
    except Exception as e:  # исходная ошибка отправки важнее — только логируем
        _logger.warning('send_email: не удалось убрать неотправленное письмо '
                        'из «Исходящих»: %s: %s', type(e).__name__, e)


def _convert_data_images_to_cid(html_body: str):
    """
    Заменяет все data:image/... на CID-вложения.
    Outlook не показывает data: URI — нужны CID.
    Возвращает (html_with_cid, список FileAttachment).
    """
    attachments = []
    counter = [0]

    def replace_data_src(match):
        mime_type = match.group(1)
        b64_data = match.group(2)
        cid = f"img_{counter[0]}_{uuid.uuid4().hex[:8]}"
        counter[0] += 1
        try:
            raw = base64.b64decode(b64_data)
        except Exception:
            return match.group(0)
        ext = (mimetypes.guess_extension(mime_type)
               or '.png').replace('.jpe', '.jpg')
        filename = f"img_{counter[0]}{ext}"
        
        att = FileAttachment(
            name=filename,
            content_type=mime_type,
            content_id=cid,
            is_inline=True,
            content=raw,
        )
        attachments.append(att)
        return f'src="cid:{cid}"'

    html_out = re.sub(
        r'src="data:([^;]+);base64,([^"]+)"',
        replace_data_src,
        html_body
    )
    return html_out, attachments


def _to_ews_datetime(dt: datetime.datetime, utc_offset: float = 3.0) -> 'EWSDateTime':
    """Converts user's local datetime to UTC EWSDateTime for PidTagDeferredSendTime."""
    try:
        utc_offset_h = float(utc_offset)
    except (TypeError, ValueError):
        utc_offset_h = 3.0
    aware = dt.replace(tzinfo=datetime.timezone(datetime.timedelta(hours=utc_offset_h)))
    utc   = aware.astimezone(datetime.timezone.utc)
    from exchangelib import UTC as _EWS_UTC
    return EWSDateTime(utc.year, utc.month, utc.day,
                       utc.hour, utc.minute, utc.second,
                       tzinfo=_EWS_UTC)


_IMPORTANCE_MAP = {'low': 'Low', 'normal': 'Normal', 'high': 'High'}


def exchange_send_email(account: 'Account', subject: str, html_body: str,
                        to: list, cc: list = None, bcc: list = None,
                        attachments: list = None,
                        send_at: datetime.datetime = None,
                        timezone: float = 3.0,
                        importance: str = 'normal',
                        read_receipt: bool = False,
                        schedule_id: str = None) -> bool:
    """Отправляет HTML-письмо через Exchange.

    ``schedule_id`` — метка отложенного письма, чтобы потом изменить его текст.

    Возвращает True, если письмо ушло от имени ящика с правом SendAs и копия
    в «Отправленные» не сохранена; иначе False.
    """
    if not to and not cc and not bcc:
        raise ValueError('Не указаны получатели')
    if to:  validate_recipients(to)
    if cc:  validate_recipients(cc)
    if bcc: validate_recipients(bcc)
    attachments_raw = attachments or []
    _logger.info('send_email: subject=%r to=%s cc=%s bcc=%s attachments=%d send_at=%s',
                 subject, to, cc, bcc, len(attachments_raw), send_at)
    try:
        html_with_cid, attachments = _convert_data_images_to_cid(html_body)
        _logger.debug('send_email: %d inline CID images converted', len(attachments))
        msg = Message(
            account=account,
            subject=subject,
            body=HTMLBody(html_with_cid),
            to_recipients=_to_mailboxes(to, account) if to else None,
            cc_recipients=_to_mailboxes(cc, account) if cc else None,
            bcc_recipients=_to_mailboxes(bcc, account) if bcc else None,
        )
        imp = _IMPORTANCE_MAP.get(str(importance).lower(), 'Normal')
        if imp != 'Normal':
            msg.importance = imp
        if read_receipt:
            msg.is_read_receipt_requested = True
        if send_at is not None:
            deferred_at = _to_ews_datetime(send_at, timezone)
            msg.deferred_delivery_time = deferred_at
            msg.client_deferred_delivery_time = deferred_at
            if schedule_id:
                msg.pochtelye_schedule_id = schedule_id
            _logger.info('send_email: deferred until %s (tz UTC+%s)', send_at, timezone)
        for att in attachments:
            msg.attach(att)
        # Прикрепляем пользовательские файлы
        for file_data in (attachments_raw or []):
            try:
                raw = base64.b64decode(file_data['content'])
                file_att = FileAttachment(
                    name=file_data['name'],
                    content_type=file_data.get('mime_type', 'application/octet-stream'),
                    content=raw,
                )
                msg.attach(file_att)
            except Exception as e:
                _logger.warning('attachment skipped %s: %s', file_data.get('name'), e)
        _logger.debug('send_email: calling msg.send()')
        if send_at is not None:
            copy_skipped = _submit_deferred(msg)
        else:
            copy_skipped = _send_message(msg)
        if send_at is not None:
            _logger.info('send_email: submitted with deferred delivery, scheduled=%s utc=%s',
                         send_at, _to_ews_datetime(send_at, timezone))
        else:
            _logger.info('send_email: success subject=%r', subject)
        return copy_skipped
    except (ValueError, ConnectionError):
        raise
    except Exception as e:
        _logger.error('send_email failed: %s: %s',
                      type(e).__name__, e, exc_info=True)
        _wrap_exchange_error(e)


# ─── Сохранение черновика ────────────────────────────────────────────────────

def exchange_save_draft(account: 'Account', subject: str, html_body: str,
                        to: list, cc: list = None, bcc: list = None,
                        attachments: list = None) -> None:
    """
    Сохраняет письмо в папку Черновики (Drafts) через EWS без отправки.
    Использует Message.save() с folder=account.drafts (MessageDisposition=SaveOnly).
    """
    if to:  validate_recipients(to)
    if cc:  validate_recipients(cc)
    if bcc: validate_recipients(bcc)
    attachments_raw = attachments or []
    _logger.info('save_draft: subject=%r to=%s cc=%s bcc=%s attachments=%d',
                 subject, to, cc, bcc, len(attachments_raw))
    try:
        html_with_cid, inline_atts = _convert_data_images_to_cid(html_body)
        msg = Message(
            account=account,
            folder=account.drafts,
            subject=subject,
            body=HTMLBody(html_with_cid),
            to_recipients=_to_mailboxes(to, account) if to else None,
            cc_recipients=_to_mailboxes(cc, account) if cc else None,
            bcc_recipients=_to_mailboxes(bcc, account) if bcc else None,
        )
        for att in inline_atts:
            msg.attach(att)
        for file_data in attachments_raw:
            try:
                raw = base64.b64decode(file_data['content'])
                msg.attach(FileAttachment(
                    name=file_data['name'],
                    content_type=file_data.get('mime_type', 'application/octet-stream'),
                    content=raw,
                ))
            except Exception as e:
                _logger.warning('draft attachment skipped %s: %s', file_data.get('name'), e)
        msg.save()
        _logger.info('save_draft: success subject=%r', subject)
    except (ValueError, ConnectionError):
        raise
    except Exception as e:
        if _is_mailbox_folders_unavailable(e):
            raise RuntimeError(
                'Для ящика есть только право SendAs: черновики в нём сохранить '
                'нельзя. Выберите свой ящик или отправляйте письмо сразу.')
        _logger.error('save_draft failed: %s: %s', type(e).__name__, e, exc_info=True)
        _wrap_exchange_error(e)


# ─── Отправка встречи ────────────────────────────────────────────────────────

def _meeting_file_attachments(user_attachments: list) -> list:
    """FileAttachment из вложений пользователя; битые пропускаются."""
    result = []
    for file_data in user_attachments:
        try:
            result.append(FileAttachment(
                name=file_data['name'],
                content_type=file_data.get('mime_type', 'application/octet-stream'),
                content=base64.b64decode(file_data['content']),
            ))
        except Exception as e:
            _logger.warning('attachment skipped %s: %s', file_data.get('name'), e)
    return result


def _send_meeting_with_fixed_rtf(account, item, html_with_cid: str, inline_atts: list) -> bool:
    """Отправляет встречу с исправленным RTF для Outlook 2013.

    Встреча сохраняется без рассылки, её RTF переписывается, затем
    приглашения рассылаются обновлением. Если что-то не вышло до рассылки,
    сохранённая встреча удаляется и возвращается False — вызывающий
    отправит встречу обычным способом.
    """
    try:
        item.save(send_meeting_invitations='SendToNone')
    except Exception as e:
        _logger.warning('send_meeting: RTF path unavailable (%s: %s), plain send',
                        type(e).__name__, e)
        return False
    try:
        send_with_fixed_rtf(account, item, html_with_cid, inline_atts)
        return True
    except Exception as e:
        _logger.warning('send_meeting: RTF fix failed (%s: %s), plain send',
                        type(e).__name__, e, exc_info=True)
    try:
        item.delete(send_meeting_cancellations='SendToNone')
    except Exception as e:
        _logger.error('send_meeting: unsent draft not deleted: %s: %s', type(e).__name__, e)
    return False


def exchange_send_meeting(account: 'Account', subject: str, html_body: str,
                          to: list, cc: list = None, bcc: list = None,
                          location: str = '', start_dt: datetime.datetime = None,
                          end_dt: datetime.datetime = None,
                          attachments: list = None,
                          timezone: float = 3.0,
                          request_responses: bool = True) -> None:
    """
    Создаёт встречу через EWS с попыткой встроить inline CID-картинки.

    ``request_responses`` — «Запросить ответы» (``is_response_requested``):
    при False ответы участников организатору не отправляются и предложить
    другое время нельзя (``allow_new_time_proposal``), как в Outlook.
    """
    if not to and not bcc:
        raise ValueError('Не указаны участники')
    if not start_dt or not end_dt:
        raise ValueError('Дата и время обязательны')
    if end_dt <= start_dt:
        raise ValueError('Время окончания должно быть позже начала')

    validate_recipients(to)
    if cc:
        validate_recipients(cc)
    if bcc:
        validate_recipients(bcc)

    user_attachments = attachments or []
    _logger.info('send_meeting: subject=%r to=%s bcc=%s start=%s end=%s attachments=%d',
                 subject, to, bcc, start_dt, end_dt, len(user_attachments))
    try:
        start_ews = _to_ews_datetime(start_dt, timezone)
        end_ews   = _to_ews_datetime(end_dt,   timezone)

        def build_item():
            html_with_cid, inline_atts = _convert_data_images_to_cid(html_body)
            item = CalendarItem(
                account=account,
                folder=account.calendar,
                subject=subject,
                body=HTMLBody(html_with_cid),
                location=location or '',
                start=start_ews,
                end=end_ews,
                required_attendees=_to_attendees(to if to else bcc, account),
                optional_attendees=_to_attendees(cc, account) if cc else None,
                attachments=inline_atts + _meeting_file_attachments(user_attachments),
                is_response_requested=bool(request_responses),
                # Как в Outlook: без запроса ответов нельзя и предложить другое время.
                allow_new_time_proposal=bool(request_responses),
            )
            return item, html_with_cid, inline_atts

        if not _send_meeting_with_fixed_rtf(account, *build_item()):
            # Одним CreateItem: приглашения уходят при создании встречи.
            item, _, _ = build_item()
            item.save(send_meeting_invitations='SendToAllAndSaveCopy')
        _logger.info('send_meeting: success subject=%r', subject)

    except (ValueError, ConnectionError):
        raise
    except Exception as e:
        _logger.error('send_meeting failed: %s: %s',
                      type(e).__name__, e, exc_info=True)
        _wrap_exchange_error(e)