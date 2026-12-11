"""Real-browser coverage for the shared mobile nav.

``web/nav.js`` is on every page. These tests load two of those pages from
``web/`` at a phone-sized window and drive the menu with the same Selenium
fixtures as ``tests/ui/test_ui.py``. ``tests/ui/conftest.py`` skips the module
when no browser binary and no ``SELENIUM_REMOTE_URL`` are available, and the
default pytest run excludes this directory with ``--ignore=tests/ui``.

A local static server answers the pages. Any ``/api/`` request is a JSON stub,
so the test does not need the API process or a live market-data host.
"""

import threading
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlparse

import pytest
from selenium.webdriver.common.by import By
from selenium.webdriver.common.keys import Keys
from selenium.webdriver.support import expected_conditions as EC
from selenium.webdriver.support.ui import WebDriverWait

WEB_ROOT = Path(__file__).resolve().parents[2] / "web"
NARROW = (375, 812)
DESKTOP = (1280, 800)
NAV_LINK_COUNT = 24

# Reject page-initiated fetches that leave the static server. Same-origin
# /api/ calls still hit the stub below.
_OFF_ORIGIN_GUARD = r"""
(function () {
    function offOrigin(url) {
        try {
            return new URL(String(url), location.href).origin !== location.origin;
        } catch (err) {
            return false;
        }
    }
    if (window.fetch) {
        var origFetch = window.fetch;
        window.fetch = function (input, init) {
            var url = typeof input === 'string' ? input : (input && input.url) || '';
            if (offOrigin(url)) {
                return Promise.reject(new Error('off-origin fetch blocked: ' + url));
            }
            return origFetch.call(this, input, init);
        };
    }
    var origOpen = XMLHttpRequest.prototype.open;
    XMLHttpRequest.prototype.open = function (method, url) {
        if (offOrigin(url)) {
            throw new Error('off-origin xhr blocked: ' + url);
        }
        return origOpen.apply(this, arguments);
    };
})();
"""


def _make_handler(directory, hits, lock):
    class Handler(SimpleHTTPRequestHandler):
        def __init__(self, *args, **kwargs):
            super().__init__(*args, directory=directory, **kwargs)

        def log_message(self, *_args):
            return

        def do_GET(self):
            if self._api_path() is not None:
                self._stub()
                return
            super().do_GET()

        def do_HEAD(self):
            if self._api_path() is not None:
                self._stub(include_body=False)
                return
            super().do_HEAD()

        def do_POST(self):
            length = int(self.headers.get("Content-Length", "0") or 0)
            if length:
                self.rfile.read(length)
            if self._api_path() is not None:
                self._stub()
                return
            self.send_error(404)

        def _api_path(self):
            path = urlparse(self.path).path
            if path == "/api" or path.startswith("/api/"):
                return path
            return None

        def _stub(self, include_body=True):
            path = self._api_path()
            with lock:
                hits.append(path)
            body = b"{}"
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            if include_body:
                self.wfile.write(body)

    return Handler


@pytest.fixture(scope="module")
def nav_origin():
    """Serve ``web/`` and record stubbed ``/api/`` paths."""
    hits = []
    lock = threading.Lock()
    server = ThreadingHTTPServer(
        ("127.0.0.1", 0),
        _make_handler(str(WEB_ROOT), hits, lock),
    )
    thread = threading.Thread(
        target=server.serve_forever,
        name="oobir-nav-ui",
        daemon=True,
    )
    thread.start()
    host, port = server.server_address
    try:
        yield {"origin": f"http://{host}:{port}", "hits": hits, "lock": lock}
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=5)


def _hits(nav_origin):
    with nav_origin["lock"]:
        return list(nav_origin["hits"])


def _clear_hits(nav_origin):
    with nav_origin["lock"]:
        nav_origin["hits"].clear()


def _classes(element):
    return (element.get_attribute("class") or "").split()


def _matches_narrow(browser):
    return bool(
        browser.execute_script(
            "return window.matchMedia('(max-width: 768px)').matches;"
        )
    )


def _inner_width(browser):
    return int(browser.execute_script("return window.innerWidth;"))


def _set_viewport(browser, width, height):
    """Apply a window size, then a layout viewport if headless Chrome ignored it.

    ``set_window_size`` is the resize the menu listens for. Headless Chrome
    sometimes keeps the startup ``--window-size`` as the layout viewport, so
    the media query would never see 375px. Device metrics force that viewport
    and still dispatch the ``matchMedia`` change the nav handler uses.
    """
    browser.set_window_size(width, height)
    inner = _inner_width(browser)
    wants_narrow = width <= 768
    aligned = inner <= 768 if wants_narrow else inner > 768
    if aligned or browser.name != "chrome":
        return inner
    browser.execute_cdp_cmd(
        "Emulation.setDeviceMetricsOverride",
        {
            "width": int(width),
            "height": int(height),
            "deviceScaleFactor": 1,
            "mobile": wants_narrow,
        },
    )
    return _inner_width(browser)


def _block_off_origin(browser):
    if browser.name != "chrome":
        return
    browser.execute_cdp_cmd(
        "Page.addScriptToEvaluateOnNewDocument",
        {"source": _OFF_ORIGIN_GUARD},
    )


def _css(browser, element, prop):
    return browser.execute_script(
        "return window.getComputedStyle(arguments[0]).getPropertyValue(arguments[1]);",
        element,
        prop,
    )


def _focused_is(browser, element):
    return bool(
        browser.execute_script(
            "return document.activeElement === arguments[0];",
            element,
        )
    )


