"""Блок «Эксперт»: маска фото и скругление подложки (аудитория HR).

Настоящая отрисовка в браузере: рисуем эксперта с красным фото на синей
подложке и смотрим пиксели результата.

  * углы подложки: радиус 48 — угол прозрачный; радиус 0 — угол закрашен;
  * маска: «ромб» (скруглённый квадрат, повёрнутый на 45°) на диагонали
    доходит до 65px от центра, «круг» — до 67.6px. Точка на расстоянии 66.5px
    по диагонали: у круга красная (фото), у ромба синяя (подложка).
"""
import pathlib

import pytest

playwright = pytest.importorskip('playwright.sync_api')

STATIC = pathlib.Path(__file__).resolve().parent.parent / 'static'
SCALE = 2  # CANVAS_CONFIG.SCALE_FACTOR

RED, BLUE = (255, 0, 0), (0, 0, 255)

# Центр фото в логических пикселях и точка на диагонали в 66.5px от центра.
CENTER = 101.5
DIAGONAL = CENTER + 66.5 / 2 ** 0.5

RENDER = """async ({profile, settings, layout}) => {
  ProfileLoader.profile = profile;
  ProfileLoader.loaded = true;

  const c = document.createElement('canvas');
  c.width = c.height = 40;
  const g = c.getContext('2d');
  g.fillStyle = '#ff0000';
  g.fillRect(0, 0, 40, 40);

  const block = {id: 1, settings: {
    variant: 'lite', bgColor: '#0000ff', scale: 115, positionX: 0, positionY: 0,
    photo: c.toDataURL('image/png'), ...settings,
  }};
  const result = await new Promise(resolve => {
    if (layout === 'column') renderExpertVerticalToDataUrl(block, 300, resolve);
    else renderExpertToDataUrl(block, resolve);
  });

  const img = new Image();
  img.src = result.dataUrl;
  await img.decode();
  const out = document.createElement('canvas');
  out.width = img.width;
  out.height = img.height;
  const ctx = out.getContext('2d');
  ctx.drawImage(img, 0, 0);
  const pixel = (x, y) => Array.from(ctx.getImageData(Math.round(x), Math.round(y), 1, 1).data);
  return {corner: pixel(2, 2), diagonal: pixel(%(d)s * 2, %(d)s * 2)};
}""" % {'d': DIAGONAL}


@pytest.fixture(scope='module')
def page():
    with playwright.sync_playwright() as p:
        try:
            browser = p.chromium.launch()
        except Exception as e:
            pytest.skip(f'Chromium для Playwright недоступен: {e}')
        tab = browser.new_page(viewport={'width': 1200, 'height': 800})
        tab.route('**/api/**', lambda route: route.abort())
        tab.goto((STATIC / 'index-user.html').as_uri())
        yield tab
        browser.close()


def _render(page, layout, defaults=None, settings=None):
    profile = {'blocks': {'expert': {'defaults': defaults or {}}}}
    return page.evaluate(RENDER, {'profile': profile, 'settings': settings or {},
                                  'layout': layout})


def _color(pixel):
    return tuple(pixel[:3])


@pytest.mark.parametrize('layout', ['wide', 'column'])
class TestExpertShape:

    def test_default_look_is_unchanged(self, page, layout):
        result = _render(page, layout)

        assert result['corner'][3] == 0, 'угол подложки со скруглением 48 прозрачен'
        assert _color(result['diagonal']) == BLUE, 'ромб на диагонали короче круга'

    def test_hr_profile_gives_circle_and_square_card(self, page, layout):
        result = _render(page, layout, {'photoMask': 'circle', 'cardRadius': 0})

        assert result['corner'][3] == 255, 'подложка без скруглений закрашивает угол'
        assert _color(result['corner']) == BLUE
        assert _color(result['diagonal']) == RED, 'круг шире ромба на диагонали'

    def test_mask_and_radius_are_independent(self, page, layout):
        circle_only = _render(page, layout, {'photoMask': 'circle'})
        square_only = _render(page, layout, {'cardRadius': 0})

        assert circle_only['corner'][3] == 0
        assert _color(circle_only['diagonal']) == RED
        assert square_only['corner'][3] == 255
        assert _color(square_only['diagonal']) == BLUE

    def test_block_setting_beats_profile(self, page, layout):
        result = _render(page, layout, {'photoMask': 'circle', 'cardRadius': 0},
                         {'photoMask': 'diamond', 'cardRadius': 48})

        assert result['corner'][3] == 0
        assert _color(result['diagonal']) == BLUE
