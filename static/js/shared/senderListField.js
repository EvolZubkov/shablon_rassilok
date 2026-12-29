/**
 * senderListField.js — поле «Дополнительные ящики» в настройках: одно поле ввода, а
 * добавленные ящики лежат в раскрывающемся списке с поиском.
 *
 * - Добавление: Enter, запятая, «;» или кнопка «Добавить». Вставка списка адресов
 *   (через запятую, пробел, с новой строки) добавляет их все и показывает итог.
 * - Файл: кнопка «Файл» или перетаскивание на поле (.txt, .csv, .xlsx, .xls, .ods):
 *   из файла берутся все адреса электронной почты.
 * - Уже добавленный ящик при вводе подсвечивается: в поле, в списке и текстом.
 * - Названия из адресной книги Exchange (SenderNames) показываются рядом с адресом.
 * - Хранение: скрытое поле ``hiddenInput`` со значением «a@rt.ru, b@rt.ru» и событие
 *   ``input`` при изменении пользователем, поэтому остальной код формы не меняется.
 *
 * SenderListField.mount(container, {hiddenInput, getPrimary, withNames}) → {set, get, refreshNames}
 * SenderListField.logic — чистые функции без DOM (разбор, проверки, поиск).
 */
(function (global) {
    'use strict';

    const MAX_ADDRESSES = 300;
    const EMAIL_RE = /^[^@\s]+@[^@\s]+\.[^@\s]+$/;
    const FOUND_EMAIL_RE = /[^\s,;<>"'()[\]]+@[^\s,;<>"'()[\]]+\.[^\s,;<>"'()[\]]+/g;
    const ANGLE_EMAIL_RE = /<([^<>\s]+@[^<>\s]+)>/g;
    const TEXT_FILE_RE = /\.(txt|csv|tsv|eml)$/i;
    const INVALID_SHOWN = 3;
    const CLEAR_CONFIRM_MS = 3000;

    // ─── Чистая логика ───────────────────────────────────────────────────────

    function isValidAddress(address) {
        return EMAIL_RE.test(address);
    }

    /** Список адресов: нижний регистр, без пробелов, дублей, пустых и неадресов. */
    function normalizeList(list) {
        const result = [];
        (list || []).forEach(item => {
            const address = String(item || '').trim().toLowerCase();
            if (isValidAddress(address) && !result.includes(address)) result.push(address);
        });
        return result.slice(0, MAX_ADDRESSES);
    }

    /** Части введённого текста: «Имя <a@rt.ru>» даёт адрес из скобок, остальное делится по , ; и пробелам. */
    function parseTokens(text) {
        const source = String(text || '');
        const angled = Array.from(source.matchAll(ANGLE_EMAIL_RE), m => m[1]);
        if (angled.length) return angled;
        return source.split(/[\s,;]+/).map(t => t.replace(/^[<"']+|[>"']+$/g, '')).filter(Boolean);
    }

    /** Все адреса почты из произвольного текста (для файлов). */
    function extractEmails(text) {
        return (String(text || '').match(FOUND_EMAIL_RE) || []).filter(isValidAddress);
    }

    /**
     * Добавляет адреса из текста к списку.
     * @returns {{list: string[], added: string[], duplicates: string[], invalid: string[],
     *            primary: string[], overflow: number}}
     */
    function addMany(existing, text, options) {
        const primary = String((options && options.primary) || '').trim().toLowerCase();
        const max = (options && options.max) || MAX_ADDRESSES;
        const list = normalizeList(existing);
        const outcome = { list, added: [], duplicates: [], invalid: [], primary: [], overflow: 0 };
        const seen = new Set(list);
        parseTokens(text).forEach(token => {
            const address = token.toLowerCase();
            if (!isValidAddress(address)) outcome.invalid.push(token);
            else if (address === primary) outcome.primary.push(address);
            else if (seen.has(address)) outcome.duplicates.push(address);
            else if (list.length >= max) outcome.overflow += 1;
            else { list.push(address); seen.add(address); outcome.added.push(address); }
        });
        return outcome;
    }

    /** Что про введённый текст говорит поле до нажатия «Добавить». */
    function classifyTyped(text, existing, primary) {
        const tokens = parseTokens(text);
        if (tokens.length !== 1) return 'ok';
        const address = tokens[0].toLowerCase();
        if (!isValidAddress(address)) return 'ok';
        if (address === String(primary || '').trim().toLowerCase()) return 'primary';
        return normalizeList(existing).includes(address) ? 'duplicate' : 'ok';
    }

    function _compare(a, b, names) {
        const nameA = (names && names[a]) || '', nameB = (names && names[b]) || '';
        if (!!nameA !== !!nameB) return nameA ? -1 : 1;          // с названием выше, чем без
        if (nameA) return nameA.toLowerCase().localeCompare(nameB.toLowerCase(), 'ru');
        return a < b ? -1 : (a > b ? 1 : 0);                      // без названия: по адресу, не зависит от локали
    }

    /** Список для показа: сначала с названием (по названию), затем по адресу; поиск по обоим. */
    function visibleList(list, names, query) {
        const needle = String(query || '').trim().toLowerCase();
        return list
            .filter(address => !needle || address.includes(needle)
                || ((names && names[address]) || '').toLowerCase().includes(needle))
            .sort((a, b) => _compare(a, b, names));
    }

    function summarize(outcome) {
        const parts = [];
        if (outcome.added.length) parts.push('Добавлено: ' + outcome.added.length);
        if (outcome.duplicates.length) parts.push('уже были: ' + outcome.duplicates.length);
        if (outcome.primary.length) parts.push('основной ящик пропущен');
        if (outcome.invalid.length) {
            const shown = outcome.invalid.slice(0, INVALID_SHOWN).join(', ');
            const rest = outcome.invalid.length - INVALID_SHOWN;
            parts.push('некорректных: ' + outcome.invalid.length + ' (' + shown + (rest > 0 ? ' и ещё ' + rest : '') + ')');
        }
        if (outcome.overflow) parts.push('не поместилось (максимум ' + MAX_ADDRESSES + '): ' + outcome.overflow);
        const bad = outcome.invalid.length || outcome.overflow;
        const text = parts.length ? parts.join(', ') : 'Адресов не найдено';
        return { text: text.charAt(0).toUpperCase() + text.slice(1),
                 type: bad || !outcome.added.length ? 'warn' : 'ok' };
    }

    // ─── Поле ────────────────────────────────────────────────────────────────

    const TEMPLATE = '' +
        '<div class="sl-add">' +
        '<input type="text" class="exc-input sl-input" autocomplete="off" ' +
        'placeholder="name@rt.ru — или вставьте список адресов">' +
        '<button type="button" class="sl-btn sl-btn--add">Добавить</button>' +
        '<button type="button" class="sl-btn sl-btn--file" title="Загрузить адреса из файла: .txt, .csv, .xlsx, .ods">Файл</button>' +
        '<input type="file" class="sl-file" accept=".txt,.csv,.tsv,.eml,.xlsx,.xls,.ods" hidden>' +
        '</div>' +
        '<div class="sl-msg" role="status"></div>' +
        '<button type="button" class="sl-toggle" aria-expanded="false">' +
        'Добавлено: <span class="sl-count">0</span> <span class="sl-caret">▾</span></button>' +
        '<div class="sl-panel" hidden>' +
        '<div class="sl-tools">' +
        '<input type="text" class="exc-input sl-search" autocomplete="off" placeholder="Поиск по названию или адресу">' +
        '<button type="button" class="sl-btn sl-btn--ghost sl-refresh" title="Заново узнать названия ящиков в Exchange">Обновить названия</button>' +
        '<button type="button" class="sl-btn sl-btn--ghost sl-clear">Очистить всё</button>' +
        '</div>' +
        '<ul class="sl-list"></ul>' +
        '</div>';

    function mount(container, options) {
        const hidden = options.hiddenInput;
        const getPrimary = options.getPrimary || (() => '');
        const withNames = options.withNames !== false && !!global.SenderNames;
        const state = { list: [], names: {}, query: '', hit: '', clearArmed: false };

        container.classList.add('sl-field');
        container.innerHTML = TEMPLATE;
        const q = selector => container.querySelector(selector);
        const input = q('.sl-input'), addBtn = q('.sl-btn--add'), fileInput = q('.sl-file');
        const msg = q('.sl-msg'), toggle = q('.sl-toggle'), panel = q('.sl-panel');
        const search = q('.sl-search'), listEl = q('.sl-list'), clearBtn = q('.sl-clear');
        const refreshBtn = q('.sl-refresh');
        if (!withNames) refreshBtn.hidden = true;

        function showMessage(text, type) {
            msg.textContent = text || '';
            msg.className = 'sl-msg' + (text ? ' sl-msg--' + (type || 'ok') : '');
        }

        function setPanelOpen(open) {
            panel.hidden = !open;
            toggle.setAttribute('aria-expanded', String(open));
            toggle.classList.toggle('sl-toggle--open', open);
        }

        function sync(notify) {
            hidden.value = state.list.join(', ');
            if (notify) hidden.dispatchEvent(new global.Event('input', { bubbles: true }));
        }

        function renderRow(address) {
            const row = document.createElement('li');
            row.className = 'sl-row' + (address === state.hit ? ' sl-row--hit' : '');
            row.dataset.address = address;
            const name = state.names[address];
            if (name) {
                const nameEl = document.createElement('span');
                nameEl.className = 'sl-name';
                nameEl.textContent = name;
                row.appendChild(nameEl);
            }
            const addrEl = document.createElement('span');
            addrEl.className = 'sl-addr';
            addrEl.textContent = address;
            row.appendChild(addrEl);
            const remove = document.createElement('button');
            remove.type = 'button';
            remove.className = 'sl-remove';
            remove.textContent = '✕';
            remove.title = 'Убрать ' + address;
            remove.setAttribute('aria-label', 'Убрать ' + address);
            row.appendChild(remove);
            return row;
        }

        function render() {
            q('.sl-count').textContent = String(state.list.length);
            toggle.disabled = !state.list.length;
            clearBtn.hidden = !state.list.length;
            listEl.textContent = '';
            const rows = visibleList(state.list, state.names, state.query);
            rows.forEach(address => listEl.appendChild(renderRow(address)));
            if (!rows.length && state.list.length) {
                const empty = document.createElement('li');
                empty.className = 'sl-empty';
                empty.textContent = 'Ничего не найдено';
                listEl.appendChild(empty);
            }
            if (!state.list.length) setPanelOpen(false);
        }

        function recheck() {
            const kind = classifyTyped(input.value, state.list, getPrimary());
            const text = String(input.value || '').trim().toLowerCase();
            state.hit = kind === 'duplicate' ? text : '';
            input.classList.toggle('sl-input--warn', kind !== 'ok');
            addBtn.disabled = kind !== 'ok' || !input.value.trim();
            if (kind === 'duplicate') showMessage('Этот ящик уже добавлен', 'warn');
            else if (kind === 'primary') showMessage('Это основной ящик, добавлять не нужно', 'warn');
            else showMessage('');
            render();
            if (state.hit) {
                setPanelOpen(true);
                const row = listEl.querySelector('.sl-row--hit');
                if (row && row.scrollIntoView) row.scrollIntoView({ block: 'nearest' });
            }
        }

        function addText(text) {
            const outcome = addMany(state.list, text, { primary: getPrimary() });
            state.list = outcome.list;
            const summary = summarize(outcome);
            state.hit = '';
            input.value = '';
            input.classList.remove('sl-input--warn');
            addBtn.disabled = true;
            showMessage(summary.text, summary.type);
            if (outcome.added.length) {
                sync(true);
                if (outcome.added.length > 1) setPanelOpen(true);
            }
            render();
            if (outcome.added.length && withNames) watchNames();
        }

        function watchNames() {
            const token = {};
            state.watchToken = token;
            global.SenderNames.watch(names => { state.names = names; render(); },
                () => state.watchToken === token);
        }

        async function readFile(file) {
            if (TEXT_FILE_RE.test(file.name) || /^text\//.test(file.type || '')) {
                return new Promise((resolve, reject) => {
                    const reader = new global.FileReader();
                    reader.onload = () => resolve(String(reader.result || ''));
                    reader.onerror = () => reject(new Error('не удалось прочитать файл'));
                    reader.readAsText(file);
                });
            }
            const body = new global.FormData();
            body.append('file', file);
            const response = await global.fetch('/api/bulk/parse', { method: 'POST', body });
            const data = await response.json();
            if (!response.ok) throw new Error(data.error || 'HTTP ' + response.status);
            const cells = [].concat(data.headers || []);
            (data.rows || []).forEach(row => cells.push.apply(cells, Object.values(row)));
            return cells.join('\n');
        }

        async function importFile(file) {
            try {
                const emails = extractEmails(await readFile(file));
                if (!emails.length) { showMessage('В файле не найдено адресов', 'warn'); return; }
                addText(emails.join(','));
            } catch (error) {
                showMessage('Не удалось прочитать файл: ' + error.message, 'warn');
            }
        }

        input.addEventListener('input', () => {
            // Запятая или «;» в конце завершают адрес, как Enter.
            if (/[,;]\s*$/.test(input.value) && parseTokens(input.value).length) { addText(input.value); return; }
            recheck();
        });
        input.addEventListener('keydown', event => {
            if (event.key === 'Enter') { event.preventDefault(); if (!addBtn.disabled) addText(input.value); }
        });
        input.addEventListener('paste', event => {
            const text = (event.clipboardData && event.clipboardData.getData('text')) || '';
            if (parseTokens(text).length < 2) return;
            event.preventDefault();
            addText(text);
        });
        addBtn.addEventListener('click', () => addText(input.value));
        q('.sl-btn--file').addEventListener('click', () => fileInput.click());
        fileInput.addEventListener('change', () => {
            if (fileInput.files[0]) importFile(fileInput.files[0]);
            fileInput.value = '';
        });
        toggle.addEventListener('click', () => setPanelOpen(panel.hidden));
        search.addEventListener('input', () => { state.query = search.value; render(); });
        listEl.addEventListener('click', event => {
            const button = event.target.closest('.sl-remove');
            if (!button) return;
            const address = button.closest('.sl-row').dataset.address;
            state.list = state.list.filter(item => item !== address);
            sync(true);
            recheck();
        });
        clearBtn.addEventListener('click', () => {
            if (!state.clearArmed) {
                state.clearArmed = true;
                clearBtn.textContent = 'Точно очистить?';
                clearBtn.classList.add('sl-btn--danger');
                global.setTimeout(() => {
                    state.clearArmed = false;
                    clearBtn.textContent = 'Очистить всё';
                    clearBtn.classList.remove('sl-btn--danger');
                }, CLEAR_CONFIRM_MS);
                return;
            }
            state.clearArmed = false;
            clearBtn.textContent = 'Очистить всё';
            clearBtn.classList.remove('sl-btn--danger');
            state.list = [];
            sync(true);
            showMessage('Список очищен', 'ok');
            render();
        });
        refreshBtn.addEventListener('click', () => {
            showMessage('Названия обновляются…', 'ok');
            global.SenderNames.forceRefresh().then(first => {
                state.names = first.names;
                render();
                watchNames();
            });
        });
        ['dragenter', 'dragover'].forEach(name => container.addEventListener(name, event => {
            if (!event.dataTransfer || !Array.from(event.dataTransfer.items || []).some(i => i.kind === 'file')) return;
            event.preventDefault();
            container.classList.add('sl-field--over');
        }));
        container.addEventListener('dragleave', event => {
            if (!container.contains(event.relatedTarget)) container.classList.remove('sl-field--over');
        });
        container.addEventListener('drop', event => {
            container.classList.remove('sl-field--over');
            const file = event.dataTransfer && event.dataTransfer.files[0];
            if (!file) return;
            event.preventDefault();
            importFile(file);
        });

        render();
        recheck();
        return {
            /** Загрузить список из настроек (без события изменения). */
            set(list) {
                state.list = normalizeList(list);
                state.hit = '';
                input.value = '';
                showMessage('');
                sync(false);
                recheck();
                if (withNames && state.list.length) watchNames();
            },
            get() { return state.list.slice(); },
            /** После сохранения настроек: подтянуть названия новых ящиков. */
            refreshNames() { if (withNames) watchNames(); },
            recheck,
        };
    }

    global.SenderListField = {
        mount, normalizeList, MAX_ADDRESSES,
        logic: { isValidAddress, normalizeList, parseTokens, extractEmails, addMany, classifyTyped, visibleList, summarize },
    };
})(window);
