"""Real-browser coverage for the local holdings backup flow.

``web/holdings-transfer.js`` is loaded by the portfolio, watchlist, and
dividend pages. The Node test in ``tests/test_holdings_transfer.py`` covers
its validation and payload helpers. These tests drive the actual pages so the
export button, the download payload, the file input, the merge choice, and the
``localStorage`` write are exercised together.

The module skips with the other Selenium tests when no browser is available.
A local static server serves ``web/`` and returns ``{}`` for every ``/api/``
request, so no API process or live market-data host is involved.
"""

import json
import threading
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlparse

import pytest
from selenium.webdriver.common.by import By
from selenium.webdriver.support import expected_conditions as EC
from selenium.webdriver.support.ui import WebDriverWait

WEB_ROOT = Path(__file__).resolve().parents[2] / "web"
EXPORTED_AT = "2026-12-11T15:00:00.000Z"

CASES = {
    "portfolio.html": {
        "kind": "portfolio",
        "title": "portfolio",
        "storage_key": "oobir_portfolio",
        "saved": {
            "ticker": "AAPL",
            "shares": 4,
            "costBasis": 150.5,
            "addedAt": "2026-03-01T15:04:05.000Z",
        },
        "incoming": {
            "ticker": "MSFT",
            "shares": 2,
            "costBasis": 310.25,
            "addedAt": "2026-04-02T15:04:05.000Z",
        },
    },
    "watchlist.html": {
        "kind": "watchlist",
        "title": "watchlist",
        "storage_key": "oobir_watchlist",
        "saved": {
            "ticker": "AAPL",
            "addedAt": "2026-03-01T15:04:05.000Z",
            "alerts": [],
        },
        "incoming": {
            "ticker": "NVDA",
            "addedAt": "2026-04-02T15:04:05.000Z",
            "alerts": [
                {
                    "id": "123e4567-e89b-41d3-a456-426614174000",
                    "type": "price_above",
                    "threshold": 200,
                    "enabled": True,
                    "createdAt": "2026-04-02T15:04:05.000Z",
                }
            ],
        },
    },
    "dividends.html": {
        "kind": "dividends",
        "title": "dividend holdings",
        "storage_key": "oobir_dividends",
        "saved": {
            "ticker": "KO",
            "shares": 10,
            "costBasis": 55.0,
            "addedAt": "2026-03-01T15:04:05.000Z",
        },
        "incoming": {
            "ticker": "JNJ",
            "shares": 5,
            "costBasis": 160.0,
            "addedAt": "2026-04-02T15:04:05.000Z",
        },
    },
}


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
            with lock:
                hits.append(self._api_path())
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
def holdings_origin():
    """Serve ``web/`` and record stubbed ``/api/`` paths."""
    hits = []
    lock = threading.Lock()
    server = ThreadingHTTPServer(
        ("127.0.0.1", 0),
        _make_handler(str(WEB_ROOT), hits, lock),
    )
    thread = threading.Thread(
        target=server.serve_forever,
        name="oobir-holdings-ui",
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


def _open_page(browser, holdings_origin, page, wait_timeout):
    browser.get(f"{holdings_origin['origin']}/{page}")
    wait = WebDriverWait(browser, wait_timeout)
    wait.until(lambda d: d.execute_script("return document.readyState") == "complete")
    wait.until(
        EC.presence_of_element_located(
            (By.CSS_SELECTOR, "[data-holdings-transfer][data-holdings-ready='true']")
        )
    )
    return wait


def _read_storage(browser, key):
    return browser.execute_script(
        "return window.localStorage.getItem(arguments[0]);", key
    )


def _wait_for_status(wait, browser, text):
    wait.until(
        lambda d: text in d.find_element(By.CSS_SELECTOR, "[data-holdings-status]").text
    )


class TestHoldingsBackupBrowser:
    """Export and merge a backup through the real page controls."""

    @pytest.mark.parametrize("page", sorted(CASES))
    def test_export_and_merge_backup(
        self, browser, holdings_origin, wait_timeout, tmp_path, page
    ):
        case = CASES[page]
        wait = _open_page(browser, holdings_origin, page, wait_timeout)

        # Seed one saved item, then export it through the page button. The
        # blob is captured in the page so the test does not depend on the
        # browser's download directory.
        browser.execute_script(
            "window.localStorage.setItem(arguments[0], arguments[1]);",
            case["storage_key"],
            json.dumps([case["saved"]]),
        )
        browser.execute_script(
            """
            window.__oobirExport = null;
            const realCreate = URL.createObjectURL.bind(URL);
            URL.createObjectURL = function (blob) {
                blob.text().then(function (text) {
                    window.__oobirExport = text;
                });
                return realCreate(blob);
            };
            HTMLAnchorElement.prototype.click = function () {};
            """
        )
        browser.find_element(By.CSS_SELECTOR, "[data-holdings-export]").click()
        _wait_for_status(wait, browser, f"Downloaded {case['title']} backup.")
        exported = json.loads(
            wait.until(lambda d: d.execute_script("return window.__oobirExport;"))
        )
        assert exported["oobir_holdings"] == 1
        assert exported["kind"] == case["kind"]
        assert exported["items"] == [case["saved"]]

        # Import a different backup through the real file input. Merge keeps
        # the saved list, but this test clears it first so the file is the only
        # source and the assertion is exact.
        browser.execute_script(
            "window.localStorage.removeItem(arguments[0]);", case["storage_key"]
        )
        backup = tmp_path / f"{case['kind']}.json"
        backup.write_text(
            json.dumps(
                {
                    "oobir_holdings": 1,
                    "kind": case["kind"],
                    "exported_at": EXPORTED_AT,
                    "items": [case["incoming"]],
                }
            ),
            encoding="utf-8",
        )
        browser.find_element(By.CSS_SELECTOR, "[data-holdings-file]").send_keys(
            str(backup)
        )
        wait.until(
            EC.visibility_of_element_located(
                (By.CSS_SELECTOR, ".holdings-transfer-modal")
            )
        )
        browser.find_element(By.CSS_SELECTOR, "[data-holdings-merge]").click()
        _wait_for_status(wait, browser, "Merged the file into 1")
        stored = json.loads(_read_storage(browser, case["storage_key"]))
        assert stored == [case["incoming"]]
