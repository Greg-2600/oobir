"""Offline unit tests for scripts/capture_screenshots.py.

Playwright is replaced with an in-memory stub and sleep/print are patched, so
the tests never launch a browser, touch the network, or write screenshots.
"""

import importlib
import os
import runpy
import sys
import types
import unittest
from unittest.mock import MagicMock, call, patch

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))


def _install_playwright_stub():
    """Provide a fake playwright package when the real one is not installed."""
    try:
        importlib.import_module("playwright.sync_api")
    except ModuleNotFoundError:
        playwright = types.ModuleType("playwright")
        playwright.__path__ = []
        sync_api = types.ModuleType("playwright.sync_api")
        sync_api.sync_playwright = MagicMock()
        playwright.sync_api = sync_api
        sys.modules["playwright"] = playwright
        sys.modules["playwright.sync_api"] = sync_api


_install_playwright_stub()

capture_screenshots = importlib.import_module("scripts.capture_screenshots")


SCREENSHOTS_DIR = "docs/screenshots"


class TestCaptureScreenshots(unittest.TestCase):
    def setUp(self):
        self.sleep_patcher = patch.object(capture_screenshots.time, "sleep")
        self.sleep = self.sleep_patcher.start()
        self.addCleanup(self.sleep_patcher.stop)

        self.print_patcher = patch("builtins.print")
        self.print = self.print_patcher.start()
        self.addCleanup(self.print_patcher.stop)

        self.sync_playwright_patcher = patch.object(
            capture_screenshots, "sync_playwright"
        )
        self.sync_playwright = self.sync_playwright_patcher.start()
        self.addCleanup(self.sync_playwright_patcher.stop)

        self.playwright = self.sync_playwright.return_value.__enter__.return_value
        self.browser = self.playwright.chromium.launch.return_value
        self.page = MagicMock(name="page")
        self.page2 = MagicMock(name="page2")
        self.page3 = MagicMock(name="page3")
        self.browser.new_page.side_effect = [self.page, self.page2, self.page3]
        self.search_input = self.page.locator.return_value.first

    def test_captures_all_pages_and_reports_success(self):
        capture_screenshots.capture_screenshots()

        self.sync_playwright.assert_called_once_with()
        self.playwright.chromium.launch.assert_called_once_with()
        self.browser.new_page.assert_has_calls(
            [
                call(viewport={"width": 1400, "height": 900}),
                call(viewport={"width": 1400, "height": 900}),
                call(viewport={"width": 1400, "height": 900}),
            ]
        )

        self.page.goto.assert_called_once_with(capture_screenshots.BASE_URL)
        self.page.wait_for_load_state.assert_has_calls(
            [call("networkidle"), call("networkidle")]
        )
        self.page.locator.assert_called_once_with('input[type="text"]')
        self.search_input.fill.assert_called_once_with("AAPL")
        self.search_input.press.assert_called_once_with("Enter")
        self.page.evaluate.assert_called_once_with("window.scrollBy(0, 900)")

        self.page.screenshot.assert_has_calls(
            [
                call(
                    path=f"{SCREENSHOTS_DIR}/01_landing_page.png",
                    full_page=False,
                ),
                call(
                    path=f"{SCREENSHOTS_DIR}/02_stock_overview.png",
                    full_page=False,
                ),
                call(
                    path=f"{SCREENSHOTS_DIR}/03_stock_full_page.png",
                    full_page=True,
                ),
                call(
                    path=f"{SCREENSHOTS_DIR}/04_fundamentals_data.png",
                    full_page=False,
                ),
            ]
        )
        self.assertEqual(self.page.screenshot.call_count, 4)

        self.page2.goto.assert_called_once_with("http://localhost:8000/docs")
        self.page2.wait_for_load_state.assert_called_once_with("networkidle")
        self.page2.screenshot.assert_called_once_with(
            path=f"{SCREENSHOTS_DIR}/05_api_docs.png",
            full_page=False,
        )
        self.page2.close.assert_called_once_with()

        self.page3.goto.assert_called_once_with(
            f"{capture_screenshots.BASE_URL}/stocks.html"
        )
        self.page3.wait_for_load_state.assert_called_once_with("networkidle")
        self.page3.screenshot.assert_called_once_with(
            path=f"{SCREENSHOTS_DIR}/06_stock_screener.png",
            full_page=False,
        )
        self.page3.close.assert_called_once_with()

        self.browser.close.assert_called_once_with()
        self.assertEqual(
            self.sleep.call_args_list,
            [call(1), call(8), call(2), call(1), call(2), call(3)],
        )
        self.assertEqual(
            [item.args[0] for item in self.print.call_args_list],
            [
                "✓ Landing page captured",
                "✓ Stock overview captured",
                "✓ Full stock page captured",
                "✓ Fundamentals data captured",
                "✓ API docs captured",
                "✓ Stock screener captured",
                f"\nAll screenshots saved to {SCREENSHOTS_DIR}/",
            ],
        )

    def test_screener_failure_is_reported_and_other_pages_still_close(self):
        self.page3.goto.side_effect = RuntimeError("screener unavailable")

        capture_screenshots.capture_screenshots()

        self.page3.goto.assert_called_once_with(
            f"{capture_screenshots.BASE_URL}/stocks.html"
        )
        self.page3.wait_for_load_state.assert_not_called()
        self.page3.screenshot.assert_not_called()
        self.page3.close.assert_not_called()
        self.page2.close.assert_called_once_with()
        self.browser.close.assert_called_once_with()
        self.assertEqual(
            [item.args[0] for item in self.print.call_args_list][-2:],
            [
                "  Skipped stock screener: screener unavailable",
                f"\nAll screenshots saved to {SCREENSHOTS_DIR}/",
            ],
        )

    def test_module_entrypoint_runs_capture(self):
        sync_api = sys.modules["playwright.sync_api"]
        with (
            patch.object(sync_api, "sync_playwright") as sync_playwright,
            patch("time.sleep"),
            patch("builtins.print"),
            patch.dict(sys.modules),
        ):
            sys.modules.pop("scripts.capture_screenshots", None)
            runpy.run_module("scripts.capture_screenshots", run_name="__main__")

        sync_playwright.assert_called_once_with()


if __name__ == "__main__":
    unittest.main()
