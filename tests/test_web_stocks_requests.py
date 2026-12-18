"""Pin the AI Picks page to two batch requests instead of one per ticker.

``web/stocks.html`` used to fetch ``/api/fundamentals/{ticker}`` and
``/api/price-history/{ticker}`` once for every card, so a 20-name screener
response made 41 requests on load. Both endpoints have GET batch forms.

These tests run the page's inline script in Node with a deterministic DOM so
the request count is measured instead of guessed. They also pin the page
formatters so non-finite inputs stay on the ``N/A`` fallback. They are fully
offline.
"""

import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
STOCKS = REPO_ROOT / "web" / "stocks.html"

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
    return script.indexOf('async function loadAllStocks') !== -1;
});
assert(source, 'stocks inline script with loadAllStocks was not found');

const TTL = 3 * 60 * 1000;

function makeElement(id) {
    const attrs = {};
    const listeners = {};
    return {
        id: id,
        innerHTML: '',
        textContent: '',
        style: {},
        children: [],
        listeners: listeners,
        offsetWidth: 100,
        offsetHeight: 100,
        className: '',
        classList: {
            add: function () {},
            remove: function () {},
            contains: function () { return false; },
            toggle: function () {}
        },
        addEventListener: function (type, handler) {
            if (!listeners[type]) listeners[type] = [];
            listeners[type].push(handler);
        },
        appendChild: function (child) { this.children.push(child); },
        closest: function () { return null; },
        setAttribute: function (name, value) { attrs[name] = String(value); },
        getAttribute: function (name) {
            return Object.prototype.hasOwnProperty.call(attrs, name)
                ? attrs[name]
                : null;
        },
        remove: function () {},
        getContext: function () {
            return {
                clearRect: function () {},
                beginPath: function () {},
                moveTo: function () {},
                lineTo: function () {},
                stroke: function () {},
                arc: function () {},
                fill: function () {},
                closePath: function () {},
                fillRect: function () {}
            };
        }
    };
}

function priceRows(start) {
    const rows = [];
    for (let i = 0; i < 30; i += 1) {
        const close = (start || 100) + i;
        rows.push({
            Date: '2026-12-' + String((i % 28) + 1).padStart(2, '0'),
            Open: close - 1,
            High: close + 2,
            Low: close - 2,
            Close: close,
            Volume: 1000 + i
        });
    }
    return rows;
}

