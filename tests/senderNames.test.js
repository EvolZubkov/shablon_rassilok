/**
 * tests/senderNames.test.js
 *
 * static/js/shared/senderNames.js: в списках «От кого» рядом с адресом ящика
 * показывается его название из адресной книги Exchange.
 */

const { JSDOM } = require('jsdom')
const fs = require('fs')

let fetchMock

function load() {
    const dom = new JSDOM('<!DOCTYPE html><body></body>', { url: 'http://localhost' })
    fetchMock = vi.fn()
    dom.window.fetch = fetchMock
    global.window = dom.window
    global.document = dom.window.document
    const source = fs.readFileSync('./static/js/shared/senderNames.js', 'utf-8')
    new Function('window', source)(dom.window)
    return dom.window.SenderNames
}

function respond(body, ok = true) {
    fetchMock.mockResolvedValue({ ok, json: async () => body })
}

function makeSelect(options) {
    const select = document.createElement('select')
    options.forEach(({ value, text, prefix, suffix }) => {
        const option = document.createElement('option')
        option.value = value
        option.textContent = text
        if (value.includes('@')) SenderNames.mark(option, value, prefix, suffix)
        select.appendChild(option)
    })
    return select
}

let SenderNames
beforeEach(() => { SenderNames = load() })

describe('label', () => {
    it('shows name and address', () => {
        expect(SenderNames.label('a@rt.ru', { 'a@rt.ru': 'Отчеты Робот' })).toBe('Отчеты Робот — a@rt.ru')
    })

    it('finds the name regardless of address case', () => {
        expect(SenderNames.label('A@RT.ru', { 'a@rt.ru': 'Имя' })).toBe('Имя — A@RT.ru')
    })

    it('shows just the address when the name is unknown', () => {
        expect(SenderNames.label('a@rt.ru', {})).toBe('a@rt.ru')
        expect(SenderNames.label('a@rt.ru', null)).toBe('a@rt.ru')
    })

    it('does not repeat the address when the name equals it', () => {
        expect(SenderNames.label('a@rt.ru', { 'a@rt.ru': 'a@rt.ru' })).toBe('a@rt.ru')
    })

    it('wraps the label with a prefix and suffix', () => {
        expect(SenderNames.label('a@rt.ru', { 'a@rt.ru': 'Имя' }, '— по умолчанию — (', ')'))
            .toBe('— по умолчанию — (Имя — a@rt.ru)')
    })
})

describe('fetchNames', () => {
    it('reads names from the server with a GET request', async () => {
        respond({ success: true, names: { 'a@rt.ru': 'Имя' }, running: false, pending: 0 })
        const state = await SenderNames.fetchNames()
        expect(fetchMock).toHaveBeenCalledTimes(1)
        expect(fetchMock.mock.calls[0][0]).toBe('/api/exchange/sender-names')
        expect(fetchMock.mock.calls[0][1]).toBeUndefined()
        expect(state).toEqual({ names: { 'a@rt.ru': 'Имя' }, running: false, pending: 0 })
    })

    it('reports that the server is still resolving names', async () => {
        respond({ success: true, names: {}, running: true, pending: 120 })
        expect(await SenderNames.fetchNames()).toEqual({ names: {}, running: true, pending: 120 })
    })

    it('returns an empty result when the request fails', async () => {
        fetchMock.mockRejectedValue(new Error('network'))
        expect(await SenderNames.fetchNames()).toEqual({ names: {}, running: false, pending: 0 })
    })
})

describe('forceRefresh', () => {
    it('posts to the refresh endpoint', async () => {
        respond({ success: true, names: {}, running: true, pending: 3 })
        const state = await SenderNames.forceRefresh()
        expect(fetchMock.mock.calls[0][0]).toBe('/api/exchange/sender-names/refresh')
        expect(fetchMock.mock.calls[0][1].method).toBe('POST')
        expect(state.running).toBe(true)
    })
})

describe('refreshSelect', () => {
    beforeEach(() => { SenderNames.pollMs = 0 })

    it('relabels options and keeps values and selection', async () => {
        respond({ success: true, names: { 'a@rt.ru': 'Отчеты Робот' }, running: false })
        const select = makeSelect([
            { value: 'u@rt.ru', text: '— по умолчанию — (u@rt.ru)', prefix: '— по умолчанию — (', suffix: ')' },
            { value: 'a@rt.ru', text: 'a@rt.ru' },
        ])
        select.value = 'a@rt.ru'
        await SenderNames.refreshSelect(select)
        expect(Array.from(select.options).map(o => o.textContent)).toEqual([
            '— по умолчанию — (u@rt.ru)', 'Отчеты Робот — a@rt.ru'])
        expect(Array.from(select.options).map(o => o.value)).toEqual(['u@rt.ru', 'a@rt.ru'])
        expect(select.value).toBe('a@rt.ru')
    })

    it('keeps asking while the server resolves and shows names as they arrive', async () => {
        fetchMock
            .mockResolvedValueOnce({ ok: true, json: async () => ({ names: {}, running: true, pending: 2 }) })
            .mockResolvedValueOnce({ ok: true, json: async () => ({ names: { 'a@rt.ru': 'Первый' }, running: true, pending: 1 }) })
            .mockResolvedValueOnce({ ok: true, json: async () => ({ names: { 'a@rt.ru': 'Первый', 'b@rt.ru': 'Второй' }, running: false, pending: 0 }) })
        const select = makeSelect([{ value: 'a@rt.ru', text: 'a@rt.ru' }, { value: 'b@rt.ru', text: 'b@rt.ru' }])
        await SenderNames.refreshSelect(select)
        expect(fetchMock).toHaveBeenCalledTimes(3)
        expect(Array.from(select.options).map(o => o.textContent)).toEqual([
            'Первый — a@rt.ru', 'Второй — b@rt.ru'])
    })

    it('stops when the server stops without finishing (error or pause)', async () => {
        respond({ success: true, names: {}, running: false, pending: 5, error: 'нет связи' })
        const select = makeSelect([{ value: 'a@rt.ru', text: 'a@rt.ru' }])
        await SenderNames.refreshSelect(select)
        expect(fetchMock).toHaveBeenCalledTimes(1)
        expect(select.options[0].textContent).toBe('a@rt.ru')
    })

    it('a newer refresh of the same select cancels the older polling', async () => {
        fetchMock.mockResolvedValue({ ok: true, json: async () => ({ names: {}, running: true, pending: 1 }) })
        const select = makeSelect([{ value: 'a@rt.ru', text: 'a@rt.ru' }])
        SenderNames.pollMs = 5
        const older = SenderNames.refreshSelect(select)
        await new Promise(resolve => setTimeout(resolve, 12))
        fetchMock.mockResolvedValue({ ok: true, json: async () => ({ names: { 'a@rt.ru': 'Имя' }, running: false, pending: 0 }) })
        await SenderNames.refreshSelect(select)
        await older
        expect(select.options[0].textContent).toBe('Имя — a@rt.ru')
    })

    it('does nothing for a select without marked addresses', async () => {
        const select = makeSelect([{ value: '', text: '— по умолчанию —' }])
        await SenderNames.refreshSelect(select)
        expect(fetchMock).not.toHaveBeenCalled()
    })

    it('does not fail on a missing select', async () => {
        await expect(SenderNames.refreshSelect(null)).resolves.toBeUndefined()
    })
})
