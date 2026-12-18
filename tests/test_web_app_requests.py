"""Exercise the web request helpers and pin the landing page request count.

The index page used to load its stock grid and "AI buys" strip with two
independent calls to ``/api/screen-undervalued`` and then refetched the same
fundamentals for every overlapping ticker. The dashboard also kept its hourly
refresh timer running for hidden tabs.

These tests run ``web/app.js`` in Node with a deterministic DOM so the request
count is measured instead of guessed. They also execute the generic
``fetchData``, ``hideCardIfEmpty``, and ``fetchStockSnapshot`` helpers, covering
their success, HTTP-error, network-error, malformed-JSON, abort, and no-card
paths. They are fully offline.
"""

import re
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
APP_JS = REPO_ROOT / "web" / "app.js"
DASHBOARD = REPO_ROOT / "web" / "dashboard.html"

NODE_TEST = r"""
'use strict';

const fs = require('fs');
const vm = require('vm');
const assert = require('assert');

const source = fs.readFileSync(process.argv[2], 'utf8');

function makeElement(id) {
    return {
        id: id,
        innerHTML: '',
        textContent: '',
        value: '',
        style: {},
        children: [],
        dataset: {},
        width: 800,
        height: 240,
        offsetWidth: 100,
        offsetHeight: 100,
        clientWidth: 100,
        clientHeight: 100,
        parentNode: null,
        classList: {
            add: function () {},
            remove: function () {},
            contains: function () { return false; },
            toggle: function () {}
        },
        addEventListener: function () {},
        appendChild: function () {},
        removeChild: function () {},
        insertBefore: function () {},
        querySelector: function () { return null; },
        querySelectorAll: function () { return []; },
        closest: function () { return null; },
        setAttribute: function () {},
        getAttribute: function () { return null; },
        removeAttribute: function () {},
        focus: function () {},
        blur: function () {},
        remove: function () {},
        getBoundingClientRect: function () {
            return { left: 0, top: 0, width: 100, height: 100, right: 100, bottom: 100 };
        },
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
                fillRect: function () {},
                fillText: function () {},
                setLineDash: function () {},
                measureText: function () { return { width: 0 }; },
                save: function () {},
                restore: function () {},
                translate: function () {},
                rotate: function () {},
                scale: function () {},
                createLinearGradient: function () {
                    return { addColorStop: function () {} };
                }
            };
        }
    };
}

function loadPage(screenPayload, options) {
    options = options || {};
    let now = options.now || 0;
    const elements = new Map();
    const listeners = {};
    const store = {};
    const fetches = [];
    const screenFailures = {
        remaining: options.screenFailures || 0,
        network: !!options.screenNetworkFailure
    };
    const fundamentalsFailures = {};
    Object.keys(options.fundamentalsFailures || {}).forEach(function (ticker) {
        const failure = options.fundamentalsFailures[ticker];
        fundamentalsFailures[ticker] = {
            remaining: failure.count,
            network: !!failure.network
        };
    });

    const sandbox = {
        console: console,
        setTimeout: setTimeout,
        clearTimeout: clearTimeout,
        setInterval: setInterval,
        clearInterval: clearInterval,
        AbortController: AbortController,
        URL: URL,
        URLSearchParams: URLSearchParams,
        fetch: function (url) {
            url = String(url);
            fetches.push(url);
            if (url.indexOf('/api/screen-undervalued') !== -1) {
                if (screenFailures.remaining > 0) {
                    screenFailures.remaining -= 1;
                    if (screenFailures.network) {
                        return Promise.reject(new Error('screen request failed'));
                    }
                    return Promise.resolve({
                        ok: false,
                        status: 500,
                        json: async function () { return null; }
                    });
                }
                return Promise.resolve({
                    ok: true,
                    status: 200,
                    json: async function () { return screenPayload; }
                });
            }
            if (url.indexOf('/api/fundamentals/') !== -1) {
                const ticker = decodeURIComponent(url.split('/').pop());
                const failure = fundamentalsFailures[ticker];
                if (failure && failure.remaining > 0) {
                    failure.remaining -= 1;
                    if (failure.network) {
                        return Promise.reject(new Error('fundamentals request failed'));
                    }
                    return Promise.resolve({
                        ok: false,
                        status: 500,
                        json: async function () { return null; }
                    });
                }
                return Promise.resolve({
                    ok: true,
                    status: 200,
                    json: async function () {
                        return {
                            currentPrice: 100,
                            shortName: ticker,
                            dividendYield: 0.01
                        };
                    }
                });
            }
            if (url.indexOf('/api/price-history/') !== -1) {
                return Promise.resolve({
                    ok: true,
                    status: 200,
                    json: async function () { return []; }
                });
            }
            return Promise.resolve({
                ok: true,
                status: 200,
                json: async function () { return {}; }
            });
        },
        localStorage: {
            getItem: function (key) {
                return Object.prototype.hasOwnProperty.call(store, key) ? store[key] : null;
            },
            setItem: function (key, value) { store[key] = String(value); },
            removeItem: function (key) { delete store[key]; }
        },
        sessionStorage: {
            getItem: function () { return null; },
            setItem: function () {},
            removeItem: function () {}
        },
        document: {
            readyState: 'complete',
            hidden: false,
            documentElement: makeElement('html'),
            body: makeElement('body'),
            getElementById: function (id) {
                if (!elements.has(id)) elements.set(id, makeElement(id));
                return elements.get(id);
            },
            createElement: function (tag) { return makeElement(tag); },
            querySelector: function () { return null; },
            querySelectorAll: function () { return []; },
            addEventListener: function (type, callback) {
                if (!listeners[type]) listeners[type] = [];
                listeners[type].push(callback);
            },
            removeEventListener: function () {}
        },
        navigator: { userAgent: 'node' }
    };

    sandbox.window = sandbox;
    sandbox.window.location = {
        origin: 'http://example.test',
        pathname: '/index.html',
        search: '',
        href: 'http://example.test/index.html'
    };
    sandbox.window.matchMedia = function () {
        return { matches: false, addEventListener: function () {} };
    };
    sandbox.window.addEventListener = function (type, callback) {
        if (!listeners[type]) listeners[type] = [];
        listeners[type].push(callback);
    };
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
    sandbox.alert = function () {};

    const RealDate = Date;
    sandbox.Date = function FakeDate(value) {
        if (!(this instanceof FakeDate)) return new RealDate(now).toString();
        return arguments.length ? new RealDate(value) : new RealDate(now);
    };
    sandbox.Date.now = function () { return now; };
    sandbox.Date.parse = RealDate.parse;
    sandbox.Date.UTC = RealDate.UTC;

    vm.createContext(sandbox);
    vm.runInContext(source, sandbox, { filename: 'app.js' });

    return {
        sandbox: sandbox,
        listeners: listeners,
        fetches: fetches,
        now: function () { return now; },
        advance: function (ms) { now += ms; },
        count: function (part) {
            return fetches.filter(function (url) {
                return url.indexOf(part) !== -1;
            }).length;
        },
        triggerLoad: function () {
            (listeners['DOMContentLoaded'] || []).forEach(function (callback) {
                callback();
            });
        }
    };
}

function waitForLoad() {
    return new Promise(function (resolve) { setTimeout(resolve, 50); });
}

async function main() {
    const candidates = [
        'AAA', 'BBB', 'CCC', 'DDD', 'EEE', 'FFF', 'GGG', 'HHH', 'III', 'JJJ',
        'KKK', 'LLL', 'MMM', 'NNN', 'OOO', 'PPP', 'QQQ', 'RRR', 'SSS', 'TTT'
    ];

    // One page load renders both sections. The screener request is shared and
    // every overlapping ticker is fetched exactly once.
    const page = loadPage(candidates);
    page.triggerLoad();
    await waitForLoad();

    assert.strictEqual(page.count('/api/screen-undervalued'), 1,
        'page load must issue exactly one screen-undervalued request');
    assert.strictEqual(page.count('/api/fundamentals/'), candidates.length,
        'each candidate should be fetched exactly once across both sections');
    assert.strictEqual(page.count('/api/price-history/'), 12,
        'the stock grid should still load charts for its 12 cards');

    const fundamentals = page.fetches
        .filter(function (url) { return url.indexOf('/api/fundamentals/') !== -1; })
        .map(function (url) { return decodeURIComponent(url.split('/').pop()); });
    assert.strictEqual(new Set(fundamentals).size, candidates.length,
        'no ticker fundamentals should be requested twice');
    assert.strictEqual(page.fetches.length, candidates.length + 13,
        'page load must make one screen, one per ticker, and 12 chart requests');

    // An empty screen renders the empty state without fetching anything else.
    const empty = loadPage([]);
    empty.triggerLoad();
    await waitForLoad();
    assert.strictEqual(empty.count('/api/screen-undervalued'), 1,
        'an empty screen still uses the single shared screener request');
    assert.strictEqual(empty.fetches.length, 1,
        'an empty screen must not request fundamentals or charts');

    // A failed request must not be cached as null. The next landing visit
    // retries the screener and the ticker fundamentals.
    const retry = loadPage(['AAA'], {
        screenFailures: 1,
        fundamentalsFailures: { AAA: { count: 1, network: true } }
    });
    retry.triggerLoad();
    await waitForLoad();
    assert.strictEqual(retry.count('/api/screen-undervalued'), 1,
        'the first landing load still shares one failed screener request');
    assert.strictEqual(retry.count('/api/fundamentals/AAA'), 0,
        'a failed screener must not trigger fundamentals requests');

    retry.sandbox.showLandingPage();
    await waitForLoad();
    assert.strictEqual(retry.count('/api/screen-undervalued'), 2,
        'a failed screener must be retried on the next landing load');
    assert.strictEqual(retry.count('/api/fundamentals/AAA'), 1,
        'the screener retry should fetch fundamentals once');

    retry.sandbox.showLandingPage();
    await waitForLoad();
    assert.strictEqual(retry.count('/api/screen-undervalued'), 2,
        'a successful screener stays cached for the rest of its lifetime');
    assert.strictEqual(retry.count('/api/fundamentals/AAA'), 2,
        'a failed fundamentals response must be retried on the next landing load');

    // Cached data expires so a long-lived tab refreshes on the next visit.
    const expiring = loadPage(['AAA']);
    expiring.triggerLoad();
    await waitForLoad();
    assert.strictEqual(expiring.count('/api/screen-undervalued'), 1,
        'the first landing load caches the screener response');
    assert.strictEqual(expiring.count('/api/fundamentals/AAA'), 1,
        'the first landing load caches each ticker response');

    expiring.advance(5 * 60 * 1000 + 1);
    expiring.sandbox.showLandingPage();
    await waitForLoad();
    assert.strictEqual(expiring.count('/api/screen-undervalued'), 2,
        'expired screener data must be refetched');
    assert.strictEqual(expiring.count('/api/fundamentals/AAA'), 2,
        'expired fundamentals data must be refetched');

    // The generic fetchData helper prefixes the API base URL, keeps the
    // signal, and hands the parsed payload and container to the renderer.
    const helpers = loadPage([]);
    const errors = [];
    helpers.sandbox.console = {
        log: function () {},
        warn: function () {},
        error: function () {
            errors.push(Array.prototype.slice.call(arguments));
        }
    };
    const dataContainer = helpers.sandbox.document.getElementById('helper-data');
    const requests = [];
    const controller = new AbortController();
    let rendered = null;
    helpers.sandbox.fetch = function (url, init) {
        requests.push({ url: url, init: init });
        return Promise.resolve({
            ok: true,
            status: 200,
            json: async function () { return { symbol: 'ABC' }; }
        });
    };
    await helpers.sandbox.fetchData(
        '/api/example/ABC?limit=2',
        'helper-data',
        function (data, container) {
            rendered = { data: data, container: container };
        },
        controller.signal
    );
    assert.strictEqual(requests.length, 1, 'fetchData makes one request');
    assert.strictEqual(
        requests[0].url,
        'http://example.test/api/example/ABC?limit=2',
        'fetchData prefixes the API base URL'
    );
    assert.strictEqual(requests[0].init.signal, controller.signal,
        'fetchData forwards the abort signal');
    assert.deepStrictEqual(rendered.data, { symbol: 'ABC' });
    assert.strictEqual(rendered.container, dataContainer,
        'fetchData passes the container element to the renderer');

    // A non-OK response and malformed JSON show the generic error message,
    // log the endpoint and error, and never call the renderer.
    let renderCalls = 0;
    for (const failure of [
        {
            name: 'http',
            fetch: function () {
                return Promise.resolve({
                    ok: false,
                    status: 503,
                    json: async function () {
                        throw new Error('json must not run for an error response');
                    }
                });
            },
            expected: 'HTTP 503'
        },
        {
            name: 'malformed json',
            fetch: function () {
                return Promise.resolve({
                    ok: true,
                    status: 200,
                    json: async function () { throw new Error('bad json'); }
                });
            },
            expected: 'bad json'
        },
        {
            name: 'network',
            fetch: function () {
                return Promise.reject(new Error('offline'));
            },
            expected: 'offline'
        }
    ]) {
        const container = helpers.sandbox.document.getElementById(
            'helper-error-' + failure.name.replace(/[^a-z]/g, '-')
        );
        container.innerHTML = 'stale';
        errors.length = 0;
        helpers.sandbox.fetch = failure.fetch;
        await helpers.sandbox.fetchData(
            '/api/fail/' + failure.name.replace(/[^a-z]/g, '-'),
            'helper-error-' + failure.name.replace(/[^a-z]/g, '-'),
            function () { renderCalls += 1; }
        );
        assert.strictEqual(renderCalls, 0,
            'fetchData must not render on ' + failure.name);
        assert.strictEqual(
            container.innerHTML,
            '<p class="text-danger">❌ Failed to load data</p>',
            'fetchData shows the error message on ' + failure.name
        );
        assert.strictEqual(errors.length, 1,
            'fetchData logs once on ' + failure.name);
        assert.strictEqual(
            errors[0][1],
            '/api/fail/' + failure.name.replace(/[^a-z]/g, '-'),
            'fetchData logs the failed endpoint on ' + failure.name
        );
        assert.ok(
            String(errors[0][2]).indexOf(failure.expected) !== -1,
            'fetchData logs the underlying error on ' + failure.name
        );
    }

    // An aborted fetchData returns quietly and leaves the loading state alone.
    const abortContainer = helpers.sandbox.document.getElementById('helper-abort');
    abortContainer.innerHTML = 'keep me';
    errors.length = 0;
    const abortError = new Error('aborted');
    abortError.name = 'AbortError';
    helpers.sandbox.fetch = function () { return Promise.reject(abortError); };
    await helpers.sandbox.fetchData(
        '/api/abort',
        'helper-abort',
        function () { renderCalls += 1; }
    );
    assert.strictEqual(renderCalls, 0, 'aborted fetchData does not render');
    assert.strictEqual(abortContainer.innerHTML, 'keep me',
        'aborted fetchData leaves the container untouched');
    assert.strictEqual(errors.length, 0, 'aborted fetchData does not log an error');

    // hideCardIfEmpty hides the enclosing card and is a harmless no-op when
    // there is no card to hide.
    const helperCard = makeElement('helper-card');
    helperCard.style.display = '';
    const helperBody = makeElement('helper-body');
    helperBody.innerHTML = 'unchanged';
    helperBody.closest = function (selector) {
        return selector === '.card' ? helperCard : null;
    };
    helpers.sandbox.hideCardIfEmpty(helperBody);
    assert.strictEqual(helperCard.style.display, 'none',
        'hideCardIfEmpty hides the enclosing card');
    assert.strictEqual(helperBody.innerHTML, 'unchanged',
        'hideCardIfEmpty does not clear the container');
    const orphan = makeElement('orphan');
    helpers.sandbox.hideCardIfEmpty(orphan);

    // fetchStockSnapshot encodes the ticker, passes the related limit and the
    // caller-encoded query values, forwards the signal, and returns JSON.
    const snapshotRequests = [];
    const snapshotPayload = {
        price_history: [],
        fundamentals: { shortName: 'Berkshire Hathaway' }
    };
    const snapshotController = new AbortController();
    helpers.sandbox.fetch = function (url, init) {
        snapshotRequests.push({ url: url, init: init });
        return Promise.resolve({
            ok: true,
            status: 200,
            json: async function () { return snapshotPayload; }
        });
    };
    const snapshot = await helpers.sandbox.fetchStockSnapshot(
        'BRK/B',
        encodeURIComponent('AAPL,MSFT'),
        encodeURIComponent('X,Y'),
        snapshotController.signal
    );
    assert.strictEqual(snapshotRequests.length, 1,
        'fetchStockSnapshot makes one request');
    assert.strictEqual(
        snapshotRequests[0].url,
        'http://example.test/api/stock-snapshot/BRK%2FB'
            + '?related_limit=3&exclude=AAPL%2CMSFT&portfolio=X%2CY',
        'fetchStockSnapshot builds the snapshot URL'
    );
    assert.strictEqual(snapshotRequests[0].init.signal, snapshotController.signal,
        'fetchStockSnapshot forwards the abort signal');
    assert.strictEqual(snapshot, snapshotPayload,
        'fetchStockSnapshot returns the parsed JSON');

    // A non-OK snapshot response and a JSON failure both reject.
    helpers.sandbox.fetch = function () {
        return Promise.resolve({
            ok: false,
            status: 502,
            json: async function () {
                throw new Error('json must not run for an error response');
            }
        });
    };
    await assert.rejects(
        helpers.sandbox.fetchStockSnapshot('AAPL', '', ''),
        /HTTP 502/
    );
    helpers.sandbox.fetch = function () {
        return Promise.resolve({
            ok: true,
            status: 200,
            json: async function () { throw new Error('bad snapshot json'); }
        });
    };
    await assert.rejects(
        helpers.sandbox.fetchStockSnapshot('AAPL', '', ''),
        /bad snapshot json/
    );
}

main().then(function () {
    console.log('app.js request tests passed');
}).catch(function (err) {
    console.error(err && err.stack ? err.stack : err);
    process.exit(1);
});
"""