function loadPage(options) {
    options = options || {};
    let now = 0;
    const elements = new Map();
    const fetches = [];

    function tickersFrom(url) {
        const query = url.split('symbols=')[1] || '';
        return decodeURIComponent(query).split(',').filter(Boolean);
    }

    const sandbox = {
        console: console,
        setTimeout: function () { return 0; },
        clearTimeout: function () {},
        fetch: function (url) {
            url = String(url);
            fetches.push(url);
            if (url.indexOf('/api/screen-undervalued') !== -1) {
                return Promise.resolve({
                    ok: true,
                    status: 200,
                    json: async function () { return options.screen || []; }
                });
            }
            if (url.indexOf('/api/batch/fundamentals') !== -1) {
                if (options.fundamentalsNetworkFailure) {
                    return Promise.reject(new Error('fundamentals network failure'));
                }
                const payload = {};
                tickersFrom(url).forEach(function (ticker) {
                    if (options.fundamentals && Object.prototype.hasOwnProperty.call(options.fundamentals, ticker)) {
                        payload[ticker] = options.fundamentals[ticker];
                    } else {
                        payload[ticker] = { currentPrice: 100, shortName: ticker };
                    }
                });
                return Promise.resolve({
                    ok: true,
                    status: 200,
                    json: async function () { return payload; }
                });
            }
            if (url.indexOf('/api/batch/price-history') !== -1) {
                const payload = {};
                tickersFrom(url).forEach(function (ticker) {
                    if (options.priceHistory && Object.prototype.hasOwnProperty.call(options.priceHistory, ticker)) {
                        payload[ticker] = { data: options.priceHistory[ticker] };
                    } else {
                        payload[ticker] = { data: priceRows(100) };
                    }
                });
                return Promise.resolve({
                    ok: true,
                    status: 200,
                    json: async function () { return payload; }
                });
            }
            return Promise.resolve({
                ok: false,
                status: 500,
                json: async function () { return null; }
            });
        },
        localStorage: {
            getItem: function () {
                if (options.throwingStorage) throw new Error('storage blocked');
                return null;
            },
            setItem: function () {
                if (options.throwingStorage) throw new Error('storage blocked');
            },
            removeItem: function () {}
        },
        document: {
            hidden: false,
            readyState: 'loading',
            documentElement: makeElement('html'),
            body: makeElement('body'),
            getElementById: function (id) {
                if (!elements.has(id)) elements.set(id, makeElement(id));
                return elements.get(id);
            },
            createElement: function (tag) { return makeElement(tag); },
            addEventListener: function (type, callback) {
                if (type === 'DOMContentLoaded') sandbox.__load = callback;
            }
        }
    };

    sandbox.window = sandbox;
    sandbox.window.location = { origin: 'http://example.test' };
    sandbox.window.matchMedia = options.matchMedia === false ? undefined : function () {
        return {
            matches: Boolean(options.prefersDark),
            addEventListener: function () {}
        };
    };

    const RealDate = Date;
    sandbox.Date = function FakeDate(value) {
        if (!(this instanceof FakeDate)) return new RealDate(now).toString();
        return arguments.length ? new RealDate(value) : new RealDate(now);
    };
    sandbox.Date.now = function () { return now; };

    vm.createContext(sandbox);
    vm.runInContext(source, sandbox, { filename: 'stocks-inline.js' });

    return {
        sandbox: sandbox,
        fetches: fetches,
        advance: function (ms) { now += ms; },
        count: function (part) {
            return fetches.filter(function (url) {
                return url.indexOf(part) !== -1;
            }).length;
        },
        perTickerCalls: function () {
            return fetches.filter(function (url) {
                return url.indexOf('/api/batch/') === -1
                    && (url.indexOf('/api/fundamentals/') !== -1
                        || url.indexOf('/api/price-history/') !== -1);
            });
        },
        queryFor: function (part) {
            const url = fetches.filter(function (value) {
                return value.indexOf(part) !== -1;
            }).pop();
            return url ? tickersFrom(url).join(',') : null;
        },
        load: async function () {
            assert(sandbox.__load, 'DOMContentLoaded handler was not registered');
            await sandbox.__load();
            await new Promise(function (resolve) { setTimeout(resolve, 20); });
        },
        reload: async function () {
            await sandbox.loadAllStocks();
            await new Promise(function (resolve) { setTimeout(resolve, 20); });
        }
    };
}

