/**
 * tests/senderListField.test.js
 *
 * static/js/shared/senderListField.js: поле «Дополнительные ящики» в настройках.
 */

const { JSDOM } = require('jsdom')
const fs = require('fs')

let window, document, SenderListField, senderNames

function load() {
    const dom = new JSDOM('<!DOCTYPE html><body></body>', { url: 'http://localhost' })
    window = dom.window
    document = window.document
    senderNames = { watch: vi.fn(async () => {}), forceRefresh: vi.fn(async () => ({ names: { 'a@rt.ru': 'Имя' } })) }
    window.SenderNames = senderNames
    global.window = window
    global.document = document
    new Function('window', fs.readFileSync('./static/js/shared/senderListField.js', 'utf-8'))(window)
    SenderListField = window.SenderListField
}

function build(options = {}) {
    const container = document.createElement('div')
    const hidden = document.createElement('input')
    hidden.type = 'hidden'
    document.body.append(container, hidden)
    const events = []
    hidden.addEventListener('input', () => events.push(hidden.value))
    const field = SenderListField.mount(container, {
        hiddenInput: hidden, getPrimary: () => options.primary || '', withNames: options.withNames,
    })
    const q = s => container.querySelector(s)
    const type = text => { q('.sl-input').value = text; q('.sl-input').dispatchEvent(new window.Event('input', { bubbles: true })) }
    const rows = () => Array.from(container.querySelectorAll('.sl-row')).map(r => r.dataset.address)
    return { field, container, hidden, events, q, type, rows }
}

beforeEach(load)

describe('logic.parseTokens', () => {
    it('splits by comma, semicolon, spaces and new lines', () => {
        expect(SenderListField.logic.parseTokens('a@rt.ru, b@rt.ru;c@rt.ru\nd@rt.ru  e@rt.ru'))
            .toEqual(['a@rt.ru', 'b@rt.ru', 'c@rt.ru', 'd@rt.ru', 'e@rt.ru'])
    })

    it('takes the address from angle brackets and ignores the name', () => {
        expect(SenderListField.logic.parseTokens('Иванов Иван <ivanov@rt.ru>, Петров <petrov@rt.ru>'))
            .toEqual(['ivanov@rt.ru', 'petrov@rt.ru'])
    })
})

describe('logic.extractEmails', () => {
    it('finds addresses in arbitrary text and table cells', () => {
        const text = 'ФИО\tПочта\nИванов\tivanov@rt.ru\nПетров (petrov@rt.ru); без адреса'
        expect(SenderListField.logic.extractEmails(text)).toEqual(['ivanov@rt.ru', 'petrov@rt.ru'])
    })
})

describe('logic.addMany', () => {
    it('adds new addresses in lower case and reports the rest', () => {
        const outcome = window.SenderListField.logic.addMany(['a@rt.ru'], 'A@rt.ru, b@RT.ru, bad, main@rt.ru, c@rt.ru',
            { primary: 'main@rt.ru' })
        expect(outcome.list).toEqual(['a@rt.ru', 'b@rt.ru', 'c@rt.ru'])
        expect(outcome.added).toEqual(['b@rt.ru', 'c@rt.ru'])
        expect(outcome.duplicates).toEqual(['a@rt.ru'])
        expect(outcome.invalid).toEqual(['bad'])
        expect(outcome.primary).toEqual(['main@rt.ru'])
    })

    it('does not exceed the maximum and counts what did not fit', () => {
        const outcome = window.SenderListField.logic.addMany(['a@rt.ru'], 'b@rt.ru, c@rt.ru, d@rt.ru', { max: 2 })
        expect(outcome.list).toEqual(['a@rt.ru', 'b@rt.ru'])
        expect(outcome.overflow).toBe(2)
    })

    it('removes duplicates inside one pasted text', () => {
        const outcome = window.SenderListField.logic.addMany([], 'a@rt.ru, A@rt.ru, a@rt.ru')
        expect(outcome.added).toEqual(['a@rt.ru'])
        expect(outcome.duplicates).toEqual(['a@rt.ru', 'a@rt.ru'])
    })
})

