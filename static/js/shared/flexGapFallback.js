/**
 * flexGapFallback.js — ставит класс no-flex-gap на <html>, если движок не умеет
 * `gap` во flex-контейнерах (встроенный Chromium 83 в QtWebEngine).
 * Для такого движка стили дублируют отступы через margin (правила
 * `.no-flex-gap …` в user-styles.css и modular-styles.css). В современных
 * браузерах класса нет, и отступы дают обычные `gap`.
 */
(function (global) {
    'use strict';

    function supportsFlexGap() {
        const probe = document.createElement('div');
        probe.style.cssText = 'display:flex;flex-direction:column;row-gap:1px;' +
            'position:absolute;visibility:hidden;pointer-events:none;';
        for (let i = 0; i < 2; i += 1) {
            const child = document.createElement('div');
            child.style.height = '1px';
            probe.appendChild(child);
        }
        document.documentElement.appendChild(probe);
        const supported = probe.scrollHeight === 3;
        probe.remove();
        return supported;
    }

    if (!supportsFlexGap()) document.documentElement.classList.add('no-flex-gap');
    global.supportsFlexGap = supportsFlexGap;
})(window);
