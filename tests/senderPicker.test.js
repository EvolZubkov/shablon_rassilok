/**
 * tests/senderPicker.test.js
 *
 * static/js/shared/senderPicker.js: выбор ящика с поиском поверх <select> «От кого».
 */

const { JSDOM } = require('jsdom')
const fs = require('fs')

let window, document, SenderPicker

function load() {
    const dom = new JSDOM('<!DOCTYPE html><body></body>', { url: 'http://localhost' })
    window = dom.window
    document = window.document
    global.window = window
    global.document = document
    new Function('window', fs.readFileSync('./static/js/shared/senderPicker.js', 'utf-8'))(window)
    SenderPicker = window.SenderPicker
}

const PREFIX = '— по умолчанию — ('

function addresses(count, names = {}) {
    return Array.from({ length: count }, (_, i) => {
        const address = `dir${String(i).padStart(3, '0')}@rt.ru`
        return { address, name: names[address] || '' }
    })
}

function makeSelect(list, { primary = 'main@rt.ru', extra = [] } = {}) {
    const select = document.createElement('select')
    select.className = 'exc-input exc-input--select'
    const add = (value, text, mark) => {
        const option = document.createElement('option')
        option.value = value
        option.textContent = text
        if (mark) {
            option.dataset.senderAddress = value
            if (mark.prefix) { option.dataset.labelPrefix = mark.prefix; option.dataset.labelSuffix = ')' }
        }
        select.appendChild(option)
    }
    add(primary, `${PREFIX}${primary})`, { prefix: PREFIX })
    list.forEach(({ address, name }) => add(address, name ? `${name} — ${address}` : address, {}))
    extra.forEach(([value, text]) => add(value, text))
    const row = document.createElement('div')
    row.append(select)
    document.body.append(row)
    return select
}

const q = (el, s) => el.parentNode.querySelector(s)
const items = select => Array.from(select.parentNode.querySelectorAll('.sp-item')).map(e => e.dataset.index)
const labels = select => Array.from(select.parentNode.querySelectorAll('.sp-item')).map(e => e.textContent)

beforeEach(() => {
    load()
    window.localStorage.clear()
})

describe('when to show the picker', () => {
    it('keeps the native select for a short list', () => {
        const select = makeSelect(addresses(3))
        SenderPicker.enhance(select)
        expect(select.style.display).toBe('')
        expect(q(select, '.sp').hidden).toBe(true)
    })

    it('replaces the select for a long list and copies its look to the button', () => {
        const select = makeSelect(addresses(20))
        SenderPicker.enhance(select)
        expect(select.style.display).toBe('none')
        expect(q(select, '.sp').hidden).toBe(false)
        expect(q(select, '.sp-btn').className).toContain('exc-input--select')
        expect(q(select, '.sp-btn').textContent).toBe(`${PREFIX}main@rt.ru)`)
    })

    it('switches on when options are added later and off when they are removed', async () => {
        const select = makeSelect([])
        SenderPicker.enhance(select)
        expect(q(select, '.sp').hidden).toBe(true)
        addresses(15).forEach(({ address }) => {
            const o = document.createElement('option'); o.value = address; o.textContent = address; select.append(o)
        })
        await Promise.resolve()
        expect(q(select, '.sp').hidden).toBe(false)
        select.innerHTML = ''
        await Promise.resolve()
        expect(q(select, '.sp').hidden).toBe(true)
        expect(select.style.display).toBe('')
    })

    it('enhancing twice does not create a second picker', () => {
        const select = makeSelect(addresses(20))
        SenderPicker.enhance(select)
        SenderPicker.enhance(select)
        expect(select.parentNode.querySelectorAll('.sp').length).toBe(1)
    })
})

describe('choosing', () => {
    it('opens the list, picks an address, sets the value and fires change', () => {
        const select = makeSelect(addresses(20))
        SenderPicker.enhance(select)
        const changes = []
        select.addEventListener('change', () => changes.push(select.value))
        q(select, '.sp-btn').click()
        expect(q(select, '.sp-menu').hidden).toBe(false)
        q(select, '.sp-item[data-index="5"]').click()
        expect(select.value).toBe('dir004@rt.ru')
        expect(changes).toEqual(['dir004@rt.ru'])
        expect(q(select, '.sp-menu').hidden).toBe(true)
        expect(q(select, '.sp-btn').textContent).toBe('dir004@rt.ru')
    })

    it('shows the label of the selected option, including a name', () => {
        const select = makeSelect(addresses(12, { 'dir003@rt.ru': 'Иванов Иван' }))
        SenderPicker.enhance(select)
        select.value = 'dir003@rt.ru'
        SenderPicker.sync(select)
        expect(q(select, '.sp-btn').textContent).toBe('Иванов Иван — dir003@rt.ru')
    })

    it('follows programmatic value and selectedIndex changes after sync()', () => {
        const select = makeSelect(addresses(12))
        SenderPicker.enhance(select)
        select.value = 'dir002@rt.ru'
        SenderPicker.sync(select)
        expect(q(select, '.sp-btn').textContent).toBe('dir002@rt.ru')
        select.selectedIndex = 0
        SenderPicker.sync(select)
        expect(q(select, '.sp-btn').textContent).toBe(`${PREFIX}main@rt.ru)`)
        expect(() => SenderPicker.sync(null)).not.toThrow()
    })

    it('updates the label when names arrive and relabel the option', async () => {
        const select = makeSelect(addresses(12))
        SenderPicker.enhance(select)
        select.value = 'dir001@rt.ru'
        SenderPicker.sync(select)
        select.options[select.selectedIndex].textContent = 'Петров Пётр — dir001@rt.ru'
        await Promise.resolve()
        expect(q(select, '.sp-btn').textContent).toBe('Петров Пётр — dir001@rt.ru')
    })

    it('closes on a click outside', () => {
        const select = makeSelect(addresses(12))
        SenderPicker.enhance(select)
        q(select, '.sp-btn').click()
        document.body.click()
        expect(q(select, '.sp-menu').hidden).toBe(true)
    })
})

