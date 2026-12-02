/**
 * Всплывающие меню не должны выходить за экран: внизу окна меню открывается
 * вверх, а если не помещается нигде — получает прокрутку.
 */
import { describe, it, expect } from 'vitest'
import fs from 'node:fs'
import { JSDOM } from 'jsdom'

const source = fs.readFileSync('./static/js/shared/popupPlacement.js', 'utf8')
    .replace(/if \(typeof window[^\n]*/, '')

const { compute } = new Function(`${source}\nreturn PopupPlacement;`)()

const VIEWPORT = { width: 400, height: 600 }
const MENU = { width: 180, height: 160 }

/** Кнопка «⋮» у правого края списка на заданной высоте. */
const anchorAt = top => ({ left: 340, right: 360, top, bottom: top + 24 })

describe('PopupPlacement.compute', () => {
    it('в верхней части окна открывает меню вниз под кнопкой', () => {
        const result = compute(anchorAt(100), MENU, VIEWPORT)

        expect(result.top).toBe(100 + 24 + 2)
        expect(result.maxHeight).toBeNull()
    })

    it('внизу окна открывает меню вверх: нижний край над кнопкой', () => {
        const result = compute(anchorAt(560), MENU, VIEWPORT)

        expect(result.top + MENU.height).toBe(560 - 2)
        expect(result.maxHeight).toBeNull()
    })

    it('прижимает правый край меню к кнопке', () => {
        const result = compute(anchorAt(100), MENU, VIEWPORT)

        expect(result.left + MENU.width).toBe(360)
    })

    it('не даёт меню выйти за левый и правый край окна', () => {
        const narrow = { width: 200, height: 600 }

        const left = compute({ left: 4, right: 24, top: 100, bottom: 124 }, MENU, narrow)
        const right = compute({ left: 190, right: 260, top: 100, bottom: 124 }, MENU, narrow)

        expect(left.left).toBe(8)
        expect(right.left + MENU.width).toBe(200 - 8)
    })

    it('в очень низком окне ограничивает высоту и включает прокрутку', () => {
        const tiny = { width: 400, height: 120 }

        const result = compute(anchorAt(40), { width: 180, height: 300 }, tiny)

        expect(result.maxHeight).toBeGreaterThan(0)
        expect(result.top).toBeGreaterThanOrEqual(8)
        expect(result.top + result.maxHeight).toBeLessThanOrEqual(tiny.height - 8)
    })

    it('выбирает сторону, где места больше', () => {
        const wide = { width: 400, height: 400 }

        const up = compute(anchorAt(300), { width: 180, height: 250 }, wide)
        const down = compute(anchorAt(60), { width: 180, height: 330 }, wide)

        expect(up.top).toBeLessThan(300)
        expect(down.top).toBeGreaterThan(60)
    })
})

describe('PopupPlacement.place', () => {
    it('ставит настоящее меню на экран и снимает скрытие', () => {
        const dom = new JSDOM('<!doctype html><body><div id="menu"></div></body>',
            { runScripts: 'outside-only' })
        const { window } = dom
        Object.defineProperty(window, 'innerWidth', { value: VIEWPORT.width })
        Object.defineProperty(window, 'innerHeight', { value: VIEWPORT.height })
        const menu = window.document.getElementById('menu')
        Object.defineProperty(menu, 'offsetWidth', { value: MENU.width })
        Object.defineProperty(menu, 'offsetHeight', { value: MENU.height })
        window.eval(`${source}\nwindow.__placement = PopupPlacement;`)

        window.__placement.place(menu, anchorAt(560))

        expect(parseFloat(menu.style.top) + MENU.height).toBe(558)
        expect(menu.style.visibility).not.toBe('hidden')
        expect(menu.style.right).toBe('auto')
    })
})

describe('PopupPlacement.openMenu', () => {
    function open() {
        const dom = new JSDOM(
            '<!doctype html><body><button id="anchor">⋮</button><p id="outside">x</p></body>',
            { runScripts: 'outside-only' })
        const { window } = dom
        window.eval(`${source}
window.__placement = PopupPlacement;`)
        const anchor = window.document.getElementById('anchor')
        const menu = window.document.createElement('div')
        menu.innerHTML = '<button id="item">Пункт</button>'
        let closed = 0
        const close = window.__placement.openMenu(anchor, menu, () => { closed += 1 })
        return { window, menu, anchor, close, closed: () => closed }
    }
    const tick = () => new Promise(resolve => setTimeout(resolve, 0))

    it('добавляет меню в документ и ставит его рядом с кнопкой', () => {
        const { window, menu } = open()

        expect(window.document.body.contains(menu)).toBe(true)
        expect(menu.style.position).toBe('fixed')
    })

    it('закрывается по клику вне меню и кнопки', async () => {
        const { window, menu, closed } = open()
        await tick()

        window.document.getElementById('outside').dispatchEvent(
            new window.MouseEvent('click', { bubbles: true }))

        expect(window.document.body.contains(menu)).toBe(false)
        expect(closed()).toBe(1)
    })

    it('клик внутри меню его не закрывает', async () => {
        const { window, menu } = open()
        await tick()

        window.document.getElementById('item').dispatchEvent(
            new window.MouseEvent('click', { bubbles: true }))

        expect(window.document.body.contains(menu)).toBe(true)
    })

    it('закрывается при смене размера окна и прокрутке страницы', async () => {
        const resized = open()
        await tick()
        resized.window.dispatchEvent(new resized.window.Event('resize'))
        expect(resized.window.document.body.contains(resized.menu)).toBe(false)

        const scrolled = open()
        await tick()
        scrolled.window.document.getElementById('outside').dispatchEvent(
            new scrolled.window.Event('scroll'))
        expect(scrolled.window.document.body.contains(scrolled.menu)).toBe(false)
    })

    it('close() можно вызвать повторно', async () => {
        const { close, closed } = open()
        await tick()

        close()
        close()

        expect(closed()).toBe(1)
    })
})
