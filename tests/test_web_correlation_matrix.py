"""Execute the correlation matrix page's inline script in Node.

``web/correlation-matrix.html`` owns the rolling-correlation math, the colour
scale, the hierarchical clustering order, and the heatmap/stat renderers. The
offline suite only checked that the page existed, so this script never ran.
These tests extract the inline script, load it in a small DOM, and assert the
calculations against hand-worked values. They use no network and no browser.
"""

import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
PAGE = REPO_ROOT / "web" / "correlation-matrix.html"

NODE_TEST = r"""
'use strict';

const fs = require('fs');
const vm = require('vm');
const assert = require('assert');

const html = fs.readFileSync(process.argv[2], 'utf8');
const match = html.match(/<script>\s*([\s\S]*?)\s*<\/script>/);
assert(match, 'correlation-matrix.html should contain an inline script');

const nodes = new Map();
function node(id) {
    if (!nodes.has(id)) {
        nodes.set(id, {
            id: id,
            innerHTML: '',
            textContent: '',
            value: '',
            style: {},
            width: 0,
            height: 0
        });
    }
    return nodes.get(id);
}

const makeContext = () => {
    const calls = { fillText: [], fillRect: 0, stroke: 0 };
    const context = {
        calls: calls,
        scale: function () {},
        save: function () {},
        restore: function () {},
        translate: function () {},
        rotate: function () {},
        beginPath: function () {},
        moveTo: function () {},
        lineTo: function () {},
        fillRect: function () { calls.fillRect += 1; },
        fillText: function (value) { calls.fillText.push(String(value)); },
        stroke: function () { calls.stroke += 1; },
        set fillStyle(value) {},
        set strokeStyle(value) {},
        set lineWidth(value) {},
        set font(value) {},
        set textAlign(value) {},
        set textBaseline(value) {}
    };
    return context;
};

const sandbox = {
    console: console,
    document: { getElementById: node },
    window: {
        OOBIR_API_BASE: '',
        location: {
            origin: 'http://example.test',
            pathname: '/correlation-matrix.html'
        },
        devicePixelRatio: 1,
        addEventListener: function () {}
    }
};
vm.createContext(sandbox);
vm.runInContext(match[1], sandbox, { filename: 'correlation-matrix.html' });

const page = sandbox;

function closeTo(actual, expected, label) {
    assert.ok(
        Math.abs(actual - expected) < 1e-9,
        label + ': ' + actual + ' != ' + expected
    );
}

const DATES = Array.from({ length: 12 }, function (_, index) {
    return '2026-01-' + String(index + 1).padStart(2, '0');
});

function series(closes, dates) {
    const labels = dates || DATES;
    return closes.map(function (close, index) {
        return { Date: labels[index], Close: close };
    });
}

function pricesFromReturns(start, returns) {
    const prices = [start];
    returns.forEach(function (value) {
        prices.push(prices[prices.length - 1] * (1 + value));
    });
    return prices;
}

// Eleven varying daily returns give twelve closes, enough for a 5-day window.
const RETURNS = [0.01, -0.02, 0.015, 0.005, -0.01, 0.02, -0.005, 0.01, 0.001, 0.008, -0.004];
const INVERSE_RETURNS = RETURNS.map(function (value) { return -value; });
const RISING = series(pricesFromReturns(100, RETURNS));
const SAME = series(pricesFromReturns(100, RETURNS));
const FALLING = series(pricesFromReturns(100, INVERSE_RETURNS));
const FLAT = series(pricesFromReturns(100, RETURNS.map(function () { return 0; })));

// Perfectly related return series correlate at 1, opposite series at -1.
closeTo(page.computeRollingCorrelation(RISING, SAME, 5), 1, 'same returns');
closeTo(page.computeRollingCorrelation(RISING, FALLING, 5), -1, 'inverse returns');

// A window needs at least windowSize + 5 common dates and returns.
assert.strictEqual(
    page.computeRollingCorrelation(
        series(pricesFromReturns(100, RETURNS.slice(0, 6)), DATES.slice(0, 7)),
        series(pricesFromReturns(50, RETURNS.slice(0, 6)), DATES.slice(0, 7)),
        5
    ),
    0,
    'too few common dates'
);
assert.strictEqual(
    page.computeRollingCorrelation(
        RISING,
        series(pricesFromReturns(100, RETURNS), DATES.map(function (date) {
            return date.replace('2026-01', '2026-02');
        })),
        5
    ),
    0,
    'no overlapping dates'
);
assert.strictEqual(
    page.computeRollingCorrelation(FLAT, RISING, 5),
    0,
    'zero-variance returns have no correlation'
);
assert.strictEqual(
    page.computeRollingCorrelation(RISING, SAME, 100),
    0,
    'window longer than the series'
);

// The matrix mirrors the pair calculation, keeps a unit diagonal, and turns
// a non-finite result into zero.
vm.runInContext(
    'priceData = ' + JSON.stringify({ RISING: RISING, SAME: SAME, FALLING: FALLING }),
    sandbox
);
const matrix = page.computeCorrelationMatrix(['RISING', 'SAME', 'FALLING'], 5);
assert.strictEqual(matrix.length, 3);
for (let i = 0; i < 3; i += 1) {
    assert.strictEqual(matrix[i][i], 1, 'unit diagonal');
    for (let j = 0; j < 3; j += 1) {
        assert.strictEqual(matrix[i][j], matrix[j][i], 'symmetric matrix');
    }
}
closeTo(matrix[0][1], 1, 'matrix rising/same');
closeTo(matrix[0][2], -1, 'matrix rising/falling');
closeTo(
    matrix[0][1],
    page.computeRollingCorrelation(RISING, SAME, 5),
    'matrix reuses pair correlation'
);

vm.runInContext(
    'priceData = ' + JSON.stringify({ FLAT: FLAT, RISING: RISING }),
    sandbox
);
const flatMatrix = page.computeCorrelationMatrix(['FLAT', 'RISING'], 5);
assert.strictEqual(flatMatrix[0][1], 0, 'flat pair becomes zero correlation');

// The colour scale maps the endpoints and midpoints to fixed RGB values.
const colourCases = [
    [1, 'rgb(16,185,80)'],
    [0.5, 'rgb(24,109,52)'],
    [0, 'rgb(32,32,24)'],
    [-0.5, 'rgb(140,53,47)'],
    [-1, 'rgb(248,81,73)']
];
colourCases.forEach(function (entry) {
    assert.strictEqual(page.correlationColor(entry[0]), entry[1]);
});
assert.strictEqual(page.textColorForBackground(-1), '#0d1117');
assert.strictEqual(page.textColorForBackground(0), '#e6edf3');
assert.strictEqual(page.textColorForBackground(1), '#e6edf3');
assert.strictEqual(page.textColorForBackground(NaN), '#e6edf3');

// escapeHtml neutralises every character that can break markup.
const escapeCases = [
    ['plain', 'plain'],
    ['A&B', 'A&amp;B'],
    ['<tag>', '&lt;tag&gt;'],
    ['"quoted"', '&quot;quoted&quot;'],
    ["it's", 'it&#39;s'],
    [null, ''],
    [undefined, ''],
    [42, '42']
];
escapeCases.forEach(function (entry) {
    assert.strictEqual(page.escapeHtml(entry[0]), entry[1]);
});

// Clustering groups similar tickers and still works past two leaves.
const groupedMatrix = [
    [1, 0.9, 0.1, 0.1],
    [0.9, 1, 0.1, 0.1],
    [0.1, 0.1, 1, 0.8],
    [0.1, 0.1, 0.8, 1]
];
const grouped = ['A', 'B', 'C', 'D'];
const order = page.hierarchicalClusterOrder(grouped, groupedMatrix);
assert.deepStrictEqual(Array.from(order).sort(), [0, 1, 2, 3]);
assert.strictEqual(Math.abs(order.indexOf(0) - order.indexOf(1)), 1);
assert.strictEqual(Math.abs(order.indexOf(2) - order.indexOf(3)), 1);
assert.deepStrictEqual(Array.from(page.hierarchicalClusterOrder(['A'], groupedMatrix)), [0]);

const tree = page.buildDendrogram(order, groupedMatrix);
assert.ok(tree, 'three or more leaves should build a dendrogram');
assert.deepStrictEqual(Array.from(tree.members).sort(), [0, 1, 2, 3]);
assert.ok(Number.isFinite(tree.height), 'root height should be finite');
assert.ok(tree.left && tree.right, 'root should have two branches');
assert.strictEqual(page.buildDendrogram([0], groupedMatrix), null);

const unusable = [
    [1, undefined, undefined],
    [undefined, 1, undefined],
    [undefined, undefined, 1]
];
assert.strictEqual(
    page.hierarchicalClusterOrder(['A', 'B', 'C'], unusable),
    null,
    'no finite distances should fall back to the caller'
);

// renderStats reports the most/least correlated pair and the pair counts.
page.renderStats(
    ['AAA', 'BBB', 'CCC'],
    [[1, 0.8, -0.2], [0.8, 1, 0.1], [-0.2, 0.1, 1]]
);
const statsMarkup = node('stats-grid').innerHTML;
assert.ok(statsMarkup.indexOf('AAA / BBB') !== -1, 'most correlated pair');
assert.ok(statsMarkup.indexOf('AAA / CCC') !== -1, 'least correlated pair');
assert.ok(statsMarkup.indexOf('r = 0.800') !== -1, 'max correlation value');
assert.ok(statsMarkup.indexOf('r = -0.200') !== -1, 'min correlation value');
assert.ok(statsMarkup.indexOf('0.233') !== -1, 'average correlation');
assert.ok(statsMarkup.indexOf('across 3 pairs') !== -1, 'pair count');
assert.ok(statsMarkup.indexOf('good hedge') !== -1, 'negative pair marker');

// renderHeatmap escapes tickers, marks the diagonal, and fills the info line.
node('lookback').value = '5';
page.renderHeatmap(['A&B', 'C<D'], [[1, 0.5], [0.5, 1]]);
const heatmapMarkup = node('heatmap-table').innerHTML;
assert.ok(heatmapMarkup.indexOf('A&amp;B') !== -1, 'escaped row label');
assert.ok(heatmapMarkup.indexOf('C&lt;D') !== -1, 'escaped column label');
assert.strictEqual((heatmapMarkup.match(/class="diagonal"/g) || []).length, 2);
assert.ok(heatmapMarkup.indexOf('1.00') !== -1);
assert.ok(heatmapMarkup.indexOf('0.50') !== -1);
assert.strictEqual(
    node('heatmap-info').textContent,
    '2×2 matrix · 5-day rolling window'
);

// The loading and error helpers toggle the page panels and copy the message.
page.showLoading(true);
assert.strictEqual(node('loading-state').style.display, 'flex');
page.showLoading(false);
assert.strictEqual(node('loading-state').style.display, 'none');
page.showError('bad data');
assert.strictEqual(node('empty-state').style.display, 'none');
assert.strictEqual(node('results').style.display, 'none');
assert.strictEqual(node('error-state').style.display, 'flex');
assert.strictEqual(node('error-text').textContent, 'bad data');

// The clustered view draws labels and a dendrogram for a three-ticker matrix.
const context = makeContext();
const canvas = node('clustered-canvas');
canvas.getContext = function () { return context; };
page.renderClusteredView(['AAA', 'BBB', 'CCC'], matrix);
assert.ok(context.calls.fillText.indexOf('AAA') !== -1, 'clustered row label');
assert.ok(context.calls.fillText.indexOf('BBB') !== -1, 'clustered row label');
assert.ok(context.calls.fillText.indexOf('CCC') !== -1, 'clustered row label');
assert.ok(context.calls.stroke > 0, 'dendrogram branches should stroke');
assert.strictEqual(canvas.width, 298, 'canvas width includes both margins');
assert.strictEqual(canvas.height, 298, 'canvas height includes both margins');

process.stdout.write('correlation matrix node tests passed\n');
"""


@unittest.skipUnless(
    shutil.which("node"), "node is required for correlation matrix tests"
)
class TestCorrelationMatrixBehaviour(unittest.TestCase):
    """Run the page script so its math, clustering, and renderers execute."""

    def test_inline_script_in_node(self):
        page_source = PAGE.read_text(encoding="utf-8")
        self.assertRegex(
            page_source,
            r"<script>\s*[\s\S]*?computeRollingCorrelation[\s\S]*?</script>",
            "the page should keep its inline correlation script",
        )

        with tempfile.TemporaryDirectory() as tmp_dir:
            script = Path(tmp_dir) / "correlation_matrix_node_test.js"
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
            "node correlation-matrix tests failed:\n"
            + (result.stdout or "")
            + (result.stderr or ""),
        )


if __name__ == "__main__":
    unittest.main()
