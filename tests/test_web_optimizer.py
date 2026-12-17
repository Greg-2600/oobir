"""Execute the portfolio optimizer page's inline script in Node.

``web/optimizer.html`` owns the return, mean, covariance, and quadratic-form
math, the Monte Carlo weight generator, the optimal-portfolio selection, the
efficient-frontier chart, and the optimal and minimum-volatility renderers.
Until now the offline suite only checked that the page existed, so none of that
logic ever ran. These tests extract the inline script, load it in a small DOM
with stubbed fetch, canvas, and a fixed ``Math.random`` sequence, and assert the
calculations against hand-worked values. They use no network, no browser, and
no live market data.
"""

import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
PAGE = REPO_ROOT / "web" / "optimizer.html"

NODE_TEST = r"""
'use strict';

const fs = require('fs');
const vm = require('vm');
const assert = require('assert');

const html = fs.readFileSync(process.argv[2], 'utf8');
const match = html.match(/<script>\s*([\s\S]*?)\s*<\/script>/);
assert(match, 'optimizer.html should contain an inline script');

function makeContext() {
    const calls = { fillText: [], fillRect: 0, stroke: 0, arc: 0 };
    return {
        calls: calls,
        scale: function () {},
        setLineDash: function () {},
        clearRect: function () {},
        beginPath: function () {},
        moveTo: function () {},
        lineTo: function () {},
        closePath: function () {},
        save: function () {},
        restore: function () {},
        translate: function () {},
        rotate: function () {},
        fill: function () {},
        stroke: function () { calls.stroke += 1; },
        fillRect: function () { calls.fillRect += 1; },
        fillText: function (value) { calls.fillText.push(String(value)); },
        arc: function () { calls.arc += 1; },
        set fillStyle(value) {},
        set strokeStyle(value) {},
        set lineWidth(value) {},
        set font(value) {},
        set textAlign(value) {}
    };
}

const nodes = new Map();
function node(id) {
    if (!nodes.has(id)) {
        const element = {
            id: id,
            innerHTML: '',
            textContent: '',
            value: '',
            style: {},
            disabled: false,
            width: 0,
            height: 0,
            offsetWidth: 640,
            offsetHeight: 480,
            listeners: {},
            addEventListener: function (name, handler) {
                if (!this.listeners[name]) this.listeners[name] = [];
                this.listeners[name].push(handler);
            },
            getContext: function () {
                if (!this._context) this._context = makeContext();
                return this._context;
            }
        };
        nodes.set(id, element);
    }
    return nodes.get(id);
}

const buttons = [node('optimize-btn'), node('optimize-btn-sidebar')];

function response(body, status) {
    status = status === undefined ? 200 : status;
    return {
        ok: status >= 200 && status < 300,
        status: status,
        json: function () { return Promise.resolve(body); }
    };
}

function rows(count, start) {
    start = start === undefined ? 100 : start;
    const result = [];
    for (let i = 0; i < count; i += 1) {
        result.push({ Date: '2026-01-' + String((i % 28) + 1).padStart(2, '0'), Close: start + i * 0.5 });
    }
    return result;
}

// A fixed sequence keeps the Monte Carlo weights and therefore the frontier
// and optimal portfolio deterministic.
const randomSequence = [0.1, 0.2, 0.3, 0.4, 0.5, 0.6, 0.7, 0.8, 0.9, 1.0];
const mathStub = Object.create(Math);
mathStub.random = function () {
    const next = randomSequence.shift();
    randomSequence.push(next);
    return next;
};

const sandbox = {
    console: console,
    // The page adds a resize listener only; fire it by hand in the tests.
    window: {
        OOBIR_API_BASE: 'http://api.test',
        location: { origin: 'http://example.test' },
        devicePixelRatio: 1,
        addEventListener: function (name, handler) {
            if (name === 'resize') sandbox.__resize = handler;
        }
    },
    document: {
        getElementById: node,
        querySelectorAll: function (selector) {
            assert.strictEqual(selector, '.btn-optimize');
            return buttons;
        }
    },
    fetch: function () {
        return Promise.reject(new Error('fetch was not stubbed'));
    }
};
sandbox.Math = mathStub;
vm.createContext(sandbox);
vm.runInContext(match[1], sandbox, { filename: 'optimizer.html' });

const page = sandbox;
// Top-level const bindings stay in the script's lexical scope, so read the
// live state object through the context instead of the sandbox properties.
const state = vm.runInContext('state', sandbox);

function closeTo(actual, expected, label) {
    assert.ok(
        Math.abs(actual - expected) < 1e-9,
        label + ': ' + actual + ' != ' + expected
    );
}

function stubPrices(byTicker) {
    const requested = [];
    sandbox.fetch = function (url) {
        requested.push(url);
        const ticker = url.split('/api/price-history/')[1].split('?')[0];
        const spec = byTicker[ticker];
        if (spec && spec.status) return Promise.resolve(response({}, spec.status));
        return Promise.resolve(response({ data: rows(spec.count) }));
    };
    return requested;
}

(async function main() {
    assert.strictEqual(
        page.escapeHtml('<b>"A&B\'</b>'),
        '&lt;b&gt;&quot;A&amp;B&#39;&lt;/b&gt;'
    );

    // Returns are one value shorter than each close series.
    assert.strictEqual(page.computeReturns([]).length, 0);
    assert.strictEqual(page.computeReturns([{ closes: [] }]).length, 0);
    const returns = page.computeReturns([{ closes: [100, 110, 99] }]);
    assert.strictEqual(returns.length, 1);
    closeTo(returns[0][0], 0.1, 'first return');
    closeTo(returns[0][1], -0.1, 'second return');

    // Mean returns average each row of the return matrix.
    const means = page.computeMeanReturns([[0.1, 0.2], [-0.1, -0.2]]);
    closeTo(means[0], 0.15, 'mean 1');
    closeTo(means[1], -0.15, 'mean 2');

    // The covariance matrix uses the sample denominator and mirrors values.
    const cov = page.computeCovMatrix([[0.1, 0.2], [0.2, 0.4]]);
    assert.strictEqual(cov.length, 2);
    closeTo(cov[0][0], 0.005, 'variance 1');
    closeTo(cov[0][1], 0.01, 'covariance 12');
    closeTo(cov[1][0], 0.01, 'covariance is symmetric');
    closeTo(cov[1][1], 0.02, 'variance 2');
    assert.strictEqual(page.computeCovMatrix([]).length, 0);

    // The quadratic form is w^T A w.
    closeTo(
        page.matrixQuadForm([0.5, 0.5], [[0.005, 0.01], [0.01, 0.02]]),
        0.01125,
        'quadratic form'
    );

    // Random weights are positive and sum to one.
    const weights = page.randomWeights(4);
    assert.strictEqual(weights.length, 4);
    closeTo(weights.reduce(function (a, b) { return a + b; }, 0), 1, 'weights sum');

    // Monte Carlo portfolios carry weight, return, volatility, and Sharpe.
    const portfolios = page.runMonteCarlo([0.1, 0.2], [[0.04, 0.01], [0.01, 0.09]], 0.02, 7);
    assert.strictEqual(portfolios.length, 7);
    portfolios.forEach(function (portfolio) {
        closeTo(portfolio.weights.reduce(function (a, b) { return a + b; }, 0), 1, 'portfolio weights');
        closeTo(portfolio.return, portfolio.weights[0] * 0.1 + portfolio.weights[1] * 0.2, 'portfolio return');
        assert.ok(portfolio.vol >= 0, 'volatility is non-negative');
        const expectedSharpe = portfolio.vol > 0 ? (portfolio.return - 0.02) / portfolio.vol : 0;
        closeTo(portfolio.sharpe, expectedSharpe, 'portfolio Sharpe');
    });
    const zeroVol = page.runMonteCarlo([0.1], [[0]], 0.02, 1)[0];
    assert.strictEqual(zeroVol.sharpe, 0, 'zero volatility keeps Sharpe at zero');

    // findOptimal follows the requested target, defaulting to Sharpe.
    const candidates = [
        { weights: [1], return: 0.05, vol: 0.20, sharpe: 0.15 },
        { weights: [1], return: 0.10, vol: 0.40, sharpe: 0.20 },
        { weights: [1], return: 0.08, vol: 0.10, sharpe: 0.60 }
    ];
    assert.strictEqual(page.findOptimal(candidates, 'minvol', 0.02).vol, 0.10);
    assert.strictEqual(page.findOptimal(candidates, 'maxreturn', 0.02).return, 0.10);
    assert.strictEqual(page.findOptimal(candidates, 'sharpe', 0.02).sharpe, 0.60);
    assert.strictEqual(page.findOptimal(candidates, 'other', 0.02).sharpe, 0.60);

    // fetchAllPrices trims every series to the shortest and uses the API base.
    const requested = stubPrices({ AAA: { count: 35 }, BBB: { count: 30 }, CCC: { count: 32 } });
    const prices = await page.fetchAllPrices(['AAA', 'BBB', 'CCC'], '2026-01-01', '2026-03-01');
    assert.strictEqual(
        Array.from(prices, function (p) { return p.ticker; }).join(','),
        'AAA,BBB,CCC'
    );
    prices.forEach(function (p) {
        assert.strictEqual(p.closes.length, 30, 'series trimmed to the shortest');
    });
    assert.deepStrictEqual(requested, [
        'http://api.test/api/price-history/AAA?start=2026-01-01&end=2026-03-01',
        'http://api.test/api/price-history/BBB?start=2026-01-01&end=2026-03-01',
        'http://api.test/api/price-history/CCC?start=2026-01-01&end=2026-03-01'
    ]);

    // A failed response and a short series both surface a useful error.
    stubPrices({ AAA: { status: 503 }, BBB: { count: 40 } });
    await assert.rejects(
        page.fetchAllPrices(['AAA', 'BBB'], '2026-01-01', '2026-03-01'),
        /Failed to fetch AAA/
    );
    stubPrices({ AAA: { count: 10 }, BBB: { count: 40 } });
    await assert.rejects(
        page.fetchAllPrices(['AAA', 'BBB'], '2026-01-01', '2026-03-01'),
        /Insufficient data for AAA/
    );

    // Fewer than three tickers is rejected before any request.
    let calls = 0;
    sandbox.fetch = function () { calls += 1; return Promise.resolve(response({ data: rows(40) })); };
    node('opt-tickers').value = 'AAPL, MSFT';
    await page.runOptimization();
    assert.strictEqual(calls, 0, 'no request for too few tickers');
    assert.strictEqual(node('opt-error').style.display, 'block');
    assert.ok(
        node('opt-error').textContent.indexOf('Need at least 3 tickers') !== -1,
        'too few tickers is reported'
    );

    // A successful run renders the frontier, the optimal card, and metrics.
    node('opt-tickers').value = ' aapl, msft , googl,';
    node('opt-start').value = '2026-01-01';
    node('opt-end').value = '2026-03-01';
    node('opt-rf').value = '0.02';
    node('opt-target').value = 'sharpe';
    node('opt-portfolios').value = '25';
    stubPrices({ AAPL: { count: 40 }, MSFT: { count: 40 }, GOOGL: { count: 40 } });
    await page.runOptimization();

    assert.strictEqual(
        Array.from(state.tickers).join(','),
        'AAPL,MSFT,GOOGL',
        'tickers are normalised'
    );
    assert.strictEqual(state.portfolios.length, 25);
    closeTo(state.rf, 0.02, 'risk-free rate');
    assert.strictEqual(node('opt-loading').style.display, 'none');
    assert.strictEqual(node('opt-empty').style.display, 'none');
    assert.strictEqual(node('opt-results').style.display, 'block');
    assert.strictEqual(node('minvol-card').style.display, 'none', 'Sharpe target hides min vol');
    assert.ok(node('frontier-info').textContent.indexOf('25 portfolios') !== -1);
    assert.ok(node('frontier-info').textContent.indexOf('Target: sharpe') !== -1);
    assert.ok(node('optimal-weights').innerHTML.indexOf('weight-row') !== -1);
    assert.ok(node('optimal-weights').innerHTML.indexOf('AAPL') !== -1);
    assert.ok(node('optimal-metrics').innerHTML.indexOf('Expected Return') !== -1);
    assert.ok(node('optimal-metrics').innerHTML.indexOf('Sharpe Ratio') !== -1);
    assert.ok(node('optimal-metrics').innerHTML.indexOf('rf=2.0%') !== -1);
    assert.ok(node('frontier-canvas').getContext().calls.fillText.length > 0, 'frontier labels');
    assert.ok(node('frontier-canvas').getContext().calls.arc > 0, 'optimal and min vol markers');
    assert.strictEqual(node('frontier-canvas').width, 640, 'canvas scaled by DPR');
    assert.strictEqual(node('frontier-canvas').height, 480);
    assert.deepStrictEqual(buttons.map(function (b) { return b.disabled; }), [false, false]);

    // A non-Sharpe target shows the minimum-volatility card.
    node('opt-target').value = 'minvol';
    await page.runOptimization();
    assert.strictEqual(node('minvol-card').style.display, 'block');
    assert.ok(node('minvol-weights').innerHTML.indexOf('weight-row') !== -1);
    assert.ok(node('minvol-metrics').innerHTML.indexOf('Assets') !== -1);
    const minVolShare = state.minvol.weights.reduce(function (a, b) { return a + b; }, 0);
    closeTo(minVolShare, 1, 'min vol weights sum');

    // Quote-bearing tickers are escaped in both weight renderers.
    const originalTickers = Array.from(state.tickers);
    state.tickers = ['A"<b>', 'MSFT', 'GOOGL'];
    page.renderOptimalPortfolio();
    const escapedWeights = node('optimal-weights').innerHTML;
    assert.ok(escapedWeights.indexOf('A&quot;&lt;b&gt;') !== -1, escapedWeights);
    assert.strictEqual(escapedWeights.indexOf('<b>'), -1, escapedWeights);
    page.renderMinVolPortfolio();
    const escapedMinVol = node('minvol-weights').innerHTML;
    assert.ok(escapedMinVol.indexOf('A&quot;&lt;b&gt;') !== -1, escapedMinVol);
    assert.strictEqual(escapedMinVol.indexOf('<b>'), -1, escapedMinVol);
    state.tickers = originalTickers;

    // Failure restores the buttons and shows the error instead of results.
    sandbox.fetch = function () { return Promise.reject(new Error('network down')); };
    await page.runOptimization();
    assert.strictEqual(node('opt-loading').style.display, 'none');
    assert.strictEqual(node('opt-error').style.display, 'block');
    assert.ok(node('opt-error').textContent.indexOf('network down') !== -1);
    assert.strictEqual(node('opt-results').style.display, 'none');
    assert.deepStrictEqual(buttons.map(function (b) { return b.disabled; }), [false, false]);

    // resize redraws only after a successful run.
    const before = node('frontier-canvas').getContext().calls.fillText.length;
    sandbox.__resize();
    assert.ok(
        node('frontier-canvas').getContext().calls.fillText.length > before,
        'resize redraws the frontier'
    );

    process.stdout.write('optimizer node tests passed\n');
})().catch(function (error) {
    console.error(error);
    process.exit(1);
});
"""


@unittest.skipUnless(shutil.which("node"), "node is required for optimizer tests")
class TestOptimizerBehaviour(unittest.TestCase):
    """Run the page script so its math, renderers, and request flow execute."""

    def test_inline_script_in_node(self):
        page_source = PAGE.read_text(encoding="utf-8")
        self.assertRegex(
            page_source,
            r"<script>\s*[\s\S]*?runMonteCarlo[\s\S]*?</script>",
            "the page should keep its inline optimizer script",
        )

        with tempfile.TemporaryDirectory() as tmp_dir:
            script = Path(tmp_dir) / "optimizer_node_test.js"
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
            "node optimizer tests failed:\n"
            + (result.stdout or "")
            + (result.stderr or ""),
        )


if __name__ == "__main__":
    unittest.main()
