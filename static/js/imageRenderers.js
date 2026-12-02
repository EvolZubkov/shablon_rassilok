// imageRenderers.js - Рендеринг баннеров и экспертов в canvas

// Шрифты Rostelecom для canvas. Canvas не ждёт @font-face: пока шрифт не загружен,
// текст рисуется запасным Arial (жирный заголовок баннера «худеет», кнопка меняет
// гарнитуру). Перед отрисовкой дожидаемся загрузки; без Font Loading API — рисуем сразу.
const _RT_CANVAS_FONTS = [
    '300 16px RostelecomBasis-Light',
    '400 16px RostelecomBasis-Regular',
    '500 16px RostelecomBasis-Medium',
    '700 16px RostelecomBasis-Bold'
];
const _RT_FONTS_WAIT_MS = 2000;
let _rtFontsSettled = false;
let _rtFontsPromise = null;

function _rtFontsSupported() {
    return typeof document !== 'undefined' && document.fonts
        && typeof document.fonts.load === 'function';
}

/**
 * Вызывает callback, когда шрифты Rostelecom готовы (сразу, если уже готовы
 * или Font Loading API недоступен). Ожидание ограничено по времени.
 * @param {Function} callback
 */
function whenRtFontsReady(callback) {
    if (_rtFontsSettled || !_rtFontsSupported()) {
        callback();
        return;
    }
    if (!_rtFontsPromise) {
        const loading = Promise.all(
            _RT_CANVAS_FONTS.map(font => document.fonts.load(font, 'Аа').catch(() => []))
        );
        const timeout = new Promise(resolve => setTimeout(resolve, _RT_FONTS_WAIT_MS));
        _rtFontsPromise = Promise.race([loading, timeout]).then(() => { _rtFontsSettled = true; });
    }
    _rtFontsPromise.then(callback);
}

// Polyfill for CanvasRenderingContext2D.roundRect (Chrome < 99, Firefox < 112, older Electron)
if (typeof CanvasRenderingContext2D !== 'undefined' &&
    typeof CanvasRenderingContext2D.prototype.roundRect !== 'function') {
    /**
     * Draws a rounded rectangle path on the canvas context.
     * @param {number} x - X coordinate of the top-left corner.
     * @param {number} y - Y coordinate of the top-left corner.
     * @param {number} w - Width of the rectangle.
     * @param {number} h - Height of the rectangle.
     * @param {number|number[]} radii - Corner radius or array [tl, tr, br, bl].
     */
    CanvasRenderingContext2D.prototype.roundRect = function (x, y, w, h, radii) {
        let tl, tr, br, bl;
        if (Array.isArray(radii)) {
            const r = radii.map(v => Math.max(0, v));
            tl = r[0] || 0;
            tr = r[1] !== undefined ? r[1] : tl;
            br = r[2] !== undefined ? r[2] : tl;
            bl = r[3] !== undefined ? r[3] : tr;
        } else {
            tl = tr = br = bl = Math.max(0, radii || 0);
        }
        // Clamp radii so they don't exceed half the rectangle's dimension
        const maxR = Math.min(w / 2, h / 2);
        tl = Math.min(tl, maxR);
        tr = Math.min(tr, maxR);
        br = Math.min(br, maxR);
        bl = Math.min(bl, maxR);

        this.moveTo(x + tl, y);
        this.lineTo(x + w - tr, y);
        this.quadraticCurveTo(x + w, y, x + w, y + tr);
        this.lineTo(x + w, y + h - br);
        this.quadraticCurveTo(x + w, y + h, x + w - br, y + h);
        this.lineTo(x + bl, y + h);
        this.quadraticCurveTo(x, y + h, x, y + h - bl);
        this.lineTo(x, y + tl);
        this.quadraticCurveTo(x, y, x + tl, y);
        this.closePath();
    };
}

// Determines whether a color is light

/**
 * Returns the relative luminance of a hex colour per WCAG 2.1.
 * @param {string} hex - Colour in #RRGGBB or #RGB format.
 * @returns {number} Luminance in [0, 1].
 */
function relativeLuminance(hex) {
    let h = hex.replace('#', '');
    if (h.length === 3) h = h.split('').map(c => c + c).join('');
    const r = parseInt(h.substr(0, 2), 16) / 255;
    const g = parseInt(h.substr(2, 2), 16) / 255;
    const b = parseInt(h.substr(4, 2), 16) / 255;
    const lin = c => c <= 0.03928 ? c / 12.92 : Math.pow((c + 0.055) / 1.055, 2.4);
    return 0.2126 * lin(r) + 0.7152 * lin(g) + 0.0722 * lin(b);
}

/**
 * Returns '#ffffff' or '#3F3E4B' — whichever achieves higher WCAG contrast
 * ratio against the given background colour.
 * @param {string} hexColor - Background colour.
 * @returns {string} Readable text colour.
 */
function getReadableTextColor(hexColor) {
    const L = relativeLuminance(hexColor);
    // Luminance of white = 1, of #3F3E4B ≈ 0.06
    const contrastWhite = 1.05 / (L + 0.05);
    const contrastDark  = (L + 0.05) / 0.11;   // (0.06 + 0.05) = 0.11
    return contrastWhite >= contrastDark ? '#ffffff' : '#3F3E4B';
}

/** @deprecated Use getReadableTextColor for badges. Kept for legacy callers. */
function isLightColor(hexColor) {
    return relativeLuminance(hexColor) > 0.179; // WCAG midpoint
}

/**
 * Per-block render generation counter.
 * Incremented each time a new render is started for a block.
 * Stale async callbacks (from superseded renders) are silently discarded.
 * @type {Map<string, number>}
 */
const _bannerRenderGen = new Map();

/**
 * Cancel any in-flight render for the given block and free its Map entry.
 * Call this when a block is removed from the document so the generation
 * counter does not accumulate indefinitely.
 *
 * After this call, any pending {@link renderBannerToDataUrl} callback for
 * the block is silently discarded because its generation number no longer
 * matches the (now-deleted) Map entry.
 *
 * @param {string} blockId
 */
function cancelBannerRender(blockId) {
    _bannerRenderGen.delete(blockId);
}

function renderBannerToDataUrl(block, callback) {
    if (!_rtFontsSettled && _rtFontsSupported()) {
        whenRtFontsReady(() => renderBannerToDataUrl(block, callback));
        return;
    }
    // Increment generation so any in-flight render for this block is superseded.
    const myGen = (_bannerRenderGen.get(block.id) || 0) + 1;
    _bannerRenderGen.set(block.id, myGen);

    const s = block.settings || {};
    const SCALE = 2;
    const WIDTH = 600;
    const BASE_HEIGHT = 250;
    const HEIGHT = Number(s.bannerHeight || BASE_HEIGHT);

    // Фиксированные параметры из Figma
    const BORDER_RADIUS = s.bannerRadius ?? 32;
    const LEFT_BLOCK_ANGLE = 13; // градусов

    // Цвета
    const backgroundColor = s.backgroundColor != null ? s.backgroundColor : '#7700FF';
    const backgroundGradient = getBannerTargetGradientForRender(s, 'background');
    const leftBlockGradient = getBannerTargetGradientForRender(s, 'leftBlock');
    const leftBlockColor = s.leftBlockColor != null ? s.leftBlockColor : '#1D2533';
    const textElements = s.textElements || [];

    // Загружаем все необходимые изображения
    const imagesToLoad = [];

    // Фоновое изображение (rounded mode)
    if (s.bgImage) {
        imagesToLoad.push({ key: 'bgImage', src: s.bgImage });
    }
    if (s.leftBlockImage) {
        imagesToLoad.push({ key: 'leftBlockImage', src: s.leftBlockImage });
    }

    // Правая картинка
    const rightImageSrc = s.rightImageCustom || s.rightImage;
    if (rightImageSrc) {
        imagesToLoad.push({ key: 'rightImage', src: rightImageSrc });
    }

    // Логотип
    const logoSrc = s.logoCustom || s.logo;
    if (logoSrc) {
        imagesToLoad.push({ key: 'logo', src: logoSrc });
    }

    // Иконки текстовых элементов
    textElements.forEach((el, index) => {
        if (el.iconEnabled) {
            const iconSrc = el.iconCustom || el.icon;
            if (iconSrc) {
                imagesToLoad.push({ key: `icon_${index}`, src: iconSrc });
            }
        }
    });

    // Загружаем все изображения
    loadAllImages(imagesToLoad, (loadedImages) => {
        // Discard result if a newer render has been started for this block.
        if (_bannerRenderGen.get(block.id) !== myGen) return;

        // Создаём canvas
        const canvas = document.createElement('canvas');
        canvas.width = WIDTH * SCALE;
        canvas.height = HEIGHT * SCALE;

        const ctx = canvas.getContext('2d');
        ctx.scale(SCALE, SCALE);

        // === 1. Рисуем общий фон баннера ===
        const mode = s.rightImageMode || 'mask';

        if (backgroundGradient.enabled) {
            ctx.fillStyle = createBannerGradientFillStyle(ctx, {
                width: WIDTH,
                height: HEIGHT,
                angle: backgroundGradient.angle,
                centerX: backgroundGradient.centerX,
                centerY: backgroundGradient.centerY,
                balance: backgroundGradient.balance,
                stops: backgroundGradient.stops
            });
            ctx.beginPath();
            ctx.roundRect(0, 0, WIDTH, HEIGHT, BORDER_RADIUS);
            ctx.fill();
        } else if (loadedImages.bgImage) {
            drawBannerBackgroundImageFill(ctx, loadedImages.bgImage, WIDTH, HEIGHT, BORDER_RADIUS, s);
        } else {
            ctx.fillStyle = backgroundColor;
            ctx.beginPath();
            ctx.roundRect(0, 0, WIDTH, HEIGHT, BORDER_RADIUS);
            ctx.fill();
        }

        // === 2. Рисуем правую картинку (маска / прямоугольник) ===
        if (loadedImages.rightImage) {
            const mode = s.rightImageMode || 'mask'; // 'mask' | 'rounded'

            if (mode === 'rounded') {
                drawRightImageRounded(ctx, loadedImages.rightImage, WIDTH, HEIGHT, BORDER_RADIUS, s);
            } else {
                drawRightImageMasked(ctx, loadedImages.rightImage, WIDTH, HEIGHT, BORDER_RADIUS, s);
            }
        }

        // === 3. Рисуем левый повёрнутый блок ===
        if (mode === 'mask') {
            if (leftBlockGradient.enabled) {
                drawLeftBlockWithGradient(ctx, {
                    angle: leftBlockGradient.angle,
                    centerX: leftBlockGradient.centerX,
                    centerY: leftBlockGradient.centerY,
                    balance: leftBlockGradient.balance,
                    stops: leftBlockGradient.stops,
                    width: WIDTH,
                    height: HEIGHT,
                    borderRadius: BORDER_RADIUS,
                    blockAngle: LEFT_BLOCK_ANGLE
                });
            } else if (loadedImages.leftBlockImage) {
                drawLeftBlockWithImage(ctx, loadedImages.leftBlockImage, WIDTH, HEIGHT, BORDER_RADIUS, LEFT_BLOCK_ANGLE, s);
            } else {
                drawLeftBlock(ctx, leftBlockColor, WIDTH, HEIGHT, BORDER_RADIUS, LEFT_BLOCK_ANGLE);
            }
        }

        // === 4. Применяем общую маску скругления ===
        ctx.save();
        ctx.globalCompositeOperation = 'destination-in';
        ctx.fillStyle = '#000';
        ctx.beginPath();
        ctx.roundRect(0, 0, WIDTH, HEIGHT, BORDER_RADIUS);
        ctx.fill();
        ctx.restore();

        // === 5. Рисуем логотип ===
        if (loadedImages.logo) {
            drawBannerLogo(ctx, loadedImages.logo, s);
        }

        // === 6. Рисуем текстовые элементы ===
        // При включённом градиенте нельзя угадать средний цвет фона по одному hex —
        // поэтому при градиенте всегда используем белый текст.
        // При обычной заливке: mask → leftBlockColor, rounded → backgroundColor
        let textBgColor;
        if ((mode === 'rounded' && (backgroundGradient.enabled || loadedImages.bgImage)) || (mode === 'mask' && (leftBlockGradient.enabled || loadedImages.leftBlockImage))) {
            textBgColor = '#000000'; // принудительно тёмный фон → белый текст
        } else {
            textBgColor = (mode === 'rounded') ? backgroundColor : leftBlockColor;
        }
        textElements.forEach((el, index) => {
            drawBannerTextElement(ctx, el, loadedImages[`icon_${index}`], index, textBgColor);
        });

        // Return result then release the pixel buffer so GC can reclaim RAM.
        const dataUrl = canvas.toDataURL('image/png');
        canvas.width = 0;
        callback(dataUrl);
    });
}

