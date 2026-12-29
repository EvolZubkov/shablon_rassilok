/**
 * senderPicker.js — выбор ящика отправителя с поиском для списков «От кого».
 *
 * Когда ящиков много (десятки), обычный выпадающий список неудобен. Пока вариантов
 * больше PICKER_MIN_OPTIONS, поверх <select> показывается поле выбора: нажатие
 * раскрывает под ним поиск и список (в потоке страницы, поэтому окно с прокруткой его
 * не обрезает). Сверху «По умолчанию», затем недавно выбранные, затем остальные:
 * сначала с названием (по названию), потом по адресу. Поиск идёт по названию и адресу.
 *
 * Сам <select> остаётся источником значения и скрыт: весь существующий код, который
 * читает select.value, слушает change или заполняет список заново, работает как раньше.
 * Подпись и список обновляются при изменении options (в том числе подписей с названиями)
 * и после выбора. Если код сам меняет select.value или selectedIndex, вызовите
 * SenderPicker.sync(select): браузер при этом не сообщает ни событий, ни мутаций.
 *
 * SenderPicker.enhance(select) — подключить (повторный вызов безопасен).
 * SenderPicker.sync(select) — обновить подпись после программной смены выбора.
 * SenderPicker.recent.get() / .add(address) — недавно выбранные (localStorage).
 * SenderPicker.logic — чистые функции без DOM.
 */