describe('logic.normalizeList', () => {
    it('lowercases, trims, drops duplicates and non-addresses', () => {
        expect(SenderListField.normalizeList([' A@rt.ru ', 'a@rt.ru', 'мусор', '', null, 'b@rt.ru']))
            .toEqual(['a@rt.ru', 'b@rt.ru'])
    })
})

describe('logic.classifyTyped', () => {
    it('flags an existing address ignoring case and spaces', () => {
        expect(window.SenderListField.logic.classifyTyped(' A@rt.ru ', ['a@rt.ru'], '')).toBe('duplicate')
    })

    it('flags the primary mailbox', () => {
        expect(window.SenderListField.logic.classifyTyped('main@rt.ru', [], 'MAIN@rt.ru')).toBe('primary')
    })

    it('is quiet for a new address, a partial address and a list', () => {
        const c = window.SenderListField.logic.classifyTyped
        expect(c('new@rt.ru', ['a@rt.ru'], '')).toBe('ok')
        expect(c('a@r', ['a@rt.ru'], '')).toBe('ok')
        expect(c('a@rt.ru, b@rt.ru', ['a@rt.ru'], '')).toBe('ok')
    })
})

describe('logic.visibleList', () => {
    it('puts named mailboxes first by name, then the rest by address, and searches both', () => {
        const names = { 'z@rt.ru': 'Андреев', 'a@rt.ru': 'Яковлев' }
        const list = ['m@rt.ru', 'a@rt.ru', 'k@rt.ru', 'z@rt.ru']
        expect(SenderListField.logic.visibleList(list, names, ''))
            .toEqual(['z@rt.ru', 'a@rt.ru', 'k@rt.ru', 'm@rt.ru'])
        expect(SenderListField.logic.visibleList(list, names, 'андр')).toEqual(['z@rt.ru'])
        expect(SenderListField.logic.visibleList(list, names, 'M@')).toEqual(['m@rt.ru'])
    })
})

describe('field: adding', () => {
    it('adds an address with the button and updates the hidden field and the event', () => {
        const ui = build()
        ui.type('A@rt.ru')
        ui.q('.sl-btn--add').click()
        expect(ui.hidden.value).toBe('a@rt.ru')
        expect(ui.events).toEqual(['a@rt.ru'])
        expect(ui.q('.sl-input').value).toBe('')
        expect(ui.q('.sl-count').textContent).toBe('1')
    })

    it('adds on Enter and on a trailing comma', () => {
        const ui = build()
        ui.type('a@rt.ru')
        ui.q('.sl-input').dispatchEvent(new window.KeyboardEvent('keydown', { key: 'Enter', bubbles: true }))
        ui.type('b@rt.ru,')
        expect(ui.hidden.value).toBe('a@rt.ru, b@rt.ru')
    })

    it('keeps the button disabled for empty input', () => {
        const ui = build()
        expect(ui.q('.sl-btn--add').disabled).toBe(true)
        ui.type('a@rt.ru')
        expect(ui.q('.sl-btn--add').disabled).toBe(false)
    })

    it('adds many pasted addresses at once and reports the result', () => {
        const ui = build({ primary: 'main@rt.ru' })
        ui.field.set(['a@rt.ru'])
        const paste = new window.Event('paste', { bubbles: true, cancelable: true })
        paste.clipboardData = { getData: () => 'a@rt.ru, b@rt.ru\nc@rt.ru; плохой; main@rt.ru' }
        ui.q('.sl-input').dispatchEvent(paste)
        expect(paste.defaultPrevented).toBe(true)
        expect(ui.field.get()).toEqual(['a@rt.ru', 'b@rt.ru', 'c@rt.ru'])
        expect(ui.q('.sl-msg').textContent).toMatch(/Добавлено: 2/)
        expect(ui.q('.sl-msg').textContent).toMatch(/уже были: 1/)
        expect(ui.q('.sl-msg').textContent).toMatch(/некорректных: 1 \(плохой\)/)
        expect(ui.q('.sl-panel').hidden).toBe(false)
    })

    it('does not intercept pasting a single address', () => {
        const ui = build()
        const paste = new window.Event('paste', { bubbles: true, cancelable: true })
        paste.clipboardData = { getData: () => 'a@rt.ru' }
        ui.q('.sl-input').dispatchEvent(paste)
        expect(paste.defaultPrevented).toBe(false)
    })
})