async function main() {
    // Currency, percent, and large-number formatters keep finite scales and
    // fall back to N/A for null, non-numeric, and non-finite input. Percent
    // values on this page are ratios, so 0.01234 is +1.23%.
    const formats = loadPage({ screen: [] });
    const formatCurrency = formats.sandbox.formatCurrency;
    const formatPercent = formats.sandbox.formatPercent;
    const formatLargeNumber = formats.sandbox.formatLargeNumber;
    assert.strictEqual(typeof formatCurrency, 'function');
    assert.strictEqual(formatCurrency(null), 'N/A');
    assert.strictEqual(formatCurrency(undefined), 'N/A');
    assert.strictEqual(formatCurrency(12.3), '$12.30');
    assert.strictEqual(formatCurrency('4.5'), '$4.50');
    assert.strictEqual(formatPercent(null), 'N/A');
    assert.strictEqual(formatPercent(undefined), 'N/A');
    assert.strictEqual(formatPercent(0.01234), '+1.23%');
    assert.strictEqual(formatPercent(0), '+0.00%');
    assert.strictEqual(formatPercent(-0.015), '-1.50%');
    assert.strictEqual(formatLargeNumber(null), 'N/A');
    assert.strictEqual(formatLargeNumber(undefined), 'N/A');
    assert.strictEqual(formatLargeNumber(1500000000000), '$1.50T');
    assert.strictEqual(formatLargeNumber(2500000000), '$2.50B');
    assert.strictEqual(formatLargeNumber(1250000), '$1.25M');
    assert.strictEqual(formatLargeNumber(1234), '$1234.00');
    assert.strictEqual(formatLargeNumber(999.5), '$999.50');
    [NaN, Infinity, -Infinity, 'Infinity', 'NaN', 'nope'].forEach(function (input) {
        assert.strictEqual(formatCurrency(input), 'N/A', String(input));
        assert.strictEqual(formatLargeNumber(input), 'N/A', String(input));
        assert.strictEqual(formatPercent(input), 'N/A', String(input));
    });

    const badCard = formats.sandbox.createStockCard('ZZZ', {
        fundamentals: {
            currentPrice: Infinity,
            marketCap: 'NaN',
            trailingPE: null,
            dividendYield: null,
            fiftyTwoWeekLow: -Infinity,
            fiftyTwoWeekHigh: 'nope'
        },
        priceHistory: { data: [{ Close: 10 }, { Close: Infinity }] }
    });
    assert.strictEqual(badCard.innerHTML.indexOf('Infinity'), -1, badCard.innerHTML);
    assert.strictEqual(badCard.innerHTML.indexOf('NaN'), -1, badCard.innerHTML);
    assert.ok(badCard.innerHTML.indexOf('N/A') !== -1, badCard.innerHTML);

    // A screener response with a duplicate ticker yields one request per
    // endpoint, and duplicate tickers are only fetched once.
    const page = loadPage({ screen: ['AAPL', 'MSFT', 'AAPL', 'NVDA'] });
    await page.load();
    assert.strictEqual(page.count('/api/screen-undervalued'), 1,
        'page load must issue exactly one screener request');
    assert.strictEqual(page.count('/api/batch/fundamentals'), 1,
        'page load must issue exactly one batch fundamentals request');
    assert.strictEqual(page.count('/api/batch/price-history'), 1,
        'page load must issue exactly one batch price-history request');
    assert.strictEqual(page.perTickerCalls().length, 0,
        'page load must not issue per-ticker fundamentals or price-history requests');
    assert.strictEqual(page.fetches.length, 3,
        'a four-name screen (three unique tickers) must take three requests');
    assert.strictEqual(page.queryFor('/api/batch/fundamentals'), 'AAPL,MSFT,NVDA',
        'duplicate screen tickers must not be requested twice');

    // A full 20-name screen is still three requests, not one screener plus two
    // per ticker (41 requests).
    const many = [];
    for (let i = 0; i < 20; i += 1) many.push('T' + i);
    const big = loadPage({ screen: many });
    await big.load();
    assert.strictEqual(big.count('/api/screen-undervalued'), 1,
        'a 20-name screen must request the screener once');
    assert.strictEqual(big.count('/api/batch/fundamentals'), 1,
        'a 20-name screen must batch fundamentals once');
    assert.strictEqual(big.count('/api/batch/price-history'), 1,
        'a 20-name screen must batch price history once');
    assert.strictEqual(big.perTickerCalls().length, 0,
        'a 20-name screen must not fall back to per-ticker calls');
    assert.strictEqual(big.fetches.length, 3,
        'a 20-name screen must take three requests instead of 41');

    // Successful entries are reusable for three minutes.
    await page.reload();
    assert.strictEqual(page.count('/api/screen-undervalued'), 2,
        'the screener is still requested on each render');
    assert.strictEqual(page.count('/api/batch/fundamentals'), 1,
        'cached fundamentals must not be refetched');
    assert.strictEqual(page.count('/api/batch/price-history'), 1,
        'cached price history must not be refetched');

    // ...and expire when the short cache lifetime elapses.
    page.advance(TTL + 1);
    await page.reload();
    assert.strictEqual(page.count('/api/batch/fundamentals'), 2,
        'expired fundamentals must be refetched');
    assert.strictEqual(page.count('/api/batch/price-history'), 2,
        'expired price history must be refetched');

    // Error payloads and empty price arrays are failures, so they are not
    // cached and the next render retries only those tickers.
    const failing = loadPage({
        screen: ['AAPL', 'MSFT', 'NVDA'],
        fundamentals: {
            AAPL: { currentPrice: 100 },
            MSFT: { error: 'provider unavailable' },
            NVDA: { currentPrice: 300 }
        },
        priceHistory: {
            AAPL: priceRows(100),
            MSFT: priceRows(200),
            NVDA: []
        }
    });
    await failing.load();
    assert.strictEqual(failing.fetches.length, 3,
        'a normal load still takes three requests');
    await failing.reload();
    assert.strictEqual(failing.count('/api/screen-undervalued'), 2,
        'the screener is still requested on each render');
    assert.strictEqual(failing.count('/api/batch/fundamentals'), 2,
        'a failed fundamentals entry must be retried');
    assert.strictEqual(failing.queryFor('/api/batch/fundamentals'), 'MSFT',
        'only the failed fundamentals ticker should be retried');
    assert.strictEqual(failing.count('/api/batch/price-history'), 2,
        'an empty price-history entry must be retried');
    assert.strictEqual(failing.queryFor('/api/batch/price-history'), 'NVDA',
        'only the empty price-history ticker should be retried');

    // A rejected request is also not cached: the next render retries it.
    const network = loadPage({
        screen: ['AAPL', 'MSFT'],
        fundamentalsNetworkFailure: true
    });
    await network.load();
    assert.strictEqual(network.count('/api/batch/fundamentals'), 1,
        'network failure must not add extra requests during one render');
    await network.reload();
    assert.strictEqual(network.count('/api/batch/fundamentals'), 2,
        'a rejected batch must be retried on the next render');

    // Blocked storage and missing matchMedia fall back to light without
    // aborting the rest of the page initialization.
    const blocked = loadPage({
        screen: [],
        throwingStorage: true,
        matchMedia: false
    });
    const blockedElement = blocked.sandbox.document.documentElement;
    assert.strictEqual(blockedElement.getAttribute('data-theme'), 'light');
    const blockedToggle = blocked.sandbox.document.getElementById('theme-toggle');
    assert.strictEqual(blockedToggle.textContent, '🌙');
    blockedToggle.listeners.click[0]();
    assert.strictEqual(blockedElement.getAttribute('data-theme'), 'dark');
    assert.strictEqual(blockedToggle.textContent, '☀️');

    const blockedDark = loadPage({
        screen: [],
        throwingStorage: true,
        prefersDark: true
    });
    assert.strictEqual(
        blockedDark.sandbox.document.documentElement.getAttribute('data-theme'),
        'dark'
    );
}