/** Maximum time (ms) to wait for a single image load before treating it as failed. */
const _IMAGE_LOAD_TIMEOUT_MS = 15000;

/**
 * Load all images in parallel and invoke `callback` with a map of loaded
 * {@link HTMLImageElement} objects keyed by {@link item.key}.
 *
 * Each image gets an independent timeout of {@link _IMAGE_LOAD_TIMEOUT_MS}.
 * A `settled` flag per image prevents double-counting if both `onload` /
 * `onerror` fire (which can happen in some Qt5 WebEngine builds).
 * Images that time out or fail are omitted from `loadedImages`; the callback
 * is still called once all slots have settled.
 *
 * @param {Array<{key: string, src: string}>} imagesToLoad
 * @param {function(Object.<string, HTMLImageElement>): void} callback
 */
function loadAllImages(imagesToLoad, callback) {
    const loadedImages = {};
    let loadedCount = 0;
    const totalCount = imagesToLoad.length;

    if (totalCount === 0) {
        callback(loadedImages);
        return;
    }

    imagesToLoad.forEach(item => {
        const img = new Image();
        img.crossOrigin = 'anonymous';
        let settled = false;

        const settle = (key, value) => {
            if (settled) return;
            settled = true;
            if (key !== null) loadedImages[key] = value;
            if (++loadedCount === totalCount) callback(loadedImages);
        };

        const timer = setTimeout(() => {
            img.src = '';
            console.warn(`[imageRenderers] Image load timeout: ${item.src}`);
            settle(null, null);
        }, _IMAGE_LOAD_TIMEOUT_MS);

        img.onload = () => { clearTimeout(timer); settle(item.key, img); };
        img.onerror = () => {
            clearTimeout(timer);
            console.error(`[imageRenderers] Failed to load image: ${item.src}`);
            settle(null, null);
        };

        img.src = new URL(item.src, window.location.origin).href;
    });
}

// Рисуем левый повёрнутый блок (как в Figma)
function drawLeftBlock(ctx, color, canvasWidth, canvasHeight, borderRadius, angle) {
    ctx.save();

    // Параметры из Figma CSS:
    // width: 449.43px; height: 317.89px;
    // left: -66px; top: -74.52px;
    // transform: rotate(13deg);

    const blockWidth = 457.43;
    const blockHeight = 317.89;
    const offsetX = -76.2;
    const offsetY = -30.52;

    // Масштабируем пропорционально если canvas не 600px
    const scale = canvasWidth / 600;

    const angleRad = angle * Math.PI / 180;

    // Точка поворота — центр блока (как в CSS transform-origin по умолчанию)
    const centerX = (offsetX + blockWidth / 2) * scale;
    const centerY = (offsetY + blockHeight / 2) * scale;

    ctx.translate(centerX, centerY);
    ctx.rotate(angleRad);
    ctx.translate(-centerX, -centerY);

    ctx.fillStyle = color;
    ctx.beginPath();
    ctx.roundRect(
        offsetX * scale,
        offsetY * scale,
        blockWidth * scale,
        blockHeight * scale,
        borderRadius
    );
    ctx.fill();

    ctx.restore();
}

function drawBannerBackgroundImageFill(ctx, img, canvasWidth, canvasHeight, borderRadius, settings) {
    ctx.save();
    ctx.beginPath();
    ctx.roundRect(0, 0, canvasWidth, canvasHeight, borderRadius);
    ctx.clip();

    const userOffsetX = Number(settings.bgImageX || 0);
    const userOffsetY = Number(settings.bgImageY || 0);
    const userRotate = Number(settings.bgImageRotate || 0);
    const userScale = Number(settings.bgImageScale || 100) / 100;
    const imgAspect = img.width / img.height;
    const boxAspect = canvasWidth / canvasHeight;

    let drawW;
    let drawH;
    if (imgAspect > boxAspect) {
        drawH = canvasHeight * userScale;
        drawW = drawH * imgAspect;
    } else {
        drawW = canvasWidth * userScale;
        drawH = drawW / imgAspect;
    }

    const centerX = canvasWidth / 2;
    const centerY = canvasHeight / 2;
    if (userRotate !== 0) {
        ctx.translate(centerX, centerY);
        ctx.rotate(userRotate * Math.PI / 180);
        ctx.translate(-centerX, -centerY);
    }

    const drawX = centerX - drawW / 2 + userOffsetX;
    const drawY = centerY - drawH / 2 + userOffsetY;
    ctx.drawImage(img, drawX, drawY, drawW, drawH);
    ctx.restore();
}

function drawLeftBlockWithGradient(ctx, {
    angle,
    centerX,
    centerY,
    balance,
    stops,
    width,
    height,
    borderRadius,
    blockAngle
}) {
    ctx.save();

    // Геометрия левого блока — та же, что в drawLeftBlock
    const blockWidth = 457.43;
    const blockHeight = 317.89;
    const offsetX = -76.2;
    const offsetY = -30.52;

    const scale = width / 600;
    const angleRad = blockAngle * Math.PI / 180;

    const blockCenterX = (offsetX + blockWidth / 2) * scale;
    const blockCenterY = (offsetY + blockHeight / 2) * scale;

    ctx.translate(blockCenterX, blockCenterY);
    ctx.rotate(angleRad);
    ctx.translate(-blockCenterX, -blockCenterY);

    ctx.beginPath();
    ctx.roundRect(
        offsetX * scale,
        offsetY * scale,
        blockWidth * scale,
        blockHeight * scale,
        borderRadius
    );
    ctx.clip();

    ctx.fillStyle = createBannerGradientFillStyle(ctx, {
        width,
        height,
        angle,
        centerX,
        centerY,
        balance,
        stops
    });

    ctx.beginPath();
    ctx.roundRect(
        offsetX * scale,
        offsetY * scale,
        blockWidth * scale,
        blockHeight * scale,
        borderRadius
    );
    ctx.fill();

    ctx.restore();
}

function drawLeftBlockWithImage(ctx, img, canvasWidth, canvasHeight, borderRadius, angle, settings) {
    ctx.save();

    const blockWidth = 457.43;
    const blockHeight = 317.89;
    const offsetX = -76.2;
    const offsetY = -30.52;
    const scale = canvasWidth / 600;
    const angleRad = angle * Math.PI / 180;

    const rectX = offsetX * scale;
    const rectY = offsetY * scale;
    const rectW = blockWidth * scale;
    const rectH = blockHeight * scale;
    const centerX = rectX + rectW / 2;
    const centerY = rectY + rectH / 2;

    ctx.translate(centerX, centerY);
    ctx.rotate(angleRad);
    ctx.translate(-centerX, -centerY);

    ctx.beginPath();
    ctx.roundRect(rectX, rectY, rectW, rectH, borderRadius);
    ctx.clip();

    const userOffsetX = Number(settings.leftBlockImageX || 0);
    const userOffsetY = Number(settings.leftBlockImageY || 0);
    const userRotate = Number(settings.leftBlockImageRotate || 0);
    const userScale = Number(settings.leftBlockImageScale || 100) / 100;
    const imgAspect = img.width / img.height;
    const boxAspect = rectW / rectH;

    let drawW;
    let drawH;
    if (imgAspect > boxAspect) {
        drawH = rectH * userScale;
        drawW = drawH * imgAspect;
    } else {
        drawW = rectW * userScale;
        drawH = drawW / imgAspect;
    }

    if (userRotate !== 0) {
        ctx.translate(centerX, centerY);
        ctx.rotate(userRotate * Math.PI / 180);
        ctx.translate(-centerX, -centerY);
    }

    const drawX = centerX - drawW / 2 + userOffsetX;
    const drawY = centerY - drawH / 2 + userOffsetY;
    ctx.drawImage(img, drawX, drawY, drawW, drawH);

    ctx.restore();
}
function clipRoundedRectAll(ctx, x, y, w, h, r) {
    const rr = Math.min(r, w / 2, h / 2);
    ctx.beginPath();
    ctx.roundRect(x, y, w, h, rr);
    ctx.clip();
}
// Рисуем правую картинику в скруглённом прямоугольнике
function clipRightRoundedRect(ctx, x, y, w, h, r) {
    // скругляем только правые углы (как правило выглядит лучше, если блок прилегает к краю баннера)
    ctx.beginPath();
    ctx.moveTo(x, y);
    ctx.lineTo(x + w - r, y);
    ctx.quadraticCurveTo(x + w, y, x + w, y + r);
    ctx.lineTo(x + w, y + h - r);
    ctx.quadraticCurveTo(x + w, y + h, x + w - r, y + h);
    ctx.lineTo(x, y + h);
    ctx.closePath();
    ctx.clip();
}

function drawRightImageRounded(ctx, img, canvasWidth, canvasHeight, borderRadius, settings) {
    ctx.save();

    // как и в твоей masked-функции: сбрасываем и возвращаем SCALE=2
    ctx.setTransform(1, 0, 0, 1, 0, 0);
    ctx.scale(2, 2);

    // размеры правого блока (база 600px ширины)
    const BASE_W = 600;
    const scaleX = canvasWidth / BASE_W;

    const boxW = 300 * scaleX;        // ширина правого блока (подбери если нужно)
    const boxH = canvasHeight;        // ✅ высота = высоте баннера (200/250)
    const boxX = canvasWidth - boxW;  // справа
    const boxY = 0;                   // ✅ сверху

    // маска прямоугольника
    const r = (typeof settings.rightRoundedRadius === 'number')
        ? settings.rightRoundedRadius
        : borderRadius;

    clipRoundedRectAll(ctx, boxX, boxY, boxW, boxH, r);

    // пользовательские настройки (двигаем картинку внутри маски)
    const userOffsetX = settings.rightImageX || 0;
    const userOffsetY = settings.rightImageY || 0;
    const userRotate = settings.rightImageRotate || 0;
    const userScale = (settings.rightImageScale || 100) / 100;

    // cover
    const imgAspect = img.width / img.height;
    const boxAspect = boxW / boxH;

    let drawW, drawH;
    if (imgAspect > boxAspect) {
        drawH = boxH * userScale;
        drawW = drawH * imgAspect;
    } else {
        drawW = boxW * userScale;
        drawH = drawW / imgAspect;
    }

    const cx = boxX + boxW / 2;
    const cy = boxY + boxH / 2;

    if (userRotate !== 0) {
        ctx.translate(cx, cy);
        ctx.rotate(userRotate * Math.PI / 180);
        ctx.translate(-cx, -cy);
    }

    const drawX = cx - drawW / 2 + userOffsetX;
    const drawY = cy - drawH / 2 + userOffsetY;

    ctx.drawImage(img, drawX, drawY, drawW, drawH);

    ctx.restore();
}

