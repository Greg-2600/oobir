"""Execute the technical indicator helpers in ``web/app.js``.

``web/app.js`` owns the browser-side SMA, Bollinger band, RSI, EMA, MACD,
stochastic, ADX, and key-indicator math. Until now those helpers were only
checked by static source assertions, so their formulas, warm-up ``null``
values, and threshold branches never ran. These tests load the real script in
Node with a small DOM and assert the calculations against hand-worked values.
They are fully offline and deterministic.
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

function makeElement(id) {
    return {
        id: id,
        innerHTML: '',
        textContent: '',
        value: '',
        style: {},
        children: [],
        dataset: {},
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
        remove: function () {}
    };
}

function boot() {
    const store = {};
    const elements = new Map();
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
        localStorage: {
            getItem: function (key) {
                return Object.prototype.hasOwnProperty.call(store, key)
                    ? store[key]
                    : null;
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
    sandbox.requestAnimationFrame = function (callback) {
        return setTimeout(callback, 0);
    };
    sandbox.alert = function () {};

    vm.createContext(sandbox);
    vm.runInContext(source, sandbox, { filename: 'app.js' });
    return sandbox;
}

function bars(values) {
    return values.map(function (value, index) {
        return {
            Date: '2026-01-' + String(index + 1).padStart(2, '0'),
            Open: value,
            High: value,
            Low: value,
            Close: value
        };
    });
}

function closeTo(actual, expected, label) {
    assert.ok(
        Math.abs(actual - expected) < 1e-9,
        label + ': ' + actual + ' != ' + expected
    );
}

function rsiSeries(gains, losses, zeros) {
    const changes = [];
    for (let i = 0; i < zeros; i += 1) changes.push(0);
    for (let i = 0; i < gains; i += 1) changes.push(1);
    for (let i = 0; i < losses; i += 1) changes.push(-1);
    while (changes.length < 14) changes.push(0);
    const closes = [100];
    changes.forEach(function (change) {
        closes.push(closes[closes.length - 1] + change);
    });
    return bars(closes);
}

const page = boot();

// SMA leaves the warm-up window null and averages the trailing closes.
const sma = Array.from(page.calculateSMA(bars([1, 2, 3, 4, 5]), 3));
assert.deepStrictEqual(sma, [null, null, 2, 3, 4]);
assert.deepStrictEqual(
    Array.from(page.calculateSMA(bars([1, 2]), 3)),
    [null, null],
    'a period longer than the series is all warm-up'
);

// Bollinger bands are the SMA plus and minus two population deviations.
const flatBands = page.calculateBollingerBands(bars([10, 10, 10, 10]), 3, 2);
assert.deepStrictEqual(Array.from(flatBands.middle), [null, null, 10, 10]);
assert.deepStrictEqual(Array.from(flatBands.upper), [null, null, 10, 10]);
assert.deepStrictEqual(Array.from(flatBands.lower), [null, null, 10, 10]);
const spreadBands = page.calculateBollingerBands(bars([1, 2, 3, 4, 5]), 3, 2);
const deviation = Math.sqrt(2 / 3);
closeTo(spreadBands.middle[2], 2, 'bollinger middle');
closeTo(spreadBands.upper[2], 2 + deviation * 2, 'bollinger upper');
closeTo(spreadBands.lower[2], 2 - deviation * 2, 'bollinger lower');

// RSI is 100 for an unbroken advance, 0 for an unbroken decline, and follows
// the gain/loss ratio for a mixed window.
const rising = Array.from(page.calculateRSI(
    bars(Array.from({ length: 20 }, function (_, index) { return 1 + index; })),
    14
));
assert.strictEqual(rising[13], null, 'RSI waits for a full period');
assert.strictEqual(rising[14], 100);
assert.strictEqual(
    page.calculateRSI(
        bars(Array.from({ length: 20 }, function (_, index) { return 100 - index; })),
        14
    )[14],
    0
);
const mixed = page.calculateRSI(bars([10, 11, 10.5, 11.5]), 2);
closeTo(mixed[2], 200 / 3, 'mixed RSI at the first full window');
closeTo(mixed[3], 200 / 3, 'mixed RSI after another window');

// EMA seeds from the first value, skips null input, and re-seeds after a gap.
assert.deepStrictEqual(
    Array.from(page.calculateEMA([1, 2, 3, null, 4], 3)),
    [1, 1.5, 2.25, null, 4]
);

// MACD composes the fast/slow EMAs and the signal EMA; the histogram is the
// difference between the MACD and signal lines.
const macd = page.calculateMACD(bars([1, 2, 3, 4, 5, 6]), 2, 3, 2);
assert.deepStrictEqual(
    Array.from(macd.macdLine),
    [
        0, 0.16666666666666652, 0.30555555555555536,
        0.39351851851851816, 0.4436728395061724, 0.47080761316872444
    ]
);
assert.deepStrictEqual(
    Array.from(macd.signalLine),
    [
        0, 0.11111111111111101, 0.2407407407407406,
        0.3425925925925923, 0.4099794238683124, 0.4505315500685871
    ]
);
assert.deepStrictEqual(
    Array.from(macd.histogram),
    [
        0, 0.05555555555555551, 0.06481481481481477,
        0.050925925925925875, 0.03369341563786005, 0.020276063100137354
    ]
);

// Stochastic %K positions the close inside its rolling high/low range and
// handles a zero-width range without dividing by zero.
const stochasticBars = [
    { High: 10, Low: 8, Close: 9 },
    { High: 11, Low: 9, Close: 10 },
    { High: 12, Low: 10, Close: 11 },
    { High: 13, Low: 11, Close: 12 }
];
assert.deepStrictEqual(
    Array.from(page.calculateStochastic(stochasticBars, 3)),
    [null, null, 75, 75]
);
assert.deepStrictEqual(
    Array.from(page.calculateStochastic([
        { High: 10, Low: 9, Close: 9 },
        { High: 10, Low: 9, Close: 10 },
        { High: 10, Low: 10, Close: 10 }
    ], 1)),
    [0, 100, 0]
);

// ADX stays inside 0..100 and reaches 100 on a clean one-way trend.
const trend = Array.from({ length: 30 }, function (_, index) {
    return { High: 10 + index, Low: 8 + index, Close: 9 + index };
});
const adx = Array.from(page.calculateADX(trend, 14));
assert.strictEqual(adx.length, 29, 'ADX consumes one row for the first change');
assert.ok(adx.every(function (value) {
    return value === null || (value >= 0 && value <= 100);
}));
closeTo(adx[28], 100, 'trending ADX');
assert.deepStrictEqual(Array.from(page.calculateADX([], 14)), []);

// getKeyIndicator maps RSI readings onto its five threshold labels.
assert.ok(page.getKeyIndicator(bars([1, 2, 3])).indexOf('Insufficient data') !== -1);
const labels = [
    [rsiSeries(14, 0, 0), 'Overbought'],
    [rsiSeries(0, 14, 0), 'Oversold'],
    [rsiSeries(2, 1, 11), 'Strong'],
    [rsiSeries(1, 2, 11), 'Weak'],
    [rsiSeries(1, 1, 12), 'Neutral']
];
labels.forEach(function (entry) {
    const markup = page.getKeyIndicator(entry[0]);
    assert.ok(
        markup.indexOf(entry[1]) !== -1,
        'expected ' + entry[1] + ' in ' + markup
    );
});
"""


@unittest.skipUnless(shutil.which("node"), "node is required for app.js tests")
class TestAppIndicatorBehaviour(unittest.TestCase):
    """Run app.js so the indicator math and RSI thresholds execute offline."""

    def test_technical_indicators_in_node(self):
        with tempfile.TemporaryDirectory() as tmp_dir:
            script = Path(tmp_dir) / "app_indicators_node_test.js"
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
            "node app.js indicator tests failed:\n"
            + (result.stdout or "")
            + (result.stderr or ""),
        )


if __name__ == "__main__":
    unittest.main()
