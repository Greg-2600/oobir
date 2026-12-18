"""Execute the volatility page's inline script in Node.

``web/volatility.html`` owns the volatility math (sample standard deviation,
percentiles, daily returns, rolling annualized volatility, the volatility cone,
IV rank/percentile, and excess kurtosis), the metric and chart renderers, and
the analysis request flow. Until now the offline suite only checked that the
page existed, so none of that logic ever ran. These tests extract the inline
script, load it in a small DOM, and assert the calculations against hand-worked
values. They use no network, no browser, and no live market data.
"""

import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
PAGE = REPO_ROOT / "web" / "volatility.html"

NODE_TEST = r"""
'use strict';

const fs = require('fs');
const vm = require('vm');
const assert = require('assert');

const html = fs.readFileSync(process.argv[2], 'utf8');
const match = html.match(/<script>\s*([\s\S]*?)\s*<\/script>/);
assert(match, 'volatility.html should contain an inline script');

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
        rect: function () {},
        fill: function () {},
        fillRect: function () { calls.fillRect += 1; },
        fillText: function (value) { calls.fillText.push(String(value)); },
        stroke: function () { calls.stroke += 1; },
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
            listeners: {},
            width: 0,
            height: 0,
            addEventListener: function (name, handler) {
                if (!this.listeners[name]) this.listeners[name] = [];
                this.listeners[name].push(handler);
            },
            getContext: function () {
                if (!this._context) this._context = makeContext();
                return this._context;
            },
            getBoundingClientRect: function () {
                return { width: 400, height: 300 };
            }
        };
        nodes.set(id, element);
    }
    return nodes.get(id);
}

function response(body, status) {
    status = status === undefined ? 200 : status;
    return {
        ok: status >= 200 && status < 300,
        status: status,
        json: function () { return Promise.resolve(body); }
    };
}

function rows(count) {
    const result = [];
    for (let i = 0; i < count; i += 1) {
        result.push({
            Date: '2026-01-' + String((i % 28) + 1).padStart(2, '0') + 'T00:00:00',
            Close: 100 + Math.sin(i / 3) * 5 + i * 0.1
        });
    }
    return result;
}

const sandbox = {
    console: console,
    setTimeout: function (callback) { callback(); },
    document: { getElementById: node },
    window: {
        OOBIR_API_BASE: '',
        location: {
            origin: 'http://example.test',
            pathname: '/volatility.html'
        },
        devicePixelRatio: 1,
        addEventListener: function () {}
    },
    fetch: function () {
        return Promise.reject(new Error('fetch was not stubbed'));
    }
};
vm.createContext(sandbox);
vm.runInContext(match[1], sandbox, { filename: 'volatility.html' });

const page = sandbox;

function closeTo(actual, expected, label) {
    assert.ok(
        Math.abs(actual - expected) < 1e-9,
        label + ': ' + actual + ' != ' + expected
    );
}

function textCallCount(id) {
    return node(id).getContext().calls.fillText.length;
}

(async function main() {
    // Sample standard deviation needs two values and divides by n - 1.
    assert.strictEqual(page.stddev([]), 0);
    assert.strictEqual(page.stddev([42]), 0);
    closeTo(page.stddev([2, 4, 4, 4, 5, 5, 7, 9]), Math.sqrt(32 / 7), 'stddev');
    closeTo(page.stddev([1, 2, 3]), 1, 'stddev of 1, 2, 3');

    // Percentiles interpolate between the two nearest sorted values.
    assert.strictEqual(page.percentile([], 50), 0);
    assert.strictEqual(page.percentile([5], 10), 5);
    closeTo(page.percentile([1, 2, 3, 4], 25), 1.75, 'p25');
    closeTo(page.percentile([1, 2, 3, 4], 50), 2.5, 'p50');
    closeTo(page.percentile([1, 2, 3, 4], 90), 3.7, 'p90');
    assert.strictEqual(page.percentile([4, 3, 2, 1], 100), 4);

    // Daily returns are one value shorter than the close series.
    const returns = page.calculateDailyReturns([100, 110, 99]);
    assert.strictEqual(returns.length, 2);
    closeTo(returns[0], 0.1, 'first daily return');
    closeTo(returns[1], -0.1, 'second daily return');
    assert.strictEqual(page.calculateDailyReturns([100]).length, 0);

    // Rolling volatility annualizes the sample standard deviation.
    const flatVol = page.calculateRollingVol([0.1, 0.1, 0.1], 3);
    assert.strictEqual(flatVol.length, 1);
    closeTo(flatVol[0], 0, 'flat rolling volatility');
    const rolling = page.calculateRollingVol([1, 2, 3], 3);
    assert.strictEqual(rolling.length, 1);
    closeTo(rolling[0], Math.sqrt(252) * 100, 'annualized rolling volatility');

    // The cone skips lookbacks that do not have enough returns.
    const cone = page.calculateVolCone([100, 120, 90, 108], [2, 3, 10]);
    assert.strictEqual(cone.length, 2);
    assert.strictEqual(cone[0].window, 2);
    assert.strictEqual(cone[1].window, 3);
    // Both 2-day windows contain the same two returns, so every quantile is equal.
    assert.strictEqual(cone[0].min, cone[0].max);
    closeTo(cone[0].p10, cone[0].median, 'cone p10/median');
    closeTo(cone[0].p25, cone[0].p75, 'cone p25/p75');
    closeTo(cone[0].p90, cone[0].max, 'cone p90/max');
    closeTo(cone[0].current, cone[0].median, 'cone current/median');
    assert.ok(cone[0].min >= 0, 'cone values are non-negative');
    assert.ok(cone[1].min <= cone[1].median, 'cone min/median order');
    assert.ok(cone[1].median <= cone[1].max, 'cone median/max order');
    assert.strictEqual(
        page.calculateVolCone([100, 110], [2]).length,
        0,
        'a two-price series has no full window'
    );

    // IV rank uses strictly below while IV percentile includes ties.
    assert.strictEqual(page.calculateIVRank(20, []), 0);
    assert.strictEqual(page.calculateIVPercentile(20, []), 0);
    closeTo(page.calculateIVRank(20, [10, 20, 30]), 100 / 3, 'IV rank');
    closeTo(page.calculateIVPercentile(20, [10, 20, 30]), 200 / 3, 'IV percentile');

    // Excess kurtosis guards short and flat samples.
    assert.strictEqual(page.calculateKurtosis([1, 2, 3]), 0);
    assert.strictEqual(page.calculateKurtosis([1, 1, 1, 1]), 0);
    closeTo(page.calculateKurtosis([-1, 1, -1, 1]), 1, 'excess kurtosis');

    // The metric tiles use the IV thresholds for colour classes.
    const metricsMarkup = page.renderMetrics({
        currentIV: 20,
        ivRank: 10,
        ivPercentile: 80,
        maxIV: 40,
        minIV: 5,
        ivHistVolRatio: 1.5
    });
    assert.ok(metricsMarkup.indexOf('20.0%') !== -1, 'current IV tile');
    assert.ok(metricsMarkup.indexOf('green">10.0%') !== -1, 'low rank is green');
    assert.ok(metricsMarkup.indexOf('red">80.0%') !== -1, 'high percentile is red');
    assert.ok(metricsMarkup.indexOf('red">1.50') !== -1, 'ratio above one is red');
    assert.ok(metricsMarkup.indexOf('40.0%') !== -1, 'max IV tile');
    assert.ok(metricsMarkup.indexOf('5.0%') !== -1, 'min IV tile');

    const midMarkup = page.renderMetrics({
        currentIV: 12.34,
        ivRank: 50,
        ivPercentile: 50,
        maxIV: 30,
        minIV: 8,
        ivHistVolRatio: 0.75
    });
    assert.ok(midMarkup.indexOf('yellow">50.0%') !== -1, 'mid rank is yellow');
    assert.ok(midMarkup.indexOf('green">0.75') !== -1, 'ratio below one is green');

    // The renderers handle empty arrays without drawing.
    page.drawHistoricalIVChart(node('empty-iv'), [], [], 0);
    assert.strictEqual(textCallCount('empty-iv'), 0);
    page.drawVolConeChart(node('empty-cone'), []);
    assert.strictEqual(textCallCount('empty-cone'), 0);
    page.drawReturnsDistribution(node('empty-returns'), []);
    assert.strictEqual(textCallCount('empty-returns'), 0);

    // A normal draw adds percentile labels, the current marker, and date ticks.
    const dates = ['2026-01-01', '2026-01-02', '2026-01-03', '2026-01-04'];
    page.drawHistoricalIVChart(node('iv-chart'), [10, 20, 15, 25], dates, 25);
    const ivText = node('iv-chart').getContext().calls.fillText;
    assert.ok(ivText.some(function (value) {
        return value.indexOf('P25:') === 0;
    }), 'P25 label');
    assert.ok(ivText.some(function (value) {
        return value.indexOf('P50:') === 0;
    }), 'P50 label');
    assert.ok(ivText.some(function (value) {
        return value.indexOf('P75:') === 0;
    }), 'P75 label');
    assert.ok(ivText.indexOf('01-01') !== -1, 'date ticks');
    assert.ok(ivText.indexOf('25.0%') !== -1, 'maximum label');
    assert.ok(ivText.indexOf('10.0%') !== -1, 'minimum label');
    assert.ok(node('iv-chart').getContext().calls.stroke > 0, 'line strokes');
    assert.ok(node('iv-chart').getContext().calls.arc > 0, 'current marker');
    assert.strictEqual(node('iv-chart').width, 400, 'canvas honours the DPR');
    assert.strictEqual(node('iv-chart').height, 300);

    // The cone chart labels each lookback and draws the range bars.
    page.drawVolConeChart(node('cone-chart'), cone);
    const coneText = node('cone-chart').getContext().calls.fillText;
    assert.ok(coneText.indexOf('2d') !== -1, 'two-day label');
    assert.ok(coneText.indexOf('3d') !== -1, 'three-day label');
    assert.ok(coneText.indexOf('Range') !== -1, 'range legend');
    assert.ok(coneText.indexOf('Current') !== -1, 'current legend');
    assert.ok(node('cone-chart').getContext().calls.fillRect > 0, 'median bars');

    // A varied return sample draws the histogram and kurtosis note.
    const varied = [0.01, -0.02, 0.015, 0.005, -0.01, 0.02, -0.005, 0.01];
    page.drawReturnsDistribution(node('returns-chart'), varied);
    const returnsText = node('returns-chart').getContext().calls.fillText;
    assert.ok(returnsText.some(function (value) {
        return value.indexOf('Kurtosis:') === 0;
    }), 'kurtosis note');
    assert.ok(returnsText.indexOf('(Red = Normal Dist.)') !== -1);
    assert.ok(returnsText.indexOf('-2.0%') !== -1, 'return axis minimum');
    assert.ok(returnsText.indexOf('2.0%') !== -1, 'return axis maximum');
    // A flat sample returns before the normal curve and kurtosis note.
    page.drawReturnsDistribution(node('flat-returns'), [0, 0, 0, 0, 0]);
    assert.ok(
        node('flat-returns').getContext().calls.fillText.every(function (value) {
            return value.indexOf('Kurtosis:') !== 0;
        }),
        'flat returns have no kurtosis note'
    );

    assert.strictEqual(
        page.escapeHtml('<b>"A&B\'</b>'),
        '&lt;b&gt;&quot;A&amp;B&#39;&lt;/b&gt;'
    );

    // Price-history requests use the configured API base and propagate failures.
    let requested = '';
    sandbox.fetch = function (url) {
        requested = url;
        return Promise.resolve(response({ data: rows(40) }));
    };
    const payload = await page.fetchPriceHistory('AAPL', '2026-01-01', '2026-03-01');
    assert.strictEqual(payload.data.length, 40);
    assert.strictEqual(
        requested,
        'http://example.test/api/price-history/AAPL?start=2026-01-01&end=2026-03-01'
    );
    sandbox.fetch = function () {
        return Promise.resolve(response({}, 502));
    };
    await assert.rejects(
        page.fetchPriceHistory('AAPL', '2026-01-01', '2026-03-01'),
        /API error: 502/
    );

    // The analysis flow validates input, guards short series, reports errors,
    // and renders the metrics and charts for a full series.
    const main = node('mainContent');
    node('ticker').value = '   ';
    await page.runAnalysis();
    assert.ok(
        main.innerHTML.indexOf('Please enter a ticker symbol') !== -1,
        'blank ticker is rejected'
    );

    node('ticker').value = 'AAPL';
    node('startDate').value = '2026-01-01';
    node('endDate').value = '2026-03-01';
    sandbox.fetch = function () {
        return Promise.resolve(response({ data: rows(5) }));
    };
    await page.runAnalysis();
    assert.ok(
        main.innerHTML.indexOf('Insufficient data for analysis') !== -1,
        'short series is rejected'
    );

    sandbox.fetch = function () {
        return Promise.reject(new Error('network down'));
    };
    await page.runAnalysis();
    assert.ok(
        main.innerHTML.indexOf('Error: network down') !== -1,
        'fetch errors are shown'
    );

    sandbox.fetch = function () {
        return Promise.reject(new Error('bad "<img>" & \'quote\''));
    };
    await page.runAnalysis();
    const errorMarkup = main.innerHTML;
    assert.ok(
        errorMarkup.indexOf('Error: bad &quot;&lt;img&gt;&quot; &amp; &#39;quote&#39;') !== -1,
        errorMarkup
    );
    assert.strictEqual(errorMarkup.indexOf('<img>'), -1, errorMarkup);

    // A pending request leaves the loading state visible until it resolves.
    let resolveRequest;
    sandbox.fetch = function () {
        return new Promise(function (resolve) {
            resolveRequest = resolve;
        });
    };
    const pending = page.runAnalysis();
    assert.ok(
        main.innerHTML.indexOf('Loading volatility data...') !== -1,
        'loading state while the request is pending'
    );
    resolveRequest(response({ data: rows(40) }));
    await pending;
    assert.ok(main.innerHTML.indexOf('Current IV') !== -1, 'current IV metric');
    assert.ok(main.innerHTML.indexOf('IV Rank') !== -1, 'IV rank metric');
    assert.ok(main.innerHTML.indexOf('IV/Hist Vol') !== -1, 'ratio metric');
    assert.ok(main.innerHTML.indexOf('Volatility Cone') !== -1, 'cone chart');
    assert.ok(main.innerHTML.indexOf('Returns Distribution') !== -1, 'returns chart');
    assert.ok(main.innerHTML.indexOf('IV Calculation Methodology') !== -1);
    assert.ok(
        node('ivChart').getContext().calls.fillText.length > 0,
        'charts are drawn after the timeout'
    );
    assert.ok(
        node('coneChart').getContext().calls.fillText.length > 0,
        'cone chart is drawn after the timeout'
    );
    assert.ok(
        node('returnsChart').getContext().calls.fillText.length > 0,
        'returns chart is drawn after the timeout'
    );

    // Changing the ticker is uppercased and trimmed before the request.
    let analysedUrl = '';
    sandbox.fetch = function (url) {
        analysedUrl = url;
        return Promise.resolve(response({ data: rows(40) }));
    };
    node('ticker').value = ' msft ';
    await page.runAnalysis();
    assert.ok(analysedUrl.indexOf('/api/price-history/MSFT?') !== -1, 'uppercased ticker');

    // The page wires the Analyze button and the Enter key to the analysis flow.
    const buttonHandlers = node('analyzeBtn').listeners.click || [];
    assert.strictEqual(buttonHandlers.length, 1);
    assert.strictEqual(typeof buttonHandlers[0], 'function');
    const keyHandlers = node('ticker').listeners.keypress || [];
    assert.strictEqual(keyHandlers.length, 1);
    node('ticker').value = '';
    keyHandlers[0]({ key: 'a' });
    assert.strictEqual(
        main.innerHTML.indexOf('Please enter a ticker symbol'),
        -1,
        'other keys do not trigger a request'
    );
    node('ticker').value = '';
    keyHandlers[0]({ key: 'Enter' });
    assert.ok(
        main.innerHTML.indexOf('Please enter a ticker symbol') !== -1,
        'Enter triggers the analysis flow'
    );

    process.stdout.write('volatility node tests passed\n');
})().catch(function (error) {
    console.error(error);
    process.exit(1);
});
"""


@unittest.skipUnless(shutil.which("node"), "node is required for volatility tests")
class TestVolatilityBehaviour(unittest.TestCase):
    """Run the page script so its math, renderers, and request flow execute."""

    def test_inline_script_in_node(self):
        page_source = PAGE.read_text(encoding="utf-8")
        self.assertRegex(
            page_source,
            r"<script>\s*[\s\S]*?calculateVolCone[\s\S]*?</script>",
            "the page should keep its inline volatility script",
        )

        with tempfile.TemporaryDirectory() as tmp_dir:
            script = Path(tmp_dir) / "volatility_node_test.js"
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
            "node volatility tests failed:\n"
            + (result.stdout or "")
            + (result.stderr or ""),
        )


if __name__ == "__main__":
    unittest.main()