describe('search', () => {
    function type(select, text) {
        const input = q(select, '.sp-search')
        input.value = text
        input.dispatchEvent(new window.Event('input'))
    }

    it('filters by address and by name, case-insensitive', () => {
        const names = { 'dir007@rt.ru': 'Сидоров Сидор' }
        const select = makeSelect(addresses(15, names))
        SenderPicker.enhance(select)
        q(select, '.sp-btn').click()
        type(select, 'DIR01')
        expect(labels(select).sort()).toEqual(['dir010@rt.ru', 'dir011@rt.ru', 'dir012@rt.ru', 'dir013@rt.ru', 'dir014@rt.ru'])
        type(select, 'сидор')
        expect(labels(select)).toEqual(['Сидоров Сидорdir007@rt.ru'])   // название и адрес в двух частях строки
        expect(items(select).length).toBe(1)
    })

    it('tells when nothing matches', () => {
        const select = makeSelect(addresses(15))
        SenderPicker.enhance(select)
        q(select, '.sp-btn').click()
        type(select, 'zzzz')
        expect(q(select, '.sp-empty').textContent).toBe('Ничего не найдено')
    })

    it('Enter picks the first match, arrows move, Escape closes', () => {
        const select = makeSelect(addresses(15))
        SenderPicker.enhance(select)
        q(select, '.sp-btn').click()
        const input = q(select, '.sp-search')
        type(select, 'dir01')
        input.dispatchEvent(new window.KeyboardEvent('keydown', { key: 'ArrowDown', bubbles: true }))
        input.dispatchEvent(new window.KeyboardEvent('keydown', { key: 'Enter', bubbles: true }))
        expect(select.value).toBe('dir011@rt.ru')
        q(select, '.sp-btn').click()
        input.dispatchEvent(new window.KeyboardEvent('keydown', { key: 'Escape', bubbles: true, cancelable: true }))
        expect(q(select, '.sp-menu').hidden).toBe(true)
    })
})

describe('order and recent', () => {
    it('puts default first, named mailboxes by name, then the rest by address', () => {
        const names = { 'dir009@rt.ru': 'Андреев', 'dir001@rt.ru': 'Яковлев' }
        const select = makeSelect(addresses(12, names))
        SenderPicker.enhance(select)
        q(select, '.sp-btn').click()
        const shown = labels(select)
        expect(shown[0]).toBe(`${PREFIX}main@rt.ru)`)
        expect(shown.slice(1, 3)).toEqual(['Андреевdir009@rt.ru', 'Яковлевdir001@rt.ru'])
        expect(shown[3]).toBe('dir000@rt.ru')
    })

    it('remembers chosen mailboxes and shows them under «Недавние»', () => {
        const select = makeSelect(addresses(15))
        SenderPicker.enhance(select)
        q(select, '.sp-btn').click()
        q(select, '.sp-item[data-index="9"]').click()
        q(select, '.sp-btn').click()
        q(select, '.sp-item[data-index="3"]').click()
        expect(SenderPicker.recent.get()).toEqual(['dir002@rt.ru', 'dir008@rt.ru'])
        q(select, '.sp-btn').click()
        const titles = Array.from(select.parentNode.querySelectorAll('.sp-group')).map(e => e.textContent)
        expect(titles).toEqual(['Недавние', 'Все ящики'])
        expect(labels(select).slice(1, 3)).toEqual(['dir002@rt.ru', 'dir008@rt.ru'])
        expect(labels(select).filter(l => l === 'dir002@rt.ru').length).toBe(1)
    })

    it('does not remember the default option and keeps at most 8', () => {
        const select = makeSelect(addresses(20))
        SenderPicker.enhance(select)
        for (let i = 1; i <= 12; i += 1) {
            q(select, '.sp-btn').click()
            q(select, `.sp-item[data-index="${i}"]`)?.click()
        }
        q(select, '.sp-btn').click()
        q(select, '.sp-item[data-index="0"]').click()
        expect(SenderPicker.recent.get().length).toBeLessThanOrEqual(8)
        expect(SenderPicker.recent.get()).not.toContain('main@rt.ru')
    })

    it('keeps special options (no address) at the bottom', () => {
        const select = makeSelect(addresses(12), { extra: [['__other__', 'Другой ящик…']] })
        SenderPicker.enhance(select)
        q(select, '.sp-btn').click()
        expect(labels(select).pop()).toBe('Другой ящик…')
    })

    it('ignores a broken recent list in storage', () => {
        window.localStorage.setItem('pochtelye-recent-senders', '{не json')
        expect(SenderPicker.recent.get()).toEqual([])
    })
})