def _link_name(value):
    """File name from a relative href or a fully resolved Selenium URL."""
    raw = value or ""
    path = urlparse(raw).path or raw
    return path.rsplit("/", 1)[-1]


def _active_nav_href(browser):
    return browser.execute_script(
        """
        const el = document.activeElement;
        if (!el || !el.closest || !el.closest('nav.app-nav')) {
            return '';
        }
        const raw = el.getAttribute('href') || el.href || '';
        const path = raw.split('?')[0].split('#')[0];
        const parts = path.split('/');
        return parts[parts.length - 1] || '';
        """
    )


def _assert_same_origin(browser, origin):
    urls = browser.execute_script(
        "return performance.getEntriesByType('resource').map(function (entry) {"
        " return entry.name; });"
    )
    for url in urls:
        parsed = urlparse(url)
        if parsed.scheme in ("data", "blob"):
            continue
        assert f"{parsed.scheme}://{parsed.netloc}" == origin, url


def _open_page(browser, nav_origin, page):
    origin = nav_origin["origin"]
    browser.get("about:blank")
    _block_off_origin(browser)
    inner = _set_viewport(browser, *NARROW)
    assert inner <= 768, f"narrow window was not applied, innerWidth={inner}"
    _clear_hits(nav_origin)
    browser.get(f"{origin}/{page}")
    if _inner_width(browser) > 768:
        _set_viewport(browser, *NARROW)
        _clear_hits(nav_origin)
        browser.get(f"{origin}/{page}")
    assert _inner_width(browser) <= 768
    assert _matches_narrow(browser)


class TestSharedMobileNav:
    """Narrow-screen open, Escape, keyboard, and desktop resize behavior."""

    @pytest.mark.parametrize("page", ["search.html", "dividends.html"])
    def test_narrow_menu_keyboard_escape_and_desktop_resize(
        self, browser, nav_origin, wait_timeout, page
    ):
        """Phone width collapses the shared nav; desktop width restores it."""
        wait = WebDriverWait(browser, wait_timeout)
        _open_page(browser, nav_origin, page)
        wait.until(
            lambda d: d.execute_script("return document.readyState") == "complete"
        )
        wait.until(
            EC.presence_of_element_located(
                (By.CSS_SELECTOR, "nav.app-nav[data-nav-ready='true']")
            )
        )
        if page == "dividends.html":
            wait.until(
                lambda d: (
                    "/api/batch/fundamentals" in _hits(nav_origin)
                    and d.find_elements(By.CSS_SELECTOR, "#div-table-wrap table")
                )
            )
        else:
            wait.until(EC.presence_of_element_located((By.ID, "q")))

        toggle = browser.find_element(By.CSS_SELECTOR, ".app-nav-toggle")
        nav = browser.find_element(By.CSS_SELECTOR, "nav.app-nav")
        shell = browser.find_element(By.CSS_SELECTOR, ".app-nav-shell")
        links = nav.find_elements(By.CSS_SELECTOR, "a")

        assert len(links) == NAV_LINK_COUNT
        assert toggle.is_displayed()
        assert "Menu" in toggle.text
        assert toggle.get_attribute("aria-expanded") == "false"
        assert toggle.get_attribute("aria-controls") == nav.get_attribute("id")
        assert nav.get_attribute("aria-hidden") == "true"
        assert "is-open" not in _classes(shell)
        assert not nav.is_displayed()
        assert _css(browser, nav, "display") == "none"
        assert all(not link.is_displayed() for link in links)
        active = nav.find_element(By.CSS_SELECTOR, "a.active")
        assert _link_name(active.get_attribute("href")) == page

        toggle.click()
        wait.until(lambda d: toggle.get_attribute("aria-expanded") == "true")
        assert "is-open" in _classes(shell)
        assert nav.get_attribute("aria-hidden") == "false"
        assert nav.is_displayed()
        assert _css(browser, nav, "display") == "flex"
        assert _css(browser, nav, "flex-direction") == "column"
        wait.until(lambda d: _active_nav_href(d) == "search.html")

        browser.switch_to.active_element.send_keys(Keys.TAB)
        wait.until(lambda d: _active_nav_href(d) == "index.html")
        reached = browser.switch_to.active_element
        assert reached.tag_name == "a"
        assert reached.is_displayed()

        browser.switch_to.active_element.send_keys(Keys.ESCAPE)
        wait.until(lambda d: toggle.get_attribute("aria-expanded") == "false")
        wait.until(lambda d: _focused_is(d, toggle))
        assert nav.get_attribute("aria-hidden") == "true"
        assert "is-open" not in _classes(shell)
        assert not nav.is_displayed()

        toggle.click()
        wait.until(lambda d: "is-open" in _classes(shell))
        inner = _set_viewport(browser, *DESKTOP)
        assert inner > 768, f"desktop window was not applied, innerWidth={inner}"
        wait.until(lambda d: _matches_narrow(d) is False)
        wait.until(lambda d: "is-open" not in _classes(shell))
        assert toggle.get_attribute("aria-expanded") == "false"
        assert nav.get_attribute("aria-hidden") == "false"
        assert _css(browser, nav, "display") == "flex"
        assert _css(browser, nav, "flex-direction") == "row"
        assert _css(browser, toggle, "display") == "none"
        assert nav.is_displayed()
        assert not toggle.is_displayed()
        assert nav.find_element(By.CSS_SELECTOR, "a.active").is_displayed()

        if page == "search.html":
            assert _hits(nav_origin) == []
        else:
            assert "/api/batch/fundamentals" in _hits(nav_origin)
        _assert_same_origin(browser, nav_origin["origin"])
