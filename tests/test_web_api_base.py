"""Contract tests for the shared web API base resolver."""

import re
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
WEB_DIR = REPO_ROOT / "web"
CONFIG_JS = WEB_DIR / "config.js"

NODE_TEST = r"""
'use strict';

const fs = require('fs');
const vm = require('vm');
const assert = require('assert');

const source = fs.readFileSync(process.argv[2], 'utf8');

function boot(options) {
    const opts = options || {};
    const location = Object.assign({
        search: '',
        protocol: 'http:',
        origin: 'http://page.example'
    }, opts.location || {});
    const meta = opts.meta;
    const document = {
        querySelector: function (selector) {
            assert.strictEqual(selector, 'meta[name="oobir-api-base"]');
            if (meta === null || meta === undefined) {
                return null;
            }
            return {
                getAttribute: function (name) {
                    assert.strictEqual(name, 'content');
                    return meta;
                }
            };
        }
    };
    const window = { location: location };
    if (Object.prototype.hasOwnProperty.call(opts, 'override')) {
        window.OOBIR_API_BASE = opts.override;
    }
    if (opts.config) {
        window.CONFIG = opts.config;
    }
    const sandbox = { window: window, document: document };
    if (opts.urlSearchParams !== false) {
        sandbox.URLSearchParams = URLSearchParams;
    }
    vm.createContext(sandbox);
    vm.runInContext(source, sandbox, { filename: 'config.js' });
    return window;
}

// An explicit window override wins, is trimmed, and loses trailing slashes.
const explicit = boot({
    override: '  https://api.example/v1///  ',
    location: { search: '?api_base=http://query.example' },
    meta: 'http://meta.example',
    config: { EXISTING: 'keep' }
});
assert.strictEqual(explicit.OOBIR_API_BASE, 'https://api.example/v1');
assert.strictEqual(explicit.CONFIG.API_BASE_URL, 'https://api.example/v1');
assert.strictEqual(explicit.CONFIG.EXISTING, 'keep');

// An invalid override falls through to the query parameter.
assert.strictEqual(boot({ override: 'javascript:alert(1)' }).OOBIR_API_BASE,
    'http://page.example');
assert.strictEqual(boot({
    override: 'api.example',
    meta: 'https://meta.example'
}).OOBIR_API_BASE, 'https://meta.example');

// The query parameter is decoded and wins over the meta tag and origin.
const fromQuery = boot({
    location: { search: '?api_base=https%3A%2F%2Fquery.example%2Fapi%2F' },
    meta: 'http://meta.example'
});
assert.strictEqual(fromQuery.OOBIR_API_BASE, 'https://query.example/api');

// Relative or non-HTTP query values are ignored.
for (const value of ['api.example', 'ftp://files.example', 'javascript:alert(1)']) {
    const invalid = boot({
        location: { search: '?api_base=' + encodeURIComponent(value) },
        meta: 'https://meta.example/'
    });
    assert.strictEqual(invalid.OOBIR_API_BASE, 'https://meta.example');
}

// The meta tag is used when it is the only valid override.
assert.strictEqual(boot({ meta: ' https://meta.example/v2/ ' }).OOBIR_API_BASE,
    'https://meta.example/v2');
assert.strictEqual(boot({ meta: 'meta.example' }).OOBIR_API_BASE,
    'http://page.example');

// Without a valid override, the page origin is used.
assert.strictEqual(boot({}).OOBIR_API_BASE, 'http://page.example');
assert.strictEqual(boot({
    location: { search: '?api_base=' },
    meta: ''
}).OOBIR_API_BASE, 'http://page.example');

// A file page has no proxy, so the resolve base stays empty.
assert.strictEqual(boot({
    location: { protocol: 'file:', origin: 'null' }
}).OOBIR_API_BASE, '');

// Older browsers without URLSearchParams still use the meta tag or origin.
assert.strictEqual(boot({
    urlSearchParams: false,
    location: { search: '?api_base=https://query.example' },
    meta: 'https://meta.example'
}).OOBIR_API_BASE, 'https://meta.example');
assert.strictEqual(boot({
    urlSearchParams: false,
    location: { search: '?api_base=https://query.example' }
}).OOBIR_API_BASE, 'http://page.example');
"""


@unittest.skipUnless(shutil.which("node"), "node is required for config.js tests")
class TestApiBaseResolverBehaviour(unittest.TestCase):
    """Run config.js so its precedence and URL validation are exercised."""

    def test_config_js_resolution_in_node(self):
        with tempfile.TemporaryDirectory() as tmp_dir:
            script = Path(tmp_dir) / "config_node_test.js"
            script.write_text(NODE_TEST, encoding="utf-8")
            result = subprocess.run(
                [shutil.which("node"), str(script), str(CONFIG_JS)],
                cwd=REPO_ROOT,
                capture_output=True,
                text=True,
                check=False,
            )

        self.assertEqual(
            result.returncode,
            0,
            "node config.js tests failed:\n"
            + (result.stdout or "")
            + (result.stderr or ""),
        )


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
