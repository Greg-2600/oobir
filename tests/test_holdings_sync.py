"""Browser sync for the server-side holdings lists."""

from __future__ import annotations

import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
WEB = ROOT / "web"
SYNC_JS = WEB / "holdings-sync.js"
PAGES = {
    "portfolio": "oobir_portfolio",
    "watchlist": "oobir_watchlist",
    "dividends": "oobir_dividends",
}

NODE_TEST = r"""
const assert = require('assert');
const fs = require('fs');
const vm = require('vm');

const source = fs.readFileSync(process.argv[2], 'utf8');
const store = {};
const calls = [];
const events = [];
let fetchHandler = function () {
    return Promise.resolve({
        ok: false,
        status: 405,
        json: function () { return Promise.resolve(null); }
    });
};

function position(ticker, shares, addedAt) {
    return {
        ticker: ticker,
        shares: shares,
        costBasis: 10,
        addedAt: addedAt || '2026-12-11T21:00:00.000Z'
    };
}

const sandbox = {
    console: console,
    localStorage: {
        getItem: function (key) {
            return Object.prototype.hasOwnProperty.call(store, key) ? store[key] : null;
        },
        setItem: function (key, value) {
            store[key] = String(value);
        }
    },
    document: {
        readyState: 'complete',
        querySelector: function () { return null; },
        dispatchEvent: function (event) {
            events.push(event);
            return true;
        },
        addEventListener: function () {}
    },
    fetch: function (url, options) {
        calls.push({ url: url, options: options || {} });
        return fetchHandler(url, options || {});
    },
    CustomEvent: function (type, init) {
        this.type = type;
        this.detail = init && init.detail;
    }
};
sandbox.window = sandbox;
vm.createContext(sandbox);
vm.runInContext(source, sandbox, { filename: 'holdings-sync.js' });
const api = sandbox.OobirHoldingsSync;
assert.ok(api, 'OobirHoldingsSync was not exported');

const older = '2026-12-11T21:00:00.000Z';
const newer = '2026-12-11T22:00:00.000Z';

function names(items) {
    return JSON.stringify(Array.from(items).map(function (item) {
        return item.ticker + ':' + item.shares;
    }));
}

let decision = api.decide('portfolio', [], '', {
    updated_at: newer,
    items: [position('AAPL', 4)]
});
assert.strictEqual(decision.action, 'adopt');
assert.strictEqual(names(decision.items), '["AAPL:4"]');

decision = api.decide('portfolio', [position('AAPL', 2)], '', {
    updated_at: null,
    items: []
});
assert.strictEqual(decision.action, 'push');
assert.strictEqual(names(decision.items), '["AAPL:2"]');

decision = api.decide(
    'portfolio',
    [position('AAPL', 2)],
    '',
    { updated_at: older, items: [position('AAPL', 9), position('MSFT', 1)] }
);
assert.strictEqual(decision.action, 'push');
assert.strictEqual(names(decision.items), '["AAPL:2","MSFT:1"]');

decision = api.decide(
    'dividends',
    [position('AAPL', 2, newer)],
    '',
    { updated_at: older, items: [position('AAPL', 9, older)] }
);
assert.strictEqual(decision.action, 'push');
assert.strictEqual(decision.items.length, 2);

decision = api.decide(
    'portfolio',
    [position('AAPL', 2)],
    older,
    { updated_at: newer, items: [position('MSFT', 5)] }
);
assert.strictEqual(decision.action, 'adopt');
assert.strictEqual(names(decision.items), '["MSFT:5"]');

decision = api.decide(
    'portfolio',
    [position('AAPL', 2)],
    older,
    { updated_at: newer, items: [position('AAPL', 2)] }
);
assert.strictEqual(decision.action, 'stamp');

decision = api.decide(
    'portfolio',
    [position('AAPL', 8)],
    newer,
    { updated_at: older, items: [position('AAPL', 1)] }
);
assert.strictEqual(decision.action, 'push');
assert.strictEqual(names(decision.items), '["AAPL:8"]');

function jsonResponse(status, body) {
    return {
        ok: status >= 200 && status < 300,
        status: status,
        json: function () { return Promise.resolve(body); }
    };
}

async function main() {
    fetchHandler = function () {
        return Promise.resolve(jsonResponse(200, {
            kind: 'portfolio',
            updated_at: newer,
            items: [position('NVDA', 3)]
        }));
    };
    await api.reconcile('portfolio');
    assert.strictEqual(events.length, 1);
    assert.strictEqual(events[0].detail.kind, 'portfolio');
    assert.ok(store.oobir_portfolio.indexOf('NVDA') !== -1);
    assert.strictEqual(store.oobir_holdings_stamp_portfolio, newer);

    calls.length = 0;
    api.install();
    sandbox.localStorage.setItem('oobir_portfolio', JSON.stringify([position('AAPL', 6)]));
    await new Promise(function (resolve) { setTimeout(resolve, 20); });
    const put = calls.find(function (call) { return call.options.method === 'PUT'; });
    assert.ok(put, 'a local save did not PUT the list');
    assert.strictEqual(put.url, '/api/holdings/portfolio');
    assert.ok(put.options.body.indexOf('"ticker":"AAPL"') !== -1);

    calls.length = 0;
    fetchHandler = function () {
        return Promise.resolve(jsonResponse(405, null));
    };
    sandbox.localStorage.setItem('oobir_watchlist', JSON.stringify([]));
    await new Promise(function (resolve) { setTimeout(resolve, 20); });
    assert.ok(calls.some(function (call) { return call.options.method === 'PUT'; }));
    assert.strictEqual(store.oobir_watchlist, '[]');
}

main().then(function () {
    console.log('holdings sync tests passed');
}).catch(function (err) {
    console.error(err && err.stack ? err.stack : err);
    process.exit(1);
});
"""


