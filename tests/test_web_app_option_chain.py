"""Execute the ``web/app.js`` option-chain renderer in Node.

The results page option-chain summary was only checked by source-string
assertions in ``tests/test_ui_static_files.py``. These tests run the real
script in a small deterministic DOM with in-memory storage, a fixed clock, and
a fake ``fetch``. They cover the empty and malformed payload fallbacks, the
columns-to-rows conversion, call and put merging, side labels, the per-side
summary statistics and quality indicators, table formatting, the 15-row cap
per side, and non-finite option number formatting. No browser or network is
used.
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

function node(app, id) {
    return app.document.getElementById(id);
}

function withCard(container) {
    const card = makeElement('card');
    card.style.display = '';
    container.closest = function (selector) {
        return selector === '.card' ? card : null;
    };
    return card;
}

function sideBlock(html, label) {
    const labelIndex = html.indexOf(label);
    assert.ok(labelIndex !== -1, 'missing option summary: ' + label);
    const start = html.lastIndexOf('<h4', labelIndex);
    const end = html.indexOf('</table>', labelIndex);
    assert.ok(start !== -1 && end !== -1, 'malformed option summary: ' + label);
    return html.slice(start, end + '</table>'.length);
}

function metricRow(html, label) {
    const start = html.indexOf(label);
    assert.ok(start !== -1, 'missing option metric row: ' + label);
    const rowStart = html.lastIndexOf('<tr', start);
    const rowEnd = html.indexOf('</tr>', start);
    assert.ok(rowStart !== -1 && rowEnd !== -1, 'malformed option metric row: ' + label);
    return html.slice(rowStart, rowEnd);
}

function hasValue(markup, value) {
    return markup.indexOf('>' + value + '<') !== -1;
}

function loadOptionFormatters() {
    const start = source.indexOf('const formatNum =');
    const end = source.indexOf('const rows = normalize(data)');
    assert.ok(start !== -1 && end > start, 'option-chain formatters were not found');
    const box = {};
    vm.createContext(box);
    vm.runInContext(
        source.slice(start, end)
            + '\nthis.formatNum = formatNum;\nthis.formatInt = formatInt;\nthis.formatIV = formatIV;',
        box
    );
    assert.strictEqual(typeof box.formatNum, 'function');
    assert.strictEqual(typeof box.formatInt, 'function');
    assert.strictEqual(typeof box.formatIV, 'function');
    return box;
}

function run() {
    // Missing, malformed, and empty option chains hide the enclosing card
    // without overwriting the container.
    {
        const app = boot();
        const container = node(app, 'option-chain-data');
        const card = withCard(container);
        const payloads = [
            null,
            undefined,
            {},
            [],
            { calls: [], puts: [] },
            { calls: {}, puts: {} },
            { calls: { strike: {} }, puts: { strike: {} } },
            'bad',
            42
        ];
        for (const payload of payloads) {
            card.style.display = '';
            container.innerHTML = 'stale';
            app.renderOptionChain(payload, container);
            assert.strictEqual(card.style.display, 'none', JSON.stringify(payload));
            assert.strictEqual(container.innerHTML, 'stale', JSON.stringify(payload));
        }

        // A detached container with no enclosing card still falls back cleanly.
        const detached = makeElement('detached');
        detached.innerHTML = 'untouched';
        app.renderOptionChain({}, detached);
        assert.strictEqual(detached.innerHTML, 'untouched');
    }

    // A raw columns payload (the shape returned by the API) is converted into
    // rows per index and treated as calls. Its summary uses the sorted rows,
    // formats integers and implied volatility, and renders tooltips.
    {
        const app = boot();
        const container = node(app, 'option-chain-data');
        const card = withCard(container);
        app.renderOptionChain({
            contractSymbol: { 0: 'AAA', 1: 'BBB' },
            strike: { 0: 105, 1: 95 },
            lastPrice: { 0: 1.5, 1: 2.5 },
            bid: { 0: 1.4, 1: 2.4 },
            ask: { 0: 1.6, 1: 2.6 },
            change: { 0: 0.2, 1: -0.3 },
            percentChange: { 0: 15, 1: -10 },
            volume: { 0: 1500, 1: 12000 },
            openInterest: { 0: 600, 1: 5500 },
            impliedVolatility: { 0: 0.4, 1: 0.2 },
            inTheMoney: { 0: false, 1: true }
        }, container);

        assert.strictEqual(card.style.display, '');
        const html = container.innerHTML;
        assert.ok(html.indexOf('Option chain summary with top 2 calls and puts by strike') !== -1);
        assert.ok(html.indexOf('📞 Call Options') !== -1);
        assert.ok(html.indexOf('📍 Put Options') === -1);
        assert.ok(html.indexOf('class="tooltip-wrapper"') !== -1);
        assert.ok(
            html.indexOf(
                'data-tooltip="Options with intrinsic value. Call: strike &lt; price, Put: strike &gt; price."'
            ) !== -1
        );

        const calls = sideBlock(html, '📞 Call Options');

        const itm = metricRow(calls, 'In-The-Money');
        assert.ok(hasValue(itm, '1/2'));
        assert.ok(itm.indexOf('background-color: transparent;') !== -1);
        assert.ok(itm.indexOf('◯') !== -1);
        assert.ok(itm.indexOf('#4b5563') !== -1);

        const volume = metricRow(calls, 'Total Volume');
        assert.ok(hasValue(volume, (13500).toLocaleString()));
        assert.ok(volume.indexOf('background-color: #f0f8f4;') !== -1);
        assert.ok(volume.indexOf('↑') !== -1);
        assert.ok(volume.indexOf('#137333') !== -1);

        const openInterest = metricRow(calls, 'Open Interest');
        assert.ok(hasValue(openInterest, (6100).toLocaleString()));
        assert.ok(openInterest.indexOf('background-color: #f0f8f4;') !== -1);

        const impliedVol = metricRow(calls, 'Avg Implied Vol');
        assert.ok(hasValue(impliedVol, '30.0%'));
        assert.ok(impliedVol.indexOf('background-color: transparent;') !== -1);
        assert.ok(impliedVol.indexOf('◯') !== -1);
    }

    // Call arrays and put column maps merge into separate summaries. Alias
    // field names, side labels, neutral and poor metric indicators, and the
    // zero-value implied volatility display are all covered.
    {
        const app = boot();
        const container = node(app, 'option-chain-data');
        withCard(container);
        app.renderOptionChain({
            calls: [
                {
                    contractSymbol: 'C1',
                    strike: 100,
                    lastPrice: 1.1,
                    bid: 1.0,
                    ask: 1.2,
                    change: 0.1,
                    percentChange: 5,
                    volume: 500,
                    openInterest: 100,
                    impliedVolatility: 0.7,
                    inTheMoney: true,
                    lastTradeDate: '2026-12-01'
                },
                {
                    contractSymbol: 'C2',
                    strike: 110,
                    lastPrice: 2.2,
                    bid: 2.1,
                    ask: 2.3,
                    change: -0.1,
                    percentChange: -2,
                    volume: 8000,
                    openInterest: 5100,
                    impliedVolatility: 0.4,
                    inTheMoney: false,
                    lastTradeDate: '2026-12-02'
                }
            ],
            puts: {
                symbol: { 0: 'P1', 1: 'P2' },
                Strike: { 0: 100, 1: 110 },
                LastPrice: { 0: 1, 1: 2 },
                Bid: { 0: 0.9, 1: 1.9 },
                Ask: { 0: 1.1, 1: 2.1 },
                Change: { 0: -0.1, 1: 0.2 },
                PercentChange: { 0: -5, 1: 10 },
                Volume: { 0: 200, 1: 300 },
                OpenInterest: { 0: 250, 1: 250 },
                ImpliedVolatility: { 0: 0, 1: 0 },
                inTheMoneyFlag: { 0: false, 1: false },
                lastTrade: { 0: '2026-12-01', 1: '2026-12-02' }
            }
        }, container);

        const html = container.innerHTML;
        const callIndex = html.indexOf('📞 Call Options');
        const putIndex = html.indexOf('📍 Put Options');
        assert.ok(callIndex !== -1, 'the call side label is present');
        assert.ok(putIndex !== -1, 'the put side label is present');
        assert.ok(callIndex < putIndex, 'calls render before puts');

        const calls = sideBlock(html, '📞 Call Options');
        assert.ok(hasValue(metricRow(calls, 'In-The-Money'), '1/2'));
        assert.ok(hasValue(metricRow(calls, 'Total Volume'), (8500).toLocaleString()));
        assert.ok(hasValue(metricRow(calls, 'Open Interest'), (5200).toLocaleString()));
        assert.ok(hasValue(metricRow(calls, 'Avg Implied Vol'), '55.0%'));
        const callVolume = metricRow(calls, 'Total Volume');
        assert.ok(callVolume.indexOf('background-color: transparent;') !== -1);
        assert.ok(callVolume.indexOf('→') !== -1);
        assert.ok(callVolume.indexOf('#4b5563') !== -1);
        const callItm = metricRow(calls, 'In-The-Money');
        assert.ok(callItm.indexOf('background-color: transparent;') !== -1);
        assert.ok(callItm.indexOf('◯') !== -1);
        const callOi = metricRow(calls, 'Open Interest');
        assert.ok(callOi.indexOf('background-color: #f0f8f4;') !== -1);
        assert.ok(callOi.indexOf('↑') !== -1);
        const callIv = metricRow(calls, 'Avg Implied Vol');
        assert.ok(callIv.indexOf('background-color: #f0f8f4;') !== -1);
        assert.ok(callIv.indexOf('⚡') !== -1);

        const puts = sideBlock(html, '📍 Put Options');
        const putItm = metricRow(puts, 'In-The-Money');
        assert.ok(hasValue(putItm, '0/2'));
        assert.ok(putItm.indexOf('background-color: #fef3f2;') !== -1);
        assert.ok(putItm.indexOf('✗') !== -1);
        assert.ok(putItm.indexOf('#b91c1c') !== -1);
        const putVolume = metricRow(puts, 'Total Volume');
        assert.ok(hasValue(putVolume, (500).toLocaleString()));
        assert.ok(putVolume.indexOf('background-color: #fef3f2;') !== -1);
        assert.ok(putVolume.indexOf('↓') !== -1);
        const putOi = metricRow(puts, 'Open Interest');
        assert.ok(hasValue(putOi, (500).toLocaleString()));
        assert.ok(putOi.indexOf('background-color: #fef3f2;') !== -1);
        assert.ok(putOi.indexOf('↓') !== -1);
        const putIv = metricRow(puts, 'Avg Implied Vol');
        assert.ok(hasValue(putIv, '0.0%'));
        assert.ok(putIv.indexOf('background-color: #fef3f2;') !== -1);
        assert.ok(putIv.indexOf('⊗') !== -1);
    }

    // A flat array with explicit side labels is split per side; a row without
    // a side defaults to calls, matching the columns-only API shape.
    {
        const app = boot();
        const container = node(app, 'option-chain-data');
        withCard(container);
        app.renderOptionChain([
            {
                symbol: 'C1',
                strike: 100,
                volume: 11000,
                openInterest: 10,
                impliedVolatility: 0.1,
                inTheMoney: true,
                side: 'Call'
            },
            {
                symbol: 'P1',
                strike: 100,
                volume: 2000,
                openInterest: 6000,
                impliedVolatility: 0.6,
                inTheMoney: 1,
                side: 'Put'
            },
            { strike: 105, volume: 200 }
        ], container);

        const html = container.innerHTML;
        const calls = sideBlock(html, '📞 Call Options');
        const puts = sideBlock(html, '📍 Put Options');

        assert.ok(hasValue(metricRow(calls, 'In-The-Money'), '1/2'));
        assert.ok(hasValue(metricRow(calls, 'Total Volume'), (11200).toLocaleString()));
        assert.ok(hasValue(metricRow(calls, 'Open Interest'), (10).toLocaleString()));
        assert.ok(hasValue(metricRow(calls, 'Avg Implied Vol'), '5.0%'));
        const callVolume = metricRow(calls, 'Total Volume');
        assert.ok(callVolume.indexOf('background-color: #f0f8f4;') !== -1);
        assert.ok(callVolume.indexOf('↑') !== -1);
        const callOi = metricRow(calls, 'Open Interest');
        assert.ok(callOi.indexOf('background-color: #fef3f2;') !== -1);
        assert.ok(callOi.indexOf('↓') !== -1);
        const callIv = metricRow(calls, 'Avg Implied Vol');
        assert.ok(callIv.indexOf('background-color: #fef3f2;') !== -1);
        assert.ok(callIv.indexOf('⊗') !== -1);

        assert.ok(hasValue(metricRow(puts, 'In-The-Money'), '1/1'));
        assert.ok(hasValue(metricRow(puts, 'Total Volume'), (2000).toLocaleString()));
        assert.ok(hasValue(metricRow(puts, 'Open Interest'), (6000).toLocaleString()));
        assert.ok(hasValue(metricRow(puts, 'Avg Implied Vol'), '60.0%'));
        const putVolume = metricRow(puts, 'Total Volume');
        assert.ok(putVolume.indexOf('background-color: transparent;') !== -1);
        assert.ok(putVolume.indexOf('→') !== -1);
        const putItm = metricRow(puts, 'In-The-Money');
        assert.ok(putItm.indexOf('background-color: #f0f8f4;') !== -1);
        assert.ok(putItm.indexOf('✓') !== -1);
        const putOi = metricRow(puts, 'Open Interest');
        assert.ok(putOi.indexOf('background-color: #f0f8f4;') !== -1);
        assert.ok(putOi.indexOf('↑') !== -1);
        const putIv = metricRow(puts, 'Avg Implied Vol');
        assert.ok(putIv.indexOf('background-color: #f0f8f4;') !== -1);
        assert.ok(putIv.indexOf('⚡') !== -1);
    }

    // Each side keeps only its 15 lowest strikes after sorting and labels the
    // summary with that capped count.
    {
        const app = boot();
        const container = node(app, 'option-chain-data');
        withCard(container);
        const makeRows = function (prefix) {
            const rows = [];
            for (let i = 0; i < 20; i++) {
                rows.push({
                    symbol: prefix + i,
                    strike: 100 + i,
                    volume: 100,
                    openInterest: 10,
                    impliedVolatility: 0.25,
                    inTheMoney: true
                });
            }
            return rows.reverse();
        };
        app.renderOptionChain({
            calls: makeRows('C'),
            puts: makeRows('P')
        }, container);

        const html = container.innerHTML;
        assert.ok(html.indexOf('Option chain summary with top 15 calls and puts by strike') !== -1);
        assert.strictEqual((html.match(/>15\/15</g) || []).length, 2);
        assert.strictEqual(html.indexOf('>20/20<'), -1);
        const cappedVolume = '>' + (1500).toLocaleString() + '<';
        assert.strictEqual(html.split(cappedVolume).length - 1, 2);
        assert.strictEqual(html.indexOf('>' + (2000).toLocaleString() + '<'), -1);
        const calls = sideBlock(html, '📞 Call Options');
        const puts = sideBlock(html, '📍 Put Options');
        assert.ok(hasValue(metricRow(calls, 'Avg Implied Vol'), '25.0%'));
        assert.ok(hasValue(metricRow(puts, 'Avg Implied Vol'), '25.0%'));
    }

    // The local helpers reject null, non-numeric, and non-finite values.
    // Implied volatility above 5 is already a percent and stays unscaled.
    {
        const fmt = loadOptionFormatters();
        assert.strictEqual(fmt.formatNum(1.2), '1.20');
        assert.strictEqual(fmt.formatNum('3.5', 1), '3.5');
        assert.strictEqual(fmt.formatInt(13500), (13500).toLocaleString());
        assert.strictEqual(fmt.formatInt('42'), (42).toLocaleString());
        assert.strictEqual(fmt.formatInt(0), (0).toLocaleString());
        assert.strictEqual(fmt.formatIV(0.2), '20.0%');
        assert.strictEqual(fmt.formatIV(0), '0.0%');
        assert.strictEqual(fmt.formatIV(5), '500.0%');
        assert.strictEqual(fmt.formatIV(6), '6.00');
        [null, undefined, NaN, Infinity, -Infinity, 'nope', 'NaN', 'Infinity'].forEach(function (input) {
            assert.strictEqual(fmt.formatNum(input), '—', 'formatNum ' + String(input));
            assert.strictEqual(fmt.formatInt(input), '—', 'formatInt ' + String(input));
            assert.strictEqual(fmt.formatIV(input), '—', 'formatIV ' + String(input));
        });
    }

    // A chain whose totals are non-finite renders the em-dash fallback and a
    // neutral indicator, never Infinity, NaN, or the infinity glyph.
    {
        const app = boot();
        const container = node(app, 'option-chain-data');
        withCard(container);
        app.renderOptionChain({
            calls: [
                {
                    contractSymbol: 'INF',
                    strike: 100,
                    bid: Infinity,
                    ask: NaN,
                    lastPrice: -Infinity,
                    volume: Infinity,
                    openInterest: -Infinity,
                    impliedVolatility: Infinity,
                    inTheMoney: true
                }
            ]
        }, container);
        const html = container.innerHTML;
        assert.strictEqual(html.indexOf('Infinity'), -1, html);
        assert.strictEqual(html.indexOf('NaN'), -1, html);
        assert.strictEqual(html.indexOf('∞'), -1, html);
        const calls = sideBlock(html, '📞 Call Options');
        ['Total Volume', 'Open Interest', 'Avg Implied Vol'].forEach(function (label) {
            const row = metricRow(calls, label);
            assert.ok(hasValue(row, '—'), label + ' ' + row);
            assert.ok(row.indexOf('background-color: transparent;') !== -1, label);
            assert.ok(row.indexOf('◯') !== -1, label);
            assert.ok(row.indexOf('#4b5563') !== -1, label);
        });
    }

    console.log('app.js option-chain tests passed');
}

run();
"""


@unittest.skipUnless(shutil.which("node"), "node is required for app.js tests")
class TestAppOptionChain(unittest.TestCase):
    """Run the real app.js option-chain renderer in Node."""

    def test_option_chain_in_node(self):
        with tempfile.TemporaryDirectory() as tmp_dir:
            script = Path(tmp_dir) / "app_option_chain_node_test.js"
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
            "node app.js option-chain tests failed:\n"
            + (result.stdout or "")
            + (result.stderr or ""),
        )


if __name__ == "__main__":
    unittest.main()
