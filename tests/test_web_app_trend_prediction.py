"""Execute the ``web/app.js`` trend prediction renderer in Node.

``renderTrendPrediction`` turns ``window.technicalIndicators`` and
``window.currentPrice`` into the results-page trend banner. These tests run the
real script in a deterministic DOM with in-memory storage and a fixed clock.
They cover the missing-container and empty-input guards, bullish, bearish,
neutral, and no-signal states, indicator threshold boundaries, and partial
indicator payloads. No browser or network is used.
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
        scrollIntoView: function () {},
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
    sandbox.requestAnimationFrame = function (callback) { return setTimeout(callback, 0); };
    sandbox.alert = function () {};

    vm.createContext(sandbox);
    vm.runInContext(source, sandbox, { filename: 'app.js' });
    sandbox._errors = errors;
    sandbox._elements = elements;
    return sandbox;
}

function render(app, indicators, currentPrice) {
    app.technicalIndicators = indicators;
    app.currentPrice = currentPrice;
    app.renderTrendPrediction();
    return app.document.getElementById('trend-prediction');
}

function assertNoKeySignals(html) {
    assert.strictEqual(html.indexOf('Key Signals:'), -1);
}

function main() {
    // A missing container is ignored without throwing or logging an error.
    {
        const app = boot({ missingIds: ['trend-prediction'] });
        app.technicalIndicators = { rsi: 25, macd: 1.2 };
        app.currentPrice = 100;
        app.renderTrendPrediction();
        assert.strictEqual(app._errors.length, 0);
    }

    // Undefined, null, empty, and all-falsy indicator payloads hide the card.
    {
        const app = boot();
        const container = app.document.getElementById('trend-prediction');
        container.style.display = 'block';

        app.renderTrendPrediction();
        assert.strictEqual(container.style.display, 'none');
        assert.strictEqual(container.innerHTML, '');

        container.style.display = 'block';
        container.innerHTML = '';
        app.technicalIndicators = null;
        app.renderTrendPrediction();
        assert.strictEqual(container.style.display, 'none');
        assert.strictEqual(container.innerHTML, '');

        container.style.display = 'block';
        app.technicalIndicators = {};
        app.renderTrendPrediction();
        assert.strictEqual(container.style.display, 'none');
        assert.strictEqual(container.innerHTML, '');

        container.style.display = 'block';
        app.technicalIndicators = { rsi: 0, macd: 0, macdHistogram: 0.4 };
        app.renderTrendPrediction();
        assert.strictEqual(container.style.display, 'none');
        assert.strictEqual(container.innerHTML, '');
    }

    // A fully bullish payload renders the banner, both signal counts, all key
    // signals, and the bullish colors.
    {
        const app = boot();
        const container = render(app, {
            rsi: 25,
            macd: 1.2,
            macdSignal: 0.7,
            macdHistogram: 0.5,
            sma20: 105,
            sma50: 100,
            stochastic: 10,
            adx: 30,
            bbUpper: 120,
            bbLower: 90
        }, 110);

        const html = container.innerHTML;
        assert.strictEqual(container.style.display, 'block');
        assert.strictEqual(container.style.borderLeftColor, '#047857');
        assert.ok(container.style.background.indexOf('#d1fae5') !== -1);
        assert.ok(container.style.background.indexOf('#a7f3d0') !== -1);
        assert.ok(html.indexOf('Trend Prediction: BULLISH') !== -1);
        assert.ok(html.indexOf('Technical indicators suggest upward momentum. Consider buying or holding.') !== -1);
        assert.ok(html.indexOf('Key Signals:') !== -1);
        assert.ok(html.indexOf(
            'RSI oversold (buy signal), MACD bullish crossover, '
            + 'Price above moving averages, Stochastic oversold'
        ) !== -1);
        assert.ok(html.indexOf('>4</div>') !== -1);
        assert.ok(html.indexOf('>0</div>') !== -1);
        assert.strictEqual(app._errors.length, 0);
    }

    // A fully bearish payload renders the bearish banner, colors, and counts.
    {
        const app = boot();
        const container = render(app, {
            rsi: 75,
            macd: -1,
            macdSignal: -0.7,
            macdHistogram: -0.3,
            sma20: 95,
            sma50: 100,
            stochastic: 90
        }, 90);

        const html = container.innerHTML;
        assert.strictEqual(container.style.display, 'block');
        assert.strictEqual(container.style.borderLeftColor, '#b91c1c');
        assert.ok(container.style.background.indexOf('#fee2e2') !== -1);
        assert.ok(container.style.background.indexOf('#fecaca') !== -1);
        assert.ok(html.indexOf('Trend Prediction: BEARISH') !== -1);
        assert.ok(html.indexOf('Technical indicators suggest downward pressure. Consider caution.') !== -1);
        assert.ok(html.indexOf(
            'RSI overbought (sell signal), MACD bearish crossover, '
            + 'Price below moving averages, Stochastic overbought'
        ) !== -1);
        assert.ok(html.indexOf('>0</div>') !== -1);
        assert.ok(html.indexOf('>4</div>') !== -1);
    }

    // Mixed signals land in the neutral trend, with the neutral icon, copy,
    // and default colors. A zero MACD histogram counts as bearish.
    {
        const app = boot();
        const container = render(app, {
            rsi: 50,
            macd: 0.1,
            macdHistogram: 0,
            sma20: 105,
            sma50: 100,
            stochastic: 50
        }, 110);

        const html = container.innerHTML;
        assert.strictEqual(container.style.display, 'block');
        assert.strictEqual(container.style.borderLeftColor, '#3b82f6');
        assert.ok(container.style.background.indexOf('#f0f9ff') !== -1);
        assert.ok(html.indexOf('Trend Prediction: NEUTRAL') !== -1);
        assert.ok(html.indexOf('Mixed signals detected. Market consolidating or transitioning.') !== -1);
        assert.ok(html.indexOf('MACD bearish crossover, Price above moving averages') !== -1);
        assert.strictEqual((html.match(/>1<\/div>/g) || []).length, 2);
    }

    // A renderable payload with no triggered signals keeps the default neutral
    // copy and omits the key-signals block. Null indicator fields are skipped.
    {
        const app = boot();
        const container = render(app, {
            rsi: null,
            macd: 0.2,
            macdHistogram: null,
            sma20: null,
            sma50: null,
            stochastic: null
        }, 110);

        const html = container.innerHTML;
        assert.strictEqual(container.style.display, 'block');
        assert.ok(html.indexOf('Trend Prediction: NEUTRAL') !== -1);
        assert.ok(html.indexOf('The market signals are mixed. Wait for clearer direction.') !== -1);
        assert.strictEqual((html.match(/>0<\/div>/g) || []).length, 2);
        assertNoKeySignals(html);
    }

    // Threshold edges do not trigger RSI, Stochastic, or moving-average
    // signals, and a missing current price skips the moving-average check.
    {
        const app = boot();
        const container = render(app, {
            rsi: 30,
            macd: 0.2,
            macdHistogram: null,
            sma20: 100,
            sma50: 90,
            stochastic: 20
        }, 100);
        assert.ok(container.innerHTML.indexOf('Trend Prediction: NEUTRAL') !== -1);
        assert.strictEqual((container.innerHTML.match(/>0<\/div>/g) || []).length, 2);
        assertNoKeySignals(container.innerHTML);

        const upper = render(app, {
            rsi: 70,
            macd: 0.2,
            macdHistogram: null,
            sma20: 100,
            sma50: 110,
            stochastic: 80
        }, 100);
        assert.ok(upper.innerHTML.indexOf('Trend Prediction: NEUTRAL') !== -1);
        assertNoKeySignals(upper.innerHTML);

        const noPrice = render(app, {
            rsi: 50,
            macd: 0.2,
            macdHistogram: null,
            sma20: 105,
            sma50: 100,
            stochastic: 50
        }, 0);
        assert.ok(noPrice.innerHTML.indexOf('Trend Prediction: NEUTRAL') !== -1);
        assertNoKeySignals(noPrice.innerHTML);
    }

    // Partial fallback payloads render when either RSI or MACD is present.
    {
        const app = boot();
        const rsiOnly = render(app, { rsi: 25 }, 0);
        assert.strictEqual(rsiOnly.style.display, 'block');
        assert.ok(rsiOnly.innerHTML.indexOf('Trend Prediction: BULLISH') !== -1);
        assert.ok(rsiOnly.innerHTML.indexOf('RSI oversold (buy signal)') !== -1);
        assert.strictEqual(rsiOnly.innerHTML.indexOf('MACD'), -1);

        const macdOnly = render(app, { macd: 0.2, macdHistogram: 0.1 }, 0);
        assert.strictEqual(macdOnly.style.display, 'block');
        assert.ok(macdOnly.innerHTML.indexOf('Trend Prediction: BULLISH') !== -1);
        assert.ok(macdOnly.innerHTML.indexOf('MACD bullish crossover') !== -1);
        assert.strictEqual(macdOnly.innerHTML.indexOf('RSI'), -1);
    }

    process.stdout.write('app.js trend prediction tests passed\n');
}

main();
"""


@unittest.skipUnless(shutil.which("node"), "node is required for app.js tests")
class TestAppTrendPrediction(unittest.TestCase):
    """Run the real app.js trend prediction renderer in Node."""

    def test_trend_prediction_in_node(self):
        with tempfile.TemporaryDirectory() as tmp_dir:
            script = Path(tmp_dir) / "app_trend_prediction_node_test.js"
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
            "node app.js trend prediction tests failed:\n"
            + (result.stdout or "")
            + (result.stderr or ""),
        )


if __name__ == "__main__":
    unittest.main()
