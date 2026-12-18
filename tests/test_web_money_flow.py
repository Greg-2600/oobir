"""Execute the money-flow page's inline script in Node.

``web/money-flow.html`` owns the period and direction controls, the money
formatters, the ranked card renderer, the request and empty/error states, and
the theme toggle. The other offline tests only check the page markup and the
HTTP route, so none of that browser logic ran. These tests load the real inline
script in a small deterministic DOM with stubbed ``fetch``. They use no network
and no browser.
"""

import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
PAGE = REPO_ROOT / "web" / "money-flow.html"

NODE_TEST = r"""
'use strict';

const fs = require('fs');
const vm = require('vm');
const assert = require('assert');

const html = fs.readFileSync(process.argv[2], 'utf8');
const match = html.match(/<script>\s*([\s\S]*?)\s*<\/script>/);
assert(match, 'money-flow.html should contain an inline script');

function escapeMarkup(value) {
    return String(value)
        .replace(/&/g, '&amp;')
        .replace(/</g, '&lt;')
        .replace(/>/g, '&gt;');
}

const nodes = new Map();
function makeNode(id) {
    const node = {
        id: id || '',
        className: '',
        style: {},
        dataset: {},
        children: [],
        listeners: {},
        classList: {
            _classes: new Set(),
            add: function (name) { this._classes.add(name); },
            remove: function (name) { this._classes.delete(name); },
            contains: function (name) { return this._classes.has(name); },
            toggle: function (name, force) {
                if (force) this._classes.add(name);
                else this._classes.delete(name);
            }
        },
        addEventListener: function (name, handler) {
            if (!this.listeners[name]) this.listeners[name] = [];
            this.listeners[name].push(handler);
        },
        appendChild: function (child) { this.children.push(child); }
    };
    let innerHTML = '';
    let textContent = '';
    Object.defineProperty(node, 'innerHTML', {
        get: function () { return innerHTML; },
        set: function (value) {
            innerHTML = String(value);
            this.children.length = 0;
        }
    });
    // Mirrors a text node closely enough for escapeHtml: assigning textContent
    // replaces any children and escapes markup in the resulting innerHTML.
    Object.defineProperty(node, 'textContent', {
        get: function () { return textContent; },
        set: function (value) {
            textContent = String(value);
            innerHTML = escapeMarkup(textContent);
            this.children.length = 0;
        }
    });
    return node;
}

function node(id) {
    if (!nodes.has(id)) nodes.set(id, makeNode(id));
    return nodes.get(id);
}

const PERIODS = ['day', 'week', 'month', '3month', '6month', 'year'];
['stocks-container', 'tab-in', 'tab-out', 'theme-toggle'].forEach(node);
PERIODS.forEach(function (period) { node('period-' + period); });
node('period-day').classList.add('active');
node('tab-in').classList.add('active');

const documentAttributes = {};
const documentListeners = {};
const localStorageValues = new Map();
const documentStub = {
    documentElement: {
        setAttribute: function (name, value) {
            documentAttributes[name] = value;
        },
        getAttribute: function (name) {
            return Object.prototype.hasOwnProperty.call(documentAttributes, name)
                ? documentAttributes[name]
                : null;
        }
    },
    getElementById: node,
    createElement: function () { return makeNode(''); },
    querySelectorAll: function (selector) {
        if (selector === '.period-btn') {
            return PERIODS.map(function (period) { return node('period-' + period); });
        }
        return [];
    },
    addEventListener: function (name, handler) {
        if (!documentListeners[name]) documentListeners[name] = [];
        documentListeners[name].push(handler);
    }
};

const sandbox = {
    console: {
        log: function () {},
        warn: function () {},
        error: function () {
            sandbox.pageError = Array.prototype.slice.call(arguments);
        }
    },
    localStorage: {
        getItem: function (key) {
            return localStorageValues.has(key) ? localStorageValues.get(key) : null;
        },
        setItem: function (key, value) {
            localStorageValues.set(key, String(value));
        }
    },
    document: documentStub,
    // Every request must be stubbed by the individual test.
    fetch: function () { return Promise.reject(new Error('unstubbed fetch')); },
    window: {
        OOBIR_API_BASE: 'https://api.example',
        location: { origin: 'https://page.example', href: '' },
        matchMedia: function () {
            return { matches: false, addEventListener: function () {} };
        }
    }
};
sandbox.pageError = null;
vm.createContext(sandbox);
vm.runInContext(match[1], sandbox, { filename: 'money-flow.html' });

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

function settle() {
    return new Promise(function (resolve) { setImmediate(resolve); });
}

function sample(overrides) {
    return Object.assign({
        symbol: 'AAPL',
        shortName: 'Apple Inc.',
        regularMarketPrice: 123.456,
        regularMarketChange: -1.234,
        regularMarketVolume: 2500000,
        marketCap: 2500000000000,
        moneyFlow: -5000000,
        periodChangePercent: -1.5
    }, overrides || {});
}

(async function main() {
    // ── Formatting helpers ──
    assert.strictEqual(evalPage('formatCurrency(null)'), 'N/A');
    assert.strictEqual(evalPage('formatCurrency(undefined)'), 'N/A');
    assert.strictEqual(evalPage('formatCurrency(12.3)'), '$12.30');
    assert.strictEqual(evalPage('formatCurrency("4.5")'), '$4.50');

    assert.strictEqual(evalPage('formatLargeNumber(null)'), 'N/A');
    assert.strictEqual(evalPage('formatLargeNumber(1500000000000)'), '$1.50T');
    assert.strictEqual(evalPage('formatLargeNumber(2500000000)'), '$2.50B');
    assert.strictEqual(evalPage('formatLargeNumber(1250000)'), '$1.25M');
    assert.strictEqual(evalPage('formatLargeNumber(1234)'), '$1.23K');
    assert.strictEqual(evalPage('formatLargeNumber(999.5)'), '$999.50');

    assert.strictEqual(evalPage('formatPercent(null)'), 'N/A');
    assert.strictEqual(evalPage('formatPercent(1.234)'), '+1.23%');
    assert.strictEqual(evalPage('formatPercent(0)'), '+0.00%');
    assert.strictEqual(evalPage('formatPercent(-1.5)'), '-1.50%');

    // Non-finite and non-numeric inputs keep the N/A fallback. They must not
    // render $Infinity, $NaN, or NaN%.
    ['NaN', 'Infinity', '-Infinity', '"Infinity"', '"NaN"', '"nope"'].forEach(function (input) {
        assert.strictEqual(evalPage('formatCurrency(' + input + ')'), 'N/A', input);
        assert.strictEqual(evalPage('formatLargeNumber(' + input + ')'), 'N/A', input);
        assert.strictEqual(evalPage('formatPercent(' + input + ')'), 'N/A', input);
    });
    assert.strictEqual(evalPage('formatLargeNumber(undefined)'), 'N/A');
    assert.strictEqual(evalPage('formatCurrency(undefined)'), 'N/A');
    assert.strictEqual(evalPage('formatPercent(undefined)'), 'N/A');

    const badCard = evalPage(
        'createMoneyFlowCard({symbol:"INF", shortName:"Infinite Co",'
        + ' regularMarketPrice:Infinity, regularMarketChange:NaN,'
        + ' regularMarketVolume:-Infinity, marketCap:"nope",'
        + ' moneyFlow:Infinity, periodChangePercent:"NaN"}, 1)'
    );
    assert.strictEqual(badCard.innerHTML.indexOf('Infinity'), -1, badCard.innerHTML);
    assert.strictEqual(badCard.innerHTML.indexOf('NaN'), -1, badCard.innerHTML);
    assert.ok(badCard.innerHTML.indexOf('N/A') !== -1, badCard.innerHTML);

    assert.strictEqual(evalPage('escapeHtml(null)'), '');
    assert.strictEqual(evalPage('escapeHtml("<b>&</b>")'), '&lt;b&gt;&amp;&lt;/b&gt;');

    // ── Defaults and period controls ──
    assert.strictEqual(evalPage('currentDirection'), 'in');
    assert.strictEqual(evalPage('currentPeriod'), 'day');

    let requested = [];
    sandbox.fetch = function (url) {
        requested.push(url);
        return Promise.resolve(response([]));
    };
    evalPage("setPeriod('week')");
    await settle();
    assert.strictEqual(evalPage('currentPeriod'), 'week');
    PERIODS.forEach(function (period) {
        assert.strictEqual(
            node('period-' + period).classList.contains('active'),
            period === 'week',
            period
        );
    });
    assert.strictEqual(requested.length, 1);
    assert.strictEqual(
        requested[0],
        'https://api.example/api/screener/money-flow?period=week&direction=in&limit=50'
    );

    requested = [];
    evalPage("setPeriod('3month')");
    await settle();
    assert.strictEqual(evalPage('currentPeriod'), '3month');
    assert.strictEqual(node('period-week').classList.contains('active'), false);
    assert.strictEqual(node('period-3month').classList.contains('active'), true);
    assert.strictEqual(requested.length, 1);
    assert.ok(requested[0].indexOf('period=3month') !== -1, requested[0]);

    // ── Direction controls ──
    requested = [];
    evalPage("setDirection('out')");
    await settle();
    assert.strictEqual(evalPage('currentDirection'), 'out');
    assert.strictEqual(node('tab-in').classList.contains('active'), false);
    assert.strictEqual(node('tab-out').classList.contains('active'), true);
    assert.strictEqual(requested.length, 1);
    assert.ok(requested[0].indexOf('direction=out') !== -1, requested[0]);

    evalPage("setDirection('in')");
    await settle();
    assert.strictEqual(evalPage('currentDirection'), 'in');
    assert.strictEqual(node('tab-in').classList.contains('active'), true);
    assert.strictEqual(node('tab-out').classList.contains('active'), false);

    // ── Loading state, ranked cards, and formatting ──
    let resolveRequest = null;
    sandbox.fetch = function () {
        return new Promise(function (resolve) { resolveRequest = resolve; });
    };
    evalPage("setPeriod('week')");
    assert.ok(
        node('stocks-container').innerHTML.indexOf('Loading this week money flow') !== -1,
        node('stocks-container').innerHTML
    );
    resolveRequest(response([
        sample({shortName: 'Apple <Inc>'}),
        sample({
            symbol: 'MSFT',
            shortName: 'Microsoft Corporation',
            regularMarketPrice: 400.5,
            regularMarketChange: 2.25,
            regularMarketVolume: 0,
            marketCap: 3000000000,
            moneyFlow: 1200000,
            periodChangePercent: null,
            regularMarketChangePercent: 0.5
        })
    ]));
    await settle();

    const container = node('stocks-container');
    assert.strictEqual(container.children.length, 1);
    const grid = container.children[0];
    assert.strictEqual(grid.className, 'money-flow-grid');
    assert.strictEqual(grid.children.length, 2);

    const first = grid.children[0];
    assert.strictEqual(first.className, 'money-flow-card money-in');
    assert.strictEqual(first.style.cursor, 'pointer');
    assert.ok(first.innerHTML.indexOf('<span class="rank-badge top">1</span>') !== -1,
        first.innerHTML);
    assert.ok(first.innerHTML.indexOf('AAPL') !== -1, first.innerHTML);
    // Symbol and company strings are escaped before entering innerHTML.
    assert.ok(first.innerHTML.indexOf('Apple &lt;Inc&gt;') !== -1, first.innerHTML);
    assert.strictEqual(first.innerHTML.indexOf('Apple <Inc>'), -1);
    assert.ok(first.innerHTML.indexOf('$123.46') !== -1, first.innerHTML);
    assert.ok(first.innerHTML.indexOf('money-flow-badge in') !== -1, first.innerHTML);
    assert.ok(first.innerHTML.indexOf('-1.50%') !== -1, first.innerHTML);
    assert.ok(first.innerHTML.indexOf('metric-value negative') !== -1, first.innerHTML);
    assert.ok(first.innerHTML.indexOf('$2.50M') !== -1, first.innerHTML);
    assert.ok(first.innerHTML.indexOf('-$5.00M') !== -1, first.innerHTML);
    assert.ok(first.innerHTML.indexOf('$2.50T') !== -1, first.innerHTML);

    const second = grid.children[1];
    assert.ok(second.innerHTML.indexOf('<span class="rank-badge top">2</span>') !== -1,
        second.innerHTML);
    assert.ok(second.innerHTML.indexOf('$400.50') !== -1, second.innerHTML);
    // A null periodChangePercent falls back to the daily change percent.
    assert.ok(second.innerHTML.indexOf('+0.50%') !== -1, second.innerHTML);
    assert.ok(second.innerHTML.indexOf('+$1.20M') !== -1, second.innerHTML);
    assert.ok(second.innerHTML.indexOf('$0.00') !== -1, second.innerHTML);

    // Ranks after the podium lose the top style, and the active direction
    // controls the card edge and badge class.
    const fourth = evalPage('createMoneyFlowCard(' + JSON.stringify(sample({
        symbol: 'BRK B',
        shortName: ''
    })) + ', 4)');
    assert.strictEqual(fourth.className, 'money-flow-card money-in');
    assert.strictEqual(fourth.innerHTML.indexOf('rank-badge top'), -1);
    assert.ok(fourth.innerHTML.indexOf('<span class="rank-badge ">4</span>') !== -1,
        fourth.innerHTML);

    evalPage("currentDirection = 'out'");
    const outgoing = evalPage('createMoneyFlowCard(' + JSON.stringify(sample()) + ', 1)');
    assert.strictEqual(outgoing.className, 'money-flow-card money-out');
    assert.ok(outgoing.innerHTML.indexOf('money-flow-badge out') !== -1,
        outgoing.innerHTML);

    // Card clicks navigate to the stock page with the ticker encoded.
    sandbox.window.location.href = '';
    fourth.listeners.click[0]();
    assert.strictEqual(
        sandbox.window.location.href,
        'index.html?ticker=BRK%20B'
    );

    // ── Empty and error states ──
    sandbox.fetch = function () { return Promise.resolve(response([])); };
    await evalPage('loadMoneyFlow()');
    assert.ok(
        node('stocks-container').innerHTML.indexOf(
            'No money flow data available for the selected criteria.'
        ) !== -1,
        node('stocks-container').innerHTML
    );

    sandbox.fetch = function () { return Promise.resolve(response(null)); };
    await evalPage('loadMoneyFlow()');
    assert.ok(
        node('stocks-container').innerHTML.indexOf(
            'No money flow data available for the selected criteria.'
        ) !== -1,
        node('stocks-container').innerHTML
    );

    sandbox.pageError = null;
    sandbox.fetch = function () {
        return Promise.resolve(response({detail: 'unavailable'}, 503));
    };
    await evalPage('loadMoneyFlow()');
    assert.strictEqual(sandbox.pageError[0], 'Error loading money flow data:');
    assert.strictEqual(String(sandbox.pageError[1]), 'Error: HTTP 503');
    assert.ok(
        node('stocks-container').innerHTML.indexOf('Failed to load money flow data')
            !== -1,
        node('stocks-container').innerHTML
    );
    assert.ok(
        node('stocks-container').innerHTML.indexOf('HTTP 503') !== -1,
        node('stocks-container').innerHTML
    );

    sandbox.fetch = function () {
        return Promise.reject(new Error('offline'));
    };
    await evalPage('loadMoneyFlow()');
    assert.ok(
        node('stocks-container').innerHTML.indexOf('offline') !== -1,
        node('stocks-container').innerHTML
    );

    // ── Initial load and the theme toggle ──
    assert.strictEqual(documentListeners.DOMContentLoaded.length, 1);
    requested = [];
    sandbox.fetch = function (url) {
        requested.push(url);
        return Promise.resolve(response([sample()]));
    };
    documentListeners.DOMContentLoaded[0]();
    await settle();
    assert.strictEqual(requested.length, 1);
    assert.ok(node('stocks-container').children[0].children.length === 1);

    assert.strictEqual(documentAttributes['data-theme'], 'light');
    assert.strictEqual(localStorageValues.get('oobir_theme'), 'light');
    assert.strictEqual(node('theme-toggle').textContent, '🌙');
    node('theme-toggle').listeners.click[0]();
    assert.strictEqual(documentAttributes['data-theme'], 'dark');
    assert.strictEqual(localStorageValues.get('oobir_theme'), 'dark');
    assert.strictEqual(node('theme-toggle').textContent, '☀️');
    node('theme-toggle').listeners.click[0]();
    assert.strictEqual(documentAttributes['data-theme'], 'light');
    assert.strictEqual(localStorageValues.get('oobir_theme'), 'light');
    assert.strictEqual(node('theme-toggle').textContent, '🌙');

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
        vm.runInContext(match[1], blocked, { filename: 'money-flow.html' });
    }

    delete documentAttributes['data-theme'];
    bootBlockedTheme({ matchMedia: false });
    assert.strictEqual(documentAttributes['data-theme'], 'light');
    assert.strictEqual(node('theme-toggle').textContent, '🌙');
    const blockedMoneyHandlers = node('theme-toggle').listeners.click;
    blockedMoneyHandlers[blockedMoneyHandlers.length - 1]();
    assert.strictEqual(documentAttributes['data-theme'], 'dark');
    assert.strictEqual(node('theme-toggle').textContent, '☀️');

    bootBlockedTheme({ prefersDark: true });
    assert.strictEqual(documentAttributes['data-theme'], 'dark');
    assert.strictEqual(node('theme-toggle').textContent, '☀️');

    process.stdout.write('money-flow node tests passed\n');
})().catch(function (error) {
    console.error(error);
    process.exit(1);
});
"""


@unittest.skipUnless(shutil.which("node"), "node is required for money-flow tests")
class TestMoneyFlowBehaviour(unittest.TestCase):
    """Run the page script so its controls, renderers, and fetches execute."""

    def test_money_flow_keeps_its_inline_script(self):
        page_source = PAGE.read_text(encoding="utf-8")
        self.assertRegex(
            page_source,
            r"<script>\s*[\s\S]*?createMoneyFlowCard[\s\S]*?</script>",
            "the page should keep its inline money-flow script",
        )

    def test_inline_script_in_node(self):
        with tempfile.TemporaryDirectory() as tmp_dir:
            script = Path(tmp_dir) / "money_flow_node_test.js"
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
            "node money-flow tests failed:\n"
            + (result.stdout or "")
            + (result.stderr or ""),
        )


if __name__ == "__main__":
    unittest.main()
