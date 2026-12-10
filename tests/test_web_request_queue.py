"""Contract tests for the shared web request queue and retry helper."""

import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
WEB_DIR = REPO_ROOT / "web"

PAGES = ("commodities.html", "crypto.html", "metals.html", "markets.html")

NODE_TEST = r"""
'use strict';

const fs = require('fs');
const vm = require('vm');
const assert = require('assert');

const source = fs.readFileSync(process.argv[2], 'utf8');

function makeClock(start) {
    let current = start || 0;
    const sleeps = [];
    return {
        now: function () { return current; },
        sleep: function (ms) {
            sleeps.push(ms);
            current += ms;
            return Promise.resolve();
        },
        random: function () { return 0; },
        sleeps: sleeps,
        get current() { return current; }
    };
}

function response(status, body, headers) {
    const lower = {};
    Object.keys(headers || {}).forEach(function (key) {
        lower[key.toLowerCase()] = headers[key];
    });
    return {
        ok: status >= 200 && status < 300,
        status: status,
        headers: {
            get: function (name) {
                return lower[String(name).toLowerCase()] || null;
            }
        },
        json: function () { return Promise.resolve(body); }
    };
}

function load(queueSource, fetchImpl, clock) {
    const sandbox = {
        console: { log: function () {}, warn: function () {}, error: function () {} },
        fetch: fetchImpl,
        setTimeout: setTimeout
    };
    sandbox.window = sandbox;
    vm.createContext(sandbox);
    vm.runInContext(queueSource, sandbox, { filename: 'request-queue.js' });
    const api = sandbox.window.OOBIR_REQUESTS;
    assert(api, 'OOBIR_REQUESTS should be exposed');
    api._setClock(clock);
    return api;
}

async function main() {
    // The heavy-zone bucket allows three immediate calls, then one per second.
    {
        const clock = makeClock(0);
        const callTimes = [];
        const api = load(source, function () {
            callTimes.push(clock.current);
            return Promise.resolve(response(200, {}));
        }, clock);
        for (let i = 0; i < 5; i += 1) {
            const res = await api.fetchWithRetry('http://example.test/heavy');
            assert.strictEqual(res.status, 200);
        }
        assert.deepStrictEqual(callTimes, [0, 0, 0, 1000, 2000]);
        assert.deepStrictEqual(clock.sleeps, [1000, 1000]);
    }

    // A 429 with Retry-After is retried after exactly that delay, then succeeds.
    {
        const clock = makeClock(0);
        const callTimes = [];
        let calls = 0;
        const api = load(source, function () {
            callTimes.push(clock.current);
            calls += 1;
            if (calls === 1) {
                return Promise.resolve(
                    response(429, { detail: 'slow down' }, { 'Retry-After': '2' })
                );
            }
            return Promise.resolve(response(200, { ok: true }));
        }, clock);
        const res = await api.fetchWithRetry('http://example.test/retry');
        assert.strictEqual(res.status, 200);
        assert.deepStrictEqual(callTimes, [0, 2000]);
        assert.deepStrictEqual(clock.sleeps, [2000]);
    }

    // The batch helper accepts arrays, pandas split objects and prices keys.
    {
        const clock = makeClock(0);
        const urls = [];
        const api = load(source, function (url) {
            urls.push(url);
            return Promise.resolve(response(200, {
                '^GSPC': [{ Close: 1 }],
                'AAPL': { schema: { fields: [] }, data: [{ Close: 2 }] },
                'BTC-USD': { prices: [{ Close: 3 }] }
            }));
        }, clock);
        const rows = await api.fetchPriceHistoryBatch(
            'http://example.test', ['^GSPC', 'AAPL', 'BTC-USD']
        );
        assert.deepStrictEqual(rows['^GSPC'], [{ Close: 1 }]);
        assert.deepStrictEqual(rows['AAPL'], [{ Close: 2 }]);
        assert.deepStrictEqual(rows['BTC-USD'], [{ Close: 3 }]);
        assert.strictEqual(urls.length, 1);
        assert.strictEqual(
            urls[0],
            'http://example.test/api/batch/price-history?symbols=%5EGSPC,AAPL,BTC-USD'
        );
    }

    // A failed batch falls back to one queued per-symbol request each.
    {
        const clock = makeClock(0);
        const urls = [];
        const api = load(source, function (url) {
            urls.push(url);
            if (url.indexOf('/api/batch/price-history') !== -1) {
                return Promise.resolve(response(500, { detail: 'nope' }));
            }
            const match = url.match(/\/api\/price-history\/([^?]+)/);
            const symbol = decodeURIComponent(match[1]);
            return Promise.resolve(response(200, [{ Close: symbol === 'AAPL' ? 10 : 20 }]));
        }, clock);
        const rows = await api.fetchPriceHistoryBatch(
            'http://example.test', ['AAPL', 'MSFT']
        );
        assert.deepStrictEqual(rows['AAPL'], [{ Close: 10 }]);
        assert.deepStrictEqual(rows['MSFT'], [{ Close: 20 }]);
        assert.strictEqual(urls.length, 3);
        assert.strictEqual(
            urls[0], 'http://example.test/api/batch/price-history?symbols=AAPL,MSFT'
        );
        assert.strictEqual(
            urls[1], 'http://example.test/api/price-history/AAPL?days=30'
        );
        assert.strictEqual(
            urls[2], 'http://example.test/api/price-history/MSFT?days=30'
        );
    }

    // Polygon's MATIC-USD card requests POL28321-USD but keeps its label key.
    {
        const clock = makeClock(0);
        const urls = [];
        const api = load(source, function (url) {
            urls.push(url);
            return Promise.resolve(response(200, { 'POL28321-USD': [{ Close: 0.5 }] }));
        }, clock);
        const rows = await api.fetchPriceHistoryBatch(
            'http://example.test', ['MATIC-USD']
        );
        assert.deepStrictEqual(rows['MATIC-USD'], [{ Close: 0.5 }]);
        assert.strictEqual(rows['POL28321-USD'], undefined);
        assert.strictEqual(
            urls[0],
            'http://example.test/api/batch/price-history?symbols=POL28321-USD'
        );
    }

    // The alias also applies to the per-symbol fallback path.
    {
        const clock = makeClock(0);
        const urls = [];
        const api = load(source, function (url) {
            urls.push(url);
            if (url.indexOf('/api/batch/price-history') !== -1) {
                return Promise.resolve(response(500, { detail: 'nope' }));
            }
            return Promise.resolve(response(200, [{ Close: 0.5 }]));
        }, clock);
        const rows = await api.fetchPriceHistoryBatch(
            'http://example.test', ['MATIC-USD']
        );
        assert.deepStrictEqual(rows['MATIC-USD'], [{ Close: 0.5 }]);
        assert.strictEqual(
            urls[1],
            'http://example.test/api/price-history/POL28321-USD?days=30'
        );
    }
}

main().then(function () {
    console.log('request-queue tests passed');
}).catch(function (err) {
    console.error(err && err.stack ? err.stack : err);
    process.exit(1);
});
"""