// Рисуем правую картинку в повёрнутой маске (как в Figma)
function drawRightImageMasked(ctx, img, canvasWidth, canvasHeight, borderRadius, settings) {
    ctx.save();

    // База (макет под 600×250)
    const BASE_W = 600;
    const BASE_H = 250;

    // Контейнер маски (твой текущий вариант)
    const maskContainerX0 = 400;
    const maskContainerY0 = 29;
    const maskContainerW0 = 196;
    const maskContainerH0 = 250;

    // X-сдвиг всего правого блока для 200px (подбери число под макет)
    const rightBlockShiftX0 = (canvasHeight <= 200) ? + 5 : 0; // например -15px в координатах 600×250

    // Внутренний повёрнутый прямоугольник
    const rectW0 = 276.24;
    const rectH0 = 287.36;
    const rectOffX0 = -6.34;
    const rectOffY0 = -56.05;
    const rectAngle = -166.92;

    const scaleX = canvasWidth / BASE_W;
    const scaleY = canvasHeight / BASE_H; // ← ключевое: отдельный масштаб по высоте
    const angleRad = rectAngle * Math.PI / 180;

    // Перемещаемся в контейнер маски (уже в координатах текущего баннера)
    const maskX = (maskContainerX0 + rightBlockShiftX0) * scaleX;
    const maskY = maskContainerY0 * scaleY;
    const maskW = maskContainerW0 * scaleX;
    const maskH = maskContainerH0 * scaleY; // при 200 станет 200, при 250 — 250

    ctx.translate(maskX, maskY);

    // Центр внутреннего прямоугольника (тоже с scaleX/scaleY)
    const rectCenterX = (rectOffX0 + rectW0 / 2) * scaleX;
    const rectCenterY = (rectOffY0 + rectH0 / 2) * scaleY;

    // Создаём маску
    ctx.translate(rectCenterX, rectCenterY);
    ctx.rotate(angleRad);
    ctx.translate(-rectCenterX, -rectCenterY);

    ctx.beginPath();
    ctx.roundRect(
        rectOffX0 * scaleX,
        rectOffY0 * scaleY,
        rectW0 * scaleX,
        rectH0 * scaleY,
        borderRadius
    );
    ctx.clip();

    // Сбрасываем трансформации для рисования картинки
    ctx.setTransform(1, 0, 0, 1, 0, 0);
    ctx.scale(2, 2); // как у тебя (лучше бы SCALE переменной)

    // Пользовательские настройки
    const userOffsetX = settings.rightImageX || 0;
    const userOffsetY = settings.rightImageY || 0;
    const userRotate = settings.rightImageRotate || 0;
    const userScale = (settings.rightImageScale || 100) / 100;

    // Рисуем картинку в области маски (cover)
    const imgAspect = img.width / img.height;
    const areaWidth = maskW;
    const areaHeight = maskH;

    let drawWidth, drawHeight;

    // ✅ было: areaWidth / canvasHeight (это ломает 200px)
    if (imgAspect > areaWidth / areaHeight) {
        // ✅ было: canvasHeight
        drawHeight = areaHeight * userScale;
        drawWidth = drawHeight * imgAspect;
    } else {
        drawWidth = areaWidth * 1.5 * userScale;
        drawHeight = drawWidth / imgAspect;
    }

    // ✅ центрируем относительно самой маски (с учётом maskY), а не всего canvas
    const areaCenterX = maskX + areaWidth / 2;
    const areaCenterY = maskY + areaHeight / 2;

    if (userRotate !== 0) {
        ctx.translate(areaCenterX, areaCenterY);
        ctx.rotate(userRotate * Math.PI / 180);
        ctx.translate(-areaCenterX, -areaCenterY);
    }

    const drawX = areaCenterX - drawWidth / 2 + userOffsetX;
    const drawY = areaCenterY - drawHeight / 2 + userOffsetY;

    ctx.drawImage(img, drawX, drawY, drawWidth, drawHeight);

    ctx.restore();
}
// Рисуем логотип
function drawBannerLogo(ctx, img, settings) {
    const logoScale = (settings.logoScale || 100) / 100;
    const logoX = settings.logoX || 24;
    const logoY = settings.logoY || 24;

    // Базовые размеры логотипа
    const baseHeight = 28;
    const aspectRatio = img.width / img.height;

    const finalHeight = baseHeight * logoScale;
    const finalWidth = finalHeight * aspectRatio;

    ctx.drawImage(img, logoX, logoY, finalWidth, finalHeight);
}

// Рисование многострочного текста с поддержкой \n
function drawMultilineText(ctx, text, x, y, fontSize, lineHeight = 1.4) {
    const lines = text.split('\n');
    const lineSpacing = fontSize * lineHeight;

    lines.forEach((line, index) => {
        ctx.fillText(line, x, y + (index * lineSpacing));
    });
}

// Измерение размеров многострочного текста
function measureMultilineText(ctx, text, fontSize, lineHeight = 1.4) {
    const lines = text.split('\n');
    let maxWidth = 0;

    lines.forEach(line => {
        const metrics = ctx.measureText(line);
        maxWidth = Math.max(maxWidth, metrics.width);
    });

    const totalHeight = lines.length * fontSize * lineHeight;

    return { width: maxWidth, height: totalHeight, lineCount: lines.length };
}
// Размеры шрифта баннера по умолчанию: первый текст и все остальные
const BANNER_TITLE_FONT_SIZE = 28;
const BANNER_EXTRA_FONT_SIZE = 14;

/**
 * Размер шрифта текста баннера: из профиля аудитории («Баннер» → «Шрифт:
 * текст 1» / «Шрифт: доп. тексты»), иначе стандартный.
 *
 * @param {number} index - номер текстового элемента (0 — первый)
 * @returns {number}
 */
function getBannerTextFontSize(index) {
    const defaults = (typeof ProfileLoader !== 'undefined' && ProfileLoader.loaded)
        ? ProfileLoader.getBlockDefaults('banner')
        : null;
    const isTitle = index === 0;
    const size = Number(defaults && defaults[isTitle ? 'titleFontSize' : 'extraFontSize']);
    if (size > 0) return size;
    return isTitle ? BANNER_TITLE_FONT_SIZE : BANNER_EXTRA_FONT_SIZE;
}

// Цвета плашки баннера, на которых текст всегда белый (по макету бренда),
// хотя по контрасту выбрался бы тёмный.
const WHITE_TEXT_BADGE_COLORS = new Set(['#ffb608', '#29cca3', '#ff5e2e', '#fe842d']);

/**
 * Цвет текста на плашке баннера.
 * @param {string} badgeColor - hex-цвет плашки
 * @returns {string}
 */
function getBadgeTextColor(badgeColor) {
    const hex = String(badgeColor || '').trim().toLowerCase();
    const normalized = hex.startsWith('#') ? hex : `#${hex}`;
    if (WHITE_TEXT_BADGE_COLORS.has(normalized)) return '#ffffff';
    return getReadableTextColor(badgeColor);
}

// Рисуем текстовый элемент
function drawBannerTextElement(ctx, el, iconImg, index = 0, bgColor = '#1D2533') {
    const x = el.x || 0;
    const y = el.y || 0;
    const fontSize = getBannerTextFontSize(index);
    const fontFamily = getBannerFontFamily(el.fontFamily || 'rt-regular');
    const color = getReadableTextColor(bgColor);
    // Кавычки в тексте баннера — всегда «ёлочки» (хранимый текст не меняем).
    const text = Typography.toGuillemets(el.text || '');
    const letterSpacing = el.letterSpacing || 0;

    // Настройка шрифта для измерения
    ctx.font = `${fontSize}px ${fontFamily}`;
    if (letterSpacing !== 0) {
        ctx.letterSpacing = `${letterSpacing}px`;
    }

    // Рассчитываем размеры иконки
    let iconWidth = 0;
    let iconHeight = 0;
    let iconGap = 0;

    if (el.iconEnabled && iconImg) {
        iconHeight = fontSize * 0.9; // 90% от размера шрифта
        iconWidth = (iconImg.width / iconImg.height) * iconHeight;
        iconGap = 6;
    }

    // ✅ ИСПРАВЛЕНИЕ: Измеряем многострочный текст
    const lineHeight = el.lineHeight || 1.4;
    const textSize = measureMultilineText(ctx, text, fontSize, lineHeight);
    const textWidth = textSize.width;
    const totalWidth = iconWidth + iconGap + textWidth;

    // Если есть плашка — рисуем её
    if (el.badgeEnabled) {
        const badgeColor = el.badgeColor || '#7700ff';
        const badgeRadius = el.badgeRadius || 25;
        const paddingX = el.badgePaddingX || 12;
        const paddingY = el.badgePaddingY || 4;

        const lineCount = text.split('\n').length;
        const lineSpacing = fontSize * lineHeight;
        // Visual height: last line carries no trailing gap
        const textVisualHeight = lineCount === 1 ? fontSize : (lineCount - 1) * lineSpacing + fontSize;

        const badgeWidth = totalWidth + paddingX * 2;
        const badgeHeight = textVisualHeight + paddingY * 2;
        const badgeX = x;
        const badgeY = y;

        ctx.fillStyle = badgeColor;
        ctx.beginPath();
        ctx.roundRect(badgeX, badgeY, badgeWidth, badgeHeight, badgeRadius);
        ctx.fill();

        // Auto-select text color for readability on the badge background
        const badgeTextColor = getBadgeTextColor(badgeColor);

        // Vertical center of the badge
        const badgeCenterY = badgeY + badgeHeight / 2;
        // Y of the first line's middle when all lines are centred as a block
        const firstLineMidY = lineCount > 1
            ? badgeCenterY - ((lineCount - 1) * lineSpacing) / 2
            : badgeCenterY;

        // Рисуем иконку внутри плашки (вертикально центрирована)
        // SVG-иконки тинтуются под цвет текста; растровые рисуются как есть
        if (el.iconEnabled && iconImg) {
            const iconX = x + paddingX;
            const iconY = badgeCenterY - iconHeight / 2;
            const iw = iconWidth - iconWidth * 0.1;
            const ih = iconHeight - iconHeight * 0.1;
            const iconSrc = el.iconCustom || el.icon || '';
            const isSvg = iconSrc.toLowerCase().includes('.svg');
            ctx.save();
            ctx.drawImage(iconImg, iconX, iconY, iw, ih);
            if (isSvg) {
                ctx.globalCompositeOperation = 'source-atop';
                ctx.fillStyle = badgeTextColor;
                ctx.fillRect(iconX, iconY, iw, ih);
            }
            ctx.restore();
        }

        // Рисуем текст внутри плашки (вертикально центрирован)
        ctx.fillStyle = badgeTextColor;
        ctx.font = `${fontSize}px ${fontFamily}`;
        ctx.textBaseline = 'middle';
        const textX = x + paddingX + iconWidth + iconGap;
        text.split('\n').forEach((line, i) => {
            ctx.fillText(line, textX, firstLineMidY + i * lineSpacing);
        });

    } else {
        // Без плашки

        // Рисуем иконку
        if (el.iconEnabled && iconImg) {
            const iconX = x;
            const iconY = y;
            ctx.drawImage(iconImg, iconX, iconY, iconWidth - (iconWidth * 0.1), iconHeight - (iconHeight * 0.1));
        }

        // Рисуем текст
        ctx.fillStyle = color;
        ctx.font = `${fontSize}px ${fontFamily}`;
        ctx.textBaseline = 'top';
        const textX = x + iconWidth + iconGap;
        drawMultilineText(ctx, text, textX, y, fontSize, lineHeight);
    }

    if (letterSpacing !== 0) {
        ctx.letterSpacing = '0px';
    }
}

// Получить CSS имя шрифта для баннера
function getBannerFontFamily(fontKey) {
    const fontMap = {
        'rt-light': 'RostelecomBasis-Light, Arial, sans-serif',
        'rt-regular': 'RostelecomBasis-Regular, Arial, sans-serif',
        'rt-medium': 'RostelecomBasis-Medium, Arial, sans-serif',
        'rt-bold': 'RostelecomBasis-Bold, Arial, sans-serif'
    };
    return fontMap[fontKey] || fontMap['rt-regular'];
}

// Контраст к теме ИНТЕРФЕЙСА АДМИНКИ — карточка без своего фона на холсте
// сидит на --canvas-bg (theme-variables.css), которая сама тёмная/светлая
// в зависимости от темы. Используется ТОЛЬКО для превью в канвасе
// (renderedExpertPreview) — держит карточку читаемой во время редактирования.
// НЕ используется для того, что реально уходит в письмо (renderedExpert,
// см. getExpertTextColor forEmail=true) — тема редактора и тема письма
// независимые вещи, и то, что было видно при СОЗДАНИИ карточки в тёмной теме
// админки, не обязано остаться видно на светлом фоне письма у получателя.
function getUiThemeAwareDefaultTextColor() {
    const theme = document.documentElement?.getAttribute('data-theme') || 'dark';
    return theme === 'light' ? '#1D2533' : '#ffffff';
}

