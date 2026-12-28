/**
 * errorReport.js — понятные сообщения об ошибках и быстрое обращение в поддержку.
 *
 * ErrorReport.explain(raw, status) — текст для пользователя вместо технического.
 * ErrorReport.show(raw, {status, context}) — красное уведомление с кнопкой
 *   «Сообщить о проблеме»: копирует текст ошибки, сохраняет последние 100 строк
 *   журнала в «Загрузки» и открывает окно с контактами поддержки.
 */
(function (global) {
    'use strict';

    const SUPPORT_CONTACT = 'zubkov.evgeniy@rt.ru';
    const REPORT_DURATION = 15000;

    /** Первое совпавшее правило задаёт текст; порядок важен. */
    const RULES = [
        {
            test: /kerberos|gssapi|kinit/i,
            message: 'Нет действующего билета Kerberos. Перезайдите в учётную запись ' +
                'Windows (или выполните kinit) и повторите.',
        },
        {
            test: /неверный логин или пароль|unauthorized|authenticationfailed|accessdenied|ошибка авторизации/i,
            message: 'Не удалось войти в Exchange. Скорее всего, пароль устарел или был ' +
                'изменён: обновите его в настройках подключения и повторите.',
        },
        {
            test: /не найден на сервере exchange|nonexistentmailbox/i,
            message: 'Почтовый ящик не найден. Проверьте адрес отправителя.',
        },
        {
            test: /ssl|tls|сертификат|certificate/i,
            message: 'Не удалось установить защищённое соединение с Exchange. Проверьте ' +
                'дату и время на компьютере и подключение к сети компании (VPN).',
        },
        {
            test: /недоступен|превышено время|timeout|timed out|connection|не удалось разрешить имя|нет связи/i,
            message: 'Нет связи с сервером Exchange. Проверьте подключение к сети или VPN ' +
                'и повторите.',
        },
    ];

    const AUTH_STATUS_MESSAGE = RULES[1].message;
    const GENERIC_MESSAGE = 'Не удалось выполнить действие. Нажмите «Сообщить о проблеме» — ' +
        'мы разберёмся.';

    /** Текст похож на техническую ошибку, а не на сообщение для человека. */
    function looksTechnical(text) {
        return !/[А-Яа-яЁё]/.test(text) ||
            /Exception|Traceback|Error \[|\w+Error\b|Внутренняя ошибка|\bHTTP \d{3}\b|0x[0-9a-f]+/i.test(text);
    }

    /**
     * @param {string} raw    - сообщение, которое пришло с сервера или из исключения.
     * @param {number} [status] - HTTP-статус ответа, если есть.
     * @returns {string} текст для пользователя.
     */
    function explain(raw, status) {
        const text = String(raw || '').trim();
        const rule = RULES.find((item) => item.test.test(text));
        if (rule) return rule.message;
        if (status === 401) return AUTH_STATUS_MESSAGE;
        if (!text || looksTechnical(text)) return GENERIC_MESSAGE;
        return text;
    }

    function buildReportText(raw, context) {
        const lines = [`Ошибка: ${String(raw || 'без текста')}`];
        if (context) lines.push(`Действие: ${context}`);
        lines.push(`Время: ${new Date().toLocaleString('ru-RU')}`);
        return lines.join('\n');
    }

    async function copyText(text) {
        try {
            await navigator.clipboard.writeText(text);
            return true;
        } catch (_) {
            // Резервный путь для окон без доступа к буферу через Clipboard API.
            const area = document.createElement('textarea');
            area.value = text;
            area.style.cssText = 'position:fixed;left:-9999px;top:0;opacity:0;';
            // Пока открыт модальный <dialog>, остальная страница инертна: поле создаём внутри него.
            const host = document.querySelector('dialog[open]') || document.body;
            host.appendChild(area);
            area.select();
            let copied = false;
            try { copied = document.execCommand('copy'); } catch (__) { copied = false; }
            area.remove();
            return copied;
        }
    }

    /** @returns {Promise<string|null>} путь к сохранённому файлу или null. */
    async function exportLog() {
        try {
            const response = await fetch('/api/support/log-export', { method: 'POST' });
            const data = await response.json();
            return data.success ? data.path : null;
        } catch (_) {
            return null;
        }
    }

    function openMail(reportText) {
        const subject = encodeURIComponent('Почтелье: ошибка');
        const body = encodeURIComponent(
            `${reportText}\n\nФайл с журналом приложите к письму.`);
        const link = document.createElement('a');
        link.href = `mailto:${SUPPORT_CONTACT}?subject=${subject}&body=${body}`;
        document.body.appendChild(link);
        link.click();
        link.remove();
    }

    const ICON_OK = '<svg width="16" height="16" viewBox="0 0 24 24" fill="none" ' +
        'stroke="currentColor" stroke-width="2.5" stroke-linecap="round" ' +
        'stroke-linejoin="round"><polyline points="20 6 9 17 4 12"/></svg>';
    const ICON_WARN = '<svg width="16" height="16" viewBox="0 0 24 24" fill="none" ' +
        'stroke="currentColor" stroke-width="2.5" stroke-linecap="round" ' +
        'stroke-linejoin="round"><line x1="12" y1="8" x2="12" y2="13"/>' +
        '<circle cx="12" cy="17" r="0.5"/></svg>';

    /** Строка списка: значок результата и текст; path — путь к файлу под текстом. */
    function buildStep({ ok, text, path }) {
        const item = document.createElement('li');
        item.className = 'support-step' + (ok ? '' : ' support-step--warn');
        const icon = document.createElement('span');
        icon.className = 'support-step__icon';
        icon.innerHTML = ok ? ICON_OK : ICON_WARN;
        const body = document.createElement('div');
        body.className = 'support-step__body';
        const label = document.createElement('div');
        label.textContent = text;
        body.appendChild(label);
        if (path) {
            const code = document.createElement('code');
            code.className = 'support-step__path';
            code.textContent = path;
            body.appendChild(code);
        }
        item.append(icon, body);
        return item;
    }

    /** Окно с итогами сбора данных и способами связаться с поддержкой. */
    function openSupportDialog({ reportText, copied, logPath }) {
        const dlg = document.createElement('dialog');
        dlg.className = 'app-dialog support-dialog';

        const title = document.createElement('h3');
        title.className = 'app-dialog__title';
        title.textContent = 'Обращение в поддержку';

        const lead = document.createElement('p');
        lead.className = 'support-dialog__lead';
        lead.textContent = 'Данные об ошибке собраны. Осталось отправить их разработчикам.';

        const steps = document.createElement('ul');
        steps.className = 'support-steps';
        steps.append(
            buildStep({ ok: copied, text: copied
                ? 'Текст ошибки скопирован в буфер обмена'
                : 'Текст ошибки скопировать не удалось, он будет в письме' }),
            buildStep({ ok: !!logPath, text: logPath
                ? 'Последние 100 строк журнала сохранены в файл'
                : 'Файл журнала сохранить не удалось', path: logPath }),
        );

        const contact = document.createElement('div');
        contact.className = 'support-contact';
        const contactLabel = document.createElement('span');
        contactLabel.className = 'support-contact__label';
        contactLabel.textContent = 'Почта и YuChat';
        const contactValue = document.createElement('span');
        contactValue.className = 'support-contact__value';
        contactValue.textContent = SUPPORT_CONTACT;
        contact.append(contactLabel, contactValue);

        const hint = document.createElement('p');
        hint.className = 'support-dialog__hint';
        hint.textContent = 'Приложите файл журнала к письму или сообщению.';

        const actions = document.createElement('div');
        actions.className = 'app-dialog__actions';
        const close = () => { dlg.close(); dlg.remove(); };
        const addButton = (label, onClick, modifier = '') => {
            const btn = document.createElement('button');
            btn.type = 'button';
            btn.className = `app-dialog__btn ${modifier}`.trim();
            btn.textContent = label;
            btn.addEventListener('click', onClick);
            actions.appendChild(btn);
        };
        addButton('Закрыть', close);
        addButton('Скопировать адрес', async () => {
            const ok = await copyText(SUPPORT_CONTACT);
            if (ok) global.Toast?.success('Адрес скопирован: найдите его в YuChat');
        });
        // Сначала закрываем диалог, затем открываем почтовый клиент.
        addButton('Написать письмо', () => { close(); openMail(reportText); },
            'app-dialog__btn--primary');

        dlg.append(title, lead, steps, contact, hint, actions);
        dlg.addEventListener('cancel', (event) => { event.preventDefault(); close(); });
        document.body.appendChild(dlg);
        dlg.showModal();
    }

    async function reportProblem(reportText) {
        const copied = await copyText(reportText);
        const logPath = await exportLog();
        openSupportDialog({ reportText, copied, logPath });
    }

    /**
     * Показать ошибку понятным текстом и кнопкой «Сообщить о проблеме».
     * @param {string} raw
     * @param {{status?: number, context?: string, support?: boolean}} [options]
     *   support: false — ошибка не требует поддержки (например, неверный пароль),
     *   кнопка «Сообщить о проблеме» не показывается.
     */
    function show(raw, options = {}) {
        const message = explain(raw, options.status);
        if (options.support === false) {
            global.Toast.error(message, REPORT_DURATION);
            return;
        }
        const reportText = buildReportText(raw, options.context);
        global.Toast.error(message, REPORT_DURATION, {
            actions: [{ label: 'Сообщить о проблеме', onClick: () => reportProblem(reportText) }],
        });
    }

    global.ErrorReport = { explain, show, SUPPORT_CONTACT };
})(window);
