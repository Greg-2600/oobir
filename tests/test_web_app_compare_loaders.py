"""Execute the ``web/app.js`` compare data, price-series, and sparkline loaders.

The compare table and market radar call a small set of loaders that read the
active ticker's cached data, fall back to the API, and render sparklines into
the DOM. These tests run the real script in Node with a deterministic DOM and
fake ``fetch`` so cache hits, URL encoding, HTTP and network failures, and
disconnected nodes are exercised offline. No browser or network is used.
"""

import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
APP_JS = REPO_ROOT / "web" / "app.js"

NODE_TEST = r"""
'use strict';

const fs = require('fs');
const vm = require('vm');
const assert = require('assert');

const source = fs.readFileSync(process.argv[2], 'utf8');
const BASE = 'http://example.test';

function makeElement(id) {
    const attrs = {};
    const listeners = {};
    const element = {
        id: id || '',
        tagName: 'DIV',
        innerHTML: '',
        textContent: '',
        value: '',
        style: {},
        dataset: {},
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
        appendChild: function () {},
        removeChild: function () {},
        insertBefore: function () {},
        querySelector: function () { return null; },
        querySelectorAll: function () { return []; },
        closest: function () { return null; },
        setAttribute: function (name, value) { attrs[name] = String(value); },
        getAttribute: function (name) {
            return Object.prototype.hasOwnProperty.call(attrs, name)
                ? attrs[name]
                : null;
        },
        removeAttribute: function (name) { delete attrs[name]; },
        focus: function () {},
        blur: function () {},
        select: function () {},
        remove: function () {},
        getBoundingClientRect: function () {
            return { left: 0, top: 0, width: 100, height: 100, right: 100, bottom: 100 };
        },
        getContext: function () { return {}; }
    };
    return element;
}

function boot(options) {
    options = options || {};
    const local = Object.assign({}, options.storage || {});
    const session = {};
    const elements = new Map();
    const calls = { fetch: [] };
    const handler = options.fetchHandler || function () {
        return Promise.resolve({
            ok: true,
            status: 200,
            json: async function () { return {}; }
        });
    };

    const sandbox = {
        console: {
            log: function () {},
            warn: function () {},
            error: function () {}
        },
        setTimeout: setTimeout,
        clearTimeout: clearTimeout,
        setInterval: setInterval,
        clearInterval: clearInterval,
        AbortController: AbortController,
        URL: URL,
        URLSearchParams: URLSearchParams,
        fetch: function (url) {
            calls.fetch.push(String(url));
            return handler(String(url), calls.fetch.length - 1);
        },
        localStorage: {
            getItem: function (key) {
                return Object.prototype.hasOwnProperty.call(local, key) ? local[key] : null;
            },
            setItem: function (key, value) { local[key] = String(value); },
            removeItem: function (key) { delete local[key]; }
        },
        sessionStorage: {
            getItem: function (key) {
                return Object.prototype.hasOwnProperty.call(session, key) ? session[key] : null;
            },
            setItem: function (key, value) { session[key] = String(value); },
            removeItem: function (key) { delete session[key]; }
        },
        document: {
            readyState: 'complete',
            hidden: false,
            documentElement: makeElement('html'),
            body: makeElement('body'),
            activeElement: null,
            getElementById: function (id) {
                if (!elements.has(id)) elements.set(id, makeElement(id));
                return elements.get(id);
            },
            createElement: function (tag) { return makeElement(tag); },
            querySelector: function () { return null; },
            querySelectorAll: function () { return []; },
            addEventListener: function () {},
            removeEventListener: function () {}
        },
        navigator: { userAgent: 'node' },
        alert: function () {}
    };
    sandbox.window = sandbox;
    sandbox.window.location = {
        origin: BASE,
        pathname: '/stocks.html',
        search: '',
        href: BASE + '/stocks.html'
    };
    sandbox.window.matchMedia = function () {
        return { matches: false, addEventListener: function () {} };
    };
    sandbox.window.addEventListener = function () {};
    sandbox.window.innerWidth = 1200;
    sandbox.window.innerHeight = 800;
    sandbox.IntersectionObserver = class {
        observe() {}
        unobserve() {}
        disconnect() {}
    };
    sandbox.ResizeObserver = class {
        observe() {}
        unobserve() {}
        disconnect() {}
    };
    sandbox.requestAnimationFrame = function (callback) { return setTimeout(callback, 0); };

    vm.createContext(sandbox);
    vm.runInContext(source, sandbox, { filename: 'app.js' });

    return {
        page: sandbox,
        calls: calls,
        run: function (code) { return vm.runInContext(code, sandbox); },
        flush: async function () {
            await Promise.resolve();
            await Promise.resolve();
            await new Promise((resolve) => setImmediate(resolve));
        }
    };
}

function okResponse(payload) {
    return Promise.resolve({
        ok: true,
        status: 200,
        json: async function () { return payload; }
    });
}

function httpErrorResponse() {
    return Promise.resolve({
        ok: false,
        status: 500,
        json: async function () { throw new Error('should not read failed body'); }
    });
}

function malformedJsonResponse() {
    return Promise.resolve({
        ok: true,
        status: 200,
        json: async function () { throw new SyntaxError('bad json'); }
    });
}

function makeSparklineNode(ticker, options) {
    options = options || {};
    const attrs = {};
    if (ticker !== undefined) attrs['data-sparkline-ticker'] = ticker;
    return {
        innerHTML: '',
        isConnected: options.connected !== false,
        getAttribute: function (name) {
            return Object.prototype.hasOwnProperty.call(attrs, name)
                ? attrs[name]
                : null;
        }
    };
}

async function run() {
    // fetchCompareRecord rejects blank tickers, prefers live fundamentals for the
    // active ticker, encodes the symbol, and caches successful payloads.
    {
        const app = boot({
            fetchHandler: function (url) {
                if (url.indexOf('/api/fundamentals/AAPL') !== -1) {
                    return okResponse({ currentPrice: 100, shortName: 'Apple' });
                }
                if (url.indexOf('/api/fundamentals/BRK%2FB') !== -1) {
                    return okResponse({ currentPrice: 300, shortName: 'Berkshire' });
                }
                return httpErrorResponse();
            }
        });
        const page = app.page;

        assert.strictEqual(await page.fetchCompareRecord(''), null);
        assert.strictEqual(await page.fetchCompareRecord('   '), null);
        assert.strictEqual(await page.fetchCompareRecord(null), null);
        assert.deepStrictEqual(app.calls.fetch, []);

        app.run("currentTicker = 'aapl'; fundamentalsData = { currentPrice: 101 };");
        const active = await page.fetchCompareRecord(' AAPL ');
        assert.strictEqual(active.currentPrice, 101);
        assert.deepStrictEqual(app.calls.fetch, []);

        app.run('fundamentalsData = {};');
        const fetched = await page.fetchCompareRecord('aapl');
        assert.deepStrictEqual(
            { currentPrice: fetched.currentPrice, shortName: fetched.shortName },
            { currentPrice: 100, shortName: 'Apple' }
        );
        assert.deepStrictEqual(app.calls.fetch, [BASE + '/api/fundamentals/AAPL']);

        // A normalized second lookup hits compareDataCache instead of fetching.
        const cached = await page.fetchCompareRecord(' AAPL ');
        assert.strictEqual(cached.currentPrice, 100);
        assert.deepStrictEqual(app.calls.fetch, [BASE + '/api/fundamentals/AAPL']);

        const encoded = await page.fetchCompareRecord(' brk/b ');
        assert.strictEqual(encoded.currentPrice, 300);
        assert.deepStrictEqual(app.calls.fetch, [
            BASE + '/api/fundamentals/AAPL',
            BASE + '/api/fundamentals/BRK%2FB'
        ]);

        // HTTP errors are not cached, so a later call retries the API.
        assert.strictEqual(await page.fetchCompareRecord('MSFT'), null);
        assert.strictEqual(await page.fetchCompareRecord('msft'), null);
        assert.deepStrictEqual(app.calls.fetch.slice(-2), [
            BASE + '/api/fundamentals/MSFT',
            BASE + '/api/fundamentals/MSFT'
        ]);
    }

    // fetchCompareRecord maps network failures and malformed JSON to null.
    {
        const failing = boot({
            fetchHandler: function (url) {
                if (url.indexOf('/api/fundamentals/OFFLINE') !== -1) {
                    return Promise.reject(new Error('offline'));
                }
                if (url.indexOf('/api/fundamentals/BADJSON') !== -1) {
                    return malformedJsonResponse();
                }
                return httpErrorResponse();
            }
        });
        assert.strictEqual(await failing.page.fetchCompareRecord('OFFLINE'), null);
        assert.strictEqual(await failing.page.fetchCompareRecord('BADJSON'), null);
        assert.deepStrictEqual(failing.calls.fetch, [
            BASE + '/api/fundamentals/OFFLINE',
            BASE + '/api/fundamentals/BADJSON'
        ]);
    }

    // fetchPriceHistorySeries reads active price data, caches fetched series,
    // encodes symbols, and returns an empty series on failures.
    {
        const app = boot({
            fetchHandler: function (url) {
                if (url.indexOf('/api/price-history/MSFT') !== -1) {
                    return okResponse({
                        data: [
                            { Close: 10 },
                            { close: 12 },
                            { price: 14 },
                            { value: 16 },
                            { nope: 1 }
                        ]
                    });
                }
                if (url.indexOf('/api/price-history/BRK%2FB') !== -1) {
                    return okResponse({ data: [{ Close: 300 }, { Close: 310 }] });
                }
                return httpErrorResponse();
            }
        });
        const page = app.page;

        assert.deepStrictEqual(JSON.parse(JSON.stringify(await page.fetchPriceHistorySeries(''))), []);
        assert.deepStrictEqual(JSON.parse(JSON.stringify(await page.fetchPriceHistorySeries('  '))), []);
        assert.deepStrictEqual(JSON.parse(JSON.stringify(await page.fetchPriceHistorySeries(null))), []);
        assert.deepStrictEqual(app.calls.fetch, []);

        app.run(
            "currentTicker = 'AAPL'; window.lastPriceData = { data: [{ close: 1 }, { Close: 2 }, { price: 3 }] };"
        );
        assert.deepStrictEqual(
            JSON.parse(JSON.stringify(await page.fetchPriceHistorySeries(' aapl '))),
            [1, 2, 3]
        );
        assert.deepStrictEqual(app.calls.fetch, []);

        app.run('window.lastPriceData = null;');
        assert.deepStrictEqual(
            JSON.parse(JSON.stringify(await page.fetchPriceHistorySeries('AAPL'))),
            []
        );
        assert.deepStrictEqual(app.calls.fetch, [BASE + '/api/price-history/AAPL']);

        const fetched = await page.fetchPriceHistorySeries('msft');
        assert.deepStrictEqual(JSON.parse(JSON.stringify(fetched)), [10, 12, 14, 16]);
        assert.deepStrictEqual(app.calls.fetch, [
            BASE + '/api/price-history/AAPL',
            BASE + '/api/price-history/MSFT'
        ]);

        // A normalized second lookup hits priceHistoryCache.
        const cached = await page.fetchPriceHistorySeries(' MSFT ');
        assert.deepStrictEqual(JSON.parse(JSON.stringify(cached)), [10, 12, 14, 16]);
        assert.deepStrictEqual(app.calls.fetch, [
            BASE + '/api/price-history/AAPL',
            BASE + '/api/price-history/MSFT'
        ]);

        const encoded = await page.fetchPriceHistorySeries(' brk/b ');
        assert.deepStrictEqual(JSON.parse(JSON.stringify(encoded)), [300, 310]);
        assert.deepStrictEqual(app.calls.fetch.slice(-1), [BASE + '/api/price-history/BRK%2FB']);

        // Failures return an empty series and are not cached.
        assert.deepStrictEqual(
            JSON.parse(JSON.stringify(await page.fetchPriceHistorySeries('NVDA'))),
            []
        );
        assert.deepStrictEqual(
            JSON.parse(JSON.stringify(await page.fetchPriceHistorySeries('nvda'))),
            []
        );
        assert.deepStrictEqual(app.calls.fetch.slice(-2), [
            BASE + '/api/price-history/NVDA',
            BASE + '/api/price-history/NVDA'
        ]);
    }

    // fetchPriceHistorySeries maps network failures and malformed JSON to [].
    {
        const app = boot({
            fetchHandler: function (url) {
                if (url.indexOf('/api/price-history/OFFLINE') !== -1) {
                    return Promise.reject(new Error('offline'));
                }
                if (url.indexOf('/api/price-history/BADJSON') !== -1) {
                    return malformedJsonResponse();
                }
                return httpErrorResponse();
            }
        });
        assert.deepStrictEqual(
            JSON.parse(JSON.stringify(await app.page.fetchPriceHistorySeries('OFFLINE'))),
            []
        );
        assert.deepStrictEqual(
            JSON.parse(JSON.stringify(await app.page.fetchPriceHistorySeries('BADJSON'))),
            []
        );
        assert.deepStrictEqual(app.calls.fetch, [
            BASE + '/api/price-history/OFFLINE',
            BASE + '/api/price-history/BADJSON'
        ]);
    }

    // populateSparklineNode guards blank nodes, shows a loading state, renders
    // the SVG or empty fallback, and leaves disconnected nodes untouched.
    {
        const app = boot({
            fetchHandler: function (url) {
                if (url.indexOf('/api/price-history/AAPL') !== -1) {
                    return okResponse({ data: [{ Close: 10 }, { Close: 12 }, { Close: 14 }] });
                }
                if (url.indexOf('/api/price-history/EMPTY') !== -1) {
                    return okResponse([]);
                }
                if (url.indexOf('/api/price-history/OFFLINE') !== -1) {
                    return Promise.reject(new Error('offline'));
                }
                return httpErrorResponse();
            }
        });
        const page = app.page;

        assert.strictEqual(await page.populateSparklineNode(null), undefined);
        assert.strictEqual(await page.populateSparklineNode(undefined), undefined);

        const blank = makeSparklineNode(undefined);
        assert.strictEqual(await page.populateSparklineNode(blank), undefined);
        assert.strictEqual(blank.innerHTML, '');

        const emptyAttr = makeSparklineNode('');
        assert.strictEqual(await page.populateSparklineNode(emptyAttr), undefined);
        assert.strictEqual(emptyAttr.innerHTML, '');
        assert.deepStrictEqual(app.calls.fetch, []);

        const node = makeSparklineNode('aapl');
        const pending = page.populateSparklineNode(node);
        assert.strictEqual(
            node.innerHTML,
            '<div class="mini-sparkline-empty">Loading trend...</div>'
        );
        await pending;
        assert.ok(node.innerHTML.indexOf('class="mini-sparkline-svg"') !== -1);
        assert.ok(node.innerHTML.indexOf('stroke="#16a34a"') !== -1);
        assert.strictEqual(node.innerHTML.indexOf('Loading trend'), -1);
        assert.deepStrictEqual(app.calls.fetch, [BASE + '/api/price-history/AAPL']);

        const empty = makeSparklineNode('EMPTY');
        await page.populateSparklineNode(empty);
        assert.strictEqual(empty.innerHTML, '<div class="mini-sparkline-empty">No trend</div>');

        const failed = makeSparklineNode('FAIL');
        await page.populateSparklineNode(failed);
        assert.strictEqual(failed.innerHTML, '<div class="mini-sparkline-empty">No trend</div>');

        const offline = makeSparklineNode('OFFLINE');
        await page.populateSparklineNode(offline);
        assert.strictEqual(offline.innerHTML, '<div class="mini-sparkline-empty">No trend</div>');

        const disconnected = makeSparklineNode('AAPL');
        const stalePending = page.populateSparklineNode(disconnected);
        disconnected.isConnected = false;
        await stalePending;
        assert.strictEqual(
            disconnected.innerHTML,
            '<div class="mini-sparkline-empty">Loading trend...</div>'
        );
    }

    // populateSparklineNodes ignores null roots, handles every sparkline node,
    // and leaves tickerless and disconnected nodes alone.
    {
        const app = boot({
            fetchHandler: function (url) {
                if (url.indexOf('/api/price-history/AAPL') !== -1) {
                    return okResponse({ data: [{ Close: 10 }, { Close: 12 }] });
                }
                if (url.indexOf('/api/price-history/MSFT') !== -1) {
                    return okResponse({ data: [{ Close: 20 }, { Close: 18 }] });
                }
                return httpErrorResponse();
            }
        });
        const page = app.page;
        assert.strictEqual(page.populateSparklineNodes(null), undefined);
        assert.strictEqual(page.populateSparklineNodes(undefined), undefined);

        const connectedAapl = makeSparklineNode('AAPL');
        const blankAttr = makeSparklineNode('');
        const missingAttr = makeSparklineNode(undefined);
        const disconnectedMsft = makeSparklineNode('MSFT', { connected: false });
        const connectedMsft = makeSparklineNode('msft');
        const nodes = [connectedAapl, blankAttr, missingAttr, disconnectedMsft, connectedMsft];
        const selectors = [];
        const root = {
            querySelectorAll: function (selector) {
                selectors.push(selector);
                return nodes;
            }
        };

        page.populateSparklineNodes(root);
        assert.deepStrictEqual(selectors, ['[data-sparkline-ticker]']);
        assert.strictEqual(
            connectedAapl.innerHTML,
            '<div class="mini-sparkline-empty">Loading trend...</div>'
        );
        assert.strictEqual(
            connectedMsft.innerHTML,
            '<div class="mini-sparkline-empty">Loading trend...</div>'
        );
        assert.strictEqual(blankAttr.innerHTML, '');
        assert.strictEqual(missingAttr.innerHTML, '');
        assert.strictEqual(
            disconnectedMsft.innerHTML,
            '<div class="mini-sparkline-empty">Loading trend...</div>'
        );

        await app.flush();
        assert.ok(connectedAapl.innerHTML.indexOf('stroke="#16a34a"') !== -1);
        assert.ok(connectedMsft.innerHTML.indexOf('stroke="#dc2626"') !== -1);
        assert.strictEqual(blankAttr.innerHTML, '');
        assert.strictEqual(missingAttr.innerHTML, '');
        assert.strictEqual(
            disconnectedMsft.innerHTML,
            '<div class="mini-sparkline-empty">Loading trend...</div>'
        );
        assert.deepStrictEqual(app.calls.fetch, [
            BASE + '/api/price-history/AAPL',
            BASE + '/api/price-history/MSFT',
            BASE + '/api/price-history/MSFT'
        ]);

        page.populateSparklineNodes({ querySelectorAll: function () { return []; } });
    }
}

run().then(
    () => {
        process.stdout.write('app.js compare loader tests passed\n');
        process.exit(0);
    },
    (error) => {
        console.error(error && error.stack ? error.stack : error);
        process.exit(1);
    }
);
"""


@unittest.skipUnless(shutil.which("node"), "node is required for app.js tests")
class TestAppCompareLoaders(unittest.TestCase):
    """Run the real app.js compare data, price-series, and sparkline loaders."""

    def test_compare_loaders_in_node(self):
        with tempfile.TemporaryDirectory() as tmp_dir:
            script = Path(tmp_dir) / "app_compare_loaders_node_test.js"
            script.write_text(NODE_TEST, encoding="utf-8")
            result = subprocess.run(
                [shutil.which("node"), str(script), str(APP_JS)],
                cwd=REPO_ROOT,
                capture_output=True,
                text=True,
                check=False,
            )

        self.assertEqual(
            result.returncode,
            0,
            "node app.js compare loader tests failed:\n"
            + (result.stdout or "")
            + (result.stderr or ""),
        )


if __name__ == "__main__":
    unittest.main()