// Возвращает цвет текста для блока эксперт по цвету фона.
// forEmail=true (по умолчанию) — рендер, который реально уходит в письмо
// (renderedExpert): без фона — всегда фиксированный тёмный, письмо почти
// всегда светлое, независимо от темы интерфейса, в которой карточку создали
// (тот же принцип, что у adaptColorForWhiteBackground() в emailGenerator.js).
// forEmail=false — рендер только для отображения в канвасе редактора
// (renderedExpertPreview, см. blockOperations.js renderExpertBlock): без
// фона — подстраивается под ТЕКУЩУЮ тему интерфейса, чтобы было видно при
// редактировании на тёмной "бумаге" холста.
function getExpertTextColor(bgColor, forEmail = true) {
    if (!bgColor || bgColor === 'transparent' || bgColor === '') {
        return forEmail ? '#1D2533' : getUiThemeAwareDefaultTextColor();
    }

    let r, g, b;
    const hex = bgColor.trim();
    if (hex.startsWith('#')) {
        const c = hex.slice(1);
        if (c.length === 3) {
            r = parseInt(c[0] + c[0], 16);
            g = parseInt(c[1] + c[1], 16);
            b = parseInt(c[2] + c[2], 16);
        } else {
            r = parseInt(c.slice(0, 2), 16);
            g = parseInt(c.slice(2, 4), 16);
            b = parseInt(c.slice(4, 6), 16);
        }
    } else if (hex.startsWith('rgb')) {
        const m = hex.match(/\d+/g);
        if (m) { r = +m[0]; g = +m[1]; b = +m[2]; }
    }
    if (r === undefined) return '#1D2533';
    const brightness = 0.299 * r + 0.587 * g + 0.114 * b;
    return brightness > 160 ? '#1D2533' : '#ffffff';
}

// ===== Эксперт: маска фото и подложка =====
// Профиль аудитории («Эксперт» → «Маска фото», «Скругление подложки») задаёт вид
// блока при отрисовке; настройка самого блока важнее профиля.
const EXPERT_PHOTO_MASKS = ['diamond', 'circle'];
const EXPERT_DEFAULT_CARD_RADIUS = 48;
const EXPERT_MAX_CARD_RADIUS = 48;
// Круг вписан так же, как скруглённый «ромб»: радиус чуть больше половины фото.
const EXPERT_CIRCLE_RADIUS_RATIO = 0.52;

/**
 * Маска фото и скругление подложки блока «Эксперт».
 *
 * @param {object} s - настройки блока
 * @returns {{photoMask: 'diamond'|'circle', cardRadius: number}}
 */
function getExpertAppearance(s) {
    const defaults = (typeof ProfileLoader !== 'undefined' && ProfileLoader.loaded)
        ? ProfileLoader.getBlockDefaults('expert')
        : null;
    const isSet = value => value !== undefined && value !== null && value !== '';
    const pick = key => (s && isSet(s[key])) ? s[key] : (defaults && defaults[key]);

    const mask = pick('photoMask');
    const rawRadius = pick('cardRadius');
    const radius = Number(rawRadius);
    return {
        photoMask: EXPERT_PHOTO_MASKS.includes(mask) ? mask : 'diamond',
        cardRadius: isSet(rawRadius) && Number.isFinite(radius)
            ? Math.min(Math.max(radius, 0), EXPERT_MAX_CARD_RADIUS)
            : EXPERT_DEFAULT_CARD_RADIUS,
    };
}

/**
 * Обрезает холст по маске фото. Начало координат — центр фото; после вызова
 * система координат не повёрнута.
 */
function clipExpertPhoto(ctx, mask, photoSize, roundRectPath) {
    if (mask === 'circle') {
        ctx.beginPath();
        ctx.arc(0, 0, photoSize * EXPERT_CIRCLE_RADIUS_RATIO, 0, Math.PI * 2);
        ctx.closePath();
        ctx.clip();
        return;
    }
    const half = photoSize / 2;
    ctx.rotate(45 * Math.PI / 180);
    // 45% от размера, как в CSS
    roundRectPath(ctx, -half, -half, photoSize, photoSize, photoSize * 0.45);
    ctx.closePath();
    ctx.clip();
    ctx.rotate(-45 * Math.PI / 180);
}

function renderExpertToDataUrl(block, callback, forEmail = true) {
    console.log('[EXPERT RENDER] Horizontal layout started', {
        blockId: block.id,
        photo: block.settings.photo ? 'loaded' : 'missing',
        scale: block.settings.scale,
        positionX: block.settings.positionX,
        positionY: block.settings.positionY
    });

    const s = block.settings;
    const { LOGICAL_WIDTH, SCALE_FACTOR } = CANVAS_CONFIG;
    const appearance = getExpertAppearance(s);

    const isLite = (s.variant || 'full') === 'lite';

    // Высота блока (как было)
    const logicalHeight = 203;
    const realHeight = logicalHeight * SCALE_FACTOR;

    // Ширина: full = ширина контента письма (TABLE_WIDTH - 2×contentPadding,
    // как у текста/заголовка — карточка вписывается в обычные поля, а не
    // растягивается на всю ширину письма как баннер), lite = ровно под
    // фото-контейнер. Раньше full всегда рендерилась на LOGICAL_WIDTH (600) —
    // блок не входит в список full-width исключений в generateEmailHTML,
    // так что 600px-картинка раздувала 546px-слот (см. emailGenerator.js).
    // containerX=16, containerSize=171, rightPadding=16 => 203
    const liteWidth = 16 + 171 + 16;
    const contentPadding = (typeof ProfileLoader !== 'undefined' && ProfileLoader.loaded)
        ? ProfileLoader.getContentPadding() : 27;
    const logicalWidth = isLite ? liteWidth : (LOGICAL_WIDTH - contentPadding * 2);
    const realWidth = logicalWidth * SCALE_FACTOR;

    const canvas = document.createElement('canvas');
    canvas.width = realWidth;
    canvas.height = realHeight;

    const ctx = canvas.getContext('2d');
    ctx.scale(SCALE_FACTOR, SCALE_FACTOR);

    // ===== ФОН КАРТОЧКИ СО СКРУГЛЁННЫМИ УГЛАМИ =====

    function roundRectPath(ctx, x, y, w, h, r) {
        const radius = Math.min(r, w / 2, h / 2);
        ctx.beginPath();
        ctx.moveTo(x + radius, y);
        ctx.lineTo(x + w - radius, y);
        ctx.quadraticCurveTo(x + w, y, x + w, y + radius);
        ctx.lineTo(x + w, y + h - radius);
        ctx.quadraticCurveTo(x + w, y + h, x + w - radius, y + h);
        ctx.lineTo(x + radius, y + h);
        ctx.quadraticCurveTo(x, y + h, x, y + h - radius);
        ctx.lineTo(x, y + radius);
        ctx.quadraticCurveTo(x, y, x + radius, y);
        ctx.closePath();
    }

    ctx.save();
    roundRectPath(ctx, 0, 0, logicalWidth, logicalHeight, appearance.cardRadius);
    ctx.clip();

    const bg = s.bgColor;

    // если фон задан и он не "transparent" — рисуем фон,
    // иначе оставляем прозрачный
    if (bg && bg !== 'transparent') {
        ctx.fillStyle = bg;
        ctx.fillRect(0, 0, logicalWidth, logicalHeight);
    }


    // ===== КОНТЕЙНЕР 171×171 ДЛЯ АВАТАРА (как в HTML) =====
    const containerX = 16;
    const containerY = 16;
    const containerSize = 171;

    const photoSize = 130;        // внутренний ромб 130×130
    const photoHalf = photoSize / 2;

    const centerX = containerX + containerSize / 2;
    const centerY = containerY + containerSize / 2;

    const photoImg = new Image();
    photoImg.crossOrigin = 'anonymous';
    photoImg.src = s.photo || 'images/expert-placeholder.png';

    photoImg.onload = () => {
        // ===== РИСУЕМ ФОТО В ВИДЕ РОМБА =====
        ctx.save();
        ctx.translate(centerX, centerY);

        // маска фото: ромб (скруглённый квадрат 130×130) или круг
        clipExpertPhoto(ctx, appearance.photoMask, photoSize, roundRectPath);

        const scale = (s.scale || 115) / 100;
        const offsetX = (s.positionX || 0) / 100 * photoSize * 2;
        const offsetY = (s.positionY || 0) / 100 * photoSize * 2;

        ctx.translate(offsetX, offsetY);
        ctx.scale(scale, scale);

        // Вычисляем размеры для cover (как object-fit: cover)
        const imgAspect = photoImg.width / photoImg.height;
        const boxAspect = 1; // квадрат

        let drawWidth, drawHeight, drawX, drawY;

        if (imgAspect > boxAspect) {
            // Изображение шире - масштабируем по высоте
            drawHeight = photoSize;
            drawWidth = photoSize * imgAspect;
            drawX = -drawWidth / 2;
            drawY = -drawHeight / 2;
        } else {
            // Изображение выше - масштабируем по ширине
            drawWidth = photoSize;
            drawHeight = photoSize / imgAspect;
            drawX = -drawWidth / 2;
            drawY = -drawHeight / 2;
        }

        ctx.drawImage(photoImg, drawX, drawY, drawWidth, drawHeight);
        ctx.restore();

        // Рамка ромба (как border:2px solid #374151)
        ctx.save();
        ctx.translate(centerX, centerY);
        ctx.rotate(45 * Math.PI / 180);
        // ctx.strokeStyle = '#374151';
        ctx.lineWidth = 0;
        roundRectPath(
            ctx,
            -photoHalf,
            -photoHalf,
            photoSize,
            photoSize,
            photoSize * 0.45
        );
        ctx.restore();

        // ===== ФУНКЦИЯ ДЛЯ ТЕКСТОВ + БЕЙДЖА =====
        const drawTextAndFinish = () => {
            const textX = containerX + containerSize + 16; // 16 (отступ слева) + 171 + 16
            const textY = 40;
            const textWidth = logicalWidth - textX - 24;

            const isLite = (s.variant || 'full') === 'lite';

            if (!isLite) {
                const textColor = getExpertTextColor(s.bgColor, forEmail);
                const nameLineHeight = 18;
                const titleTop = textY + 22;
                const titleLineHeight = 16;
                const bioGap = 8;
                // Имя
                ctx.font = 'bold 15px Arial, sans-serif';
                ctx.fillStyle = textColor;
                ctx.textBaseline = 'top';
                wrapText(ctx, s.name || 'Имя эксперта', textX, textY, textWidth, nameLineHeight);

                // Должность
                ctx.font = '12px Arial, sans-serif';
                ctx.fillStyle = textColor;
                const titleMetrics = wrapText(ctx, s.title || 'Должность', textX, titleTop, textWidth, titleLineHeight);

                // Био
                ctx.font = '13px Arial, sans-serif';
                ctx.fillStyle = textColor;
                const bioTop = titleTop + titleMetrics.height + bioGap;
                wrapText(ctx, s.bio || 'Краткое описание эксперта', textX, bioTop, textWidth, 18);
            }


            // снимаем clip скруглённого прямоугольника
            ctx.restore();

            const dataUrl = canvas.toDataURL('image/png');
            callback({
                dataUrl: dataUrl,
                width: logicalWidth  // full = ширина контента (546 при дефолте), lite = liteWidth
            });
        };

        // ===== БЕЙДЖ (иконка), ТОЧНО КАК В HTML: bottom:5px; right:-10px; =====
        if (s.badgeIcon) {
            const badgeImg = new Image();
            badgeImg.crossOrigin = 'anonymous';
            badgeImg.src = s.badgeIcon;

            badgeImg.onload = () => {
                const badgeSize = 45;

                // Используем badgePositionX и badgePositionY (проценты 0-100)
                const badgeX = s.badgePositionX ?? 100; // по умолчанию справа
                const badgeY = s.badgePositionY ?? 100; // по умолчанию снизу

                // Вычисляем позицию в пикселях
                // 0% = containerX, 100% = containerX + containerSize - badgeSize
                const badgeLeft = containerX + (containerSize - badgeSize) * (badgeX / 100);
                const badgeTop = containerY + (containerSize - badgeSize) * (badgeY / 100);

                ctx.drawImage(badgeImg, badgeLeft, badgeTop, badgeSize, badgeSize);
                drawTextAndFinish();
            };

            badgeImg.onerror = () => {
                drawTextAndFinish();
            };
        } else {
            drawTextAndFinish();
        }
    };

    photoImg.onerror = () => {
        console.warn('Не удалось загрузить фото эксперта');
        ctx.restore(); // снимем clip
        callback(null);
    };
}

