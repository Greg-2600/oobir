"""Execute the ``web/app.js`` decision-summary fallback in Node.

``renderDecisionSummaryFallback`` renders the heuristic decision summary when a
ticker has no cached or fetched decision payload. These tests run the real
script in Node with a deterministic DOM, in-memory storage, and a fixed clock.
They cover the missing-container guard, the RSI, MACD, moving-average, and P/E
thresholds, bullish, bearish, and neutral action labels, the note cap, and
malformed indicator and fundamentals payloads. No browser or network is used.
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

const NOW = Date.UTC(2026, 11, 17, 12, 0, 0);
const RealDate = Date;

class FixedDate extends RealDate {
    constructor(...args) {
        if (args.length === 0) {
            super(NOW);
        } else {
            super(...args);
        }
    }

    static now() {
        return NOW;
    }
}

function makeElement(id) {
    const listeners = {};
    const attrs = {};
    const element = {
        id: id || '',
        tagName: 'DIV',
        value: '',
        checked: false,
        disabled: false,
        isConnected: true,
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
        setAttribute: function (name, value) {
            attrs[name] = String(value);
            if (name === 'id') element.id = String(value);
            if (name === 'class') element.className = String(value);
        },
        getAttribute: function (name) {
            return Object.prototype.hasOwnProperty.call(attrs, name)
                ? attrs[name]
                : null;
        },
        removeAttribute: function (name) { delete attrs[name]; },
        focus: function () {},
        blur: function () {},
        remove: function () {},
        getBoundingClientRect: function () {
            return { left: 0, top: 0, width: 100, height: 100, right: 100, bottom: 100 };
        },
        getContext: function () { return {}; },
        _listeners: listeners,
        _attrs: attrs
    };
    let html = '';
    Object.defineProperty(element, 'innerHTML', {
        get: function () { return html; },
        set: function (value) { html = String(value); }
    });
    let text = '';
    Object.defineProperty(element, 'textContent', {
        get: function () { return text; },
        set: function (value) {
            text = String(value);
            element.innerHTML = text;
        }
    });
    return element;
}

function boot(options) {
    options = options || {};
    const local = {};
    const elements = new Map();
    const missingIds = new Set(options.missingIds || []);
    const errors = [];
    const sandbox = {
        console: {
            log: function () {},
            warn: function () {},
            error: function () {
                errors.push(Array.prototype.map.call(arguments, String).join(' '));
            }
        },
        setTimeout: setTimeout,
        clearTimeout: clearTimeout,
        setInterval: setInterval,
        clearInterval: clearInterval,
        AbortController: AbortController,
        URL: URL,
        URLSearchParams: URLSearchParams,
        Date: FixedDate,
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
                if (missingIds.has(id)) return null;
                if (!elements.has(id)) elements.set(id, makeElement(id));
                return elements.get(id);
            },
            createElement: function (tag) { return makeElement(tag); },
            querySelector: function () { return null; },
            querySelectorAll: function () { return []; },
            addEventListener: function () {},
            removeEventListener: function () {}
        },
        navigator: { userAgent: 'node' }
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
    sandbox.alert = function () {};

    vm.createContext(sandbox);
    vm.runInContext(source, sandbox, { filename: 'app.js' });
    sandbox._errors = errors;
    sandbox._elements = elements;
    return sandbox;
}

function node(app, id) {
    return app.document.getElementById(id);
}

function setLexical(app, code) {
    vm.runInContext(code, app);
}

function renderFallback(app, options) {
    options = options || {};
    app.technicalIndicators = options.indicators;
    app.currentPrice = options.currentPrice;
    const fundamentals = Object.prototype.hasOwnProperty.call(options, 'fundamentals')
        ? options.fundamentals
        : {};
    setLexical(app, 'fundamentalsData = ' + JSON.stringify(fundamentals) + ';');
    const container = Object.prototype.hasOwnProperty.call(options, 'container')
        ? options.container
        : node(app, 'decision-summary-content');
    app.renderDecisionSummaryFallback(container);
    return container;
}

function assertSummary(html, bullish, bearish, action, color) {
    assert.ok(html.indexOf('Bullish: ' + bullish) !== -1, html);
    assert.ok(html.indexOf('Bearish: ' + bearish) !== -1, html);
    assert.ok(html.indexOf('Action: ' + action) !== -1, html);
    assert.ok(html.indexOf('style="color: ' + color + ';"') !== -1, html);
}

function assertNoNote(html, text) {
    assert.strictEqual(html.indexOf(text), -1, html);
}

function main() {
    // A missing container is ignored without throwing or logging an error,
    // both directly and through the caller.
    {
        const app = boot({ missingIds: ['decision-summary-content'] });
        app.technicalIndicators = { rsi: 20, macdHistogram: 0.5 };
        app.currentPrice = 100;
        app.renderDecisionSummaryFallback(null);
        app.renderDecisionSummaryFallback(undefined);
        app.renderDecisionSummary();
        assert.strictEqual(app._errors.length, 0);
    }

    // Empty inputs render the neutral summary with placeholders and the
    // collecting-signals fallback instead of a note list.
    {
        const app = boot();
        const container = node(app, 'decision-summary-content');
        container.innerHTML = 'stale';
        const target = renderFallback(app, {
            indicators: {},
            currentPrice: 0,
            fundamentals: {}
        });
        assert.strictEqual(target, container);
        const html = container.innerHTML;
        assertSummary(html, 0, 0, 'WAIT', '#6b7280');
        assert.ok(html.indexOf('P/E: N/A') !== -1);
        assert.ok(html.indexOf('Dividend: 0.00%') !== -1);
        assert.ok(html.indexOf('Collecting additional signals...') !== -1);
        assert.ok(html.indexOf('<ul class="decision-notes">') === -1);
        assert.strictEqual(app._errors.length, 0);
    }

    // RSI is bullish below 35 (including zero), bearish above 70, and ignored
    // at the inclusive 35 and 70 boundaries.
    {
        const app = boot();
        const cases = [
            {
                rsi: 34.99,
                bullish: 1,
                bearish: 0,
                note: 'RSI indicates oversold conditions'
            },
            { rsi: 35, bullish: 0, bearish: 0, note: null },
            { rsi: 70, bullish: 0, bearish: 0, note: null },
            {
                rsi: 70.01,
                bullish: 0,
                bearish: 1,
                note: 'RSI indicates overbought conditions'
            },
            { rsi: 0, bullish: 1, bearish: 0, note: 'RSI indicates oversold conditions' }
        ];
        for (const item of cases) {
            const html = renderFallback(app, {
                indicators: { rsi: item.rsi },
                currentPrice: 0,
                fundamentals: {}
            }).innerHTML;
            assertSummary(html, item.bullish, item.bearish, 'WAIT', '#6b7280');
            if (item.note === null) {
                assertNoNote(html, 'RSI indicates');
            } else {
                assert.ok(html.indexOf(item.note) !== -1, html);
            }
        }
        assert.strictEqual(app._errors.length, 0);
    }

    // MACD histogram is bullish above zero, bearish below zero, and ignored at
    // exactly zero.
    {
        const app = boot();
        const cases = [
            {
                histogram: 0.01,
                bullish: 1,
                bearish: 0,
                note: 'MACD momentum is positive'
            },
            { histogram: 0, bullish: 0, bearish: 0, note: null },
            {
                histogram: -0.01,
                bullish: 0,
                bearish: 1,
                note: 'MACD momentum is negative'
            }
        ];
        for (const item of cases) {
            const html = renderFallback(app, {
                indicators: { macdHistogram: item.histogram },
                currentPrice: 0,
                fundamentals: {}
            }).innerHTML;
            assertSummary(html, item.bullish, item.bearish, 'WAIT', '#6b7280');
            if (item.note === null) {
                assertNoNote(html, 'MACD momentum');
            } else {
                assert.ok(html.indexOf(item.note) !== -1, html);
            }
        }
        assert.strictEqual(app._errors.length, 0);
    }

    // Moving averages require a current price and a strict bullish or bearish
    // stack; ties and missing fields are ignored.
    {
        const app = boot();
        const cases = [
            {
                currentPrice: 110,
                indicators: { sma20: 105, sma50: 100 },
                bullish: 1,
                bearish: 0,
                note: 'Price is above key moving averages'
            },
            {
                currentPrice: 90,
                indicators: { sma20: 100, sma50: 110 },
                bullish: 0,
                bearish: 1,
                note: 'Price is below key moving averages'
            },
            {
                currentPrice: 105,
                indicators: { sma20: 105, sma50: 100 },
                bullish: 0,
                bearish: 0,
                note: null
            },
            {
                currentPrice: 110,
                indicators: { sma20: 100, sma50: 100 },
                bullish: 0,
                bearish: 0,
                note: null
            },
            {
                currentPrice: 0,
                indicators: { sma20: 105, sma50: 100 },
                bullish: 0,
                bearish: 0,
                note: null
            },
            {
                currentPrice: 110,
                indicators: { sma20: 105 },
                bullish: 0,
                bearish: 0,
                note: null
            }
        ];
        for (const item of cases) {
            const html = renderFallback(app, {
                indicators: item.indicators,
                currentPrice: item.currentPrice,
                fundamentals: {}
            }).innerHTML;
            assertSummary(html, item.bullish, item.bearish, 'WAIT', '#6b7280');
            if (item.note === null) {
                assertNoNote(html, 'Price is');
            } else {
                assert.ok(html.indexOf(item.note) !== -1, html);
            }
        }
        assert.strictEqual(app._errors.length, 0);
    }

    // P/E below 20 is bullish, above 35 is bearish, and 20 through 35 is
    // neutral. Both field spellings, formatted strings, and dividend aliases
    // render in the pill row.
    {
        const app = boot();
        const cases = [
            {
                fundamentals: { trailingPE: 15 },
                bullish: 1,
                bearish: 0,
                note: 'Valuation appears reasonable (P/E &lt; 20)',
                peText: 'P/E: 15.0'
            },
            {
                fundamentals: { trailingPE: 19.9 },
                bullish: 1,
                bearish: 0,
                note: 'Valuation appears reasonable (P/E &lt; 20)',
                peText: 'P/E: 19.9'
            },
            {
                fundamentals: { trailingPE: 20 },
                bullish: 0,
                bearish: 0,
                note: null,
                peText: 'P/E: 20.0'
            },
            {
                fundamentals: { trailingPE: 35 },
                bullish: 0,
                bearish: 0,
                note: null,
                peText: 'P/E: 35.0'
            },
            {
                fundamentals: { trailingPE: 35.01 },
                bullish: 0,
                bearish: 1,
                note: 'Valuation is elevated (P/E &gt; 35)',
                peText: 'P/E: 35.0'
            },
            {
                fundamentals: { trailingPE: 0 },
                bullish: 0,
                bearish: 0,
                note: null,
                peText: 'P/E: N/A'
            },
            {
                fundamentals: { trailing_pe: '40', dividend_yield: '0.025' },
                bullish: 0,
                bearish: 1,
                note: 'Valuation is elevated (P/E &gt; 35)',
                peText: 'P/E: 40.0'
            }
        ];
        for (const item of cases) {
            const html = renderFallback(app, {
                indicators: {},
                currentPrice: 0,
                fundamentals: item.fundamentals
            }).innerHTML;
            assertSummary(html, item.bullish, item.bearish, 'WAIT', '#6b7280');
            assert.ok(html.indexOf(item.peText) !== -1, html);
            if (item.note === null) {
                assertNoNote(html, 'Valuation');
            } else {
                assert.ok(html.indexOf(item.note) !== -1, html);
            }
        }
        const aliasHtml = renderFallback(app, {
            indicators: {},
            currentPrice: 0,
            fundamentals: { trailing_pe: '40', dividend_yield: '0.025' }
        }).innerHTML;
        assert.ok(aliasHtml.indexOf('Dividend: 2.50%') !== -1);
        assert.strictEqual(app._errors.length, 0);
    }

    // The action label needs a two-signal lead. A one-signal lead stays WAIT.
    {
        const app = boot();
        let html = renderFallback(app, {
            indicators: { rsi: 25, macdHistogram: 0.5 },
            currentPrice: 0,
            fundamentals: {}
        }).innerHTML;
        assertSummary(html, 2, 0, 'CONSIDER LONG', '#047857');

        html = renderFallback(app, {
            indicators: { rsi: 80, macdHistogram: -0.5 },
            currentPrice: 0,
            fundamentals: {}
        }).innerHTML;
        assertSummary(html, 0, 2, 'REDUCE RISK', '#b91c1c');

        html = renderFallback(app, {
            indicators: { rsi: 25, macdHistogram: 0.5 },
            currentPrice: 0,
            fundamentals: { trailingPE: 40 }
        }).innerHTML;
        assertSummary(html, 2, 1, 'WAIT', '#6b7280');

        html = renderFallback(app, {
            indicators: { rsi: 80, macdHistogram: 0.5 },
            currentPrice: 0,
            fundamentals: { trailingPE: 40 }
        }).innerHTML;
        assertSummary(html, 1, 2, 'WAIT', '#6b7280');
        assert.strictEqual(app._errors.length, 0);
    }

    // All four signals in one direction render every count but cap the notes
    // list at three, in indicator order.
    {
        const app = boot();
        let html = renderFallback(app, {
            indicators: { rsi: 25, macdHistogram: 0.5, sma20: 105, sma50: 100 },
            currentPrice: 110,
            fundamentals: { trailingPE: 15, dividendYield: '0.01' }
        }).innerHTML;
        assertSummary(html, 4, 0, 'CONSIDER LONG', '#047857');
        assert.ok(html.indexOf('RSI indicates oversold conditions') !== -1);
        assert.ok(html.indexOf('MACD momentum is positive') !== -1);
        assert.ok(html.indexOf('Price is above key moving averages') !== -1);
        assertNoNote(html, 'Valuation appears reasonable');
        assert.strictEqual((html.match(/<li>/g) || []).length, 3);
        assert.ok(html.indexOf('P/E: 15.0') !== -1);
        assert.ok(html.indexOf('Dividend: 1.00%') !== -1);

        html = renderFallback(app, {
            indicators: { rsi: 80, macdHistogram: -0.5, sma20: 95, sma50: 100 },
            currentPrice: 90,
            fundamentals: { trailingPE: 40 }
        }).innerHTML;
        assertSummary(html, 0, 4, 'REDUCE RISK', '#b91c1c');
        assert.ok(html.indexOf('RSI indicates overbought conditions') !== -1);
        assert.ok(html.indexOf('MACD momentum is negative') !== -1);
        assert.ok(html.indexOf('Price is below key moving averages') !== -1);
        assertNoNote(html, 'Valuation is elevated');
        assert.strictEqual((html.match(/<li>/g) || []).length, 3);
        assert.strictEqual(app._errors.length, 0);
    }

    // Malformed indicator payloads and non-finite or non-numeric fields are
    // ignored rather than throwing or producing stray signals.
    {
        const app = boot();
        const malformed = [
            null,
            undefined,
            'bad',
            42,
            true,
            [],
            ['rsi'],
            {},
            { rsi: null, macdHistogram: null, sma20: null, sma50: null },
            {
                rsi: '25',
                macdHistogram: '0.5',
                sma20: '105',
                sma50: '100'
            },
            {
                rsi: 'bad',
                macdHistogram: 'bad',
                sma20: 'bad',
                sma50: 'bad'
            },
            {
                rsi: true,
                macdHistogram: true,
                sma20: true,
                sma50: true
            },
            {
                rsi: NaN,
                macdHistogram: Infinity,
                sma20: -Infinity,
                sma50: NaN
            }
        ];
        for (const indicators of malformed) {
            const html = renderFallback(app, {
                indicators: indicators,
                currentPrice: 120,
                fundamentals: {}
            }).innerHTML;
            assertSummary(html, 0, 0, 'WAIT', '#6b7280');
            assert.ok(html.indexOf('Collecting additional signals...') !== -1);
        }

        // A malformed current price skips the moving-average check while valid
        // RSI and MACD numeric fields still count.
        let html = renderFallback(app, {
            indicators: { rsi: 25, macdHistogram: 0.5, sma20: 105, sma50: 100 },
            currentPrice: '110',
            fundamentals: {}
        }).innerHTML;
        assertSummary(html, 2, 0, 'CONSIDER LONG', '#047857');
        assertNoNote(html, 'Price is above key moving averages');

        // Malformed fundamentals fall back to empty P/E and dividend values
        // while still rendering the technical signals.
        for (const fundamentals of [null, 'bad', 42]) {
            html = renderFallback(app, {
                indicators: { rsi: 25 },
                currentPrice: 0,
                fundamentals: fundamentals
            }).innerHTML;
            assertSummary(html, 1, 0, 'WAIT', '#6b7280');
            assert.ok(html.indexOf('P/E: N/A') !== -1);
            assert.ok(html.indexOf('Dividend: 0.00%') !== -1);
        }

        // Malformed indicators do not hide valid fundamentals signals.
        html = renderFallback(app, {
            indicators: 'bad',
            currentPrice: 0,
            fundamentals: { trailingPE: 15 }
        }).innerHTML;
        assertSummary(html, 1, 0, 'WAIT', '#6b7280');
        assert.ok(html.indexOf('Valuation appears reasonable (P/E &lt; 20)') !== -1);
        assert.strictEqual(app._errors.length, 0);
    }

    process.stdout.write('app.js decision summary fallback tests passed\n');
}

main();
"""


@unittest.skipUnless(shutil.which("node"), "node is required for app.js tests")
class TestAppDecisionSummaryFallback(unittest.TestCase):
    """Run the real app.js decision-summary fallback in Node."""

    def test_decision_summary_fallback_in_node(self):
        with tempfile.TemporaryDirectory() as tmp_dir:
            script = Path(tmp_dir) / "app_decision_summary_fallback_node_test.js"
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
            "node app.js decision summary fallback tests failed:\n"
            + (result.stdout or "")
            + (result.stderr or ""),
        )


if __name__ == "__main__":
    unittest.main()
