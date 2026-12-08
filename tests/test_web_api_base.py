"""Contract tests for the shared web API base resolver."""

import re
import unittest
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
WEB_DIR = REPO_ROOT / "web"


class TestWebApiBasePorts(unittest.TestCase):
    """Keep browser assets from falling back to retired API ports."""

    def test_no_web_asset_hardcodes_port_8000(self):
        offenders = []
        for path in sorted(WEB_DIR.rglob("*")):
            if not path.is_file():
                continue
            text = path.read_text(encoding="utf-8", errors="ignore")
            if re.search(r":8000\b", text):
                offenders.append(str(path.relative_to(REPO_ROOT)))
        self.assertEqual(
            offenders, [], "Hardcoded :8000 found in: " + ", ".join(offenders)
        )

    def test_app_js_does_not_hardcode_port_2010(self):
        app_js = (WEB_DIR / "app.js").read_text(encoding="utf-8")
        self.assertNotRegex(app_js, r":2010\b")


class TestSharedApiBaseResolver(unittest.TestCase):
    """config.js owns overrides and the four dashboard pages load it."""

    def test_config_js_supports_query_and_meta_overrides(self):
        config_js = (WEB_DIR / "config.js").read_text(encoding="utf-8")
        for snippet in (
            "window.OOBIR_API_BASE",
            "URLSearchParams",
            "api_base",
            'meta[name="oobir-api-base"]',
            "window.location.origin",
            "window.CONFIG.API_BASE_URL",
        ):
            with self.subTest(snippet=snippet):
                self.assertIn(snippet, config_js)

    def test_dashboard_pages_load_config_before_using_shared_base(self):
        for page in ("commodities.html", "crypto.html", "metals.html", "markets.html"):
            with self.subTest(page=page):
                html = (WEB_DIR / page).read_text(encoding="utf-8")
                include = '<script src="config.js"></script>'
                self.assertIn(include, html)
                self.assertIn("window.OOBIR_API_BASE || window.location.origin", html)
                self.assertLess(html.index(include), html.index("const apiBase"))


if __name__ == "__main__":
    unittest.main()