/**
 * Гарантирует, что у блока-кнопки есть растровая картинка (renderedButton).
 * Без неё в письмо уходит запасной HTML (другой шрифт/вес, Outlook его
 * искажает), поэтому вызывается при добавлении блока и перед сборкой письма.
 *
 * @param {Object} block
 * @param {number} [columnsCount=1] - число колонок в строке с кнопкой
 * @returns {Promise<void>}
 */
function ensureButtonRendered(block, columnsCount = 1) {
    return new Promise((resolve) => {
        const s = block && block.settings;
        if (!s || block.type !== 'button' || s.renderedButton) {
            resolve();
            return;
        }
        s._isInColumn = columnsCount > 1;
        s._columnsCount = columnsCount;
        renderButtonToDataUrl(block, (result) => {
            if (result && result.dataUrl) {
                s.renderedButton = result.dataUrl;
                s.renderedButtonW = result.width || null;
                s.renderedButtonH = result.height || null;
            }
            resolve();
        });
    });
}

function renderButtonToDataUrl(block, callback) {
    if (!_rtFontsSettled && _rtFontsSupported()) {
        whenRtFontsReady(() => renderButtonToDataUrl(block, callback));
        return;
    }
    const s = block.settings || {};
    const fullText = s.text || 'Кнопка';

    const autoStyle = getButtonAutoStyle(s);
    const isMif = autoStyle.isMif;
    const isAlpina = autoStyle.isAlpina;
    const renderColor = autoStyle.color;
    const renderIcon = autoStyle.icon;

    const text = fullText.length > 25 ? fullText.slice(0, 25) + '…' : fullText;

    const scale = 1;
    const basePaddingX = 18;
    const baseRadius = 6;

    const columnsCount = Number(s._columnsCount || 1);
    const baseFontSize = (columnsCount >= 4) ? 12 : 14;
    const baseHeight = (columnsCount >= 4) ? 31 : 45;

    const paddingX = basePaddingX * scale;
    const rectHeight = baseHeight * scale;
    const radius = baseRadius * scale;
    // Явно заданный s.fontSize переопределяет авто-логику (14px/12px по
    // числу колонок) — высота/паддинг кнопки при этом не пересчитываются.
    // В 4-колоночной раскладке колонки узкие — даже ручной размер не
    // должен превышать 14px, иначе текст не влезает.
    const effectiveFontSize = Number(s.fontSize) || (baseFontSize * scale);
    const fontSize = columnsCount >= 4 ? Math.min(effectiveFontSize, 14) : effectiveFontSize;

    const hasIcon = !!(renderIcon && renderIcon !== 'none' && renderIcon.length > 0);

    const measureCanvas = document.createElement('canvas');
    const mctx = measureCanvas.getContext('2d');
    mctx.font = `500 ${fontSize}px RostelecomBasis-Medium, sans-serif`;
    const textWidth = mctx.measureText(text).width;
    measureCanvas.width = 0;

    const rectWidth = textWidth + paddingX * 2;
    const gap = 0;
    const iconSize = hasIcon ? rectHeight : 0;

    const totalWidth = rectWidth + (hasIcon ? iconSize + gap : 0);
    const totalHeight = rectHeight;

    const SCALE = 2;
    const canvas = document.createElement('canvas');
    canvas.width = Math.round(totalWidth * SCALE);
    canvas.height = Math.round(totalHeight * SCALE);

    const ctx = canvas.getContext('2d');
    ctx.scale(SCALE, SCALE);

    function draw(iconImg) {
        ctx.clearRect(0, 0, totalWidth, totalHeight);

        let rectX = 0;

        if (iconImg) {
            ctx.drawImage(iconImg, 0, 0, iconSize, iconSize);
            rectX = iconSize + gap;
        }

        ctx.save();
        roundRectPath(ctx, rectX, 0, rectWidth, rectHeight, radius);
        ctx.fillStyle = renderColor;
        ctx.fill();
        ctx.restore();

        ctx.font = `500 ${fontSize}px RostelecomBasis-Medium, sans-serif`;
        ctx.fillStyle = (isMif || isAlpina)
            ? '#ffffff'
            : getReadableTextColor(renderColor);

        ctx.textBaseline = 'middle';
        ctx.fillText(text, rectX + paddingX, totalHeight / 2);

        callback({
            dataUrl: canvas.toDataURL('image/png'),
            width: totalWidth,
            height: totalHeight
        });
    }

    if (hasIcon) {
        const img = new Image();
        img.crossOrigin = 'anonymous';
        img.src = renderIcon;

        img.onload = () => draw(img);
        img.onerror = () => {
            console.warn('Не удалось загрузить иконку кнопки', renderIcon);
            draw(null);
        };
    } else {
        draw(null);
    }
}

function renderListBulletsToDataUrls(block, callback) {
    const s = block.settings || {};
    const items = s.items || [];
    const isNumbered = s.listStyle === 'numbered';

    if (items.length === 0) {
        block.settings.renderedBullets = [];
        block.settings.renderedBulletFlat = null;
        if (callback) callback([]);
        return;
    }

    // Обычный (не нумерованный) список — растрируем ОДНУ иконку буллита в
    // самодостаточный data:URL и переиспользуем её для всех пунктов. Без
    // этого <img src> ссылается на путь вида bullets/*.png, который в
    // редакторе резолвится относительно локального сервера приложения, а в
    // реально отправленном письме превращается в битую картинку (получатель
    // не может достучаться до этого сервера) — см. renderFlatBulletToDataUrl.
    if (!isNumbered) {
        block.settings.renderedBullets = [];
        renderFlatBulletToDataUrl(block, () => {
            if (callback) callback([]);
        });
        return;
    }

    const bulletSize = s.bulletSize || 20;
    const bulletSrc = s.bulletCustom || ((BULLET_TYPES.find(b => b.id === s.bulletType || b.src === s.bulletType) || BULLET_TYPES[0])?.src || null);

    const SCALE = 2;
    const numberFontSize = Math.max(10, Math.round(bulletSize * 0.45));

    const results = new Array(items.length);
    let remaining = items.length;

    function done() {
        remaining--;
        if (remaining <= 0) {
            block.settings.renderedBullets = results;
            if (callback) callback(results);
        }
    }

    // Функция для определения яркости изображения
    function getImageBrightness(img, size) {
        const tempCanvas = document.createElement('canvas');
        tempCanvas.width = size;
        tempCanvas.height = size;
        const tempCtx = tempCanvas.getContext('2d');
        tempCtx.drawImage(img, 0, 0, size, size);

        const imageData = tempCtx.getImageData(0, 0, size, size);
        const data = imageData.data;
        let totalBrightness = 0;
        let pixelCount = 0;

        // Вычисляем среднюю яркость (игнорируем полностью прозрачные пиксели)
        for (let i = 0; i < data.length; i += 4) {
            const alpha = data[i + 3];
            if (alpha > 50) { // учитываем только непрозрачные пиксели
                const r = data[i];
                const g = data[i + 1];
                const b = data[i + 2];
                // Формула яркости (относительная светимость)
                const brightness = (0.299 * r + 0.587 * g + 0.114 * b);
                totalBrightness += brightness;
                pixelCount++;
            }
        }

        return pixelCount > 0 ? totalBrightness / pixelCount : 128;
    }

    function drawForIndex(index, baseImg) {
        const canvas = document.createElement('canvas');
        canvas.width = bulletSize * SCALE;
        canvas.height = bulletSize * SCALE;
        const ctx = canvas.getContext('2d');
        ctx.scale(SCALE, SCALE);

        // фон-буллит: либо картинка, либо кружок
        let textColor = '#ffffff'; // по умолчанию белый

        if (baseImg) {
            ctx.drawImage(baseImg, 0, 0, bulletSize, bulletSize);
            // Определяем яркость иконки
            const brightness = getImageBrightness(baseImg, bulletSize);
            // Если яркость больше 160 (светлая иконка) - используем тёмный текст
            textColor = brightness > 160 ? '#1D2533' : '#ffffff';
        } else {
            // Для фиолетового кружка (#a855f7) оставляем белый текст
            ctx.fillStyle = '#a855f7';
            ctx.beginPath();
            ctx.arc(bulletSize / 2, bulletSize / 2, bulletSize / 2, 0, Math.PI * 2);
            ctx.fill();
            textColor = '#ffffff';
        }

        // номер
        const startNumber = s.startNumber != null ? s.startNumber : 1;
        const num = index + startNumber;
        const numLabel = (s.numberFormat === 'plain') ? String(num) : (num < 10 ? '0' + num : String(num));

        ctx.font = `${numberFontSize}px RostelecomBasis-Light, sans-serif`;
        ctx.fillStyle = textColor;
        ctx.textAlign = 'center';
        ctx.textBaseline = 'middle';
        ctx.fillText(numLabel, bulletSize / 2, bulletSize / 2 + numberFontSize * 0.1);

        results[index] = canvas.toDataURL('image/png');
        canvas.width = 0;
        done();
    }

    // грузим базовый bullet-икон, если он есть
    if (bulletSrc) {
        const img = new Image();
        img.crossOrigin = 'anonymous';
        img.src = bulletSrc;

        img.onload = () => {
            items.forEach((_, idx) => drawForIndex(idx, img));
        };

        img.onerror = () => {
            console.warn('Не удалось загрузить иконку буллита', bulletSrc);
            items.forEach((_, idx) => drawForIndex(idx, null));
        };
    } else {
        items.forEach((_, idx) => drawForIndex(idx, null));
    }
}

// Растрирует иконку буллита (без номера) в самодостаточный data:URL —
// используется для обычных (не нумерованных) списков, см. вызов из
// renderListBulletsToDataUrls.
function renderFlatBulletToDataUrl(block, callback) {
    const s = block.settings || {};
    const bulletSize = s.bulletSize || 20;
    const bulletSrc = s.bulletCustom || ((BULLET_TYPES.find(b => b.id === s.bulletType || b.src === s.bulletType) || BULLET_TYPES[0])?.src || null);

    // Счётчик поколений: выбор иконки в панели настроек бьёт по
    // updateBlockSetting ДВА раза подряд (сброс bulletCustom, потом сама
    // bulletType) — каждый вызов запускает свою асинхронную загрузку
    // картинки, и они могут завершиться в любом порядке. Без этой проверки
    // более старый (уже неактуальный) вызов может завершиться ПОСЛЕ нового
    // и затереть результат устаревшей иконкой.
    const gen = (block.settings._bulletRenderGen = (block.settings._bulletRenderGen || 0) + 1);

    // Нет иконки (цветной кружок) — рендерить нечего, кружок и так рисуется CSS.
    if (!bulletSrc) {
        block.settings.renderedBulletFlat = null;
        if (callback) callback(null);
        return;
    }

    // Уже самодостаточный data:URL (например, загруженная пользователем своя иконка).
    if (bulletSrc.startsWith('data:')) {
        block.settings.renderedBulletFlat = bulletSrc;
        if (callback) callback(bulletSrc);
        return;
    }

    // Мелкий булит (3–5px) в 2x — это PNG 6–10px: кружок выглядит угловатым.
    // Рендерим не меньше 64px по стороне, клиент сам уменьшит до нужного размера.
    const SCALE = Math.max(2, Math.ceil(64 / bulletSize));
    const img = new Image();
    img.crossOrigin = 'anonymous';
    img.src = bulletSrc;

    img.onload = () => {
        if (block.settings._bulletRenderGen !== gen) return;
        const canvas = document.createElement('canvas');
        canvas.width = bulletSize * SCALE;
        canvas.height = bulletSize * SCALE;
        const ctx = canvas.getContext('2d');
        ctx.scale(SCALE, SCALE);
        ctx.imageSmoothingQuality = 'high';
        ctx.drawImage(img, 0, 0, bulletSize, bulletSize);
        block.settings.renderedBulletFlat = canvas.toDataURL('image/png');
        canvas.width = 0;
        if (callback) callback(block.settings.renderedBulletFlat);
    };
    img.onerror = () => {
        if (block.settings._bulletRenderGen !== gen) return;
        console.warn('Не удалось загрузить иконку буллита', bulletSrc);
        block.settings.renderedBulletFlat = null;
        if (callback) callback(null);
    };
}