(function (global) {
    'use strict';

    const PICKER_MIN_OPTIONS = 8;
    const RECENT_KEY = 'pochtelye-recent-senders';
    const RECENT_MAX = 8;
    const EMAIL_RE = /^[^@\s]+@[^@\s]+\.[^@\s]+$/;

    // ─── Недавно выбранные ───────────────────────────────────────────────────

    const recent = {
        get() {
            try {
                const list = JSON.parse(global.localStorage.getItem(RECENT_KEY) || '[]');
                return Array.isArray(list) ? list.filter(a => typeof a === 'string') : [];
            } catch (_) {
                return [];
            }
        },
        add(address) {
            const value = String(address || '').toLowerCase();
            if (!EMAIL_RE.test(value)) return;
            const list = [value, ...recent.get().filter(a => a !== value)].slice(0, RECENT_MAX);
            try { global.localStorage.setItem(RECENT_KEY, JSON.stringify(list)); } catch (_) { /* нет места: не страшно */ }
        },
    };

    // ─── Чистая логика ───────────────────────────────────────────────────────

    /** Название из подписи «Название — адрес» (с учётом префикса и суффикса option). */
    function nameFromLabel(label, address, prefix, suffix) {
        let core = String(label || '');
        if (prefix && core.startsWith(prefix)) core = core.slice(prefix.length);
        if (suffix && core.endsWith(suffix)) core = core.slice(0, core.length - suffix.length);
        const tail = ' — ' + address;
        return address && core !== address && core.endsWith(tail) ? core.slice(0, core.length - tail.length) : '';
    }

    function readItems(select) {
        return Array.from(select.options).map((option, index) => {
            const address = (option.dataset.senderAddress || (EMAIL_RE.test(option.value) ? option.value : '')).toLowerCase();
            return {
                index, value: option.value, label: option.textContent, address,
                name: nameFromLabel(option.textContent, option.dataset.senderAddress || address,
                    option.dataset.labelPrefix, option.dataset.labelSuffix),
            };
        });
    }

    function _compare(a, b) {
        if (!!a.name !== !!b.name) return a.name ? -1 : 1;          // с названием выше, чем без
        if (a.name) return a.name.toLowerCase().localeCompare(b.name.toLowerCase(), 'ru');
        return a.address < b.address ? -1 : (a.address > b.address ? 1 : 0);
    }

    function _matches(item, needle) {
        return !needle || item.label.toLowerCase().includes(needle) || item.value.toLowerCase().includes(needle);
    }

    /**
     * Разделы списка: [{title, items}]. Без запроса: первый вариант, «Недавние», «Все ящики»,
     * служебные варианты (без адреса). С запросом: найденное одним списком.
     */
    function buildGroups(items, recentList, query) {
        const needle = String(query || '').trim().toLowerCase();
        const first = items[0];
        const addresses = items.slice(1).filter(i => i.address);
        const specials = items.slice(1).filter(i => !i.address);
        if (needle) {
            const found = [first, ...addresses].filter(Boolean).filter(i => _matches(i, needle));
            const sorted = found.filter(i => i.index > 0).sort(_compare);
            const head = found.filter(i => i.index === 0);
            return [{ title: '', items: [...head, ...sorted, ...specials.filter(i => _matches(i, needle))] }]
                .filter(g => g.items.length);
        }
        const recentItems = recentList
            .map(address => addresses.find(i => i.address === address))
            .filter(Boolean);
        const rest = addresses.filter(i => !recentItems.includes(i)).sort(_compare);
        return [
            { title: '', items: first ? [first] : [] },
            { title: 'Недавние', items: recentItems },
            { title: recentItems.length ? 'Все ящики' : '', items: rest },
            { title: '', items: specials },
        ].filter(g => g.items.length);
    }

    // ─── Поле ────────────────────────────────────────────────────────────────

    function enhance(select, options) {
        if (!select || select._senderPicker) return select && select._senderPicker;
        const minOptions = (options && options.minOptions) || PICKER_MIN_OPTIONS;
        const doc = select.ownerDocument;
        const win = doc.defaultView;
        const state = { open: false, active: -1, flat: [] };

        const root = doc.createElement('div');
        root.className = 'sp';
        root.innerHTML = '<button type="button" class="sp-btn" aria-haspopup="listbox" aria-expanded="false"></button>' +
            '<div class="sp-menu" hidden>' +
            '<input type="text" class="sp-search" autocomplete="off" placeholder="Поиск по названию или адресу">' +
            '<ul class="sp-list" role="listbox"></ul></div>';
        select.parentNode.insertBefore(root, select);
        const button = root.querySelector('.sp-btn');
        const menu = root.querySelector('.sp-menu');
        const search = root.querySelector('.sp-search');
        const list = root.querySelector('.sp-list');
        button.className = (select.className ? select.className + ' ' : '') + 'sp-btn';

        function selectedLabel() {
            const option = select.options[select.selectedIndex];
            return option ? option.textContent : '';
        }

        function setOpen(open) {
            state.open = open;
            menu.hidden = !open;
            button.setAttribute('aria-expanded', String(open));
            if (open) { search.value = ''; renderList(); search.focus(); }
        }

        function choose(index) {
            const option = select.options[index];
            if (!option) return;
            select.selectedIndex = index;
            if (index > 0 && EMAIL_RE.test(option.value)) recent.add(option.value);
            select.dispatchEvent(new win.Event('change', { bubbles: true }));
            setOpen(false);
            button.focus();
        }

        function setActive(position) {
            state.active = Math.max(0, Math.min(position, state.flat.length - 1));
            list.querySelectorAll('.sp-item').forEach((el, i) => el.classList.toggle('sp-item--active', i === state.active));
            const el = list.querySelectorAll('.sp-item')[state.active];
            if (el && el.scrollIntoView) el.scrollIntoView({ block: 'nearest' });
        }

        function renderList() {
            const groups = buildGroups(readItems(select), recent.get(), search.value);
            list.textContent = '';
            state.flat = [];
            groups.forEach(group => {
                if (group.title) {
                    const title = doc.createElement('li');
                    title.className = 'sp-group';
                    title.textContent = group.title;
                    list.appendChild(title);
                }
                group.items.forEach(item => {
                    const row = doc.createElement('li');
                    row.className = 'sp-item' + (item.index === select.selectedIndex ? ' sp-item--selected' : '');
                    row.setAttribute('role', 'option');
                    row.setAttribute('aria-selected', String(item.index === select.selectedIndex));
                    row.dataset.index = String(item.index);
                    if (item.name && item.address) {
                        const name = doc.createElement('span');
                        name.className = 'sp-name';
                        name.textContent = item.name;
                        const address = doc.createElement('span');
                        address.className = 'sp-addr';
                        address.textContent = item.address;
                        row.append(name, address);
                    } else {
                        row.textContent = item.label;
                    }
                    list.appendChild(row);
                    state.flat.push(item);
                });
            });
            if (!state.flat.length) {
                const empty = doc.createElement('li');
                empty.className = 'sp-empty';
                empty.textContent = 'Ничего не найдено';
                list.appendChild(empty);
            }
            const selectedPos = state.flat.findIndex(i => i.index === select.selectedIndex);
            setActive(search.value ? 0 : Math.max(selectedPos, 0));
        }

        function sync() {
            const many = select.options.length > minOptions;
            root.hidden = !many;
            select.style.display = many ? 'none' : '';
            button.textContent = selectedLabel();
            button.title = selectedLabel();
            if (state.open) renderList();
            if (!many && state.open) setOpen(false);
        }

        button.addEventListener('click', () => setOpen(!state.open));
        search.addEventListener('input', renderList);
        search.addEventListener('keydown', event => {
            if (event.key === 'ArrowDown') { event.preventDefault(); setActive(state.active + 1); }
            else if (event.key === 'ArrowUp') { event.preventDefault(); setActive(state.active - 1); }
            else if (event.key === 'Enter') { event.preventDefault(); if (state.flat[state.active]) choose(state.flat[state.active].index); }
            else if (event.key === 'Escape') { event.preventDefault(); event.stopPropagation(); setOpen(false); button.focus(); }
        });
        list.addEventListener('click', event => {
            const row = event.target.closest('.sp-item');
            if (row) choose(Number(row.dataset.index));
        });
        doc.addEventListener('click', event => {
            if (state.open && !root.contains(event.target)) setOpen(false);
        });
        select.addEventListener('change', sync);

        new win.MutationObserver(sync).observe(select, { childList: true, subtree: true, characterData: true });

        select._senderPicker = { sync, open: () => setOpen(true), close: () => setOpen(false), root };
        sync();
        return select._senderPicker;
    }

    function syncSelect(select) {
        if (select && select._senderPicker) select._senderPicker.sync();
    }

    global.SenderPicker = { enhance, sync: syncSelect, recent, minOptions: PICKER_MIN_OPTIONS,
        logic: { nameFromLabel, readItems, buildGroups } };
})(window);