describe('field: duplicate highlighting', () => {
    it('highlights the existing row, warns and blocks the button', () => {
        const ui = build()
        ui.field.set(['a@rt.ru', 'b@rt.ru'])
        ui.type('B@rt.ru')
        expect(ui.q('.sl-msg').textContent).toBe('Этот ящик уже добавлен')
        expect(ui.q('.sl-input').classList.contains('sl-input--warn')).toBe(true)
        expect(ui.q('.sl-btn--add').disabled).toBe(true)
        expect(ui.q('.sl-panel').hidden).toBe(false)
        const hit = ui.container.querySelectorAll('.sl-row--hit')
        expect(hit.length).toBe(1)
        expect(hit[0].dataset.address).toBe('b@rt.ru')
    })

    it('clears the highlight when the text changes', () => {
        const ui = build()
        ui.field.set(['a@rt.ru'])
        ui.type('a@rt.ru')
        ui.type('a@rt.ru2')
        expect(ui.container.querySelectorAll('.sl-row--hit').length).toBe(0)
        expect(ui.q('.sl-msg').textContent).toBe('')
        expect(ui.q('.sl-input').classList.contains('sl-input--warn')).toBe(false)
    })

    it('warns when the typed address is the primary mailbox', () => {
        const ui = build({ primary: 'main@rt.ru' })
        ui.type('main@rt.ru')
        expect(ui.q('.sl-msg').textContent).toMatch(/основной ящик/)
        expect(ui.q('.sl-btn--add').disabled).toBe(true)
    })
})