class TestPagesUseBatchPriceHistory(unittest.TestCase):
    """Dashboard pages must not burst the heavy per-symbol rate-limit zone."""

    def test_pages_load_request_queue_and_use_batch_helper(self):
        queue_js = (WEB_DIR / "request-queue.js").read_text(encoding="utf-8")
        self.assertIn("/api/batch/price-history?symbols=", queue_js)
        self.assertIn("_setClock", queue_js)

        for page in PAGES:
            with self.subTest(page=page):
                html = (WEB_DIR / page).read_text(encoding="utf-8")
                config = '<script src="config.js"></script>'
                queue = '<script src="request-queue.js"></script>'
                self.assertIn(config, html)
                self.assertIn(queue, html)
                self.assertIn("fetchPriceHistoryBatch", html)
                self.assertLess(html.index(config), html.index(queue))
                self.assertLess(html.index(queue), html.index("fetchPriceHistoryBatch"))

    def test_pages_drop_per_symbol_fetch_loop(self):
        for page in PAGES:
            with self.subTest(page=page):
                html = (WEB_DIR / page).read_text(encoding="utf-8")
                self.assertNotIn("/api/price-history/", html)
                self.assertNotIn(
                    "if (!res.ok) { chartEl.textContent = 'No data';", html
                )


@unittest.skipUnless(shutil.which("node"), "node is required for JS helper tests")
class TestRequestQueueBehaviour(unittest.TestCase):
    """Exercise the shared helper in Node with a deterministic clock."""

    def test_request_queue_js_in_node(self):
        with tempfile.TemporaryDirectory() as tmp_dir:
            script = Path(tmp_dir) / "request_queue_node_test.js"
            script.write_text(NODE_TEST, encoding="utf-8")
            result = subprocess.run(
                [
                    shutil.which("node"),
                    str(script),
                    str(WEB_DIR / "request-queue.js"),
                ],
                cwd=REPO_ROOT,
                capture_output=True,
                text=True,
                check=False,
            )

        self.assertEqual(
            result.returncode,
            0,
            "node request-queue tests failed:\n"
            + (result.stdout or "")
            + (result.stderr or ""),
        )


if __name__ == "__main__":
    unittest.main()
