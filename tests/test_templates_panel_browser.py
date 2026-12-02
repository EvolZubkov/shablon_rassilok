"""Список шаблонов админки в настоящем браузере: контекстное меню.

Страница — настоящая static/index.html, ответы API подставляются. Меню шаблона
у нижнего края окна открывается вверх и не выходит за экран.
"""
import functools
import http.server
import json
import pathlib
import threading

import pytest

playwright = pytest.importorskip('playwright.sync_api')

STATIC = pathlib.Path(__file__).resolve().parent.parent / 'static'

CATEGORIES = ['HR', 'Новости']
TEMPLATES = [
    {'id': f't{i}', 'name': f'Шаблон {i}', 'type': 'shared',
     'category': 'HR' if i < 12 else 'Новости'}
    for i in range(14)
]


class _Quiet(http.server.SimpleHTTPRequestHandler):
    def log_message(self, *args):
        pass


@pytest.fixture(scope='module')
def site():
    handler = functools.partial(_Quiet, directory=str(STATIC))
    server = http.server.ThreadingHTTPServer(('127.0.0.1', 0), handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    yield f'http://127.0.0.1:{server.server_address[1]}'
    server.shutdown()


@pytest.fixture()
def admin_page(site):
    with playwright.sync_playwright() as p:
        try:
            browser = p.chromium.launch()
        except Exception as e:
            pytest.skip(f'Chromium для Playwright недоступен: {e}')
        # Небольшое окно: список шаблонов длиннее экрана, нижние строки у края.
        page = browser.new_page(viewport={'width': 1200, 'height': 600})

        def api(route):
            path = route.request.url.split('/api/', 1)[1].split('?')[0]
            body = {'success': True}
            if path == 'mode':
                body = {'mode': 'admin'}
            elif path == 'templates/list':
                body = {'success': True, 'templates': {'shared': TEMPLATES, 'personal': []}}
            elif path == 'templates/categories':
                body = {'success': True, 'categories': CATEGORIES}
            route.fulfill(status=200, content_type='application/json',
                          body=json.dumps(body, ensure_ascii=False))

        page.route('**/api/**', api)
        page.goto(site + '/index.html')
        page.wait_for_function('typeof TemplatesUI !== "undefined"')
        page.evaluate('''async () => {
            TemplatesUI._isAdmin = true;
            await TemplatesUI.open();
        }''')
        # Список шаблонов лежит в свёрнутой секции боковой панели.
        page.locator('.accordion-item[data-panel="templates"] .accordion-trigger').click()
        page.locator('.templates-category-group').first.wait_for(state='visible')
        yield page
        browser.close()


def test_template_menu_near_the_bottom_opens_upwards_and_fits_the_window(admin_page):
    page = admin_page
    buttons = page.locator('.template-menu-btn')
    page.locator('#templates-list, .templates-list').first.evaluate(
        'el => { el.scrollTop = el.scrollHeight; }')

    last = buttons.last
    last.scroll_into_view_if_needed()
    button_box = last.bounding_box()
    last.click()

    menu = page.locator('.template-menu-dropdown')
    box = menu.bounding_box()
    height = page.evaluate('window.innerHeight')
    assert box['y'] >= 0
    assert box['y'] + box['height'] <= height
    # Кнопка в нижней половине окна — меню над ней, а не под ней.
    if button_box['y'] > height / 2:
        assert box['y'] + box['height'] <= button_box['y'] + 4
