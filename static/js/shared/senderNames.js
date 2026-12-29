/**
 * senderNames.js — названия ящиков отправителя в списках «От кого».
 *
 * Адрес вроде aas@nw.rt.ru мало что говорит, особенно когда ящиков много и они
 * похожи. Названия берутся из адресной книги Exchange и показываются рядом с
 * адресом: «Отчеты Робот — education.bti@rt.ru». Отправка идёт по адресу, название
 * только подпись.
 *
 * Сервер хранит названия в credentials.json и отдаёт их мгновенно
 * (GET /api/exchange/sender-names). Новые и устаревшие адреса он определяет в фоне
 * (около 100 мс на адрес), пока идёт работа, ответ содержит running: true, и список
 * обновляется по мере прихода названий. Нет названия — виден один адрес.
 *
 * SenderNames.mark(option, address, prefix, suffix) — запомнить адрес в <option>.
 * SenderNames.label(address, names, prefix, suffix) — текст подписи.
 * SenderNames.fetchNames() — {names, running, pending}, без исключений.
 * SenderNames.watch(onNames, isCurrent) — вызывать onNames(names), пока сервер определяет
 *   названия; isCurrent() == false отменяет опрос.
 * SenderNames.refreshSelect(select) — подписать отмеченные <option> и дождаться конца
 *   фонового определения.
 * SenderNames.forceRefresh() — «Обновить названия»: перепроверить все.
 */
(function (global) {
    'use strict';

    const ENDPOINT = '/api/exchange/sender-names';
    const MAX_POLLS = 300;
    const api = { pollMs: 1000 };

    function label(address, names, prefix, suffix) {
        const name = names && names[String(address).toLowerCase()];
        const text = name && name !== address ? name + ' — ' + address : address;
        return (prefix || '') + text + (suffix || '');
    }

    function mark(option, address, prefix, suffix) {
        option.dataset.senderAddress = address;
        option.dataset.labelPrefix = prefix || '';
        option.dataset.labelSuffix = suffix || '';
        return option;
    }

    const EMPTY = { names: {}, running: false, pending: 0 };

    async function _request(url, options) {
        try {
            const response = await global.fetch(url, options);
            const data = await response.json();
            return {
                names: (data && data.names) || {},
                running: !!(data && data.running),
                pending: (data && data.pending) || 0,
            };
        } catch (_) {
            return EMPTY;
        }
    }

    function fetchNames() {
        return _request(ENDPOINT);
    }

    function forceRefresh() {
        return _request(ENDPOINT + '/refresh', { method: 'POST' });
    }

    function _apply(select, names) {
        Array.from(select.options).forEach(option => {
            if (!option.dataset.senderAddress) return;
            option.textContent = label(option.dataset.senderAddress, names,
                option.dataset.labelPrefix, option.dataset.labelSuffix);
        });
    }

    function _hasMarked(select) {
        return Array.from(select.options).some(o => o.dataset.senderAddress);
    }

    async function watch(onNames, isCurrent) {
        for (let i = 0; i < MAX_POLLS; i += 1) {
            const state = await fetchNames();
            if (isCurrent && !isCurrent()) return;           // запущен более новый опрос
            onNames(state.names, state);
            if (!state.running) return;
            await new Promise(resolve => setTimeout(resolve, api.pollMs));
        }
    }

    async function refreshSelect(select) {
        if (!select || !_hasMarked(select)) return;
        const token = {};
        select._senderNamesPoll = token;                     // список перезаполнен: работает новый опрос
        await watch(names => _apply(select, names), () => select._senderNamesPoll === token);
    }

    Object.assign(api, { label, mark, fetchNames, forceRefresh, watch, refreshSelect });
    global.SenderNames = api;
})(window);
