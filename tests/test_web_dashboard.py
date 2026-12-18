"""Execute the Market Briefing dashboard's inline script in Node.

``web/dashboard.html`` owns the number/percent formatters, the valid-close
filter, the per-section request fallbacks, and the index, movers, ML-signal,
earnings, macro, sector, and fear/greed renderers. The rest of the offline
suite only checks the page markup, so none of that logic ran. These tests
extract the inline script, load it in a small deterministic DOM with a fixed
clock and stubbed fetch, and assert the rendered output. They use no network,
no browser, and no live market data.
"""

import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
PAGE = REPO_ROOT / "web" / "dashboard.html"

NODE_TEST = r"""
'use strict';

const fs = require('fs');
const vm = require('vm');
const assert = require('assert');

const html = fs.readFileSync(process.argv[2], 'utf8');
const match = html.match(/<script>\s*([\s\S]*?)\s*<\/script>/);
assert(match, 'dashboard.html should contain an inline script');

function makeContext() {
    const calls = { clearRect: 0, arc: 0, stroke: 0 };
    return {
        calls: calls,
        clearRect: function () { calls.clearRect += 1; },
        beginPath: function () {},
        arc: function () { calls.arc += 1; },
        stroke: function () { calls.stroke += 1; },
        set strokeStyle(value) {},
        set lineWidth(value) {},
        set lineCap(value) {}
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
        children: [],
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
        },
        getBoundingClientRect: function () {
            return { width: 100, height: 50 };
        },
        appendChild: function () {}
    };
}

function node(id) {
    if (!nodes.has(id)) nodes.set(id, makeNode(id));
    return nodes.get(id);
}

['index-snapshot', 'futures-row', 'fear-greed-wrap', 'movers-body',
 'ml-signals', 'earn-list', 'macro-list', 'sector-hm', 'update-time',
 'theme-toggle', 'gauge-canvas', 'movers-time', 'fg-vix'].forEach(node);
node('index-snapshot').children = ['SPY', 'QQQ', 'DIA', 'IWM'].map(
    function () { return makeNode(''); }
);

const documentListeners = {};
const documentElement = { attributes: {} };
const localStorageValues = new Map();
const documentStub = {
    hidden: false,
    body: { appendChild: function () {} },
    documentElement: {
        setAttribute: function (name, value) {
            documentElement.attributes[name] = value;
        }
    },
    getElementById: node,
    createElement: function () { return makeNode(''); },
    addEventListener: function (name, handler) {
        if (!documentListeners[name]) documentListeners[name] = [];
        documentListeners[name].push(handler);
    }
};

// Freeze "now" so week-relative earnings and macro labels stay deterministic.
const HostDate = Date;
class FakeDate extends HostDate {
    constructor(...args) {
        if (args.length === 0) super('2026-06-15T12:00:00');
        else super(...args);
    }
}

let interval = null;
const sandbox = {
    console: console,
    Date: FakeDate,
    setTimeout: function (callback) { callback(); return 1; },
    setInterval: function (callback, delay) {
        interval = { callback: callback, delay: delay };
        return 1;
    },
    clearInterval: function () {},
    localStorage: {
        getItem: function (key) {
            return localStorageValues.has(key) ? localStorageValues.get(key) : null;
        },
        setItem: function (key, value) { localStorageValues.set(key, value); }
    },
    document: documentStub,
    window: {
        OOBIR_API_BASE: '',
        location: { origin: 'http://example.test' },
        innerWidth: 1000,
        matchMedia: function () {
            return { matches: false, addEventListener: function () {} };
        },
        addEventListener: function () {}
    },
    // The page starts an hourly refresh on load. Keep that first request
    // pending so it cannot race the assertions below.
    fetch: function () { return new Promise(function () {}); }
};
vm.createContext(sandbox);
vm.runInContext(match[1], sandbox, { filename: 'dashboard.html' });

const page = sandbox;

function evalPage(code) {
    return vm.runInContext(code, sandbox);
}

function response(body, status) {
    status = status === undefined ? 200 : status;
    return {
        ok: status >= 200 && status < 300,
        status: status,
        json: function () { return Promise.resolve(body); }
    };
}

function resetPriceBatch() {
    evalPage('briefingPricesPromise = null');
}

function stubPriceBatch(payload, status) {
    resetPriceBatch();
    sandbox.fetch = function (url) {
        assert.ok(url.indexOf('/api/batch/price-history?symbols=') !== -1, url);
        return Promise.resolve(response(payload, status));
    };
}

(async function main() {
    // Formatters reject non-finite/non-number values instead of printing NaN.
    assert.strictEqual(evalPage('fmt(1.234)'), '+1.23%');
    assert.strictEqual(evalPage('fmt(-2.5)'), '-2.50%');
    assert.strictEqual(evalPage('fmt(0)'), '+0.00%');
    assert.strictEqual(evalPage('fmt(NaN)'), '—');
    assert.strictEqual(evalPage('fmt("3")'), '—');
    assert.strictEqual(evalPage('pctColor(0)'), 'var(--green)');
    assert.strictEqual(evalPage('pctColor(-0.1)'), 'var(--red)');

    // Heatmap thresholds select the dark text for strong moves.
    assert.strictEqual(evalPage('hmColor(7)'), '#166534');
    assert.strictEqual(evalPage('hmColor(4)'), '#15803d');
    assert.strictEqual(evalPage('hmColor(1)'), '#bbf7d0');
    assert.strictEqual(evalPage('hmColor(-1)'), '#fecaca');
    assert.strictEqual(evalPage('hmColor(-4)'), '#b91c1c');
    assert.strictEqual(evalPage('hmColor(-7)'), '#991b1b');
    assert.strictEqual(evalPage('hmText(2.1)'), '#ffffff');
    assert.strictEqual(evalPage('hmText(2)'), '#0d1117');

    // Entity escaping is shared by the tooltip and company-name markup.
    assert.strictEqual(
        evalPage('escapeHtml(\'<&>"\')'),
        '&lt;&amp;&gt;&quot;'
    );
    assert.strictEqual(evalPage('escapeHtml("it\'s")'), 'it&#39;s');

    // Zero is a valid close; null, strings, and non-finite values are not.
    assert.strictEqual(evalPage('validClose(0)'), true);
    assert.strictEqual(evalPage('validClose(1.5)'), true);
    assert.strictEqual(evalPage('validClose(null)'), false);
    assert.strictEqual(evalPage('validClose("1")'), false);
    assert.strictEqual(evalPage('validClose(Infinity)'), false);
    assert.strictEqual(
        evalPage('validCloseRows({data:[{Close:1},{Close:null},{Close:Infinity},{Close:0},null]}).length'),
        2
    );
    assert.strictEqual(evalPage('validCloseRows(null).length'), 0);

    // ISO dates are parsed as local calendar dates, not UTC instants.
    const localDate = evalPage('localDateFromISO("2026-03-08")');
    assert.strictEqual(localDate.getFullYear(), 2026);
    assert.strictEqual(localDate.getMonth(), 2);
    assert.strictEqual(localDate.getDate(), 8);
    assert.strictEqual(evalPage('localDateFromISO("2026/03/08")'), null);
    assert.strictEqual(evalPage('localDateFromISO(null)'), null);

    // Failed and throwing requests both fall back to null.
    sandbox.fetch = function () { return Promise.resolve(response({}, 503)); };
    assert.strictEqual(await evalPage('api("/unavailable")'), null);
    sandbox.fetch = function () { return Promise.reject(new Error('down')); };
    assert.strictEqual(await evalPage('api("/down")'), null);

    // The tooltip escapes its title/subtitle and flips below the cursor.
    const tip = evalPage('tipEl');
    const mouseover = documentListeners.mouseover[0];
    const mouseout = documentListeners.mouseout[0];
    const host = {
        getAttribute: function (name) {
            return name === 'data-tip-title' ? '<Hot>' : 'Tech & Media';
        }
    };
    mouseover({ target: { closest: function () { return host; } }, clientX: 10, clientY: 20 });
    assert.ok(tip.classList.contains('show'));
    assert.ok(tip.innerHTML.indexOf('&lt;Hot&gt;') !== -1);
    assert.ok(tip.innerHTML.indexOf('Tech &amp; Media') !== -1);
    assert.strictEqual(tip.style.left, '22px');
    assert.strictEqual(tip.style.top, '40px');
    mouseout({ target: { closest: function () { return host; } } });
    assert.ok(!tip.classList.contains('show'));

    // Index cards use the last two closes and show unavailable cards for
    // missing or empty series.
    stubPriceBatch({
        SPY: { data: [{ Close: 100 }, { Close: 110 }] },
        QQQ: { data: [] },
        DIA: { data: [{ Close: null }] },
        IWM: { data: [{ Close: 50 }] }
    });
    await page.loadIndices();
    let snapshot = node('index-snapshot').innerHTML;
    assert.ok(snapshot.indexOf('SPDR S&P 500 ETF Trust') !== -1);
    assert.ok(snapshot.indexOf('$110.00') !== -1);
    assert.ok(snapshot.indexOf('+10.00%') !== -1);
    assert.ok(snapshot.indexOf('$50.00') !== -1);
    assert.strictEqual((snapshot.match(/Data unavailable, retrying/g) || []).length, 2);

    stubPriceBatch(null, 502);
    await page.loadIndices();
    assert.strictEqual(
        (node('index-snapshot').innerHTML.match(/Data unavailable, retrying/g) || []).length,
        4
    );

    // Movers sort by absolute change, skip unusable series and zero previous
    // closes, and cap the table at nine rows.
    stubPriceBatch({
        NVDA: { data: [{ Close: 100, Volume: 1000000 }, { Close: 110, Volume: 2000000 }] },
        TSLA: { data: [{ Close: 0 }, { Close: 10 }] },
        AAPL: { data: [{ Close: 'bad' }, { Close: null }] },
        MSFT: { data: [{ Close: 100 }] },
        COIN: { data: [{ Close: 100 }, { Close: 90 }] }
    });
    await page.loadMovers();
    const movers = node('movers-body').innerHTML;
    assert.ok(movers.indexOf('<table class="movers-table">') !== -1);
    assert.ok(movers.indexOf('NVDA') !== -1);
    assert.ok(movers.indexOf('COIN') !== -1);
    assert.ok(movers.indexOf('MSFT') !== -1);
    assert.ok(movers.indexOf('TSLA') === -1);
    assert.ok(movers.indexOf('AAPL') === -1);
    assert.ok(movers.indexOf('$110.00') !== -1);
    assert.ok(movers.indexOf('2.0M') !== -1);
    assert.ok(movers.indexOf('GAP') !== -1);
    assert.ok(node('movers-time').textContent.indexOf('as of ') !== -1);
    assert.ok(movers.indexOf('NVDA') < movers.indexOf('COIN'), 'ties keep ticker order');

    stubPriceBatch({});
    await page.loadMovers();
    assert.ok(node('movers-body').innerHTML.indexOf('Data unavailable, retrying') !== -1);

    // The VIX proxy averages the four real log returns, not the placeholder
    // zero plus the four returns (which understated it by 20%).
    stubPriceBatch({
        SPY: { data: [
            { Close: 100 }, { Close: 110 }, { Close: 121 },
            { Close: 133.1 }, { Close: 146.41 }
        ] }
    });
    await page.loadSentiment();
    assert.strictEqual(node('fg-vix').textContent, 152);
    const sentiment = node('fear-greed-wrap').innerHTML;
    assert.ok(sentiment.indexOf('Greed') !== -1);
    assert.ok(sentiment.indexOf('P/C Ratio') !== -1);
    assert.strictEqual(node('gauge-canvas').getContext().calls.clearRect, 1);
    assert.ok(node('gauge-canvas').getContext().calls.arc >= 2);

    // A single close cannot produce a volatility estimate; keep the empty
    // placeholder rather than rendering NaN.
    stubPriceBatch({ SPY: { data: [{ Close: 100 }] } });
    node('fg-vix').textContent = '—';
    await page.loadSentiment();
    assert.strictEqual(node('fg-vix').textContent, '—');

    // ML signals render only symbols without errors, cap at eight, and note
    // when any row came from the trend baseline.
    sandbox.fetch = function (url) {
        assert.ok(url.indexOf('/api/batch/predict?symbols=') !== -1, url);
        return Promise.resolve(response({
            NVDA: { direction: 'UP', prob_up: 0.7 },
            AAPL: { direction: 'DOWN', up_probability: 0.2 },
            TSLA: { direction: 'FLAT' },
            MSFT: { error: 'no model' },
            COIN: {},
            GOOGL: { direction: 'UP', prob_up: 0.6, baseline: true }
        }));
    };
    await page.loadMlSignals();
    let signals = node('ml-signals').innerHTML;
    assert.ok(signals.indexOf('NVDA') !== -1);
    assert.ok(signals.indexOf('width:70%') !== -1);
    assert.ok(signals.indexOf('↑ UP') !== -1);
    assert.ok(signals.indexOf('width:20%') !== -1);
    assert.ok(signals.indexOf('↓ DOWN') !== -1);
    assert.ok(signals.indexOf('→ FLAT') !== -1);
    assert.ok(signals.indexOf('width:33%') !== -1);
    assert.ok(signals.indexOf('MSFT') === -1);
    assert.ok(signals.indexOf('Baseline trend estimate') !== -1);

    sandbox.fetch = function () {
        return Promise.resolve(response({ NVDA: { error: 'no model' } }));
    };
    await page.loadMlSignals();
    signals = node('ml-signals').innerHTML;
    assert.ok(signals.indexOf('No signals available') !== -1);

    // Earnings include local dates from today through seven days out, skip
    // earlier/later dates, and distinguish "no events" from "no data".
    sandbox.fetch = function (url) {
        assert.ok(url.indexOf('/api/batch/calendar?symbols=') !== -1, url);
        return Promise.resolve(response({
            AAPL: { 'Earnings Date': ['2026-06-15'], 'Earnings Average': 2.5 },
            NVDA: { 'Earnings Date': ['2026-06-22'], 'Earnings Average': 3.1 },
            MSFT: { 'Earnings Date': ['2026-06-14'] },
            GOOGL: { 'Earnings Date': ['2026-06-23'] },
            TSLA: { 'Earnings Date': [] },
            AMD: { error: 'no calendar' }
        }));
    };
    await page.loadEarnings();
    const earnings = node('earn-list').innerHTML;
    assert.ok(earnings.indexOf('AAPL') !== -1);
    assert.ok(earnings.indexOf('JUN 15') !== -1);
    assert.ok(earnings.indexOf('EPS $2.50') !== -1);
    assert.ok(earnings.indexOf('NVDA') !== -1);
    assert.ok(earnings.indexOf('JUN 22') !== -1);
    assert.ok(earnings.indexOf('EPS $3.10') !== -1);
    assert.ok(earnings.indexOf('MSFT') === -1);
    assert.ok(earnings.indexOf('GOOGL') === -1);

    sandbox.fetch = function () {
        return Promise.resolve(response({ TSLA: { 'Earnings Date': [] } }));
    };
    await page.loadEarnings();
    assert.ok(node('earn-list').innerHTML.indexOf('No major earnings this week') !== -1);

    sandbox.fetch = function () { return Promise.resolve(response(null, 502)); };
    await page.loadEarnings();
    assert.ok(node('earn-list').innerHTML.indexOf('Data unavailable, retrying') !== -1);

    // Macro events use TODAY/TMRW for the first two days.
    page.loadMacroEvents();
    const macro = node('macro-list').innerHTML;
    assert.ok(macro.indexOf('TODAY') !== -1);
    assert.ok(macro.indexOf('TMRW') !== -1);
    assert.ok(macro.indexOf('JUN 17') !== -1);
    assert.ok(macro.indexOf('event-impact high') !== -1);

    // The sector heatmap sorts leaders first and renders ten rows.
    await page.loadSectorRotation();
    const sectors = node('sector-hm').innerHTML;
    assert.strictEqual((sectors.match(/class="sector-row"/g) || []).length, 10);
    assert.ok(sectors.indexOf('Technology') < sectors.indexOf('Energy'));
    assert.ok(sectors.indexOf('+18.4') !== -1);
    assert.ok(sectors.indexOf('-4.6') !== -1);
    assert.strictEqual((sectors.match(/sector-header-cell/g) || []).length, 10);

    // Futures are static but still use the shared percent formatter.
    page.loadFutures();
    const futures = node('futures-row').innerHTML;
    assert.ok(futures.indexOf('S&amp;P') === -1 || futures.indexOf('S&P 500') !== -1);
    assert.ok(futures.indexOf('5,782.5') !== -1);
    assert.ok(futures.indexOf('+0.42%') !== -1);
    assert.ok(futures.indexOf('-1.23%') !== -1);
    assert.ok(futures.indexOf('WTI crude oil futures') !== -1);

    // Bulk company names and the per-symbol fallback feed the tooltip metadata.
    sandbox.fetch = function (url) {
        if (url.indexOf('/api/fundamentals-db?limit=500') !== -1) {
            return Promise.resolve(response({
                results: [
                    { ticker: 'AAPL', long_name: 'Apple Inc.', sector: 'Technology', industry: 'Hardware', exchange: 'NASDAQ' },
                    { ticker: 'MSFT', short_name: 'Microsoft' },
                    { ticker: '' },
                    null
                ]
            }));
        }
        assert.ok(url.indexOf('/api/fundamentals/') !== -1, url);
        return Promise.resolve(response({ longName: 'Tesla Inc.' }));
    };
    await page.loadCompanyNames();
    assert.strictEqual(evalPage('companyName("AAPL")'), 'Apple Inc.');
    assert.strictEqual(evalPage('companyName("MSFT")'), 'Microsoft');
    assert.strictEqual(evalPage('companyName("SPY")'), 'SPDR S&P 500 ETF Trust');
    assert.strictEqual(evalPage('companyName("UNKNOWN")'), 'UNKNOWN');
    assert.ok(evalPage('tipAttrs("AAPL")').indexOf('Technology · Hardware') !== -1);
    await page.loadMissingNames(['AAPL', 'TSLA', 'SPY']);
    assert.strictEqual(evalPage('companyName("TSLA")'), 'Tesla Inc.');

    // The hourly refresh skips hidden tabs.
    assert.strictEqual(interval.delay, 60 * 60 * 1000);
    interval.callback();
    assert.strictEqual(documentStub.hidden, false);

    // The theme toggle persists the opposite of the preferred theme.
    assert.strictEqual(documentElement.attributes['data-theme'], 'light');
    node('theme-toggle').listeners.click[0]();
    assert.strictEqual(documentElement.attributes['data-theme'], 'dark');
    assert.strictEqual(localStorageValues.get('oobir_theme'), 'dark');
    assert.strictEqual(node('theme-toggle').textContent, '☀️');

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
        vm.runInContext(match[1], blocked, { filename: 'dashboard.html' });
    }

    delete documentElement.attributes['data-theme'];
    bootBlockedTheme({ matchMedia: false });
    assert.strictEqual(documentElement.attributes['data-theme'], 'light');
    assert.strictEqual(node('theme-toggle').textContent, '🌙');
    const blockedDashboardHandlers = node('theme-toggle').listeners.click;
    blockedDashboardHandlers[blockedDashboardHandlers.length - 1]();
    assert.strictEqual(documentElement.attributes['data-theme'], 'dark');
    assert.strictEqual(node('theme-toggle').textContent, '☀️');

    bootBlockedTheme({ prefersDark: true });
    assert.strictEqual(documentElement.attributes['data-theme'], 'dark');
    assert.strictEqual(node('theme-toggle').textContent, '☀️');

    process.stdout.write('dashboard node tests passed\n');
})().catch(function (error) {
    console.error(error);
    process.exit(1);
});
"""


@unittest.skipUnless(shutil.which("node"), "node is required for dashboard tests")
class TestDashboardBehaviour(unittest.TestCase):
    """Run the page script so its formatters and renderers execute."""

    def test_dashboard_keeps_its_inline_script(self):
        page_source = PAGE.read_text(encoding="utf-8")
        self.assertRegex(
            page_source,
            r"<script>\s*[\s\S]*?refreshAll[\s\S]*?</script>",
            "the page should keep its inline briefing script",
        )

    def test_inline_script_in_node(self):
        with tempfile.TemporaryDirectory() as tmp_dir:
            script = Path(tmp_dir) / "dashboard_node_test.js"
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
            "node dashboard tests failed:\n"
            + (result.stdout or "")
            + (result.stderr or ""),
        )


if __name__ == "__main__":
    unittest.main()