function roundRectPath(ctx, x, y, w, h, r) {
    const radius = Math.min(r, w / 2, h / 2);
    ctx.beginPath();
    ctx.moveTo(x + radius, y);
    ctx.lineTo(x + w - radius, y);
    ctx.quadraticCurveTo(x + w, y, x + w, y + radius);
    ctx.lineTo(x + w, y + h - radius);
    ctx.quadraticCurveTo(x + w, y + h, x + w - radius, y + h);
    ctx.lineTo(x + radius, y + h);
    ctx.quadraticCurveTo(x, y + h, x, y + h - radius);
    ctx.lineTo(x, y + radius);
    ctx.quadraticCurveTo(x, y, x + radius, y);
    ctx.closePath();
}

function wrapText(ctx, text, x, y, maxWidth, lineHeight) {
    const words = String(text || '').split(' ');
    let line = '';
    let currentY = y;

    for (let n = 0; n < words.length; n++) {
        const testLine = line + words[n] + ' ';
        const metrics = ctx.measureText(testLine);
        const testWidth = metrics.width;

        if (testWidth > maxWidth && n > 0) {
            ctx.fillText(line, x, currentY);
            line = words[n] + ' ';
            currentY += lineHeight;
        } else {
            line = testLine;
        }
    }
    ctx.fillText(line, x, currentY);
    return {
        lastY: currentY,
        height: currentY - y + lineHeight
    };
}
// Рендеринг иконки для блока "Важно"
function renderImportantIconToDataUrl(block, callback) {
    const s = block.settings || {};
    const iconSrc = s.icon;

    // Если иконки нет, возвращаем null
    if (!iconSrc) {
        callback(null);
        return;
    }

    const SIZE = 60; // Размер иконки
    const SCALE = 2; // Для retina

    const canvas = document.createElement('canvas');
    canvas.width = SIZE * SCALE;
    canvas.height = SIZE * SCALE;

    const ctx = canvas.getContext('2d');
    ctx.scale(SCALE, SCALE);

    const img = new Image();
    img.crossOrigin = 'anonymous';

    img.onload = function () {
        // Рисуем иконку с сохранением пропорций
        const aspectRatio = img.width / img.height;
        let drawWidth = SIZE;
        let drawHeight = SIZE;
        let offsetX = 0;
        let offsetY = 0;

        if (aspectRatio > 1) {
            // Широкая картинка
            drawHeight = SIZE / aspectRatio;
            offsetY = (SIZE - drawHeight) / 2;
        } else if (aspectRatio < 1) {
            // Высокая картинка
            drawWidth = SIZE * aspectRatio;
            offsetX = (SIZE - drawWidth) / 2;
        }

        ctx.drawImage(img, offsetX, offsetY, drawWidth, drawHeight);

        const dataUrl = canvas.toDataURL('image/png');
        callback(dataUrl);
    };

    img.onerror = function () {
        console.error('Ошибка загрузки иконки для блока "Важно"');
        callback(null);
    };

    img.src = iconSrc;
}

// Рендеринг блока картинки
function renderImageToDataUrl(block, callback) {
    const s = block.settings || {};
    const imageSrc = s.src;

    console.log('[IMAGE RENDER] Starting render for image block:', {
        src: imageSrc ? imageSrc.substring(0, 50) + '...' : 'NO SRC',
        width: s.width,
        borderRadius: s.borderRadius,
        aspectRatio: s.aspectRatio
    });

    // Если картинки нет, возвращаем null
    if (!imageSrc) {
        console.log('[IMAGE RENDER] No source, skipping render');
        callback(null);
        return;
    }

    const SCALE = 2; // Для retina
    const MAX_WIDTH = 600; // АБСОЛЮТНЫЙ МАКСИМУМ
    // Получаем border-radius для каждого угла
    let borderRadii;
    if (s.borderRadiusMode === 'each') {
        borderRadii = [
            s.borderRadiusTL || 0,
            s.borderRadiusTR || 0,
            s.borderRadiusBR || 0,
            s.borderRadiusBL || 0
        ];
    } else {
        const r = s.borderRadiusAll || 0;
        borderRadii = [r, r, r, r];
    }

    const img = new Image();
    img.crossOrigin = 'anonymous';

    img.onload = function () {
        console.log('[IMAGE RENDER] Image loaded. Original size:', img.width, 'x', img.height);

        // ШАГ 1: Определяем целевую ширину
        let sourceWidth = img.width;
        let sourceHeight = img.height;

        if (sourceWidth > MAX_WIDTH) {
            const aspectRatio = sourceWidth / sourceHeight;
            sourceWidth = MAX_WIDTH;
            sourceHeight = Math.round(MAX_WIDTH / aspectRatio);
        }

        // ШАГ 2: Применяем настройки пользователя
        let targetWidth;

        if (s.width === 'auto') {
            targetWidth = sourceWidth;
        } else if (s.width && s.width.includes('%')) {
            const percent = parseInt(s.width);
            targetWidth = Math.round(sourceWidth * percent / 100);
        } else if (s.width && s.width.includes('px')) {
            targetWidth = Math.min(parseInt(s.width), sourceWidth);
        } else {
            targetWidth = sourceWidth;
        }

        targetWidth = Math.min(targetWidth, MAX_WIDTH);

        // ШАГ 3: Рассчитываем высоту с учётом aspectRatio
        let targetHeight;
        const aspectRatio = s.aspectRatio || 'original';

        if (aspectRatio === 'original') {
            targetHeight = Math.round(targetWidth / (img.width / img.height));
        } else {
            // Парсим соотношение сторон (например '16:9')
            const [w, h] = aspectRatio.split(':').map(Number);
            targetHeight = Math.round(targetWidth / (w / h));
        }

        console.log('[IMAGE RENDER] Final render size:', targetWidth, 'x', targetHeight, 'aspectRatio:', aspectRatio);

        const canvas = document.createElement('canvas');
        canvas.width = targetWidth * SCALE;
        canvas.height = targetHeight * SCALE;

        const ctx = canvas.getContext('2d');
        ctx.scale(SCALE, SCALE);

        // Рисуем со скруглением
        ctx.beginPath();
        ctx.roundRect(0, 0, targetWidth, targetHeight, borderRadii);
        ctx.clip();

        // Рисуем картинку с обрезкой (cover)
        const imgAspect = img.width / img.height;
        const targetAspect = targetWidth / targetHeight;

        let drawWidth, drawHeight, drawX, drawY;

        if (imgAspect > targetAspect) {
            // Картинка шире — обрезаем по бокам
            drawHeight = targetHeight;
            drawWidth = targetHeight * imgAspect;
            drawX = (targetWidth - drawWidth) / 2;
            drawY = 0;
        } else {
            // Картинка выше — обрезаем сверху/снизу
            drawWidth = targetWidth;
            drawHeight = targetWidth / imgAspect;
            drawX = 0;
            drawY = (targetHeight - drawHeight) / 2;
        }

        ctx.drawImage(img, drawX, drawY, drawWidth, drawHeight);

        const dataUrl = canvas.toDataURL('image/png');
        console.log('[IMAGE RENDER] Render complete! DataURL length:', dataUrl.length);
        callback({
            dataUrl: dataUrl,
            width: targetWidth,
            height: targetHeight
        });
    };

    img.onerror = function () {
        console.error('[IMAGE RENDER] Error loading image');
        callback(null);
    };

    img.src = imageSrc;
}
// Вертикальный рендеринг эксперта для колонок
function renderExpertVerticalToDataUrl(block, columnWidth, callback, forEmail = true) {
    console.log('[EXPERT RENDER] Vertical layout started', {
        blockId: block.id,
        columnWidth: columnWidth,
        photo: block.settings.photo ? 'loaded' : 'missing',
        scale: block.settings.scale,
        positionX: block.settings.positionX,
        positionY: block.settings.positionY
    });

    const s = block.settings;
    const SCALE_FACTOR = 2;
    const appearance = getExpertAppearance(s);

    const logicalWidth = columnWidth || 300;
    const realWidth = logicalWidth * SCALE_FACTOR;

    // Размеры
    const photoContainerSize = Math.min(171, logicalWidth - 32); // max 171px или меньше если колонка узкая
    const photoSize = Math.min(130, photoContainerSize * 0.76);
    const photoHalf = photoSize / 2;
    const padding = 16;

    // Высота: фото + отступ + текст
    const photoAreaHeight = photoContainerSize + padding * 2;
    const isLite = (s.variant || 'full') === 'lite';
    const textAreaHeight = isLite ? 0 : 120;
    const logicalHeight = photoAreaHeight + textAreaHeight;
    const realHeight = logicalHeight * SCALE_FACTOR;

    const canvas = document.createElement('canvas');
    canvas.width = realWidth;
    canvas.height = realHeight;

    const ctx = canvas.getContext('2d');
    ctx.scale(SCALE_FACTOR, SCALE_FACTOR);

    // Фон со скруглёнными углами
    function roundRectPath(ctx, x, y, w, h, r) {
        const radius = Math.min(r, w / 2, h / 2);
        ctx.beginPath();
        ctx.moveTo(x + radius, y);
        ctx.lineTo(x + w - radius, y);
        ctx.quadraticCurveTo(x + w, y, x + w, y + radius);
        ctx.lineTo(x + w, y + h - radius);
        ctx.quadraticCurveTo(x + w, y + h, x + w - radius, y + h);
        ctx.lineTo(x + radius, y + h);
        ctx.quadraticCurveTo(x, y + h, x, y + h - radius);
        ctx.lineTo(x, y + radius);
        ctx.quadraticCurveTo(x, y, x + radius, y);
        ctx.closePath();
    }

    ctx.save();
    roundRectPath(ctx, 0, 0, logicalWidth, logicalHeight, appearance.cardRadius);
    ctx.clip();

    const bg = s.bgColor;
    if (bg && bg !== 'transparent') {
        ctx.fillStyle = bg;
        ctx.fillRect(0, 0, logicalWidth, logicalHeight);
    }

    // Центрируем фото по горизонтали
    // Размещаем фото слева (как текст)
    const centerX = padding + photoContainerSize / 2;
    const centerY = padding + photoContainerSize / 2;

    const photoImg = new Image();
    photoImg.crossOrigin = 'anonymous';
    photoImg.src = s.photo || 'images/expert-placeholder.png';

    photoImg.onload = () => {
        // Рисуем фото в маске: ромб или круг
        ctx.save();
        ctx.translate(centerX, centerY);

        clipExpertPhoto(ctx, appearance.photoMask, photoSize, roundRectPath);

        const scale = (s.scale || 115) / 100;
        const offsetX = (s.positionX || 0) / 100 * photoSize * 2;
        const offsetY = (s.positionY || 0) / 100 * photoSize * 2;

        ctx.translate(offsetX, offsetY);
        ctx.scale(scale, scale);

        // Вычисляем размеры для cover (как object-fit: cover)
        const imgAspect = photoImg.width / photoImg.height;
        const boxAspect = 1; // квадрат

        let drawWidth, drawHeight, drawX, drawY;

        if (imgAspect > boxAspect) {
            // Изображение шире - масштабируем по высоте
            drawHeight = photoSize;
            drawWidth = photoSize * imgAspect;
            drawX = -drawWidth / 2;
            drawY = -drawHeight / 2;
        } else {
            // Изображение выше - масштабируем по ширине
            drawWidth = photoSize;
            drawHeight = photoSize / imgAspect;
            drawX = -drawWidth / 2;
            drawY = -drawHeight / 2;
        }

        ctx.drawImage(photoImg, drawX, drawY, drawWidth, drawHeight);
        ctx.restore();

        // Рамка ромба
        ctx.save();
        ctx.translate(centerX, centerY);
        ctx.rotate(45 * Math.PI / 180);
        // ctx.strokeStyle = '#374151';
        ctx.lineWidth = 0;
        roundRectPath(ctx, -photoHalf, -photoHalf, photoSize, photoSize, photoSize * 0.45);
        // ctx.stroke();
        ctx.restore();

        const drawTextAndFinish = () => {
            const textY = photoAreaHeight;
            const textX = padding;
            const textWidth = logicalWidth - padding * 2;
            const nameLineHeight = 18;
            const titleTop = textY + 20;
            const titleLineHeight = 16;
            const bioGap = 8;

            const textColorV = getExpertTextColor(s.bgColor, forEmail);
            // Имя (слева)
            ctx.font = 'bold 15px Arial, sans-serif';
            ctx.fillStyle = textColorV;
            ctx.textBaseline = 'top';
            ctx.textAlign = 'left';
            ctx.fillText(s.name || 'Имя эксперта', textX, textY);

            // Должность (слева)
            ctx.font = '12px Arial, sans-serif';
            ctx.fillStyle = textColorV;
            const titleMetrics = wrapText(ctx, s.title || 'Должность', textX, titleTop, textWidth, titleLineHeight);

            // Био (слева, с переносами)
            ctx.font = '13px Arial, sans-serif';
            ctx.fillStyle = textColorV;
            const bioTop = titleTop + titleMetrics.height + bioGap;
            wrapText(ctx, s.bio || 'Краткое описание эксперта', textX, bioTop, textWidth, 18);

            const dataUrl = canvas.toDataURL('image/png');
            callback({
                dataUrl: dataUrl,
                width: logicalWidth
            });
        };

        // Бейдж
        if (s.badgeIcon) {
            const badgeImg = new Image();
            badgeImg.crossOrigin = 'anonymous';
            badgeImg.src = s.badgeIcon;

            const badgeSize = Math.min(42, photoContainerSize * 0.25);

            // Используем badgePositionX и badgePositionY
            const badgeX = s.badgePositionX ?? 100;
            const badgeY = s.badgePositionY ?? 100;

            // Вычисляем позицию относительно контейнера фото
            const badgeLeft = (centerX - photoContainerSize / 2) + (photoContainerSize - badgeSize) * (badgeX / 100);
            const badgeTop = (centerY - photoContainerSize / 2) + (photoContainerSize - badgeSize) * (badgeY / 100);


            badgeImg.onload = () => {
                ctx.drawImage(badgeImg, badgeLeft, badgeTop, badgeSize, badgeSize);
                drawTextAndFinish();
            };

            badgeImg.onerror = () => {
                drawTextAndFinish();
            };
        } else {
            drawTextAndFinish();
        }
    };

    photoImg.onerror = () => {
        console.warn('Не удалось загрузить фото эксперта');
        ctx.restore();
        callback(null);
    };
}