describe('field: list', () => {
    it('set() fills the list silently and normalizes it', () => {
        const ui = build()
        ui.field.set(['B@rt.ru', 'a@rt.ru', 'b@rt.ru'])
        expect(ui.field.get()).toEqual(['b@rt.ru', 'a@rt.ru'])
        expect(ui.hidden.value).toBe('b@rt.ru, a@rt.ru')
        expect(ui.events).toEqual([])
    })

    it('removes an address with the cross and notifies', () => {
        const ui = build()
        ui.field.set(['a@rt.ru', 'b@rt.ru'])
        ui.q('.sl-toggle').click()
        ui.container.querySelector('.sl-row[data-address="a@rt.ru"] .sl-remove').click()
        expect(ui.field.get()).toEqual(['b@rt.ru'])
        expect(ui.events).toEqual(['b@rt.ru'])
    })

    it('opens and closes with the toggle and is disabled while empty', () => {
        const ui = build()
        expect(ui.q('.sl-toggle').disabled).toBe(true)
        ui.field.set(['a@rt.ru'])
        expect(ui.q('.sl-panel').hidden).toBe(true)
        ui.q('.sl-toggle').click()
        expect(ui.q('.sl-panel').hidden).toBe(false)
        ui.q('.sl-toggle').click()
        expect(ui.q('.sl-panel').hidden).toBe(true)
    })

    it('searches by address and shows a hint when nothing matches', () => {
        const ui = build()
        ui.field.set(['ivanov@rt.ru', 'petrov@rt.ru'])
        ui.q('.sl-toggle').click()
        ui.q('.sl-search').value = 'petr'
        ui.q('.sl-search').dispatchEvent(new window.Event('input'))
        expect(ui.rows()).toEqual(['petrov@rt.ru'])
        ui.q('.sl-search').value = 'zzz'
        ui.q('.sl-search').dispatchEvent(new window.Event('input'))
        expect(ui.container.querySelector('.sl-empty').textContent).toBe('Ничего не найдено')
    })

    it('shows names from Exchange next to addresses and searches by them', async () => {
        const ui = build()
        senderNames.watch.mockImplementation(async onNames => onNames({ 'a@rt.ru': 'Иванов Иван' }))
        ui.field.set(['a@rt.ru', 'b@rt.ru'])
        await Promise.resolve()
        ui.q('.sl-toggle').click()
        expect(ui.container.querySelector('.sl-row[data-address="a@rt.ru"] .sl-name').textContent).toBe('Иванов Иван')
        ui.q('.sl-search').value = 'иванов'
        ui.q('.sl-search').dispatchEvent(new window.Event('input'))
        expect(ui.rows()).toEqual(['a@rt.ru'])
    })

    it('clear-all needs a second click and then notifies', () => {
        const ui = build()
        ui.field.set(['a@rt.ru', 'b@rt.ru'])
        ui.q('.sl-toggle').click()
        ui.q('.sl-clear').click()
        expect(ui.field.get().length).toBe(2)
        expect(ui.q('.sl-clear').textContent).toBe('Точно очистить?')
        ui.q('.sl-clear').click()
        expect(ui.field.get()).toEqual([])
        expect(ui.events).toEqual([''])
    })

    it('hides the names button when names are off', () => {
        const ui = build({ withNames: false })
        expect(ui.q('.sl-refresh').hidden).toBe(true)
    })
})

describe('field: file import', () => {
    function dropFile(ui, file) {
        const event = new window.Event('drop', { bubbles: true, cancelable: true })
        event.dataTransfer = { files: [file], items: [{ kind: 'file' }] }
        ui.container.dispatchEvent(event)
        return event
    }

    it('takes every address from a text file', async () => {
        const ui = build()
        const file = new window.File(['Имя;Почта\nИванов;ivanov@rt.ru\nПетров;petrov@rt.ru'], 'list.csv', { type: 'text/csv' })
        const event = dropFile(ui, file)
        expect(event.defaultPrevented).toBe(true)
        await vi.waitFor(() => expect(ui.field.get()).toEqual(['ivanov@rt.ru', 'petrov@rt.ru']))
        expect(ui.events.length).toBe(1)
    })

    it('reads spreadsheets through the server parser', async () => {
        const ui = build()
        window.fetch = vi.fn(async () => ({
            ok: true, json: async () => ({ headers: ['ФИО', 'Почта'], rows: [{ 'ФИО': 'Иванов', 'Почта': 'ivanov@rt.ru' }] }),
        }))
        dropFile(ui, new window.File(['x'], 'list.xlsx'))
        await vi.waitFor(() => expect(ui.field.get()).toEqual(['ivanov@rt.ru']))
        expect(window.fetch.mock.calls[0][0]).toBe('/api/bulk/parse')
    })

    it('tells when a file has no addresses', async () => {
        const ui = build()
        dropFile(ui, new window.File(['просто текст'], 'a.txt', { type: 'text/plain' }))
        await vi.waitFor(() => expect(ui.q('.sl-msg').textContent).toBe('В файле не найдено адресов'))
        expect(ui.field.get()).toEqual([])
    })

    it('reports a parser failure without breaking the field', async () => {
        const ui = build()
        window.fetch = vi.fn(async () => ({ ok: false, json: async () => ({ error: 'формат не поддерживается' }) }))
        dropFile(ui, new window.File(['x'], 'list.xlsx'))
        await vi.waitFor(() => expect(ui.q('.sl-msg').textContent).toMatch(/Не удалось прочитать файл: формат не поддерживается/))
    })
})
