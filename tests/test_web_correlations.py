"""Execute the Stock Twins page's inline script in Node.

``web/correlations.html`` owns the Pearson correlation math, price
normalisation, the sparkline builder, the pair renderer, the sector filter,
the modal, and the fetch fallbacks. The rest of the offline suite only checks
that the page and its nav link exist, so none of that logic ran. These tests
extract the inline script, load it in a small deterministic DOM with stubbed
fetch, and assert the rendered output. They use no network and no browser.
"""

import os
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
PAGE = REPO_ROOT / "web" / "correlations.html"

NODE_TEST = r"""
'use strict';

const fs = require('fs');
const vm = require('vm');
const assert = require('assert');

const html = fs.readFileSync(process.argv[2], 'utf8');
const match = html.match(/<script>\s*([\s\S]*?)\s*<\/script>/);
assert(match, 'correlations.html should contain an inline script');

function makeContext() {
    const calls = {
        clearRect: 0,
        stroke: 0,
        fill: 0,
        arc: 0,
        fillText: []
    };
    return {
        calls: calls,
        clearRect: function () { calls.clearRect += 1; },
        beginPath: function () {},
        moveTo: function () {},
        lineTo: function () {},
        stroke: function () { calls.stroke += 1; },
        setLineDash: function () {},
        arc: function () { calls.arc += 1; },
        fill: function () { calls.fill += 1; },
        fillText: function (value) { calls.fillText.push(String(value)); },
        save: function () {},
        restore: function () {},
        translate: function () {},
        rotate: function () {},
        set fillStyle(value) {},
        set strokeStyle(value) {},
        set lineWidth(value) {},
        set font(value) {},
        set textAlign(value) {}
    };
}

const nodes = new Map();
function makeNode(id) {
    const listeners = {};
    return {
        id: id || '',
        innerHTML: '',
        textContent: '',
        value: '',
        style: {},
        width: 0,
        height: 0,
        offsetWidth: 320,
        offsetHeight: 140,
        listeners: listeners,
        classList: {
            _classes: new Set(),
            add: function (name) { this._classes.add(name); },
            remove: function (name) { this._classes.delete(name); },
            contains: function (name) { return this._classes.has(name); }
        },
        addEventListener: function (name, handler) {
            if (!listeners[name]) listeners[name] = [];
            listeners[name].push(handler);
        },
        getContext: function () {
            if (!this._context) this._context = makeContext();
            return this._context;
        }
    };
}

function node(id) {
    if (!nodes.has(id)) nodes.set(id, makeNode(id));
    return nodes.get(id);
}

['twin-grid', 'inverse-grid', 'sector-filter', 'pair-modal', 'modal-title',
 'modal-sub', 'modal-metrics', 'modal-why', 'theme-toggle',
 'scatter-canvas'].forEach(node);

const periodButtons = [30, 60, 90, 180].map(function (days) {
    const button = makeNode('');
    button.textContent = days + ' Days';
    button.classList.add('period-btn');
    if (days === 30) button.classList.add('active');
    return button;
});

const documentElement = { attributes: {} };
const localStorageValues = new Map();
const documentStub = {
    documentElement: {
        setAttribute: function (name, value) {
            documentElement.attributes[name] = value;
        },
        getAttribute: function (name) {
            return Object.prototype.hasOwnProperty.call(documentElement.attributes, name)
                ? documentElement.attributes[name]
                : null;
        }
    },
    getElementById: node,
    querySelectorAll: function (selector) {
        assert.strictEqual(selector, '.period-btn');
        return periodButtons;
    }
};

const sandbox = {
    console: console,
    document: documentStub,
    localStorage: {
        getItem: function (key) {
            return localStorageValues.has(key) ? localStorageValues.get(key) : null;
        },
        setItem: function (key, value) {
            localStorageValues.set(key, value);
        }
    },
    window: {
        OOBIR_API_BASE: '',
        location: { origin: 'http://example.test' },
        matchMedia: function () {
            return { matches: false };
        }
    },
    // The initial load must not settle and overwrite the grids between tests.
    fetch: function () { return new Promise(function () {}); }
};
vm.createContext(sandbox);
vm.runInContext(match[1], sandbox, { filename: 'correlations.html' });

const page = sandbox;

function evalPage(code) {
    return vm.runInContext(code, sandbox);
}

function closeTo(actual, expected, label) {
    assert.ok(
        Math.abs(actual - expected) < 1e-9,
        label + ': ' + actual + ' != ' + expected
    );
}

function response(body, status) {
    status = status === undefined ? 200 : status;
    return {
        ok: status >= 200 && status < 300,
        status: status,
        json: function () { return Promise.resolve(body); }
    };
}

function closeSeries(closes) {
    return closes.map(function (close) { return { Close: close }; });
}

function installSeries(series, requested) {
    sandbox.fetch = function (url) {
        if (requested) requested.push(url);
        const ticker = url.split('/api/price-history/')[1].split('?')[0];
        const closes = series[ticker] || [];
        return Promise.resolve(response({ data: closeSeries(closes) }));
    };
}

function countCards(html, type) {
    return (html.match(new RegExp('class="pair-card ' + type + '"', 'g')) || []).length;
}

// 24 rising closes and 24 falling closes give exact +1 and -1 pairs.
const RISING = Array.from({ length: 24 }, function (_, index) {
    return 100 + index;
});
const FALLING = Array.from({ length: 24 }, function (_, index) {
    return 200 - index;
});
const SERIES = { AAPL: RISING, MSFT: RISING, XOM: FALLING, SLB: FALLING };

(async function main() {
    // The page starts in the loading state before any request resolves.
    assert.ok(node('twin-grid').innerHTML.indexOf('Fetching price data...') !== -1);
    assert.ok(node('inverse-grid').innerHTML.indexOf('Fetching price data...') !== -1);

    // Pearson correlation: +1 for an identical series, -1 for an inverted one,
    // 0 below ten observations, and 0 when one side is constant.
    const TWELVE = Array.from({ length: 12 }, function (_, index) {
        return index + 1;
    });
    closeTo(page.pearsonCorrelation(TWELVE, TWELVE), 1, 'identical');
    closeTo(
        page.pearsonCorrelation(TWELVE, TWELVE.map(function (v) { return -v; })),
        -1,
        'inverted'
    );
    assert.strictEqual(
        page.pearsonCorrelation(TWELVE.slice(0, 9), TWELVE.slice(0, 9)),
        0,
        'fewer than ten observations'
    );
    assert.strictEqual(
        page.pearsonCorrelation(new Array(12).fill(5), TWELVE),
        0,
        'constant series'
    );

    // Normalisation is relative to the first close and rejects short input.
    assert.strictEqual(page.normalizePrices(null), null);
    assert.strictEqual(page.normalizePrices([]), null);
    assert.strictEqual(page.normalizePrices([100]), null);
    const normalized = page.normalizePrices([100, 110, 90]);
    closeTo(normalized[0], 0, 'normalized first');
    closeTo(normalized[1], 0.1, 'normalized up');
    closeTo(normalized[2], -0.1, 'normalized down');

    // The sparkline builder draws one bar per point, clamps the smallest bar
    // to three pixels, and refuses fewer than five points.
    assert.strictEqual(page.buildSparkline(null, '#000'), '');
    assert.strictEqual(page.buildSparkline([0, 1, 2, 3], '#000'), '');
    const spark = page.buildSparkline([0, 0.5, 1, 0.25, 0.75], '#10b981');
    assert.strictEqual((spark.match(/<div style="flex:1;/g) || []).length, 5);
    assert.ok(spark.indexOf('height:38px') !== -1, spark);
    assert.ok(spark.indexOf('height:3px') !== -1, spark);
    assert.ok(spark.indexOf('background:#10b981') !== -1, spark);
    const flat = page.buildSparkline([0, 0, 0, 0, 0], '#ef4444');
    assert.strictEqual((flat.match(/height:3px/g) || []).length, 5);
    assert.strictEqual((flat.match(/margin-top:35px/g) || []).length, 5);

    // The explanation follows sector, index, and ETF precedence.
    assert.strictEqual(
        page.getWhyCorrelated('AAPL', 'MSFT'),
        'Both are Technology stocks — sector momentum drives both'
    );
    assert.strictEqual(
        page.getWhyCorrelated('XOM', 'CVX'),
        'Both are Energy stocks — sector momentum drives both'
    );
    assert.strictEqual(
        page.getWhyCorrelated('SPY', 'QQQ'),
        'Both are ETF / Index stocks — sector momentum drives both'
    );
    assert.strictEqual(
        page.getWhyCorrelated('AAPL', 'SPY'),
        'Both track broad market indices'
    );
    assert.strictEqual(page.getWhyCorrelated('AAPL', 'ZZZ'), null);
    assert.strictEqual(page.getWhyCorrelated('ZZZ', 'YYY'), null);

    // fetchPrice reads the wrapped payload, the bare array, and the closing
    // prices, drops null closes, and returns null for every failure path.
    let requested = [];
    sandbox.fetch = function (url) {
        requested.push(url);
        return Promise.resolve(response({
            data: [{ Close: 100 }, { Close: null }, { Close: 101.5 }]
        }));
    };
    assert.deepStrictEqual(await page.fetchPrice('AAPL'), [100, 101.5]);
    assert.deepStrictEqual(requested, [
        'http://example.test/api/price-history/AAPL?days=30'
    ]);

    sandbox.fetch = function () {
        return Promise.resolve(response([{ Close: 42 }, { Close: 43 }]));
    };
    assert.deepStrictEqual(await page.fetchPrice('MSFT'), [42, 43]);

    sandbox.fetch = function () {
        return Promise.resolve(response(null, 503));
    };
    assert.strictEqual(await page.fetchPrice('XOM'), null);

    sandbox.fetch = function () {
        return Promise.resolve(response({ data: null }));
    };
    assert.strictEqual(await page.fetchPrice('SLB'), null);

    sandbox.fetch = function () {
        return Promise.resolve(response({ data: 'nope' }));
    };
    assert.strictEqual(await page.fetchPrice('SLB'), null);

    sandbox.fetch = function () {
        return Promise.reject(new Error('offline'));
    };
    assert.strictEqual(await page.fetchPrice('SLB'), null);

    // A full load keeps four series, builds positive and negative pairs, and
    // sorts the twins by descending correlation.
    const universeSize = evalPage('UNIVERSE.length');
    requested = [];
    installSeries(SERIES, requested);
    await page.loadCorrelations();
    assert.strictEqual(requested.length, universeSize);
    const twins = JSON.parse(evalPage(
        'JSON.stringify(allTwins.map(function (p) { return [p.a, p.b, p.corr]; }))'
    ));
    assert.deepStrictEqual(
        twins.map(function (pair) { return pair.slice(0, 2); }),
        [['AAPL', 'MSFT'], ['XOM', 'SLB']]
    );
    twins.forEach(function (pair) { closeTo(pair[2], 1, pair.join('/')); });

    const inverses = JSON.parse(evalPage(
        'JSON.stringify(allInverses.map(function (p) { return [p.a, p.b, p.corr]; }))'
    ));
    assert.strictEqual(inverses.length, 4);
    inverses.forEach(function (pair) {
        closeTo(pair[2], -1, pair.join('/'));
    });

    // The sector filter keeps only pairs touching that sector.
    node('sector-filter').value = '';
    page.applyFilter();
    assert.strictEqual(countCards(node('twin-grid').innerHTML, 'twin'), 2);
    assert.strictEqual(countCards(node('inverse-grid').innerHTML, 'inverse'), 4);

    node('sector-filter').value = 'tech';
    page.applyFilter();
    let twinHtml = node('twin-grid').innerHTML;
    assert.strictEqual(countCards(twinHtml, 'twin'), 1);
    assert.ok(twinHtml.indexOf('AAPL') !== -1);
    assert.ok(twinHtml.indexOf('MSFT') !== -1);
    assert.ok(twinHtml.indexOf('XOM') === -1);
    assert.ok(twinHtml.indexOf('SLB') === -1);
    assert.strictEqual(countCards(node('inverse-grid').innerHTML, 'inverse'), 4);

    node('sector-filter').value = 'energy';
    page.applyFilter();
    twinHtml = node('twin-grid').innerHTML;
    assert.strictEqual(countCards(twinHtml, 'twin'), 1);
    assert.ok(twinHtml.indexOf('XOM') !== -1);
    assert.ok(twinHtml.indexOf('SLB') !== -1);
    assert.ok(twinHtml.indexOf('AAPL') === -1);
    assert.ok(twinHtml.indexOf('MSFT') === -1);

    node('sector-filter').value = 'crypto';
    page.applyFilter();
    assert.strictEqual(node('twin-grid').innerHTML, '');
    assert.strictEqual(node('inverse-grid').innerHTML, '');

    // The rendered card carries the signed correlation, percent, data count,
    // sparklines, explanation, strength bar, and a quoted modal type.
    node('sector-filter').value = '';
    page.applyFilter();
    twinHtml = node('twin-grid').innerHTML;
    assert.ok(twinHtml.indexOf('class="pair-card twin"') !== -1);
    assert.ok(twinHtml.indexOf('pair-corr twin">+1.000') !== -1);
    assert.ok(twinHtml.indexOf('24 days of data') !== -1);
    assert.ok(twinHtml.indexOf('100% correlated over 30d') !== -1);
    assert.ok(twinHtml.indexOf('Both are Technology stocks') !== -1);
    assert.ok(twinHtml.indexOf('width:100%; background:#10b981') !== -1);
    assert.ok(twinHtml.indexOf(",'twin')") !== -1, twinHtml);
    assert.ok(twinHtml.indexOf(',twin)') === -1, twinHtml);
    assert.strictEqual(
        (twinHtml.match(/class="sparkline-wrap"/g) || []).length,
        4
    );

    const inverseHtml = node('inverse-grid').innerHTML;
    assert.ok(inverseHtml.indexOf('class="pair-card inverse"') !== -1);
    assert.ok(inverseHtml.indexOf('pair-corr inverse">-1.000') !== -1);
    assert.ok(inverseHtml.indexOf('width:100%; background:#ef4444') !== -1);
    assert.ok(inverseHtml.indexOf(",'inverse')") !== -1, inverseHtml);

    // Named ETFs and unknown tickers both render.
    const named = page.renderPairCard(
        { a: 'SPY', b: 'QQQ', corr: 0.9, dataA: RISING, dataB: RISING },
        'twin'
    );
    assert.ok(named.indexOf('S&amp;P 500 ETF') !== -1 || named.indexOf('S&P 500 ETF') !== -1);
    assert.ok(named.indexOf('Nasdaq ETF') !== -1);
    assert.ok(named.indexOf('Both are ETF / Index stocks') !== -1);

    const unknown = page.renderPairCard(
        { a: 'ZZZ', b: 'YYY', corr: -0.5, dataA: [1, 2, 3, 4, 5], dataB: [1, 2, 3, 4, 5] },
        'inverse'
    );
    assert.ok(unknown.indexOf('pair-why') === -1);
    assert.ok(unknown.indexOf('50% correlated over 30d') !== -1);

    // A filter never renders more than twenty cards per grid.
    evalPage([
        "allTwins = Array.from({ length: 25 }, function () {",
        "    return { a: 'AAPL', b: 'MSFT', corr: 0.9, dataA: [1, 2, 3, 4, 5],",
        "             dataB: [1, 2, 3, 4, 5] };",
        "});"
    ].join('\n'));
    page.applyFilter();
    assert.strictEqual(countCards(node('twin-grid').innerHTML, 'twin'), 20);

    installSeries(SERIES, []);
    await page.loadCorrelations();

    // The twin modal fills the title, subtitle, metrics, explanation, and
    // scatter plot from the stored pair.
    page.openPairModal('AAPL', 'MSFT', 1, 'twin');
    assert.ok(!node('pair-modal').classList.contains('hidden'));
    assert.strictEqual(node('modal-title').textContent, 'AAPL ↔ MSFT');
    assert.ok(node('modal-sub').textContent.indexOf('AAPL vs MSFT') !== -1);
    assert.ok(node('modal-sub').textContent.indexOf('Twin Pair (+1.0000)') !== -1);
    const metrics = node('modal-metrics').innerHTML;
    assert.ok(metrics.indexOf('100.0%') !== -1);
    assert.ok(metrics.indexOf('>Twin<') !== -1);
    assert.ok(metrics.indexOf('>30d<') !== -1);
    assert.strictEqual(
        node('modal-why').textContent,
        '💡 Both are Technology stocks — sector momentum drives both'
    );
    assert.strictEqual(node('modal-why').style.display, '');
    const context = node('scatter-canvas')._context;
    assert.strictEqual(node('scatter-canvas').width, 640);
    assert.strictEqual(node('scatter-canvas').height, 280);
    assert.strictEqual(context.calls.clearRect, 1);
    assert.ok(context.calls.stroke > 0);
    assert.ok(context.calls.fill > 0);
    assert.ok(context.calls.fillText.indexOf('AAPL normalized return') !== -1);
    assert.ok(context.calls.fillText.indexOf('MSFT normalized return') !== -1);

    page.closePairModal();
    assert.ok(node('pair-modal').classList.contains('hidden'));

    // An inverse pair uses the red metric and hides the explanation when the
    // two sectors say nothing useful.
    page.openPairModal('AAPL', 'XOM', -1, 'inverse');
    assert.ok(node('modal-sub').textContent.indexOf('Inverse Twin Pair (-1.0000)') !== -1);
    const inverseMetrics = node('modal-metrics').innerHTML;
    assert.ok(inverseMetrics.indexOf('100.0%') !== -1);
    assert.ok(inverseMetrics.indexOf('>Inverse<') !== -1);
    assert.ok(inverseMetrics.indexOf('color:#b91c1c') !== -1);
    assert.strictEqual(node('modal-why').style.display, 'none');

    // An unknown pair still opens the modal without drawing a scatter.
    page.openPairModal('ZZZ', 'YYY', 0.42, 'twin');
    assert.ok(node('modal-sub').textContent.indexOf('(+0.4200)') !== -1);
    assert.strictEqual(node('modal-why').style.display, 'none');

    // Too few usable series renders the insufficient-data state.
    sandbox.fetch = function () {
        return Promise.resolve(response({ data: [] }));
    };
    await page.loadCorrelations();
    assert.strictEqual(
        node('twin-grid').innerHTML,
        '<div class="loading-state"><div style="color:#b91c1c;">Insufficient data</div></div>'
    );
    assert.strictEqual(node('inverse-grid').innerHTML, '');

    // Two series that move independently fall below the 0.3 threshold.
    const ALTERNATING = Array.from({ length: 20 }, function (_, index) {
        return 100 + (index % 2 ? 1 : -1);
    });
    const BLOCKS = Array.from({ length: 20 }, function (_, index) {
        return 100 + (Math.floor(index / 2) % 2 ? 1 : -1);
    });
    installSeries({ AAPL: ALTERNATING, MSFT: BLOCKS }, []);
    await page.loadCorrelations();
    assert.strictEqual(node('twin-grid').innerHTML, '');
    assert.strictEqual(node('inverse-grid').innerHTML, '');

    // setDays moves the active button, stores the period, and refetches with
    // the new day count.
    const urls = [];
    sandbox.fetch = function (url) {
        urls.push(url);
        return new Promise(function () {});
    };
    page.event = { target: periodButtons[2] };
    page.setDays(90);
    assert.strictEqual(evalPage('currentDays'), 90);
    assert.ok(!periodButtons[0].classList.contains('active'));
    assert.ok(periodButtons[2].classList.contains('active'));
    assert.strictEqual(urls.length, universeSize);
    assert.ok(urls.every(function (url) { return url.endsWith('?days=90'); }));
    assert.ok(node('twin-grid').innerHTML.indexOf('Fetching price data...') !== -1);

    // The theme starts from the light preference and persists each toggle.
    assert.strictEqual(documentElement.attributes['data-theme'], 'light');
    assert.strictEqual(node('theme-toggle').textContent, '🌙');
    node('theme-toggle').listeners.click[0]();
    assert.strictEqual(documentElement.attributes['data-theme'], 'dark');
    assert.strictEqual(localStorageValues.get('oobir_theme'), 'dark');
    assert.strictEqual(node('theme-toggle').textContent, '☀️');
    node('theme-toggle').listeners.click[0]();
    assert.strictEqual(documentElement.attributes['data-theme'], 'light');
    assert.strictEqual(localStorageValues.get('oobir_theme'), 'light');

    // Blocked storage and a missing matchMedia fall back to light safely.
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
        vm.runInContext(match[1], blocked, { filename: 'correlations.html' });
    }

    delete documentElement.attributes['data-theme'];
    bootBlockedTheme({ matchMedia: false });
    assert.strictEqual(documentElement.attributes['data-theme'], 'light');
    assert.strictEqual(node('theme-toggle').textContent, '🌙');
    const blockedCorrelationHandlers = node('theme-toggle').listeners.click;
    blockedCorrelationHandlers[blockedCorrelationHandlers.length - 1]();
    assert.strictEqual(documentElement.attributes['data-theme'], 'dark');
    assert.strictEqual(node('theme-toggle').textContent, '☀️');

    bootBlockedTheme({ prefersDark: true });
    assert.strictEqual(documentElement.attributes['data-theme'], 'dark');
    assert.strictEqual(node('theme-toggle').textContent, '☀️');

    process.stdout.write('correlations node tests passed\n');
})().catch(function (error) {
    console.error(error);
    process.exit(1);
});
"""


@unittest.skipUnless(shutil.which("node"), "node is required for correlations tests")
class TestCorrelationsBehaviour(unittest.TestCase):
    """Run the page script so its math, filters, and renderers execute."""

    def test_correlations_page_keeps_its_inline_script(self):
        page_source = PAGE.read_text(encoding="utf-8")
        self.assertRegex(
            page_source,
            r"<script>\s*[\s\S]*?pearsonCorrelation[\s\S]*?</script>",
            "the page should keep its inline correlation script",
        )

    def test_inline_script_in_node(self):
        with tempfile.TemporaryDirectory() as tmp_dir:
            script = Path(tmp_dir) / "correlations_node_test.js"
            script.write_text(NODE_TEST, encoding="utf-8")
            env = dict(os.environ, TZ="UTC")
            result = subprocess.run(
                [shutil.which("node"), str(script), str(PAGE)],
                cwd=REPO_ROOT,
                capture_output=True,
                text=True,
                env=env,
                check=False,
            )

        self.assertEqual(
            result.returncode,
            0,
            "node correlations tests failed:\n"
            + (result.stdout or "")
            + (result.stderr or ""),
        )


if __name__ == "__main__":
    unittest.main()
