"""Execute the ``web/app.js`` compare-set controls and ticker mutation helpers.

The compare panel saves up to three extra tickers, mutates the selection from
click handlers, and renders saved compare sets with escaped attributes and
text. These tests run the real script in Node with a deterministic DOM and
in-memory storage, so normalization, storage caps, re-rendering calls, markup
escaping, and load/delete click wiring are covered offline. No browser or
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

const COMPARE_KEY = 'oobir_compare_tickers';
const COMPARE_SETS_KEY = 'oobir_compare_sets';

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
        style: {},
        dataset: {},
        className: '',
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
        toggle: function () { return false; }
    };
    return element;
}

function boot(options) {
    options = options || {};
    const local = Object.assign({}, options.storage || {});
    const session = {};
    const elements = new Map();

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
            createElement: function (tag) { return makeElement('', tag); },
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
    sandbox.requestAnimationFrame = function (callback) { return setTimeout(callback, 0); };

    vm.createContext(sandbox);
    vm.runInContext(source, sandbox, { filename: 'app.js' });

    return {
        page: sandbox,
        local: local,
        session: session,
        setCurrentTicker: function (ticker) {
            vm.runInContext('currentTicker = ' + JSON.stringify(ticker) + ';', sandbox);
        },
        compareTickers: function () {
            return JSON.parse(local[COMPARE_KEY] || '[]');
        },
        compareSets: function () {
            return JSON.parse(local[COMPARE_SETS_KEY] || '[]');
        }
    };
}

function makeClickNode(attrs) {
    const listeners = {};
    return {
        _listeners: listeners,
        getAttribute: function (name) {
            return Object.prototype.hasOwnProperty.call(attrs, name)
                ? attrs[name]
                : null;
        },
        addEventListener: function (type, handler) {
            if (!listeners[type]) listeners[type] = [];
            listeners[type].push(handler);
        }
    };
}

function makePanel(nodesBySelector) {
    return {
        querySelectorAll: function (selector) {
            return nodesBySelector[selector] || [];
        }
    };
}

function fire(node, type, extra) {
    const handlers = (node._listeners && node._listeners[type]) || [];
    assert.ok(handlers.length, 'expected a ' + type + ' listener');
    const event = Object.assign({
        type: type,
        target: {},
        currentTarget: node,
        preventDefault: function () {
            event.preventDefaultCalled = true;
        },
        stopPropagation: function () {
            event.stopPropagationCalled = true;
        }
    }, extra || {});
    handlers.forEach((handler) => handler(event));
    return event;
}

// normalizeCompareTicker trims and uppercases, and maps empty input to empty.
{
    const app = boot();
    const page = app.page;
    assert.strictEqual(page.normalizeCompareTicker(' aapl '), 'AAPL');
    assert.strictEqual(page.normalizeCompareTicker('brk/b'), 'BRK/B');
    assert.strictEqual(page.normalizeCompareTicker(''), '');
    assert.strictEqual(page.normalizeCompareTicker('   '), '');
    assert.strictEqual(page.normalizeCompareTicker(null), '');
    assert.strictEqual(page.normalizeCompareTicker(undefined), '');
}

// normalizeCompareSetName trims, collapses whitespace, caps at 36 chars, and
// treats nullish input as empty.
{
    const app = boot();
    const page = app.page;
    assert.strictEqual(page.normalizeCompareSetName('  Tech\t  picks\nnow  '), 'Tech picks now');
    assert.strictEqual(page.normalizeCompareSetName(''), '');
    assert.strictEqual(page.normalizeCompareSetName(null), '');
    assert.strictEqual(page.normalizeCompareSetName(undefined), '');
    assert.strictEqual(page.normalizeCompareSetName('x'.repeat(40)).length, 36);
    assert.strictEqual(page.normalizeCompareSetName('  ' + 'y'.repeat(40) + '  '), 'y'.repeat(36));
}

// saveCompareTickers persists at most three tickers to both storages without
// normalizing the supplied values.
{
    const app = boot();
    app.page.saveCompareTickers(['aapl', 'MSFT', 'NVDA', 'AMD']);
    assert.deepStrictEqual(app.compareTickers(), ['aapl', 'MSFT', 'NVDA']);
    assert.deepStrictEqual(JSON.parse(app.session[COMPARE_KEY]), ['aapl', 'MSFT', 'NVDA']);

    app.page.saveCompareTickers([]);
    assert.deepStrictEqual(app.compareTickers(), []);
    assert.deepStrictEqual(JSON.parse(app.session[COMPARE_KEY]), []);
}

// addTickerToCompare ignores blanks and the active ticker, moves duplicates to
// the front, caps the list at three, and re-renders the panel.
{
    const app = boot({
        storage: {
            [COMPARE_KEY]: JSON.stringify(['MSFT', 'NVDA'])
        }
    });
    const page = app.page;
    const renders = [];
    page.renderComparePanel = function (ticker) { renders.push(ticker); };
    app.setCurrentTicker('AAPL');

    page.addTickerToCompare('   ');
    page.addTickerToCompare('');
    page.addTickerToCompare('aapl');
    assert.deepStrictEqual(app.compareTickers(), ['MSFT', 'NVDA']);
    assert.deepStrictEqual(renders, []);

    page.addTickerToCompare(' msft ');
    assert.deepStrictEqual(app.compareTickers(), ['MSFT', 'NVDA']);
    assert.deepStrictEqual(renders, ['AAPL']);

    page.addTickerToCompare('ko');
    assert.deepStrictEqual(app.compareTickers(), ['KO', 'MSFT', 'NVDA']);
    assert.deepStrictEqual(renders, ['AAPL', 'AAPL']);

    page.addTickerToCompare('amd');
    assert.deepStrictEqual(app.compareTickers(), ['AMD', 'KO', 'MSFT']);
    assert.deepStrictEqual(renders, ['AAPL', 'AAPL', 'AAPL']);
}

// removeTickerFromCompare removes the normalized ticker case-insensitively and
// re-renders, while a missing ticker leaves the stored list intact.
{
    const app = boot({
        storage: {
            [COMPARE_KEY]: JSON.stringify(['AMD', 'KO', 'MSFT'])
        }
    });
    const page = app.page;
    const renders = [];
    page.renderComparePanel = function (ticker) { renders.push(ticker); };
    app.setCurrentTicker('NVDA');

    page.removeTickerFromCompare('ko');
    assert.deepStrictEqual(app.compareTickers(), ['AMD', 'MSFT']);
    assert.deepStrictEqual(renders, ['NVDA']);

    page.removeTickerFromCompare('MISSING');
    assert.deepStrictEqual(app.compareTickers(), ['AMD', 'MSFT']);
    assert.deepStrictEqual(renders, ['NVDA', 'NVDA']);
}

// clearCompareTickers stores an empty selection and re-renders for the active
// ticker.
{
    const app = boot({
        storage: {
            [COMPARE_KEY]: JSON.stringify(['AMD', 'KO'])
        }
    });
    const page = app.page;
    const renders = [];
    page.renderComparePanel = function (ticker) { renders.push(ticker); };
    app.setCurrentTicker('MSFT');

    page.clearCompareTickers();
    assert.deepStrictEqual(app.compareTickers(), []);
    assert.deepStrictEqual(renders, ['MSFT']);
}

// renderCompareSetsMarkup shows an empty-state placeholder when no sets exist
// and escapes names and tickers in text, data attributes, and titles.
{
    const app = boot();
    const page = app.page;
    assert.strictEqual(
        page.renderCompareSetsMarkup(),
        '<div class="compare-sets-empty">No saved compare sets yet.</div>'
    );

    const dangerousName = 'A & <B> "Q" \'z\'';
    const escapedName = 'A &amp; &lt;B&gt; &quot;Q&quot; &#39;z&#39;';
    app.local[COMPARE_SETS_KEY] = JSON.stringify([
        { name: 'Older', tickers: ['KO', 'PEP'], updatedAt: 1 },
        { name: dangerousName, tickers: ['<x>', 'y & z'], updatedAt: 2 }
    ]);

    const markup = page.renderCompareSetsMarkup();
    const dangerousIndex = markup.indexOf('data-compare-set-load="' + escapedName + '"');
    const olderIndex = markup.indexOf('data-compare-set-load="Older"');
    assert.ok(dangerousIndex !== -1, 'expected escaped load attribute');
    assert.ok(markup.indexOf('title="Load ' + escapedName + '"') !== -1, 'expected escaped load title');
    assert.ok(markup.indexOf('data-compare-set-delete="' + escapedName + '"') !== -1, 'expected escaped delete attribute');
    assert.ok(markup.indexOf('title="Delete ' + escapedName + '"') !== -1, 'expected escaped delete title');
    assert.ok(
        markup.indexOf('>\n                ' + escapedName + '\n') !== -1,
        'expected escaped visible set name'
    );
    assert.ok(markup.indexOf('class="compare-set-tickers"') !== -1);
    assert.ok(markup.indexOf('&lt;X&gt; · Y &amp; Z') !== -1, 'expected escaped ticker list');
    assert.strictEqual(markup.indexOf('<B>'), -1, 'raw set name markup must not be emitted');
    assert.strictEqual(markup.indexOf('<X>'), -1, 'raw ticker markup must not be emitted');
    assert.ok(olderIndex !== -1, 'expected older set row');
    assert.ok(dangerousIndex < olderIndex, 'newer sets should render before older sets');
    assert.strictEqual((markup.match(/class="compare-set-row"/g) || []).length, 2);
}

// wireCompareSetActions wires load clicks to applyCompareSet and delete clicks
// to a persisted removal plus re-render, using currentTarget and ignoring blank
// names while still preventing delete events from bubbling.
{
    const app = boot({
        storage: {
            [COMPARE_SETS_KEY]: JSON.stringify([
                { name: 'Core', tickers: ['MSFT', 'NVDA'], updatedAt: 1 }
            ])
        }
    });
    const page = app.page;
    const renders = [];
    page.renderComparePanel = function (ticker) { renders.push(ticker); };
    app.setCurrentTicker('AAPL');

    const loadNode = makeClickNode({ 'data-compare-set-load': 'core' });
    const blankLoad = makeClickNode({ 'data-compare-set-load': '' });
    const deleteNode = makeClickNode({ 'data-compare-set-delete': 'CORE' });
    const blankDelete = makeClickNode({ 'data-compare-set-delete': '' });
    const panel = makePanel({
        '[data-compare-set-load]': [loadNode, blankLoad],
        '[data-compare-set-delete]': [deleteNode, blankDelete]
    });

    page.wireCompareSetActions(panel, 'AAPL');

    fire(blankLoad, 'click');
    assert.deepStrictEqual(app.compareTickers(), []);
    assert.deepStrictEqual(renders, []);

    fire(loadNode, 'click');
    assert.deepStrictEqual(app.compareTickers(), ['MSFT', 'NVDA']);
    assert.deepStrictEqual(renders, ['AAPL']);
    assert.strictEqual(app.compareSets().length, 1);

    const blankEvent = fire(blankDelete, 'click');
    assert.strictEqual(blankEvent.preventDefaultCalled, true);
    assert.strictEqual(blankEvent.stopPropagationCalled, true);
    assert.strictEqual(app.compareSets().length, 1);
    assert.deepStrictEqual(renders, ['AAPL']);

    const deleteEvent = fire(deleteNode, 'click');
    assert.strictEqual(deleteEvent.preventDefaultCalled, true);
    assert.strictEqual(deleteEvent.stopPropagationCalled, true);
    assert.deepStrictEqual(app.compareSets(), []);
    assert.deepStrictEqual(renders, ['AAPL', 'AAPL']);
}

process.stdout.write('app.js compare-set control tests passed\n');
"""


@unittest.skipUnless(shutil.which("node"), "node is required for app.js tests")
class TestAppCompareSetControls(unittest.TestCase):
    """Run the real app.js compare-set controls and ticker mutation helpers."""

    def test_compare_set_controls_in_node(self):
        with tempfile.TemporaryDirectory() as tmp_dir:
            script = Path(tmp_dir) / "app_compare_controls_node_test.js"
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
            "node app.js compare-set control tests failed:\n"
            + (result.stdout or "")
            + (result.stderr or ""),
        )


if __name__ == "__main__":
    unittest.main()
