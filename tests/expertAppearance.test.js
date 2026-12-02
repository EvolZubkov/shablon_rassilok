/**
 * Маска фото и скругление подложки блока «Эксперт» берутся из профиля
 * аудитории при отрисовке, а не только при создании блока.
 */
import { describe, it, expect, beforeAll } from 'vitest'
import fs from 'node:fs'

const MARKER = '// ===== Эксперт: маска фото и подложка ====='
let appearance
let profileDefaults = null

beforeAll(() => {
    const source = fs.readFileSync('./static/js/imageRenderers.js', 'utf-8')
    const start = source.indexOf(MARKER)
    const end = source.indexOf('function renderExpertToDataUrl', start)
    expect(start).toBeGreaterThan(-1)
    const fn = new Function('ProfileLoader',
        source.slice(start, end) + '\nreturn getExpertAppearance;')
    appearance = fn({ loaded: true, getBlockDefaults: () => profileDefaults })
})

describe('getExpertAppearance', () => {
    it('без профиля — прежний вид: ромб и скругление подложки 48', () => {
        profileDefaults = null

        expect(appearance({})).toEqual({ photoMask: 'diamond', cardRadius: 48 })
    })

    it('берёт маску и скругление из профиля аудитории', () => {
        profileDefaults = { photoMask: 'circle', cardRadius: 0 }

        expect(appearance({})).toEqual({ photoMask: 'circle', cardRadius: 0 })
    })

    it('нулевое скругление — это значение, а не «не задано»', () => {
        profileDefaults = { cardRadius: 0 }

        expect(appearance({}).cardRadius).toBe(0)
    })

    it('настройка самого блока важнее профиля', () => {
        profileDefaults = { photoMask: 'circle', cardRadius: 0 }

        expect(appearance({ photoMask: 'diamond', cardRadius: 24 }))
            .toEqual({ photoMask: 'diamond', cardRadius: 24 })
    })

    it('неизвестная маска и мусорное скругление заменяются прежним видом', () => {
        profileDefaults = { photoMask: 'star', cardRadius: 'много' }

        expect(appearance({})).toEqual({ photoMask: 'diamond', cardRadius: 48 })
    })

    it('скругление ограничено диапазоном 0–48', () => {
        profileDefaults = { cardRadius: 500 }
        expect(appearance({}).cardRadius).toBe(48)

        profileDefaults = { cardRadius: -5 }
        expect(appearance({}).cardRadius).toBe(0)
    })
})

describe('настройки профиля и новые блоки', () => {
    it('профиль аудитории даёт выбрать маску и скругление эксперта', () => {
        const admin = fs.readFileSync('./static/js/admin/profilesAdmin.js', 'utf-8')
        const expert = admin.slice(admin.indexOf("type: 'expert'"),
            admin.indexOf("type: 'important'"))

        expect(expert).toContain("key: 'photoMask'")
        expect(expert).toContain("key: 'cardRadius'")
    })

    it('новый блок не копирует маску и скругление: они читаются из профиля', () => {
        const source = fs.readFileSync('./static/js/blockDefaults.js', 'utf-8')

        expect(source).toContain('delete base.photoMask')
        expect(source).toContain('delete base.cardRadius')
    })
})