function getAdvancedBannerGradientConfig({
    width,
    height,
    angle,
    centerX,
    centerY,
    balance
}) {
    const safeAngle = Number(angle) || 0;
    const safeCenterX = clamp(Number(centerX) || 50, 0, 100);
    const safeCenterY = clamp(Number(centerY) || 50, 0, 100);
    const safeBalance = Math.max(1, Number(balance) || 100);

    const cx = width * (safeCenterX / 100);
    const cy = height * (safeCenterY / 100);

    const radians = safeAngle * Math.PI / 180;
    const dx = Math.cos(radians);
    const dy = Math.sin(radians);

    const baseLength = Math.sqrt(width * width + height * height);
    const halfLength = (baseLength * safeBalance / 100) / 2;

    const x0 = cx - dx * halfLength;
    const y0 = cy - dy * halfLength;
    const x1 = cx + dx * halfLength;
    const y1 = cy + dy * halfLength;

    return { x0, y0, x1, y1 };
}

function applyOpacityToHex(hex, opacityPercent) {
    if (!hex || typeof hex !== 'string') return 'rgba(0,0,0,1)';

    let normalized = hex.replace('#', '').trim();
    if (normalized.length === 3) {
        normalized = normalized.split('').map(ch => ch + ch).join('');
    }
    if (normalized.length !== 6) return 'rgba(0,0,0,1)';

    const r = parseInt(normalized.slice(0, 2), 16);
    const g = parseInt(normalized.slice(2, 4), 16);
    const b = parseInt(normalized.slice(4, 6), 16);
    const a = clamp(Number(opacityPercent) || 100, 0, 100) / 100;

    return `rgba(${r}, ${g}, ${b}, ${a})`;
}

function clamp(value, min, max) {
    return Math.min(max, Math.max(min, value));
}

function getBannerGradientStopsForRender(settings) {
    if (Array.isArray(settings.gradientStops) && settings.gradientStops.length >= 2) {
        return normalizeRenderGradientStops(settings.gradientStops);
    }

    // Дефолтный градиент зависит от режима:
    // mask → градиент на левом блоке, стартовый цвет = leftBlockColor
    // rounded → градиент на фоне, стартовый цвет = backgroundColor
    const mode = settings.rightImageMode || 'mask';
    const baseColor = (mode === 'mask')
        ? (settings.leftBlockColor != null ? settings.leftBlockColor : '#1D2533')
        : (settings.backgroundColor != null ? settings.backgroundColor : '#7700FF');

    return normalizeRenderGradientStops([
        {
            id: 1,
            color: baseColor,
            opacity: 100,
            position: Number(settings.gradientStart ?? 0)
        },
        {
            id: 2,
            color: settings.gradientColor || '#A855F7',
            opacity: Number(settings.gradientOpacity ?? 100),
            position: Number(settings.gradientEnd ?? 100)
        }
    ]);
}

function getBannerTargetGradientForRender(settings, target) {
    if (typeof getBannerGradientState === 'function') {
        const state = getBannerGradientState(settings, target);
        return {
            enabled: Boolean(state.enabled),
            angle: Number(state.angle ?? 0),
            centerX: Number(state.centerX ?? 50),
            centerY: Number(state.centerY ?? 50),
            balance: Number(state.balance ?? 100),
            stops: normalizeRenderGradientStops(state.stops || [])
        };
    }

    return {
        enabled: Boolean(settings.gradientEnabled),
        angle: Number(settings.gradientAngle ?? 0),
        centerX: Number(settings.gradientCenterX ?? 50),
        centerY: Number(settings.gradientCenterY ?? 50),
        balance: Number(settings.gradientBalance ?? 100),
        stops: getBannerGradientStopsForRender(settings)
    };
}

function normalizeRenderGradientStops(stops) {
    return [...stops]
        .map((stop, index) => ({
            id: stop?.id ?? Date.now() + index,
            color: normalizeRenderHex(stop?.color || '#7700FF'),
            opacity: clamp(stop?.opacity != null ? Number(stop.opacity) : 100, 0, 100),
            position: clamp(stop?.position != null ? Number(stop.position) : (index === 0 ? 0 : 100), 0, 100)
        }))
        .sort((a, b) => a.position - b.position);
}

function createBannerGradientFillStyle(ctx, {
    width,
    height,
    angle,
    centerX,
    centerY,
    balance,
    stops
}) {
    const gradientConfig = getAdvancedBannerGradientConfig({
        width,
        height,
        angle,
        centerX,
        centerY,
        balance
    });

    const gradient = ctx.createLinearGradient(
        gradientConfig.x0,
        gradientConfig.y0,
        gradientConfig.x1,
        gradientConfig.y1
    );

    stops.forEach(stop => {
        gradient.addColorStop(
            stop.position / 100,
            applyOpacityToHex(stop.color, stop.opacity)
        );
    });

    return gradient;
}

function normalizeRenderHex(value) {
    const raw = String(value || '').trim().replace('#', '');
    if (/^[0-9a-fA-F]{6}$/.test(raw)) {
        return `#${raw.toUpperCase()}`;
    }
    return '#7700FF';
}

// ─────────────────────────────────────────────────────────────────────────────
// renderFreeBlockToDataUrl — рендер свободного блока через Canvas 2D API
// Работает без DOM, как баннер: загружает картинки → рисует → toDataURL
// ─────────────────────────────────────────────────────────────────────────────

function _freeBlockClipPath(ctx, e, x, y, w, h) {
    const cp = e.clipPath !== undefined ? e.clipPath
             : e.shapeType === 'oval'     ? 'circle'
             : e.shapeType === 'triangle' ? 'tri'
             : e.maskType  === 'circle'   ? 'circle'
             : 'none';
    const br = (!e.clipPath && e.shapeType === 'strip') ? 100 : (e.borderRadius || 0);

    ctx.beginPath();
    if (cp === 'circle') {
        const r = Math.min(w, h) / 2;
        ctx.arc(x + w / 2, y + h / 2, r, 0, Math.PI * 2);
    } else if (cp === 'tri') {
        ctx.moveTo(x + w * 0.5, y);
        ctx.lineTo(x, y + h);
        ctx.lineTo(x + w, y + h);
        ctx.closePath();
    } else if (cp === 'trid') {
        ctx.moveTo(x, y);
        ctx.lineTo(x + w, y);
        ctx.lineTo(x + w * 0.5, y + h);
        ctx.closePath();
    } else if (cp === 'diamond') {
        ctx.moveTo(x + w * 0.5, y);
        ctx.lineTo(x + w, y + h * 0.5);
        ctx.lineTo(x + w * 0.5, y + h);
        ctx.lineTo(x, y + h * 0.5);
        ctx.closePath();
    } else if (cp === 'hex') {
        ctx.moveTo(x + w * 0.25, y);
        ctx.lineTo(x + w * 0.75, y);
        ctx.lineTo(x + w, y + h * 0.5);
        ctx.lineTo(x + w * 0.75, y + h);
        ctx.lineTo(x + w * 0.25, y + h);
        ctx.lineTo(x, y + h * 0.5);
        ctx.closePath();
    } else if (cp === 'angled') {
        ctx.moveTo(x + w * 0.14, y);
        ctx.lineTo(x + w, y);
        ctx.lineTo(x + w, y + h);
        ctx.lineTo(x, y + h);
        ctx.closePath();
    } else if (cp === 'angledR') {
        ctx.moveTo(x, y);
        ctx.lineTo(x + w * 0.86, y);
        ctx.lineTo(x + w, y + h);
        ctx.lineTo(x, y + h);
        ctx.closePath();
    } else {
        // none — прямоугольник с optional borderRadius
        const r = Math.min(br, w / 2, h / 2);
        if (r > 0) {
            ctx.roundRect(x, y, w, h, r);
        } else {
            ctx.rect(x, y, w, h);
        }
    }
}

function _freeBlockDrawImage(ctx, img, x, y, w, h, fit) {
    const ia = img.width / img.height;
    const ba = w / h;
    let dw, dh, dx, dy;
    if (fit === 'fill') {
        dw = w; dh = h; dx = x; dy = y;
    } else if (fit === 'contain') {
        if (ia > ba) { dw = w; dh = w / ia; }
        else         { dh = h; dw = h * ia; }
        dx = x + (w - dw) / 2;
        dy = y + (h - dh) / 2;
    } else { // cover
        if (ia > ba) { dh = h; dw = h * ia; }
        else         { dw = w; dh = w / ia; }
        dx = x + (w - dw) / 2;
        dy = y + (h - dh) / 2;
    }
    ctx.drawImage(img, dx, dy, dw, dh);
}

function _freeBlockWrapLines(ctx, text, maxWidth) {
    const lines = [];
    text.split('\n').forEach(paragraph => {
        if (!paragraph) { lines.push(''); return; }
        const words = paragraph.split(' ');
        let line = '';
        for (const word of words) {
            const test = line ? line + ' ' + word : word;
            if (ctx.measureText(test).width <= maxWidth || !line) {
                line = test;
            } else {
                lines.push(line);
                line = word;
            }
        }
        if (line) lines.push(line);
    });
    return lines;
}

