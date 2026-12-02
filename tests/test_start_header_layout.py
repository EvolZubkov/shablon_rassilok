"""Шапка стартового экрана пользователя на узких окнах.

Баг: при ширине примерно 770–1100px табы забирали всё место, поле поиска
сжималось до десятков пикселей и налезало на кнопку темы.

Проверяется в настоящем браузере (Playwright). Он новее встроенного Chromium 83,
поэтому новые правила CSS не должны использовать flex-`gap` и `inset`.
"""
import pathlib

import pytest

playwright = pytest.importorskip('playwright.sync_api')

STATIC = pathlib.Path(__file__).resolve().parent.parent / 'static'
MIN_SEARCH_WIDTH = 160
WIDTHS = (360, 700, 840, 1000, 1400)

PREPARE_PAGE = """() => {
  document.getElementById('start-mode-switch-slot').innerHTML =
    '<button class="btn-editor" style="white-space:nowrap">Режим конструктора</button>';
  const tabs = document.querySelector('.category-tabs');
  ['Личные', 'HR', 'ДМС', 'ДУО', 'Региональные шаблоны', 'Федеральные'].forEach(name => {
    const tab = document.createElement('button');
    tab.className = 'category-tab';
    tab.textContent = name;
    tabs.appendChild(tab);
  });
}"""

MEASURE = """() => {
  const box = selector => {
    const r = document.querySelector(selector).getBoundingClientRect();
    return { left: r.left, right: r.right, top: r.top, bottom: r.bottom, width: r.width };
  };
  return {
    search: box('.start-header-search'),
    tabs: box('.category-tabs'),
    theme: box('#theme-toggle-btn-user-start'),
    mode: box('#start-mode-switch-slot'),
    pageWidth: document.documentElement.scrollWidth,
  };
}"""


@pytest.fixture(scope='module')
def browser():
    with playwright.sync_playwright() as p:
        try:
            instance = p.chromium.launch()
        except Exception as e:  # браузер не установлен
            pytest.skip(f'Chromium для Playwright недоступен: {e}')
        yield instance
        instance.close()


def _measure(browser, width):
    page = browser.new_page(viewport={'width': width, 'height': 700})
    try:
        page.route('**/api/**', lambda route: route.abort())
        page.goto((STATIC / 'index-user.html').as_uri())
        page.evaluate(PREPARE_PAGE)
        return page.evaluate(MEASURE)
    finally:
        page.close()


def _overlap(a, b):
    horizontal = a['left'] < b['right'] and b['left'] < a['right']
    vertical = a['top'] < b['bottom'] and b['top'] < a['bottom']
    return horizontal and vertical


@pytest.mark.parametrize('width', WIDTHS)
def test_search_is_usable_and_inside_the_window(browser, width):
    m = _measure(browser, width)

    assert m['search']['width'] >= MIN_SEARCH_WIDTH
    assert m['search']['left'] >= 0
    assert m['search']['right'] <= width


@pytest.mark.parametrize('width', WIDTHS)
def test_header_parts_do_not_overlap(browser, width):
    m = _measure(browser, width)

    assert not _overlap(m['search'], m['theme'])
    assert not _overlap(m['search'], m['mode'])
    assert not _overlap(m['tabs'], m['search'])
    assert not _overlap(m['tabs'], m['mode'])
    assert not _overlap(m['tabs'], m['theme'])


@pytest.mark.parametrize('width', WIDTHS)
def test_page_does_not_scroll_sideways(browser, width):
    assert _measure(browser, width)['pageWidth'] <= width


def test_new_header_rules_avoid_what_the_embedded_chromium_lacks():
    css = (STATIC / 'user-styles.css').read_text(encoding='utf-8')
    block = css[css.index('/* Шапка стартового экрана: узкие окна */'):]

    for line in block.splitlines():
        assert not line.strip().startswith(('inset:', 'gap:'))
