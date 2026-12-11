"""Pin the watchlist page to the minimum number of alert requests.

The page used to fetch batch fundamentals twice on load: once from
``loadAndRender`` and again from ``checkAlerts``. It also kept polling every
five minutes for hidden tabs and for watchlists without any enabled alert.

These tests run the page's inline script in Node with a deterministic DOM so
the request count is measured instead of guessed. They are fully offline.
"""

import re
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
WATCHLIST = REPO_ROOT / "web" / "watchlist.html"

NODE_TEST = r"""
'use strict';

const fs = require('fs');
const vm = require('vm');
const assert = require('assert');

const html = fs.readFileSync(process.argv[2], 'utf8');
const scripts = [];
const scriptPattern = /<script(?![^>]*\bsrc=)[^>]*>([\s\S]*?)<\/script>/gi;
let match;
while ((match = scriptPattern.exec(html)) !== null) {
    scripts.push(match[1]);
}
const source = scripts.find(function (script) {
    return script.indexOf('function checkAlerts') !== -1;
});
assert(source, 'watchlist inline script with checkAlerts was not found');

function makeElement(id) {
    return {
        id: id,
        innerHTML: '',
        textContent: '',
        style: {},
        children: [],
        width: 80,
        height: 36,
        classList: {
            add: function () {},
            remove: function () {},
            contains: function () { return false; }
        },
        addEventListener: function () {},
        appendChild: function () {},
        closest: function () { return null; },
        setAttribute: function () {},
        getAttribute: function () { return null; },
        getContext: function () {
            return {
                clearRect: function () {},
                beginPath: function () {},
                moveTo: function () {},
                lineTo: function () {},
                stroke: function () {},
                arc: function () {}
            };
        }
    };
}

function loadPage(watchlist, hidden) {
    const store = { oobir_watchlist: JSON.stringify(watchlist) };
    const elements = new Map();
    const fetches = [];
    const intervals = [];

    const sandbox = {
        console: console,
        setTimeout: setTimeout,
        clearTimeout: clearTimeout,
        fetch: function (url) {
            fetches.push(String(url));
            return Promise.resolve({
                ok: true,
                status: 200,
                json: async function () { return {}; }
            });
        },
        localStorage: {
            getItem: function (key) {
                return Object.prototype.hasOwnProperty.call(store, key)
                    ? store[key]
                    : null;
            },
            setItem: function (key, value) {
                store[key] = String(value);
            }
        },
        setInterval: function (callback, delay) {
            intervals.push({ callback: callback, delay: delay });
            return intervals.length;
        },
        document: {
            hidden: Boolean(hidden),
            documentElement: makeElement('html'),
            body: makeElement('body'),
            getElementById: function (id) {
                if (!elements.has(id)) elements.set(id, makeElement(id));
                return elements.get(id);
            },
            createElement: function (tag) { return makeElement(tag); },
            addEventListener: function () {}
        }
    };

    sandbox.window = sandbox;
    sandbox.window.location = { origin: 'http://example.test' };
    sandbox.window.matchMedia = function () {
        return {
            matches: false,
            addEventListener: function () {}
        };
    };

    vm.createContext(sandbox);
    vm.runInContext(source, sandbox, { filename: 'watchlist-inline.js' });

    return {
        sandbox: sandbox,
        fetches: fetches,
        intervals: intervals,
        batchCalls: function () {
            return fetches.filter(function (url) {
                return url.indexOf('/api/batch/fundamentals') !== -1;
            });
        }
    };
}

function waitForLoad() {
    return new Promise(function (resolve) { setTimeout(resolve, 20); });
}

async function main() {
    // A watchlist with an enabled alert renders once and fetches prices once.
    const alert = {
        ticker: 'AAPL',
        alerts: [{ id: 'a1', type: 'price_above', threshold: 200, enabled: true }]
    };
    const page = loadPage([alert], false);
    await waitForLoad();
    assert.strictEqual(page.batchCalls().length, 1,
        'page load must issue exactly one batch fundamentals request');
    assert.strictEqual(page.fetches.length, 2,
        'page load must issue one batch + one sparkline request');
    assert.strictEqual(page.intervals.length, 1,
        'the alert poller should be registered once');

    // A hidden tab must not poll prices.
    page.sandbox.document.hidden = true;
    await page.intervals[0].callback();
    assert.strictEqual(page.batchCalls().length, 1,
        'hidden tabs must not issue alert polling requests');

    // A visible tab with an enabled alert still polls normally.
    page.sandbox.document.hidden = false;
    await page.intervals[0].callback();
    assert.strictEqual(page.batchCalls().length, 2,
        'visible tabs with alerts must keep polling');

    // No enabled alerts means no polling work at all.
    const idle = loadPage([{ ticker: 'MSFT', alerts: [] }], false);
    await waitForLoad();
    assert.strictEqual(idle.batchCalls().length, 1,
        'page load with no alerts must not duplicate the batch request');
    await idle.intervals[0].callback();
    assert.strictEqual(idle.batchCalls().length, 1,
        'watchlists without enabled alerts must not poll');

    // An empty watchlist makes no API calls.
    const empty = loadPage([], false);
    await waitForLoad();
    await empty.intervals[0].callback();
    assert.strictEqual(empty.fetches.length, 0,
        'an empty watchlist must not call the API');
}

main().then(function () {
    console.log('watchlist request tests passed');
}).catch(function (err) {
    console.error(err && err.stack ? err.stack : err);
    process.exit(1);
});
"""


class TestWatchlistRequestContracts(unittest.TestCase):
    """Static checks keep the request-saving guards in the shipped page."""

    def test_check_alerts_guards_hidden_and_idle_polling(self):
        html = WATCHLIST.read_text(encoding="utf-8")
        self.assertIn("async function checkAlerts(refreshPrices = true)", html)
        self.assertIn("const hasEnabledAlerts", html)
        self.assertIn("if (!hasEnabledAlerts || document.hidden) return;", html)
        self.assertIn("if (refreshPrices) await fetchPrices();", html)
        self.assertIn("checkAlerts(false);", html)

    def test_load_and_render_reuses_loaded_prices(self):
        html = WATCHLIST.read_text(encoding="utf-8")
        load_and_render = re.search(
            r"async function loadAndRender\(\) \{(.*?)\n    \}",
            html,
            flags=re.DOTALL,
        )
        self.assertIsNotNone(load_and_render, "loadAndRender not found")
        body = load_and_render.group(1)
        self.assertEqual(body.count("await fetchPrices()"), 1)
        self.assertIn("checkAlerts(false);", body)


@unittest.skipUnless(shutil.which("node"), "node is required for JS page tests")
class TestWatchlistRequestBehaviour(unittest.TestCase):
    """Run the inline watchlist script in Node and count real fetch calls."""

    def test_watchlist_requests_in_node(self):
        with tempfile.TemporaryDirectory() as tmp_dir:
            script = Path(tmp_dir) / "watchlist_node_test.js"
            script.write_text(NODE_TEST, encoding="utf-8")
            result = subprocess.run(
                [shutil.which("node"), str(script), str(WATCHLIST)],
                cwd=REPO_ROOT,
                capture_output=True,
                text=True,
                check=False,
            )

        self.assertEqual(
            result.returncode,
            0,
            "node watchlist tests failed:\n"
            + (result.stdout or "")
            + (result.stderr or ""),
        )


if __name__ == "__main__":
    unittest.main()