function renderFreeBlockToDataUrl(block, callback) {
    const s = block.settings || {};
    const SCALE = 2;
    const W = 600;
    const H = s.height || 250;
    const bgEnabled = s.bgEnabled !== false;
    const bgColor = s.bgColor || '#1D2533';
    const elements = Array.isArray(s.freeElements) ? s.freeElements : [];

    // Собираем все картинки для предзагрузки
    const imagesToLoad = [];
    elements.forEach((e, i) => {
        if ((e.type === 'image') && e.src) {
            imagesToLoad.push({ key: String(i), src: e.src });
        }
    });

    loadAllImages(imagesToLoad, (loadedImages) => {
        const canvas = document.createElement('canvas');
        canvas.width  = W * SCALE;
        canvas.height = H * SCALE;
        const ctx = canvas.getContext('2d');
        ctx.scale(SCALE, SCALE);

        // Фон
        if (bgEnabled) {
            ctx.fillStyle = bgColor;
            ctx.fillRect(0, 0, W, H);
        }

        elements.forEach((e, i) => {
            if (e.visible === false) return;

            const x   = e.x || 0;
            const y   = e.y || 0;
            const w   = e.w || 100;
            const h   = e.h != null ? e.h : 60;
            const rot = e.rotation || 0;
            const op  = e.opacity != null ? e.opacity : 1;

            ctx.save();
            ctx.globalAlpha = op;

            if (rot !== 0) {
                const cx = x + w / 2;
                const cy = y + h / 2;
                ctx.translate(cx, cy);
                ctx.rotate(rot * Math.PI / 180);
                ctx.translate(-cx, -cy);
            }

            if (e.type === 'text' || e.type === 'heading') {
                const fontSize   = e.fontSize   || 16;
                const fontWeight = e.fontWeight  || 400;
                const color      = e.color       || '#ffffff';
                const align      = e.textAlign   || 'left';
                const lh         = e.lineHeight  || 1.3;
                const text       = e.text || '';

                ctx.font         = `${fontWeight} ${fontSize}px Arial, sans-serif`;
                ctx.fillStyle    = color;
                ctx.textBaseline = 'top';
                ctx.textAlign    = align;

                const textX = align === 'center' ? x + w / 2
                            : align === 'right'  ? x + w
                            : x;

                const lineH = fontSize * lh;
                _freeBlockWrapLines(ctx, text, w).forEach((line, li) => {
                    ctx.fillText(line, textX, y + li * lineH);
                });

            } else if (e.type === 'shape') {
                ctx.fillStyle = e.bgColor || '#a855f7';
                _freeBlockClipPath(ctx, e, x, y, w, h);
                ctx.fill();

            } else if (e.type === 'image') {
                const img = loadedImages[String(i)];
                ctx.save();
                _freeBlockClipPath(ctx, e, x, y, w, h);
                ctx.clip();
                if (img) {
                    _freeBlockDrawImage(ctx, img, x, y, w, h, e.objectFit || 'cover');
                } else {
                    ctx.fillStyle = '#2a2a40';
                    ctx.fillRect(x, y, w, h);
                }
                ctx.restore();

            } else if (e.type === 'line') {
                const lineH     = e.h || 2;
                const lineStyle = e.lineStyle || 'solid';
                ctx.strokeStyle = e.color || '#ffffff';
                ctx.lineWidth   = lineH;
                ctx.setLineDash(lineStyle === 'dashed' ? [8, 8]
                              : lineStyle === 'dotted' ? [2, 6]
                              : []);
                ctx.beginPath();
                ctx.moveTo(x,     y + lineH / 2);
                ctx.lineTo(x + w, y + lineH / 2);
                ctx.stroke();
                ctx.setLineDash([]);
            }

            ctx.restore();
        });

        const dataUrl = canvas.toDataURL('image/png');
        canvas.width = 0;
        callback(dataUrl);
    });
}

// ── Блок "Таблица" — рендер градиентной плашки-заголовка ──────────────────
// Outlook не умеет CSS-градиенты, поэтому плашка растрируется в PNG (как
// фон баннера), а тело таблицы ниже остаётся обычным HTML (см. emailGenerator.js).

/**
 * Переводит угол CSS linear-gradient в координаты линии градиента для canvas.
 * @param {number} angleDeg - угол в градусах (CSS-семантика: 0deg = "к верху").
 * @param {number} w - ширина прямоугольника.
 * @param {number} h - высота прямоугольника.
 * @returns {{x1:number,y1:number,x2:number,y2:number}}
 */
function computeCssLinearGradientLine(angleDeg, w, h) {
    const angle = ((Number(angleDeg) || 0) % 360 + 360) % 360;
    const rad = (angle * Math.PI) / 180;
    const dx = Math.sin(rad);
    const dy = -Math.cos(rad);
    const halfW = w / 2, halfH = h / 2;
    const length = Math.abs(halfW * dx) + Math.abs(halfH * dy);
    const cx = w / 2, cy = h / 2;
    return {
        x1: cx - dx * length,
        y1: cy - dy * length,
        x2: cx + dx * length,
        y2: cy + dy * length
    };
}

const TABLE_TITLE_PADDING_V = 30;
const TABLE_TITLE_PADDING_H = 40;

/**
 * Рендерит плашку-заголовок блока "Таблица" — по принципу баннера:
 * сплошной цвет ИЛИ градиент (titleGradientEnabled) + опциональная картинка
 * справа (titleRightImage). Асинхронно (картинка грузится через Image()),
 * поэтому результат приходит в callback, как у renderBannerToDataUrl.
 */
function renderTableTitleToDataUrl(block, callback) {
    const s = block.settings || {};
    const SCALE = 2;
    const WIDTH = 600;
    const fontSize = Number(s.titleFontSize) || 32;
    const HEIGHT = fontSize + TABLE_TITLE_PADDING_V * 2;
    const RADIUS = Number(s.titleRadius) || 0;
    const pageBg = (typeof getCurrentEmailRenderContext === 'function' && getCurrentEmailRenderContext().bodyBg) || '#ffffff';

    const imagesToLoad = s.titleRightImage ? [{ key: 'rightImage', src: s.titleRightImage }] : [];

    loadAllImages(imagesToLoad, (loadedImages) => {
        const canvas = document.createElement('canvas');
        canvas.width = WIDTH * SCALE;
        canvas.height = HEIGHT * SCALE;

        const ctx = canvas.getContext('2d');
        ctx.scale(SCALE, SCALE);

        // Картинка полностью НЕПРОЗРАЧНАЯ — не полагаемся на alpha вообще.
        // Outlook (движок Word) масштабирует эту картинку почти вдвое
        // (холст рисуется в 2x для чёткости, а показывается в ~1x), и на
        // масштабировании границы alpha-прозрачных скруглённых уголков дают
        // артефакты/шов. Поэтому оба цвета для уголков закрашиваются прямо
        // в холсте ДО клипа: сверху — pageBg (фон страницы письма, снаружи
        // карточки), снизу — containerBg (карточка, задуманный эффект —
        // полоска карточки выглядывает из-под скруглённого низа плашки).
        ctx.fillStyle = pageBg;
        ctx.fillRect(0, 0, RADIUS, RADIUS);
        ctx.fillRect(WIDTH - RADIUS, 0, RADIUS, RADIUS);

        ctx.fillStyle = s.containerBg || '#EBF1F6';
        ctx.fillRect(0, HEIGHT - RADIUS, RADIUS, RADIUS);
        ctx.fillRect(WIDTH - RADIUS, HEIGHT - RADIUS, RADIUS, RADIUS);

        // Ручные moveTo/lineTo/arcTo вместо per-corner формы
        // roundRect([tl,tr,br,bl]) — как и в renderTableBottomCapToDataUrl,
        // per-corner форма может быть не реализована в QWebEngineView.
        ctx.save();
        ctx.beginPath();
        ctx.moveTo(RADIUS, 0);
        ctx.lineTo(WIDTH - RADIUS, 0);
        ctx.arcTo(WIDTH, 0, WIDTH, RADIUS, RADIUS);
        ctx.lineTo(WIDTH, HEIGHT - RADIUS);
        ctx.arcTo(WIDTH, HEIGHT, WIDTH - RADIUS, HEIGHT, RADIUS);
        ctx.lineTo(RADIUS, HEIGHT);
        ctx.arcTo(0, HEIGHT, 0, HEIGHT - RADIUS, RADIUS);
        ctx.lineTo(0, RADIUS);
        ctx.arcTo(0, 0, RADIUS, 0, RADIUS);
        ctx.closePath();
        ctx.clip();

        // Фон: сплошной цвет или градиент — как у backgroundColor/gradientEnabled баннера.
        if (s.titleGradientEnabled !== false) {
            const { x1, y1, x2, y2 } = computeCssLinearGradientLine(
                s.titleGradientAngle ?? 90, WIDTH, HEIGHT
            );
            const gradient = ctx.createLinearGradient(x1, y1, x2, y2);
            gradient.addColorStop(0, s.titleGradientStart || '#0E059A');
            gradient.addColorStop(1, s.titleGradientEnd || '#AA1FE6');
            ctx.fillStyle = gradient;
        } else {
            ctx.fillStyle = s.titleBgColor || '#0E059A';
        }
        ctx.fillRect(0, 0, WIDTH, HEIGHT);

        // Картинка справа: по высоте плашки (cover), но не шире 40% ширины.
        const img = loadedImages.rightImage;
        if (img && img.width && img.height) {
            const maxImgWidth = WIDTH * 0.4;
            let drawWidth = img.width * (HEIGHT / img.height);
            let drawHeight = HEIGHT;
            if (drawWidth > maxImgWidth) {
                drawWidth = maxImgWidth;
                drawHeight = img.height * (maxImgWidth / img.width);
            }
            ctx.drawImage(img, WIDTH - drawWidth, (HEIGHT - drawHeight) / 2, drawWidth, drawHeight);
        }

        ctx.restore();

        // Заголовок
        const fontFamily = getBannerFontFamily('rt-regular');
        ctx.font = `400 ${fontSize}px ${fontFamily}`;
        ctx.fillStyle = s.titleColor || '#ffffff';
        ctx.textBaseline = 'middle';
        ctx.textAlign = 'left';
        ctx.fillText(String(s.title || ''), TABLE_TITLE_PADDING_H, HEIGHT / 2);

        const dataUrl = canvas.toDataURL('image/png');
        callback(dataUrl);
    });
}

/**
 * Рендерит нижнюю "крышку" карточки блока "Таблица" — узкую полосу цвета
 * containerBg со скруглёнными только нижними углами (верхние = 0, чтобы
 * плавно продолжать плоскую середину карточки над ней).
 *
 * Растрируется в PNG по тому же принципу, что и renderTableTitleToDataUrl:
 * Outlook (движок Word) не поддерживает CSS border-radius, а высота этой
 * полосы, в отличие от высоты всей карточки, ФИКСИРОВАНА (= containerRadius)
 * и не зависит от количества строк/длины текста — поэтому, в отличие от
 * фона всей карточки, её можно безопасно нарисовать один раз при экспорте,
 * не дожидаясь фактической раскладки текста у получателя.
 */
function renderTableBottomCapToDataUrl(block, callback) {
    const s = block.settings || {};
    const SCALE = 2;
    const WIDTH = 600;
    const RADIUS = Number(s.containerRadius) || 0;

    if (RADIUS <= 0) {
        callback(null);
        return;
    }

    const HEIGHT = RADIUS;
    const canvas = document.createElement('canvas');
    canvas.width = WIDTH * SCALE;
    canvas.height = HEIGHT * SCALE;

    const ctx = canvas.getContext('2d');
    ctx.scale(SCALE, SCALE);

    // Скругляем только нижние два угла вручную через moveTo/lineTo/arcTo —
    // без per-corner формы roundRect([tl,tr,br,bl]): это самая новая часть
    // спецификации и на не самых свежих сборках Chromium (в т.ч. в
    // QWebEngineView) может быть не реализована корректно, из-за чего вместо
    // прозрачных скруглённых уголков получается сплошной прямоугольник.
    // moveTo/lineTo/arcTo — базовые примитивы, поддерживаются всегда.
    ctx.beginPath();
    ctx.moveTo(0, 0);
    ctx.lineTo(WIDTH, 0);
    ctx.lineTo(WIDTH, HEIGHT - RADIUS);
    ctx.arcTo(WIDTH, HEIGHT, WIDTH - RADIUS, HEIGHT, RADIUS);
    ctx.lineTo(RADIUS, HEIGHT);
    ctx.arcTo(0, HEIGHT, 0, HEIGHT - RADIUS, RADIUS);
    ctx.closePath();
    ctx.fillStyle = s.containerBg || '#EBF1F6';
    ctx.fill();

    const dataUrl = canvas.toDataURL('image/png');
    canvas.width = 0;
    callback(dataUrl);
}
