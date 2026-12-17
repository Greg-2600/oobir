"""Execute the ``web/app.js`` visited/recent ticker and portfolio context helpers.

``web/app.js`` remembers visited tickers, keeps the recent-ticker list, and
builds the peer ticker list for the portfolio context query. These tests run the
real script in Node with a deterministic DOM and in-memory storage, so storage
fallbacks, normalization, deduplication, and display limits are covered offline.
No browser or network is used.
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

const VISITED_KEY = 'oobir_visited_tickers';
const RECENT_KEY = 'oobir_recent_tickers';
const COMPARE_KEY = 'oobir_compare_tickers';

function plain(value) {
    return JSON.parse(JSON.stringify(value));
}

function makeElement(id) {
    const attrs = {};
    const classes = new Set();
    const listeners = {};
    const element = {
        id: id || '',
        tagName: 'DIV',
        innerHTML: '',
        textContent: '',
        value: '',
        checked: false,
        style: {},
        dataset: {},
        className: '',
        children: [],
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
    element.classList = {
        add: function (name) { classes.add(name); },
        remove: function (name) { classes.delete(name); },
        contains: function (name) { return classes.has(name); },
        toggle: function (name, force) {
            const shouldAdd = force === undefined ? !classes.has(name) : Boolean(force);
            if (shouldAdd) { classes.add(name); } else { classes.delete(name); }
            return shouldAdd;
        }
    };
    return element;
}

function boot(options) {
    options = options || {};
    const local = Object.assign({}, options.local || {});
    const session = Object.assign({}, options.session || {});
    const controls = {
        localGetThrows: !!options.localGetThrows,
        localSetThrows: !!options.localSetThrows,
        sessionGetThrows: !!options.sessionGetThrows,
        sessionSetThrows: !!options.sessionSetThrows
    };
    const elements = new Map();

    function makeStorage(store, getThrows, setThrows) {
        return {
            getItem: function (key) {
                if (getThrows()) throw new Error('storage blocked');
                return Object.prototype.hasOwnProperty.call(store, key)
                    ? store[key]
                    : null;
            },
            setItem: function (key, value) {
                if (setThrows()) throw new Error('storage full');
                store[key] = String(value);
            },
            removeItem: function (key) { delete store[key]; }
        };
    }

    const documentStub = {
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
    };

    const sandbox = {
        console: console,
        setTimeout: setTimeout,
        clearTimeout: clearTimeout,
        setInterval: setInterval,
        clearInterval: clearInterval,
        AbortController: AbortController,
        URL: URL,
        URLSearchParams: URLSearchParams,
        fetch: function () {
            return Promise.resolve({
                ok: true,
                status: 200,
                json: async function () { return {}; }
            });
        },
        localStorage: makeStorage(
            local,
            function () { return controls.localGetThrows; },
            function () { return controls.localSetThrows; }
        ),
        sessionStorage: makeStorage(
            session,
            function () { return controls.sessionGetThrows; },
            function () { return controls.sessionSetThrows; }
        ),
        document: documentStub,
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
    sandbox.requestAnimationFrame = function (callback) {
        return setTimeout(callback, 0);
    };
    sandbox.alert = function () {};

    vm.createContext(sandbox);
    vm.runInContext(source, sandbox, { filename: 'app.js' });
    return { page: sandbox, local: local, session: session, controls: controls };
}

// getVisitedTickers reads local storage first, then session storage fallbacks.
{
    const app = boot();
    assert.deepStrictEqual(plain(app.page.getVisitedTickers()), []);

    app.local[VISITED_KEY] = 'not json';
    assert.deepStrictEqual(plain(app.page.getVisitedTickers()), []);

    app.session[VISITED_KEY] = JSON.stringify(['NVDA', 'AAPL']);
    assert.deepStrictEqual(plain(app.page.getVisitedTickers()), ['NVDA', 'AAPL']);

    app.local[VISITED_KEY] = JSON.stringify(['MSFT']);
    assert.deepStrictEqual(plain(app.page.getVisitedTickers()), ['MSFT']);

    app.local[VISITED_KEY] = JSON.stringify({ ticker: 'AAPL' });
    assert.deepStrictEqual(plain(app.page.getVisitedTickers()), ['NVDA', 'AAPL']);

    app.controls.localGetThrows = true;
    assert.deepStrictEqual(plain(app.page.getVisitedTickers()), ['NVDA', 'AAPL']);

    app.controls.sessionGetThrows = true;
    assert.deepStrictEqual(plain(app.page.getVisitedTickers()), []);
}

// pushRecentTicker normalizes, deduplicates, prepends, and keeps 10 entries.
{
    const app = boot();
    app.local[RECENT_KEY] = JSON.stringify(['AAPL']);

    app.page.pushRecentTicker('aapl');
    assert.strictEqual(app.local[RECENT_KEY], JSON.stringify(['AAPL']));
    assert.strictEqual(app.session[RECENT_KEY], JSON.stringify(['AAPL']));

    app.page.pushRecentTicker('msft');
    assert.strictEqual(
        app.local[RECENT_KEY],
        JSON.stringify(['MSFT', 'AAPL'])
    );
    assert.strictEqual(
        app.session[RECENT_KEY],
        JSON.stringify(['MSFT', 'AAPL'])
    );

    const beforeBlank = app.local[RECENT_KEY];
    app.page.pushRecentTicker('');
    app.page.pushRecentTicker(null);
    app.page.pushRecentTicker(undefined);
    assert.strictEqual(app.local[RECENT_KEY], beforeBlank);

    app.local[RECENT_KEY] = JSON.stringify([
        'T1', 'T2', 'T3', 'T4', 'T5', 'T6', 'T7', 'T8', 'T9', 'T10'
    ]);
    app.page.pushRecentTicker('T11');
    const capped = JSON.parse(app.local[RECENT_KEY]);
    assert.strictEqual(capped.length, 10);
    assert.strictEqual(capped[0], 'T11');
    assert.strictEqual(capped[capped.length - 1], 'T9');
}

// Recent tickers fall back to session storage and write there if local fails.
{
    const app = boot();
    app.local[RECENT_KEY] = '{bad';
    app.session[RECENT_KEY] = JSON.stringify(['TSLA', 'NVDA']);
    app.page.pushRecentTicker('amd');
    assert.deepStrictEqual(
        JSON.parse(app.local[RECENT_KEY]),
        ['AMD', 'TSLA', 'NVDA']
    );
    assert.deepStrictEqual(
        JSON.parse(app.session[RECENT_KEY]),
        ['AMD', 'TSLA', 'NVDA']
    );

    const blocked = boot();
    blocked.controls.localSetThrows = true;
    blocked.page.pushRecentTicker('aapl');
    blocked.page.pushRecentTicker('msft');
    assert.strictEqual(blocked.local[RECENT_KEY], undefined);
    assert.strictEqual(
        blocked.session[RECENT_KEY],
        JSON.stringify(['MSFT', 'AAPL'])
    );
}

// markTickerVisited updates both the visited list and the recent list.
{
    const app = boot();
    app.page.markTickerVisited('');
    app.page.markTickerVisited(null);
    assert.strictEqual(app.local[VISITED_KEY], undefined);
    assert.strictEqual(app.local[RECENT_KEY], undefined);

    app.page.markTickerVisited('aapl');
    assert.deepStrictEqual(
        JSON.parse(app.local[VISITED_KEY]),
        ['AAPL']
    );
    assert.deepStrictEqual(
        JSON.parse(app.local[RECENT_KEY]),
        ['AAPL']
    );
    assert.deepStrictEqual(
        JSON.parse(app.session[VISITED_KEY]),
        ['AAPL']
    );
    assert.deepStrictEqual(
        JSON.parse(app.session[RECENT_KEY]),
        ['AAPL']
    );

    app.page.markTickerVisited('MSFT');
    assert.deepStrictEqual(
        JSON.parse(app.local[VISITED_KEY]),
        ['MSFT', 'AAPL']
    );
    assert.deepStrictEqual(
        JSON.parse(app.local[RECENT_KEY]),
        ['MSFT', 'AAPL']
    );
    assert.deepStrictEqual(plain(app.page.getRecentTickers()), ['MSFT', 'AAPL']);

    app.page.markTickerVisited('aapl');
    assert.deepStrictEqual(
        JSON.parse(app.local[VISITED_KEY]),
        ['AAPL', 'MSFT']
    );
    assert.deepStrictEqual(
        JSON.parse(app.local[RECENT_KEY]),
        ['AAPL', 'MSFT']
    );
}

// Visited history keeps 40 entries and recent history keeps 10.
{
    const app = boot();
    const visited = [];
    for (let i = 0; i < 40; i += 1) visited.push('V' + i);
    const recent = [];
    for (let i = 0; i < 10; i += 1) recent.push('R' + i);
    app.local[VISITED_KEY] = JSON.stringify(visited);
    app.local[RECENT_KEY] = JSON.stringify(recent);

    app.page.markTickerVisited('new');
    const savedVisited = JSON.parse(app.local[VISITED_KEY]);
    assert.strictEqual(savedVisited.length, 40);
    assert.strictEqual(savedVisited[0], 'NEW');
    assert.strictEqual(savedVisited[savedVisited.length - 1], 'V38');
    assert.strictEqual(savedVisited.includes('V39'), false);

    const savedRecent = JSON.parse(app.local[RECENT_KEY]);
    assert.strictEqual(savedRecent.length, 10);
    assert.strictEqual(savedRecent[0], 'NEW');
    assert.strictEqual(savedRecent[savedRecent.length - 1], 'R8');
    assert.strictEqual(savedRecent.includes('R9'), false);
}

// markTickerVisited reads the session fallback before prepending.
{
    const app = boot();
    app.local[VISITED_KEY] = 'broken';
    app.session[VISITED_KEY] = JSON.stringify(['NVDA']);
    app.page.markTickerVisited('amd');
    assert.deepStrictEqual(
        JSON.parse(app.local[VISITED_KEY]),
        ['AMD', 'NVDA']
    );
    assert.deepStrictEqual(
        JSON.parse(app.local[RECENT_KEY]),
        ['AMD']
    );
}

// getRecentTickers slices the visited list with a default limit of five.
{
    const app = boot();
    assert.deepStrictEqual(plain(app.page.getRecentTickers()), []);

    app.local[VISITED_KEY] = JSON.stringify(['A', 'B', 'C', 'D', 'E', 'F', 'G']);
    assert.deepStrictEqual(plain(app.page.getRecentTickers()), ['A', 'B', 'C', 'D', 'E']);
    assert.deepStrictEqual(plain(app.page.getRecentTickers(6)), ['A', 'B', 'C', 'D', 'E', 'F']);
    assert.deepStrictEqual(plain(app.page.getRecentTickers(20)), ['A', 'B', 'C', 'D', 'E', 'F', 'G']);
    assert.deepStrictEqual(plain(app.page.getRecentTickers(0)), []);

    app.local[RECENT_KEY] = JSON.stringify(['RECENT']);
    assert.deepStrictEqual(plain(app.page.getRecentTickers(1)), ['A']);

    const fallback = boot();
    fallback.local[VISITED_KEY] = 'broken';
    fallback.session[VISITED_KEY] = JSON.stringify(['X', 'Y', 'Z']);
    assert.deepStrictEqual(plain(fallback.page.getRecentTickers(2)), ['X', 'Y']);
}

// buildPortfolioContext normalizes, removes the active ticker, deduplicates,
// and caps the peer list at eight without rewriting stored compare tickers.
{
    const app = boot();
    assert.deepStrictEqual(plain(app.page.buildPortfolioContext('AAPL')), []);

    app.local[COMPARE_KEY] = JSON.stringify([
        'msft', ' AAPL ', 'nvda', 'msft', '', 'TSLA'
    ]);
    assert.deepStrictEqual(
        plain(app.page.buildPortfolioContext('aapl')),
        ['MSFT', 'NVDA', 'TSLA']
    );
    assert.deepStrictEqual(
        plain(app.page.buildPortfolioContext(' aapl ')),
        ['MSFT', 'NVDA', 'TSLA']
    );
    assert.deepStrictEqual(
        plain(app.page.buildPortfolioContext('')),
        ['MSFT', 'AAPL', 'NVDA', 'TSLA']
    );
    assert.deepStrictEqual(
        JSON.parse(app.local[COMPARE_KEY]),
        ['msft', ' AAPL ', 'nvda', 'msft', '', 'TSLA']
    );

    const many = [];
    for (let i = 0; i < 12; i += 1) many.push('T' + i);
    app.local[COMPARE_KEY] = JSON.stringify(many);
    const capped = plain(app.page.buildPortfolioContext('T0'));
    assert.strictEqual(capped.length, 8);
    assert.deepStrictEqual(capped, ['T1', 'T2', 'T3', 'T4', 'T5', 'T6', 'T7', 'T8']);
    assert.deepStrictEqual(
        plain(app.page.buildPortfolioContext('ZZZ')),
        ['T0', 'T1', 'T2', 'T3', 'T4', 'T5', 'T6', 'T7']
    );

    const fallback = boot();
    fallback.local[COMPARE_KEY] = 'broken';
    fallback.session[COMPARE_KEY] = JSON.stringify(['tsla', 'aapl', 'msft']);
    assert.deepStrictEqual(
        plain(fallback.page.buildPortfolioContext('AAPL')),
        ['TSLA', 'MSFT']
    );
}

process.stdout.write('app.js visited, recent, and portfolio context tests passed\n');
"""


@unittest.skipUnless(shutil.which("node"), "node is required for app.js tests")
class TestAppVisitedAndPortfolioContext(unittest.TestCase):
    """Run app.js visited, recent, and portfolio context helpers offline."""

    def test_visited_recent_and_portfolio_context_in_node(self):
        with tempfile.TemporaryDirectory() as tmp_dir:
            script = Path(tmp_dir) / "app_context_node_test.js"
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
            "node app.js visited/recent context tests failed:\n"
            + (result.stdout or "")
            + (result.stderr or ""),
        )


if __name__ == "__main__":
    unittest.main()
