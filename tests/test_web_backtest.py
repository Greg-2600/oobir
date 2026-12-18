"""Execute the backtest page's inline script in Node.

``web/backtest.html`` owns the indicator helpers, the entry and exit
conditions, the backtest engine, the Monte Carlo bootstrap, and the metric
calculations. Until now the offline suite only checked that the page existed,
so none of that logic ever ran. These tests extract the inline script, load it
in a small DOM, and assert the calculations against hand-worked values. They
use no network and no browser.
"""

import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
PAGE = REPO_ROOT / "web" / "backtest.html"

NODE_TEST = r"""
'use strict';

const fs = require('fs');
const vm = require('vm');
const assert = require('assert');

const html = fs.readFileSync(process.argv[2], 'utf8');
const match = html.match(/<script>\s*([\s\S]*?)\s*<\/script>/);
assert.ok(match, 'backtest.html should contain an inline script');

const nodes = new Map();
function node(id) {
    if (!nodes.has(id)) {
        nodes.set(id, {
            id: id,
            value: '',
            style: {},
            innerHTML: '',
            textContent: '',
            listeners: {},
            addEventListener: function (name, handler) {
                if (!this.listeners[name]) this.listeners[name] = [];
                this.listeners[name].push(handler);
            },
            querySelector: function () {
                return { textContent: '' };
            }
        });
    }
    return nodes.get(id);
}

const documentAttributes = {};
const storage = {};
const sandbox = {
    console: console,
    document: {
        getElementById: node,
        documentElement: {
            setAttribute: function (name, value) {
                documentAttributes[name] = String(value);
            }
        },
        addEventListener: function () {}
    },
    window: {
        OOBIR_API_BASE: '',
        location: {
            origin: 'http://example.test',
            pathname: '/backtest.html'
        },
        matchMedia: function () {
            return { matches: false };
        },
        addEventListener: function () {}
    },
    localStorage: {
        getItem: function (key) {
            return Object.prototype.hasOwnProperty.call(storage, key)
                ? storage[key]
                : null;
        },
        setItem: function (key, value) {
            storage[key] = String(value);
        }
    }
};
vm.createContext(sandbox);
vm.runInContext(match[1], sandbox, { filename: 'backtest.html' });

const page = sandbox;

function closeTo(actual, expected, label) {
    assert.ok(
        Math.abs(actual - expected) < 1e-9,
        label + ': ' + actual + ' != ' + expected
    );
}

function setConditions(conditions) {
    vm.runInContext(
        'conditions = ' + JSON.stringify(conditions) + ';',
        sandbox
    );
}

function conditionCount() {
    return vm.runInContext('conditions.length', sandbox);
}

// ─── Indicators ──────────────────────────────────────────────────────────────

assert.deepStrictEqual(
    Array.from(page.calcRSI([1, 2, 3, 4, 5, 6], 2)),
    [null, null, 100, 100, 100, 100],
    'an unbroken rise pins RSI at 100 after the warm-up'
);
assert.deepStrictEqual(
    Array.from(page.calcRSI([6, 5, 4, 3, 2, 1], 2)),
    [null, null, 0, 0, 0, 0],
    'an unbroken fall pins RSI at 0 after the warm-up'
);

const mixedRsi = Array.from(page.calcRSI([10, 11, 10.5, 11.5], 2));
assert.strictEqual(mixedRsi[0], null);
assert.strictEqual(mixedRsi[1], null);
closeTo(mixedRsi[2], 100 - 100 / (1 + 0.5 / 0.25), 'first mixed RSI');
closeTo(mixedRsi[3], 40, 'Wilder-smoothed mixed RSI');

assert.deepStrictEqual(
    Array.from(page.calcRSI([1, 2, 3], 14)),
    [null, null, null],
    'a series shorter than the period stays null'
);

assert.deepStrictEqual(
    Array.from(page.calcSMA([1, 2, 3, 4, 5], 3)),
    [null, null, 2, 3, 4],
    'SMA warms up with nulls'
);
assert.deepStrictEqual(
    Array.from(page.calcEMA([1, 2, 3, 4, 5], 3)),
    [null, null, 2, 3, 4],
    'EMA seeds on the first full window'
);

const closes = Array.from({ length: 40 }, function (_, index) {
    return 100 + index;
});
const macd = page.calcMACD(closes);
assert.strictEqual(macd.macd.length, 40);
assert.strictEqual(macd.macd[24], null, 'MACD needs the slow EMA first');
closeTo(macd.macd[25], 7, 'linear series MACD spread');
assert.strictEqual(macd.signal[32], null, 'signal needs nine MACD values');
closeTo(macd.signal[33], 7, 'signal aligns after its warm-up');
closeTo(macd.histogram[39], 0, 'a flat MACD line has no histogram');

const bollinger = Array.from(page.calcBollingerB([1, 2, 4, 1, 2], 5, 2));
assert.strictEqual(bollinger[3], null, 'Bollinger warms up with nulls');
closeTo(bollinger[4], 0.5, 'a value on the mean sits at %B 0.5');

assert.deepStrictEqual(
    Array.from(page.calcVolumeRatio([10, 10, 10, 20, 30], 3)),
    [null, null, 1, 1.5, 1.5],
    'volume ratio compares each bar with the average'
);

// ─── Conditions ──────────────────────────────────────────────────────────────

setConditions([]);
assert.strictEqual(
    page.checkConditions({ rsi: 40 }),
    false,
    'no conditions means no signal'
);

page.applyPreset('rsi_oversold');
assert.strictEqual(conditionCount(), 1);
assert.strictEqual(page.checkConditions({ rsi: 29 }), true);
assert.strictEqual(page.checkConditions({ rsi: 31 }), false);
assert.strictEqual(page.checkConditions({}), false, 'a missing value fails');

page.applyPreset('ma_cross_up');
assert.strictEqual(conditionCount(), 2);
assert.strictEqual(
    page.checkConditions({ price_vs_sma20: 1.1, price_vs_sma50: 1.2 }),
    true
);
assert.strictEqual(
    page.checkConditions({ price_vs_sma20: 0.9, price_vs_sma50: 1.2 }),
    false
);
const listMarkup = node('condition-list').innerHTML;
assert.ok(listMarkup.indexOf('AND') !== -1, 'conditions are joined with AND');
assert.ok(
    listMarkup.indexOf('removeCondition(0)') !== -1,
    'each condition keeps a remove control'
);

page.applyPreset('bollinger_bounce');
assert.strictEqual(page.checkConditions({ bb_percent: -0.5 }), true);
assert.strictEqual(page.checkConditions({ bb_percent: 0.5 }), false);

page.applyPreset('macd_bull');
assert.strictEqual(page.checkConditions({ macd_hist: 0.5 }), true);

setConditions([
    { indicator: 'macd_hist', op: '==', value: 1, label: 'MACD Hist' }
]);
assert.strictEqual(page.checkConditions({ macd_hist: 1.0005 }), true);
assert.strictEqual(page.checkConditions({ macd_hist: 1.002 }), false);

setConditions([
    { indicator: 'rsi', op: '<=', value: 30, label: 'RSI(14)' },
    { indicator: 'rsi', op: '>=', value: 20, label: 'RSI(14)' }
]);
assert.strictEqual(page.checkConditions({ rsi: 30 }), true);
assert.strictEqual(page.checkConditions({ rsi: 19 }), false);

page.applyPreset('unknown');
assert.strictEqual(conditionCount(), 0, 'an unknown preset clears the list');
assert.ok(
    node('condition-list').innerHTML.indexOf('No conditions') !== -1,
    'an empty list explains itself'
);

// ─── Engine ──────────────────────────────────────────────────────────────────

function engine(prices, options) {
    const config = {
        closes: prices,
        highs: prices,
        lows: prices,
        volumes: prices.map(function () { return 100; }),
        dates: prices.map(function (_, index) {
            return '2026-01-' + String(index + 1).padStart(2, '0');
        }),
        getVals: function () { return { rsi: 40 }; },
        capital: 10000,
        posSizePct: 1,
        stopLoss: 0,
        takeProfit: 0,
        trailStop: 0,
        flipOnOpposite: false,
        commission: 0,
        startIndex: 0
    };
    Object.keys(options || {}).forEach(function (key) {
        config[key] = options[key];
    });
    return page.runEngine(config);
}

setConditions([
    { indicator: 'rsi', op: '<', value: 50, label: 'RSI(14)' }
]);
const entryThenExit = {
    0: { rsi: 40 },
    1: { rsi: 40 },
    2: { rsi: 60 },
    3: { rsi: 60 }
};

const roundTrip = engine([100, 90, 110, 110], {
    flipOnOpposite: true,
    getVals: function (index) {
        return entryThenExit[index] || { rsi: 60 };
    }
});
const roundTripExits = roundTrip.trades.filter(function (trade) {
    return trade.type === 'exit';
});
assert.strictEqual(roundTripExits.length, 1);
assert.strictEqual(roundTripExits[0].exitDate, '2026-01-03');
assert.strictEqual(roundTripExits[0].shares, 100);
assert.strictEqual(
    roundTripExits[0].pnl,
    1000,
    'realized pnl runs from the entry price, not the previous bar'
);
assert.strictEqual(roundTripExits[0].pnlPct, 10);
assert.strictEqual(roundTrip.finalEquity, 11000);

const withCommission = engine([100, 90, 110, 110], {
    flipOnOpposite: true,
    commission: 5,
    getVals: function (index) {
        return entryThenExit[index] || { rsi: 60 };
    }
});
const commissionExit = withCommission.trades.filter(function (trade) {
    return trade.type === 'exit';
})[0];
assert.strictEqual(
    commissionExit.pnl,
    990,
    'both sides of the round trip pay the flat commission'
);
assert.strictEqual(withCommission.finalEquity, 10990);

const stopped = engine([100, 80], { stopLoss: 0.1 });
const stopExit = stopped.trades.filter(function (trade) {
    return trade.type === 'exit';
})[0];
assert.strictEqual(stopExit.exitDate, '2026-01-02');
assert.strictEqual(stopExit.pnl, -2000);
assert.strictEqual(stopExit.pnlPct, -20);

const tookProfit = engine([100, 120], { takeProfit: 0.1 });
const profitExit = tookProfit.trades.filter(function (trade) {
    return trade.type === 'exit';
})[0];
assert.strictEqual(profitExit.exitDate, '2026-01-02');
assert.strictEqual(profitExit.pnl, 2000);
assert.strictEqual(profitExit.pnlPct, 20);

const trailed = engine([100, 110, 80], { trailStop: 0.2 });
const trailExit = trailed.trades.filter(function (trade) {
    return trade.type === 'exit';
})[0];
assert.strictEqual(trailExit.exitDate, '2026-01-03');
assert.strictEqual(trailExit.pnl, -2000);

const stillOpen = engine([100, 105]);
assert.strictEqual(
    stillOpen.trades.filter(function (trade) {
        return trade.type === 'exit';
    }).length,
    0
);
assert.strictEqual(stillOpen.trades[0].holdPnl, 500);
assert.strictEqual(stillOpen.trades[0].holdPnlPct, 5);
assert.strictEqual(stillOpen.finalEquity, 10500);

page.renderTradeLog(roundTrip.trades);
assert.ok(
    node('trade-tbody').innerHTML.indexOf('+$1000.00') !== -1,
    'the trade log shows the realized pnl'
);
assert.strictEqual(node('trade-count-label').textContent, '1 closed trades');

assert.strictEqual(
    page.escapeHtml('<b>"A&B\'</b>'),
    '&lt;b&gt;&quot;A&amp;B&#39;&lt;/b&gt;'
);
page.renderTradeLog([
    { type: 'exit', exitDate: '<b>"A&\'>', exitPrice: 110, shares: 10, pnl: 100, pnlPct: 10 }
]);
const quotedTradeHtml = node('trade-tbody').innerHTML;
assert.ok(quotedTradeHtml.indexOf('&lt;b&gt;&quot;A&amp;&#39;&gt;') !== -1, quotedTradeHtml);
assert.strictEqual(quotedTradeHtml.indexOf('<b>'), -1, quotedTradeHtml);

vm.runInContext(
    'stratResults = ' + JSON.stringify([{
        ticker: '<b>"A&B\'</b>',
        initialCapital: 1000,
        finalEquity: 1100,
        equityCurve: [{ equity: 1000 }, { equity: 1100 }],
        trades: [{ type: 'exit', pnl: 100, pnlPct: 10 }]
    }]) + ';',
    sandbox
);
page.renderStrategyCompare();
const compareHtml = node('strat-compare').innerHTML;
assert.ok(compareHtml.indexOf('&lt;b&gt;&quot;A&amp;B&#39;&lt;/b&gt;') !== -1, compareHtml);
assert.strictEqual(compareHtml.indexOf('<b>'), -1, compareHtml);
vm.runInContext('stratResults = [];', sandbox);

setConditions([]);
const idle = engine([100, 100]);
assert.deepStrictEqual(Array.from(idle.trades), []);
assert.strictEqual(idle.finalEquity, 10000);

// ─── Monte Carlo ─────────────────────────────────────────────────────────────

function seedRandom(seed) {
    vm.runInContext(
        'Math.random = (function () {' +
            'var state = ' + seed + ';' +
            'return function () {' +
            'state = (1103515245 * state + 12345) % 2147483648;' +
            'return state / 2147483648;' +
            '};' +
        '})();',
        sandbox
    );
}

const monteCarloInput = {
    initialCapital: 1000,
    trades: [
        { type: 'entry' },
        { type: 'exit', pnlPct: 10 },
        { type: 'exit', pnlPct: -5 },
        { type: 'exit', pnlPct: 20 }
    ]
};

seedRandom(7);
const firstRuns = Array.from(page.runMonteCarlo(monteCarloInput, 5).runs);
seedRandom(7);
const secondRuns = Array.from(page.runMonteCarlo(monteCarloInput, 5).runs);
assert.deepStrictEqual(firstRuns, secondRuns, 'a fixed seed replays a run');

const monteCarlo = page.runMonteCarlo(monteCarloInput, 5);
assert.strictEqual(monteCarlo.runs.length, 5);
assert.strictEqual(monteCarlo.initial, 1000);
const sortedRuns = Array.from(monteCarlo.runs).slice().sort(function (a, b) {
    return a - b;
});
assert.deepStrictEqual(Array.from(monteCarlo.runs), sortedRuns);
assert.strictEqual(monteCarlo.pct5, monteCarlo.runs[0]);
assert.strictEqual(monteCarlo.pct95, monteCarlo.runs[4]);
assert.ok(monteCarlo.pct5 <= monteCarlo.pct25);
assert.ok(monteCarlo.pct25 <= monteCarlo.pct50);
assert.ok(monteCarlo.pct50 <= monteCarlo.pct75);
assert.ok(monteCarlo.pct75 <= monteCarlo.pct95);

assert.strictEqual(
    page.runMonteCarlo(
        { initialCapital: 1000, trades: [{ type: 'entry' }] },
        5
    ),
    null,
    'a run without closed trades has no distribution'
);

// ─── Metrics ─────────────────────────────────────────────────────────────────

const metrics = page.calcMetrics({
    initialCapital: 1000,
    finalEquity: 1200,
    equityCurve: [
        { equity: 1000 },
        { equity: 1100 },
        { equity: 900 },
        { equity: 1200 }
    ],
    trades: [
        { type: 'entry' },
        { type: 'exit', pnl: 100, pnlPct: 10 },
        { type: 'exit', pnl: -200, pnlPct: -10 },
        { type: 'exit', pnl: 50, pnlPct: 5 }
    ]
});
closeTo(metrics.totalReturn, 0.2, 'total return');
assert.strictEqual(metrics.pnl, 200);
assert.strictEqual(metrics.numTrades, 3);
assert.strictEqual(metrics.numWins, 2);
closeTo(metrics.winRate, 2 / 3, 'win rate');
closeTo(metrics.avgRet, 5 / 3, 'average trade return');
closeTo(metrics.profitFactor, 0.75, 'profit factor');
closeTo(metrics.maxDD, -2 / 11, 'max drawdown');
assert.ok(Number.isFinite(metrics.sharpe));
assert.ok(Number.isFinite(metrics.cagr));

const allWins = page.calcMetrics({
    initialCapital: 1000,
    finalEquity: 1100,
    equityCurve: [{ equity: 1000 }, { equity: 1100 }],
    trades: [{ type: 'exit', pnl: 100, pnlPct: 10 }]
});
assert.strictEqual(allWins.profitFactor, Infinity);

const noTrades = page.calcMetrics({
    initialCapital: 1000,
    finalEquity: 1000,
    equityCurve: [{ equity: 1000 }],
    trades: []
});
assert.strictEqual(noTrades.numTrades, 0);
assert.strictEqual(noTrades.winRate, 0);
assert.strictEqual(noTrades.profitFactor, 0);
assert.strictEqual(noTrades.sharpe, 0);

// Blocked storage and missing matchMedia fall back to light without throwing.
function bootBlockedTheme(options) {
    options = options || {};
    const blocked = Object.assign({}, sandbox, {
        localStorage: {
            getItem: function () { throw new Error('storage blocked'); },
            setItem: function () { throw new Error('storage blocked'); }
        },
        window: Object.assign({}, sandbox.window, {
            matchMedia: options.matchMedia === false ? undefined : function () {
                return { matches: Boolean(options.prefersDark) };
            }
        }),
        fetch: function () { return new Promise(function () {}); }
    });
    vm.createContext(blocked);
    vm.runInContext(match[1], blocked, { filename: 'backtest.html' });
}

delete documentAttributes['data-theme'];
bootBlockedTheme({ matchMedia: false });
assert.strictEqual(documentAttributes['data-theme'], 'light');
assert.strictEqual(node('theme-toggle').textContent, '🌙');
const blockedThemeHandlers = node('theme-toggle').listeners.click;
blockedThemeHandlers[blockedThemeHandlers.length - 1]();
assert.strictEqual(documentAttributes['data-theme'], 'dark');
assert.strictEqual(node('theme-toggle').textContent, '☀️');

bootBlockedTheme({ prefersDark: true });
assert.strictEqual(documentAttributes['data-theme'], 'dark');
assert.strictEqual(node('theme-toggle').textContent, '☀️');
"""


@unittest.skipUnless(shutil.which("node"), "node is required for backtest tests")
class TestBacktestBehaviour(unittest.TestCase):
    """Run the backtest inline script so its math and engine execute offline."""

    def test_backtest_page_in_node(self):
        with tempfile.TemporaryDirectory() as tmp_dir:
            script = Path(tmp_dir) / "backtest_node_test.js"
            script.write_text(NODE_TEST, encoding="utf-8")
            result = subprocess.run(
                [shutil.which("node"), str(script), str(PAGE)],
                cwd=REPO_ROOT,
                capture_output=True,
                text=True,
                check=False,
            )

        self.assertEqual(
            result.returncode,
            0,
            "node backtest.html tests failed:\n"
            + (result.stdout or "")
            + (result.stderr or ""),
        )


class TestBacktestPageContract(unittest.TestCase):
    """The page must load the shared API base before its inline script."""

    def test_page_loads_config_before_inline_script(self):
        html = PAGE.read_text(encoding="utf-8")
        config = '<script src="config.js"></script>'
        inline = "<script>\n"
        self.assertIn(config, html)
        self.assertIn(inline, html)
        self.assertLess(html.index(config), html.index(inline))


if __name__ == "__main__":
    unittest.main()