class TestHoldingsSyncPages(unittest.TestCase):
    """The three holdings pages load the shared sync script."""

    def test_pages_include_the_sync_script_after_backup(self):
        script = SYNC_JS.read_text(encoding="utf-8")
        self.assertIn("/api/holdings/", script)
        self.assertNotIn("innerHTML", script)
        self.assertNotIn(
            "/api/", (WEB / "holdings-transfer.js").read_text(encoding="utf-8")
        )

        for kind, storage_key in PAGES.items():
            html = (WEB / f"{kind}.html").read_text(encoding="utf-8")
            with self.subTest(kind=kind):
                self.assertIn(storage_key, html)
                self.assertIn('src="holdings-sync.js"', html)
                self.assertLess(
                    html.index('src="holdings-transfer.js"'),
                    html.index('src="holdings-sync.js"'),
                )
                self.assertLess(
                    html.index('src="holdings-sync.js"'),
                    html.index('src="nav.js"'),
                )

    def test_watchlist_alert_toast_uses_the_saved_ticker(self):
        html = (WEB / "watchlist.html").read_text(encoding="utf-8")
        self.assertIn("const savedTicker = alertModalTicker;", html)
        self.assertIn("Alert set for ${savedTicker}", html)
        self.assertNotIn("Alert set for ${ticker}", html)


@unittest.skipUnless(shutil.which("node"), "node is required for holdings sync tests")
class TestHoldingsSyncBehaviour(unittest.TestCase):
    """Load, merge, and save decisions run in Node."""

    def test_sync_script_in_node(self):
        with tempfile.TemporaryDirectory() as tmp_dir:
            script = Path(tmp_dir) / "holdings_sync_node_test.js"
            script.write_text(NODE_TEST, encoding="utf-8")
            result = subprocess.run(
                [shutil.which("node"), str(script), str(SYNC_JS)],
                cwd=ROOT,
                capture_output=True,
                text=True,
                check=False,
            )
        self.assertEqual(
            result.returncode,
            0,
            "node holdings sync tests failed:\n"
            + (result.stdout or "")
            + (result.stderr or ""),
        )


if __name__ == "__main__":
    unittest.main()
