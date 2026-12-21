/**
 * tests/errorReport.test.js
 *
 * static/js/shared/errorReport.js: технические ошибки заменяются понятными
 * подсказками, а кнопка «Сообщить о проблеме» передаётся в уведомление.
 */

const { JSDOM } = require('jsdom')
const fs = require('fs')

let toastError

function load() {
    const dom = new JSDOM('<!DOCTYPE html><body></body>', { url: 'http://localhost' })
    toastError = vi.fn()
    dom.window.Toast = { error: toastError, success: vi.fn() }
    global.window = dom.window
    global.document = dom.window.document
    const source = fs.readFileSync('./static/js/shared/errorReport.js', 'utf-8')
    new Function('window', source)(dom.window)
    return dom.window.ErrorReport
}

let ErrorReport

beforeEach(() => { ErrorReport = load() })

describe('explain', () => {
    it('tells about an expired password when login fails', () => {
        const text = ErrorReport.explain('Неверный логин или пароль / нет доступа к ящику')
        expect(text).toMatch(/пароль устарел/)
    })

    it('treats HTTP 401 as an authorization problem', () => {
        expect(ErrorReport.explain('', 401)).toMatch(/пароль устарел/)
    })

    it('explains Kerberos ticket problems', () => {
        const text = ErrorReport.explain('Ошибка Kerberos — нет действующего тикета (выполните kinit): x')
        expect(text).toMatch(/Kerberos/)
        expect(text).not.toMatch(/пароль устарел/)
    })

    it('explains network problems', () => {
        expect(ErrorReport.explain('Сервер Exchange недоступен: timeout')).toMatch(/Нет связи/)
    })

    it('explains TLS problems', () => {
        expect(ErrorReport.explain('Ошибка SSL/TLS при подключении к Exchange')).toMatch(/защищённое/)
    })

    it('replaces unknown technical text with a neutral hint', () => {
        const text = ErrorReport.explain('Внутренняя ошибка: ValueError')
        expect(text).toMatch(/Сообщить о проблеме/)
        expect(text).not.toMatch(/ValueError/)
    })

    it('keeps a readable server message that needs no translation', () => {
        expect(ErrorReport.explain('Укажите хотя бы одного получателя')).toBe('Укажите хотя бы одного получателя')
    })

    it('does not turn an empty message into an empty toast', () => {
        expect(ErrorReport.explain('')).toMatch(/Сообщить о проблеме/)
    })
})

describe('show', () => {
    it('shows the friendly text with a report button', () => {
        ErrorReport.show('Неверный логин или пароль', { context: 'Отправка письма' })
        const [message, , options] = toastError.mock.calls[0]
        expect(message).toMatch(/пароль устарел/)
        expect(options.actions).toHaveLength(1)
        expect(options.actions[0].label).toBe('Сообщить о проблеме')
    })

    it('omits the report button for authorization errors', () => {
        ErrorReport.show('Неверный логин или пароль', { status: 401, support: false })
        const [message, , options] = toastError.mock.calls[0]
        expect(message).toMatch(/пароль устарел/)
        expect(options).toBeUndefined()
    })

    it('exposes the support contact', () => {
        expect(ErrorReport.SUPPORT_CONTACT).toBe('zubkov.evgeniy@rt.ru')
    })
})