class TestWebRequestContracts(unittest.TestCase):
    """Static checks keep the request-saving guards in the shipped pages."""

    def test_landing_loaders_share_the_screener_request(self):
        source = APP_JS.read_text(encoding="utf-8")
        self.assertEqual(
            source.count("fetch(`${API_BASE_URL}/api/screen-undervalued`)"),
            1,
            "app.js should fetch the screener from one shared helper",
        )
        self.assertIn("let undervaluedStocksPromise = null;", source)
        self.assertIn("const landingFundamentalsCache = new Map();", source)
        self.assertIn("const LANDING_CACHE_TTL_MS = 5 * 60 * 1000;", source)
        self.assertIn("function fetchUndervaluedStocks()", source)
        self.assertIn("function fetchLandingFundamentals(ticker)", source)

        load_all = re.search(
            r"async function loadAllStocks\(\) \{(.*?)\n\}",
            source,
            flags=re.DOTALL,
        )
        self.assertIsNotNone(load_all, "loadAllStocks not found")
        self.assertIn("await fetchUndervaluedStocks()", load_all.group(1))
        self.assertIn("await fetchLandingFundamentals(ticker)", load_all.group(1))

        ai_buys = re.search(
            r"async function loadAIBuys\(\) \{(.*?)\n\}",
            source,
            flags=re.DOTALL,
        )
        self.assertIsNotNone(ai_buys, "loadAIBuys not found")
        self.assertNotIn("/api/screen-undervalued", ai_buys.group(1))
        self.assertNotIn("fetch(`${API_BASE_URL}/api/fundamentals/", ai_buys.group(1))
        self.assertIn("await fetchUndervaluedStocks()", ai_buys.group(1))
        self.assertIn("await fetchLandingFundamentals(ticker)", ai_buys.group(1))

    def test_dashboard_pauses_refresh_for_hidden_tabs(self):
        html = DASHBOARD.read_text(encoding="utf-8")
        self.assertIn("setInterval(() => {", html)
        self.assertIn("if (document.hidden) return;", html)
        self.assertIn("}, 60 * 60 * 1000);", html)
        self.assertNotIn(
            "setInterval(refreshAll, 60 * 60 * 1000);",
            html,
            "hidden tabs must not run refreshAll directly from the timer",
        )


@unittest.skipUnless(shutil.which("node"), "node is required for JS page tests")
class TestWebRequestBehaviour(unittest.TestCase):
    """Run web/app.js in Node and count real fetch calls."""

    def test_landing_page_requests_in_node(self):
        with tempfile.TemporaryDirectory() as tmp_dir:
            script = Path(tmp_dir) / "app_node_test.js"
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
            "node app tests failed:\n" + (result.stdout or "") + (result.stderr or ""),
        )


if __name__ == "__main__":
    unittest.main()
