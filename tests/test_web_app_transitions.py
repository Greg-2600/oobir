"""Execute the ``web/app.js`` page transition and ticker-click helpers in Node.

The stock analysis page switches between the landing view and the results view
with ``showLandingPage`` and ``showResultsPage``, and opens a ticker from result
cards with ``handleTickerClick``. These tests run the real script in Node with a
deterministic DOM, in-memory storage, and stubbed stock loaders, so the view
class changes, ticker input handling, focus call, loader arguments, error
banner clearing, and empty-ticker guard are covered offline. No browser or
network is used.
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

function makeElement(id, tagName) {
    const attrs = {};
    const classes = new Set();
    const listeners = {};
    const element = {
        id: id || '',
        tagName: tagName || 'DIV',
        innerHTML: '',
        textContent: '',
        value: '',
        checked: false,
        style: {},
        dataset: {},
        className: '',
        _focusCalls: 0,
        _blurCalls: 0,
        _attrs: attrs,
        _classes: classes,
        _listeners: listeners,
        addEventListener: function (type, handler) {
            if (!listeners[type]) listeners[type] = [];
            listeners[type].push(handler);
        },
        appendChild: function (child) {
            if (child) child.parentNode = element;
            return child;
        },
        removeChild: function (child) { return child; },
        insertBefore: function (child) { return child; },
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
        focus: function () { element._focusCalls += 1; },
        blur: function () { element._blurCalls += 1; },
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

function boot() {
    const elements = new Map();
    const documentStub = {
        readyState: 'complete',
        hidden: false,
        documentElement: makeElement('html', 'HTML'),
        body: makeElement('body', 'BODY'),
        activeElement: null,
        getElementById: function (id) {
            if (!elements.has(id)) elements.set(id, makeElement(id));
            return elements.get(id);
        },
        createElement: function (tag) { return makeElement('', tag); },
        querySelector: function () { return null; },
        querySelectorAll: function () { return []; },
        addEventListener: function () {},
        removeEventListener: function () {}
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
        fetch: function () {
            return Promise.resolve({
                ok: true,
                status: 200,
                json: async function () { return {}; }
            });
        },
        localStorage: {
            getItem: function () { return null; },
            setItem: function () {},
            removeItem: function () {}
        },
        sessionStorage: {
            getItem: function () { return null; },
            setItem: function () {},
            removeItem: function () {}
        },
        document: documentStub,
        navigator: { userAgent: 'node' },
        alert: function () {}
    };

    sandbox.window = sandbox;
    sandbox.window.location = {
        origin: 'http://example.test',
        pathname: '/stocks.html',
        search: '',
        href: 'http://example.test/stocks.html'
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

    vm.createContext(sandbox);
    vm.runInContext(source, sandbox, { filename: 'app.js' });

    return {
        page: sandbox,
        elements: elements,
        element: function (id) {
            return documentStub.getElementById(id);
        }
    };
}

function readCurrentTicker(app) {
    return vm.runInContext('currentTicker', app.page);
}

// showLandingPage reveals the landing view, hides the results view, clears and
// focuses the ticker input, and reloads the landing stock grid.
{
    const app = boot();
    const unifiedPage = app.element('unified-page');
    const resultsPage = app.element('results-page');
    const tickerInput = app.element('ticker-input');

    unifiedPage.classList.add('hidden');
    resultsPage.classList.remove('hidden');
    tickerInput.value = 'TSLA';

    let loadCalls = 0;
    app.page.loadAllStocks = function () { loadCalls += 1; };

    app.page.showLandingPage();

    assert.strictEqual(unifiedPage.classList.contains('hidden'), false);
    assert.strictEqual(resultsPage.classList.contains('hidden'), true);
    assert.strictEqual(tickerInput.value, '');
    assert.strictEqual(tickerInput._focusCalls, 1);
    assert.strictEqual(loadCalls, 1);

    // A second call repeats the transition and reload.
    tickerInput.value = 'AAPL';
    app.page.showLandingPage();
    assert.strictEqual(tickerInput.value, '');
    assert.strictEqual(tickerInput._focusCalls, 2);
    assert.strictEqual(loadCalls, 2);
}

// showResultsPage hides the landing view and reveals the results view with
// its loading spinner while keeping the results container hidden.
{
    const app = boot();
    const unifiedPage = app.element('unified-page');
    const resultsPage = app.element('results-page');
    const loadingSpinner = app.element('loading-spinner');
    const resultsContainer = app.element('results-container');

    unifiedPage.classList.remove('hidden');
    resultsPage.classList.add('hidden');
    loadingSpinner.classList.add('hidden');
    resultsContainer.classList.remove('hidden');

    app.page.showResultsPage();

    assert.strictEqual(unifiedPage.classList.contains('hidden'), true);
    assert.strictEqual(resultsPage.classList.contains('hidden'), false);
    assert.strictEqual(loadingSpinner.classList.contains('hidden'), false);
    assert.strictEqual(resultsContainer.classList.contains('hidden'), true);
}

// handleTickerClick clears the error banner, records the ticker, mirrors it
// into the input, and loads the stock data with the ticker unchanged.
{
    const app = boot();
    const errorMessage = app.element('error-message');
    const tickerInput = app.element('ticker-input');
    const calls = [];

    errorMessage.textContent = 'Previous failure';
    errorMessage.classList.add('show');
    tickerInput.value = 'OLD';

    app.page.loadStockData = function (ticker) {
        calls.push({
            ticker: ticker,
            currentTicker: readCurrentTicker(app),
            inputValue: tickerInput.value,
            errorVisible: errorMessage.classList.contains('show')
        });
    };

    app.page.handleTickerClick('BRK/B');

    assert.deepStrictEqual(calls, [{
        ticker: 'BRK/B',
        currentTicker: 'BRK/B',
        inputValue: 'BRK/B',
        errorVisible: false
    }]);
    assert.strictEqual(readCurrentTicker(app), 'BRK/B');
    assert.strictEqual(tickerInput.value, 'BRK/B');
    assert.strictEqual(errorMessage.classList.contains('show'), false);
    assert.strictEqual(errorMessage.textContent, 'Previous failure');
}

// Empty tickers are ignored without clearing the error, changing the input or
// current ticker, or loading stock data.
{
    const app = boot();
    const errorMessage = app.element('error-message');
    const tickerInput = app.element('ticker-input');
    let loadCalls = 0;

    errorMessage.classList.add('show');
    tickerInput.value = 'KEEP';
    vm.runInContext("currentTicker = 'INITIAL';", app.page);
    app.page.loadStockData = function () { loadCalls += 1; };

    for (const ticker of ['', null, undefined]) {
        app.page.handleTickerClick(ticker);
        assert.strictEqual(loadCalls, 0);
        assert.strictEqual(readCurrentTicker(app), 'INITIAL');
        assert.strictEqual(tickerInput.value, 'KEEP');
        assert.strictEqual(errorMessage.classList.contains('show'), true);
    }
}

process.stdout.write('app.js page transition tests passed\n');
"""


@unittest.skipUnless(shutil.which("node"), "node is required for app.js tests")
class TestAppPageTransitions(unittest.TestCase):
    """Run the real app.js page transition helpers in Node."""

    def test_page_transitions_in_node(self):
        with tempfile.TemporaryDirectory() as tmp_dir:
            script = Path(tmp_dir) / "app_transitions_node_test.js"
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
            "node app.js page transition tests failed:\n"
            + (result.stdout or "")
            + (result.stderr or ""),
        )


if __name__ == "__main__":
    unittest.main()