main().then(function () {
    console.log('stocks request tests passed');
}).catch(function (err) {
    console.error(err && err.stack ? err.stack : err);
    process.exit(1);
});
"""


class TestStocksRequestContracts(unittest.TestCase):
    """Static checks keep the batch calls in the shipped page."""

    def test_page_uses_batch_endpoints(self):
        html = STOCKS.read_text(encoding="utf-8")
        self.assertIn("/api/batch/fundamentals?symbols=", html)
        self.assertIn("/api/batch/price-history?symbols=", html)

    def test_page_has_no_per_ticker_data_requests(self):
        html = STOCKS.read_text(encoding="utf-8")
        self.assertNotIn("${API_BASE_URL}/api/fundamentals/${", html)
        self.assertNotIn("${API_BASE_URL}/api/price-history/${", html)

    def test_cache_is_short_lived_and_success_only(self):
        html = STOCKS.read_text(encoding="utf-8")
        self.assertIn("const STOCK_DATA_TTL_MS = 3 * 60 * 1000;", html)
        self.assertIn("payload.error ||", html)
        self.assertIn("writeCached(priceHistoryCache, ticker, rows, now)", html)


@unittest.skipUnless(shutil.which("node"), "node is required for JS page tests")
class TestStocksRequestBehaviour(unittest.TestCase):
    """Run the inline stocks script in Node and count real fetch calls."""

    def test_stocks_requests_in_node(self):
        with tempfile.TemporaryDirectory() as tmp_dir:
            script = Path(tmp_dir) / "stocks_node_test.js"
            script.write_text(NODE_TEST, encoding="utf-8")
            result = subprocess.run(
                [shutil.which("node"), str(script), str(STOCKS)],
                cwd=REPO_ROOT,
                capture_output=True,
                text=True,
                check=False,
            )

        self.assertEqual(
            result.returncode,
            0,
            "node stocks tests failed:\n"
            + (result.stdout or "")
            + (result.stderr or ""),
        )


if __name__ == "__main__":
    unittest.main()
