// shared/popupPlacement.js — размещение всплывающих меню так, чтобы они не
// выходили за экран: внизу окна меню открывается вверх, а если места нет
// ни сверху, ни снизу — получает ограниченную высоту и прокрутку.

const PopupPlacement = (() => {
    /** Минимальный отступ меню от края окна. */
    const MARGIN = 8;
    /** Зазор между кнопкой и меню. */
    const GAP = 2;

    const clamp = (value, min, max) => Math.max(min, Math.min(value, max));

    /**
     * Положение меню рядом с кнопкой.
     *
     * @param {{left:number,right:number,top:number,bottom:number}} anchor - рамка кнопки
     * @param {{width:number,height:number}} size - естественный размер меню
     * @param {{width:number,height:number}} viewport - размер окна
     * @param {{align?: 'end'|'start'}} [options] - 'end': правый край меню по правому
     *   краю кнопки (по умолчанию), 'start': левые края совпадают
     * @returns {{left:number, top:number, maxHeight:(number|null)}}
     *   maxHeight не null — меню выше доступного места и должно прокручиваться
     */
    function compute(anchor, size, viewport, { align = 'end' } = {}) {
        const below = viewport.height - anchor.bottom - GAP - MARGIN;
        const above = anchor.top - GAP - MARGIN;
        const openUp = size.height > below && above > below;
        const available = Math.max(openUp ? above : below, 0);
        const height = Math.min(size.height, available);

        const wanted = align === 'end' ? anchor.right - size.width : anchor.left;
        return {
            left: clamp(wanted, MARGIN, Math.max(viewport.width - size.width - MARGIN, MARGIN)),
            top: openUp ? anchor.top - GAP - height : anchor.bottom + GAP,
            maxHeight: size.height > available ? available : null,
        };
    }

    /**
     * Ставит уже добавленное в документ меню рядом с кнопкой.
     * Меню должно быть position: fixed.
     *
     * @param {HTMLElement} popup
     * @param {{left:number,right:number,top:number,bottom:number}} anchor - обычно
     *   результат getBoundingClientRect() кнопки
     * @param {{align?: 'end'|'start'}} [options]
     */
    function place(popup, anchor, options) {
        popup.style.visibility = 'hidden';
        popup.style.maxHeight = '';
        const size = { width: popup.offsetWidth, height: popup.offsetHeight };
        const spot = compute(anchor, size,
            { width: window.innerWidth, height: window.innerHeight }, options);

        popup.style.left = `${spot.left}px`;
        popup.style.top = `${spot.top}px`;
        popup.style.right = 'auto';
        popup.style.bottom = 'auto';
        if (spot.maxHeight !== null) {
            popup.style.maxHeight = `${spot.maxHeight}px`;
            popup.style.overflowY = 'auto';
        }
        popup.style.visibility = '';
    }

    /**
     * Открывает меню у кнопки: добавляет в документ, ставит на экран и закрывает
     * при клике снаружи, смене размера окна и прокрутке (меню привязано к
     * положению кнопки и не должно «зависать» на старом месте).
     *
     * @param {HTMLElement} anchor - кнопка, открывшая меню
     * @param {HTMLElement} dropdown - меню
     * @param {function()} [onClose] - вызывается один раз при закрытии
     * @returns {function()} close — закрыть меню (можно вызывать повторно)
     */
    function openMenu(anchor, dropdown, onClose = () => {}) {
        document.body.appendChild(dropdown);
        dropdown.style.position = 'fixed';
        place(dropdown, anchor.getBoundingClientRect());

        let closed = false;
        const onClick = (event) => {
            if (!anchor.contains(event.target) && !dropdown.contains(event.target)) close();
        };
        const onScroll = (event) => { if (!dropdown.contains(event.target)) close(); };
        function close() {
            if (closed) return;
            closed = true;
            dropdown.remove();
            document.removeEventListener('click', onClick, true);
            document.removeEventListener('scroll', onScroll, true);
            window.removeEventListener('resize', close);
            onClose();
        }
        // Клик, открывший меню, уже идёт — подписываемся после него.
        setTimeout(() => {
            if (closed) return;
            document.addEventListener('click', onClick, true);
            document.addEventListener('scroll', onScroll, true);
            window.addEventListener('resize', close);
        }, 0);
        return close;
    }

    return { compute, place, openMenu };
})();

if (typeof window !== 'undefined') window.PopupPlacement = PopupPlacement;
