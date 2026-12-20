"""Execute the ``web/app.js`` price-history, analyst-target and calendar renderers.

These renderers on the results page were only checked by source-string
assertions in ``tests/test_ui_static_files.py``. These tests run the real
script in a small deterministic DOM with in-memory storage, a fixed clock, and
a fake ``fetch``. They cover the empty and malformed payload fallbacks, the
price trend summary and candlestick/indicator chart markup, news markers, the
analyst-target metric table and its quality indicators, and calendar event
cards. No browser or network is used.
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

const NOW = Date.UTC(2026, 11, 14, 12, 0, 0);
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
            element.innerHTML = text
                .replace(/&/g, '&amp;')
                .replace(/</g, '&lt;')
                .replace(/>/g, '&gt;');
        }
    });
    return element;
}

function boot() {
    const local = {};
    const elements = new Map();
    const sandbox = {
        console: {
            log: function () {},
            warn: console.warn,
            error: console.error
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
    return sandbox;
}

function makeApp() {
    const page = boot();
    const calls = { trend: 0, decision: 0, strategy: 0, lastView: [] };
    page.renderTrendPrediction = function () { calls.trend += 1; };
    page.renderDecisionSummary = function () { calls.decision += 1; };
    page.renderTradingStrategy = function () { calls.strategy += 1; };
    page.renderSinceLastViewBadge = function (ticker, price, token) {
        calls.lastView.push([ticker, price, token]);
    };
    return { page: page, calls: calls };
}

function node(app, id) {
    return app.page.document.getElementById(id);
}

function makeHistory(count) {
    const rows = [];
    const start = Date.UTC(2026, 0, 1);
    for (let i = 0; i < count; i++) {
        const close = 100 + i * 0.5 + (i % 5 === 0 ? -2 : 0);
        const open = close - 0.5;
        rows.push({
            Date: new Date(start + i * 86400000).toISOString().slice(0, 10),
            Open: open,
            High: close + 1,
            Low: close - 1,
            Close: close,
            Volume: 1000000 + i * 1000
        });
    }
    return rows;
}

function metricRow(html, label) {
    const start = html.indexOf(label);
    assert.ok(start !== -1, 'missing metric row: ' + label);
    const rowStart = html.lastIndexOf('<tr', start);
    const rowEnd = html.indexOf('</tr>', start);
    assert.ok(rowStart !== -1 && rowEnd !== -1, 'malformed metric row: ' + label);
    return html.slice(rowStart, rowEnd);
}

function run() {
    // Missing, malformed, and empty price histories show the muted fallback
    // and leave the chart data untouched.
    {
        const app = makeApp();
        const container = node(app, 'price-history-data');
        for (const payload of [null, undefined, {}, { data: 'bad' }, { data: [] }]) {
            container.innerHTML = 'stale';
            app.page.renderPriceHistory(payload, container);
            assert.ok(container.innerHTML.indexOf('No price history available') !== -1);
        }
        assert.strictEqual(app.page.lastPriceData, undefined);
        assert.strictEqual(app.calls.trend, 0);
        assert.strictEqual(app.calls.decision, 0);
        assert.strictEqual(app.calls.strategy, 0);
        assert.strictEqual(app.calls.lastView.length, 0);
    }

    // A full price history fills the trend summary, price badge, candlestick
    // chart, indicator panels, statistics, date labels, and news marker.
    {
        const app = makeApp();
        const page = app.page;
        const container = node(app, 'price-history-data');
        const history = makeHistory(130);
        const scoped = history.slice(-121);
        const last = scoped[scoped.length - 1];

        vm.runInContext(
            "fundamentalsData = { fiftyTwoWeekHigh: 180, fiftyTwoWeekLow: 90 };"
                + " currentTicker = 'AAPL'; currentViewToken = 'view-1';",
            page
        );
        page.newsArticles = [{
            dateStr: last.Date,
            title: 'Earnings "beat" & guidance',
            link: 'https://example.test/n?a=1&b=2',
            sentiment: 'positive'
        }];

        page.renderPriceHistory({ symbol: 'AAPL', data: history }, container);

        assert.strictEqual(page.lastPriceData.data.length, 121);
        assert.strictEqual(page.lastPriceData.symbol, 'AAPL');
        assert.strictEqual(page.currentPrice, last.Close);
        assert.deepStrictEqual(app.calls.lastView, [['AAPL', last.Close, 'view-1']]);
        assert.strictEqual(app.calls.trend, 1);
        assert.strictEqual(app.calls.decision, 1);
        assert.strictEqual(app.calls.strategy, 1);

        const trend = node(app, 'price-trend-summary').innerHTML;
        assert.ok(trend.indexOf('Price Change') !== -1);
        assert.ok(trend.indexOf('1D: ▲') !== -1);
        assert.ok(trend.indexOf('1W: ▲') !== -1);
        assert.ok(trend.indexOf('1M: ▲') !== -1);
        assert.ok(trend.indexOf('52W Range') !== -1);
        assert.ok(trend.indexOf('High: $180.00') !== -1);
        assert.ok(trend.indexOf('Low: $90.00') !== -1);
        assert.ok(trend.indexOf('Volume') !== -1);
        assert.ok(trend.indexOf('% vs avg') !== -1);

        const price = node(app, 'stock-price').innerHTML;
        assert.ok(price.indexOf('$164.50') !== -1);
        assert.ok(price.indexOf('text-success') !== -1);
        assert.ok(price.indexOf('▲') !== -1);
        assert.ok(price.indexOf('(121d)') !== -1);

        const html = container.innerHTML;
        assert.ok(html.indexOf('Up Day') !== -1);
        assert.ok(html.indexOf('Down Day') !== -1);
        assert.ok(html.indexOf('SMA 20') !== -1);
        assert.ok(html.indexOf('SMA 50') !== -1);
        assert.ok(html.indexOf('Bollinger Bands') !== -1);
        assert.ok(html.indexOf('RSI (14)') !== -1);
        assert.ok(html.indexOf('MACD Histogram (Count: 121)') !== -1);
        assert.ok(html.indexOf('Stochastic (14)') !== -1);
        const minPrice = Math.min(...scoped.map((row) => row.Low));
        const maxPrice = Math.max(...scoped.map((row) => row.High));
        assert.ok(html.indexOf('Latest Close:</strong> $164.50') !== -1);
        assert.ok(html.indexOf('High:</strong> $' + maxPrice.toFixed(2)) !== -1);
        assert.ok(html.indexOf('Low:</strong> $' + minPrice.toFixed(2)) !== -1);
        assert.ok(html.indexOf('SMA 20:</strong> $') !== -1);
        assert.ok(html.indexOf('SMA 50:</strong> $') !== -1);
        assert.ok(html.indexOf('RSI:</strong> ') !== -1);
        assert.ok(html.indexOf('MACD Hist:</strong> ') !== -1);
        assert.ok(html.indexOf('Stoch:</strong> ') !== -1);
        assert.ok(html.indexOf('ADX:</strong> ') !== -1);
        assert.ok(html.indexOf('>01/10<') !== -1);
        assert.ok(html.indexOf('>05/10<') !== -1);
        assert.ok(
            html.indexOf(
                'title="' + last.Date + ': O:$' + last.Open.toFixed(2)
                + ' H:$' + last.High.toFixed(2)
                + ' L:$' + last.Low.toFixed(2)
                + ' C:$' + last.Close.toFixed(2) + '"'
            ) !== -1
        );
        assert.ok(html.indexOf('href="https://example.test/n?a=1&amp;b=2"') !== -1);
        assert.strictEqual(
            (html.match(/target="_blank" rel="noopener noreferrer"/g) || []).length,
            1
        );
        assert.ok(html.indexOf('title="Earnings &quot;beat&quot; &amp; guidance"') !== -1);
        assert.ok(html.indexOf('🟢') !== -1);
        assert.ok(html.indexOf('color: #047857;') !== -1);

        const ind = page.technicalIndicators;
        for (const key of ['rsi', 'macd', 'macdSignal', 'macdHistogram', 'stochastic',
            'adx', 'sma20', 'sma50', 'bbUpper', 'bbLower']) {
            assert.ok(
                typeof ind[key] === 'number' && Number.isFinite(ind[key]),
                'expected finite technical indicator ' + key + ', got ' + ind[key]
            );
        }
    }

    // News markers only link absolute http(s) URLs; missing or hostile
    // provider schemes render an inert marker with the escaped title.
    {
        const app = makeApp();
        const page = app.page;
        const container = node(app, 'price-history-data');
        const history = makeHistory(3);
        const last = history[history.length - 1];
        const cases = [
            ['http://example.test/news?a=1&b=2', true],
            ['https://example.test/secure', true],
            ['javascript:alert(1)', false],
            ['data:text/html,<script>alert(1)</script>', false],
            [null, false]
        ];
        for (const [link, safe] of cases) {
            page.newsArticles = [{
                dateStr: last.Date,
                title: 'Marker <title>',
                link: link,
                sentiment: 'negative'
            }];
            page.renderPriceHistory({ data: history }, container);
            const html = container.innerHTML;
            assert.ok(html.indexOf('title="Marker &lt;title&gt;"') !== -1);
            assert.ok(html.indexOf('🔴') !== -1);
            assert.strictEqual(html.indexOf('<script>'), -1);
            if (safe) {
                assert.ok(html.indexOf('href="' + link.replace(/&/g, '&amp;') + '"') !== -1);
                assert.strictEqual(
                    (html.match(/target="_blank" rel="noopener noreferrer"/g) || []).length,
                    1
                );
            } else {
                assert.strictEqual(html.indexOf('href='), -1);
                assert.strictEqual(html.indexOf('target="_blank"'), -1);
                assert.strictEqual(html.indexOf('javascript:'), -1);
                assert.strictEqual(html.indexOf('data:text'), -1);
            }
        }
    }

    // A short history omits the unavailable weekly and monthly changes but
    // still renders the chart statistics.
    {
        const app = makeApp();
        const page = app.page;
        const container = node(app, 'price-history-data');
        const history = makeHistory(3);
        page.newsArticles = [];

        page.renderPriceHistory({ data: history }, container);

        assert.strictEqual(page.lastPriceData.data.length, 3);
        const trend = node(app, 'price-trend-summary').innerHTML;
        assert.ok(trend.indexOf('1D: ▲') !== -1);
        assert.ok(trend.indexOf('1W:') === -1);
        assert.ok(trend.indexOf('1M:') === -1);
        const price = node(app, 'stock-price').innerHTML;
        assert.ok(price.indexOf('(3d)') !== -1);
        assert.ok(container.innerHTML.indexOf('MACD Histogram (Count: 3)') !== -1);
        assert.ok(container.innerHTML.indexOf('RSI:</strong> N/A') !== -1);
        assert.ok(container.innerHTML.indexOf('Stoch:</strong> N/A') !== -1);
    }

    // Analyst targets hide the enclosing card on invalid payloads and render
    // a metric table with escaped tooltips and quality indicators.
    {
        const app = makeApp();
        const page = app.page;
        const container = node(app, 'analyst-targets-data');
        const card = makeElement('card');
        container.closest = function (selector) {
            return selector === '.card' ? card : null;
        };

        page.renderAnalystTargets(null, container);
        assert.strictEqual(card.style.display, 'none');
        container.innerHTML = 'stale';
        page.renderAnalystTargets('not an object', container);
        assert.strictEqual(container.innerHTML, 'stale');

        page.renderAnalystTargets({
            currentPrice: 100,
            targetHighPrice: 150,
            targetMeanPrice: 105,
            targetLowPrice: 80,
            targetMedianPrice: 90
        }, container);
        const html = container.innerHTML;
        assert.ok(html.indexOf('data-tooltip="Most bullish analyst price target."') !== -1);
        assert.ok(metricRow(html, 'Current Price').indexOf('$100.00') !== -1);
        assert.ok(metricRow(html, 'Current Price').indexOf('◯') !== -1);
        assert.ok(metricRow(html, 'Current Price').indexOf('transparent') !== -1);

        const highRow = metricRow(html, 'Target High');
        assert.ok(highRow.indexOf('$150.00') !== -1);
        assert.ok(highRow.indexOf('background-color: #f0f8f4') !== -1);
        assert.ok(highRow.indexOf('↑') !== -1);
        assert.ok(highRow.indexOf('#137333') !== -1);

        const meanRow = metricRow(html, 'Target Mean');
        assert.ok(meanRow.indexOf('$105.00') !== -1);
        assert.ok(meanRow.indexOf('background-color: transparent') !== -1);
        assert.ok(meanRow.indexOf('→') !== -1);
        assert.ok(meanRow.indexOf('#4b5563') !== -1);

        const lowRow = metricRow(html, 'Target Low');
        assert.ok(lowRow.indexOf('$80.00') !== -1);
        assert.ok(lowRow.indexOf('background-color: #fef3f2') !== -1);
        assert.ok(lowRow.indexOf('↓') !== -1);
        assert.ok(lowRow.indexOf('#b91c1c') !== -1);

        const medianRow = metricRow(html, 'Target Median');
        assert.ok(medianRow.indexOf('$90.00') !== -1);
        assert.ok(medianRow.indexOf('background-color: #fef3f2') !== -1);
        assert.ok(medianRow.indexOf('↓') !== -1);

        page.renderAnalystTargets({
            currentPrice: 100,
            targetHighPrice: 110,
            targetMeanPrice: 120,
            targetLowPrice: 105,
            targetMedianPrice: 102
        }, container);
        const secondHtml = container.innerHTML;
        assert.ok(metricRow(secondHtml, 'Target High').indexOf('→') !== -1);
        assert.ok(metricRow(secondHtml, 'Target High').indexOf('transparent') !== -1);
        assert.ok(metricRow(secondHtml, 'Target Mean').indexOf('↑') !== -1);
        assert.ok(metricRow(secondHtml, 'Target Mean').indexOf('background-color: #f0f8f4') !== -1);
        assert.ok(metricRow(secondHtml, 'Target Low').indexOf('↑') !== -1);
        assert.ok(metricRow(secondHtml, 'Target Low').indexOf('background-color: #f0f8f4') !== -1);
        assert.ok(metricRow(secondHtml, 'Target Median').indexOf('→') !== -1);

        page.renderAnalystTargets({}, container);
        const sparseHtml = container.innerHTML;
        assert.strictEqual((sparseHtml.match(/N\/A/g) || []).length, 5);
        assert.ok(metricRow(sparseHtml, 'Target High').indexOf('◯') !== -1);
        assert.ok(metricRow(sparseHtml, 'Target High').indexOf('transparent') !== -1);
    }

    // Calendar payloads show the muted fallback for malformed data, hide the
    // card for empty events, and render each available event once.
    {
        const app = makeApp();
        const page = app.page;
        const container = node(app, 'calendar-data');
        const card = makeElement('card');
        container.closest = function (selector) {
            return selector === '.card' ? card : null;
        };

        page.renderCalendar(null, container);
        assert.ok(container.innerHTML.indexOf('No upcoming events') !== -1);
        page.renderCalendar('not an object', container);
        assert.ok(container.innerHTML.indexOf('No upcoming events') !== -1);

        container.innerHTML = 'stale';
        page.renderCalendar({}, container);
        assert.strictEqual(card.style.display, 'none');
        assert.strictEqual(container.innerHTML, 'stale');

        card.style.display = '';
        page.renderCalendar({
            'Dividend Date': '2026-12-20',
            'Ex-Dividend Date': '2026-12-18',
            'Earnings Date': ['2027-01-15', '2027-04-15']
        }, container);
        const html = container.innerHTML;
        assert.strictEqual((html.match(/class="news-item"/g) || []).length, 3);
        assert.ok(html.indexOf('💰 Dividend Date') !== -1);
        assert.ok(html.indexOf('📅 Ex-Dividend Date') !== -1);
        assert.ok(html.indexOf('📊 Earnings Date') !== -1);
        assert.ok(html.indexOf('2026-12-20') !== -1);
        assert.ok(html.indexOf('2026-12-18') !== -1);
        assert.ok(html.indexOf('2027-01-15') !== -1);
        assert.ok(html.indexOf('2027-04-15') === -1);

        card.style.display = '';
        page.renderCalendar({
            'Dividend Date': '2026-12-20',
            'Earnings Date': 'not-an-array'
        }, container);
        const partialHtml = container.innerHTML;
        assert.strictEqual((partialHtml.match(/class="news-item"/g) || []).length, 1);
        assert.ok(partialHtml.indexOf('💰 Dividend Date') !== -1);
        assert.ok(partialHtml.indexOf('Earnings Date') === -1);

        card.style.display = '';
        page.renderCalendar({ 'Earnings Date': [] }, container);
        assert.strictEqual(card.style.display, 'none');

        card.style.display = '';
        page.renderCalendar({
            'Dividend Date': '<img src=x onerror=alert(1)>'
        }, container);
        const escapedCalendar = container.innerHTML;
        assert.strictEqual(escapedCalendar.indexOf('<img'), -1);
        assert.ok(
            escapedCalendar.indexOf('&lt;img src=x onerror=alert(1)&gt;') !== -1
        );
    }

    // Price-history dates are escaped in tooltips and date labels.
    {
        const app = makeApp();
        const page = app.page;
        const container = node(app, 'price-history-data');
        const history = makeHistory(3);
        history[1].Date = '<img src=x onerror=alert(1)>';
        history[2].Date = '<img src=x onerror=alert(1)>';
        page.newsArticles = [];
        page.renderPriceHistory({ data: history }, container);
        const html = container.innerHTML;
        assert.strictEqual(html.indexOf('<img'), -1);
        assert.ok(html.indexOf('&lt;img src=x onerror=alert(1)&gt;') !== -1);
    }

    console.log('app.js price history, analyst target, and calendar tests passed');
}

run();
"""


@unittest.skipUnless(shutil.which("node"), "node is required for app.js tests")
class TestAppPriceHistoryTargetsCalendar(unittest.TestCase):
    """Run the real app.js price-history, analyst-target and calendar code in Node."""

    def test_price_history_targets_calendar_in_node(self):
        with tempfile.TemporaryDirectory() as tmp_dir:
            script = Path(tmp_dir) / "app_price_history_targets_calendar_node_test.js"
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
            "node app.js price-history/analyst-target/calendar tests failed:\n"
            + (result.stdout or "")
            + (result.stderr or ""),
        )


if __name__ == "__main__":
    unittest.main()
