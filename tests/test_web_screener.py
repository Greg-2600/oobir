"""Execute the fundamental screener page's inline script in Node.

``web/screener.html`` owns the value formatters, the recommendation badge, the
filter query builder, the results table renderer and its sort handlers, the
sector loader, and the fetch error states. The rest of the offline suite only
checks the page markup and the HTTP route, so none of that browser logic ran.
These tests unwrap and load the real inline script in a small deterministic DOM
with stubbed ``fetch``. They use no network and no browser.
"""

import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
PAGE = REPO_ROOT / "web" / "screener.html"

NODE_TEST = r"""
'use strict';

const fs = require('fs');
const vm = require('vm');
const assert = require('assert');

const html = fs.readFileSync(process.argv[2], 'utf8');
const match = html.match(/<script>\s*([\s\S]*?)\s*<\/script>/);
assert(match, 'screener.html should contain an inline script');

// The page wraps its work in an IIFE. Unwrap it so the pure helpers and the
// renderer can be called directly; all page state is still the real script's.
let source = match[1];
const open = source.indexOf('(function () {');
assert(open !== -1, 'screener.html should keep its IIFE');
source = source.slice(0, open) + source.slice(open + '(function () {'.length);
const close = source.lastIndexOf('})();');
assert(close !== -1, 'screener.html IIFE should be closed');
source = source.slice(0, close) + source.slice(close + '})();'.length);

const nodes = new Map();
function makeNode(id) {
    const attrs = {};
    const parsed = new Map();
    const node = {
        id: id || '',
        innerHTML: '',
        textContent: '',
        value: '',
        style: {},
        dataset: {},
        listeners: {},
        options: [],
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
        setAttribute: function (name, value) {
            attrs[name] = String(value);
        },
        getAttribute: function (name) {
            return Object.prototype.hasOwnProperty.call(attrs, name)
                ? attrs[name]
                : null;
        },
        appendChild: function (child) { this.options.push(child); },
        reset: function () {
            ['f-sector', 'f-market-cap', 'f-max-pe', 'f-min-div', 'f-min-roe',
             'f-max-de'].forEach(function (field) {
                nodes.get(field).value = '';
            });
        },
        querySelectorAll: function (selector) {
            const cached = parsed.get(selector);
            if (cached && cached.html === this.innerHTML) return cached.nodes;
            const found = [];
            if (selector === 'tr[data-ticker]') {
                const pattern = /<tr data-ticker="([^"]*)">/g;
                let row;
                while ((row = pattern.exec(this.innerHTML)) !== null) {
                    const tr = makeNode('');
                    tr.dataset.ticker = row[1];
                    found.push(tr);
                }
            } else if (selector === 'th[data-col]') {
                const pattern = /data-col="([^"]+)"/g;
                let header;
                while ((header = pattern.exec(this.innerHTML)) !== null) {
                    const th = makeNode('');
                    th.dataset.col = header[1];
                    found.push(th);
                }
            }
            parsed.set(selector, { html: this.innerHTML, nodes: found });
            return found;
        }
    };
    return node;
}

function node(id) {
    if (!nodes.has(id)) nodes.set(id, makeNode(id));
    return nodes.get(id);
}

['filter-form', 'f-sector', 'f-market-cap', 'f-max-pe', 'f-min-div',
 'f-min-roe', 'f-max-de', 'reset-btn', 'table-container', 'results-count',
 'theme-toggle'].forEach(node);

let pageError = null;
const sandbox = {
    AbortController: AbortController,
    URLSearchParams: URLSearchParams,
    console: {
        log: function () {},
        warn: function () {},
        error: function () {
            pageError = Array.prototype.slice.call(arguments);
        }
    },
    document: {
        documentElement: makeNode('html'),
        getElementById: node,
        createElement: function (tag) {
            const element = makeNode('');
            element.tagName = String(tag).toUpperCase();
            return element;
        },
        querySelectorAll: function () { return []; }
    },
    localStorage: (function () {
        const values = new Map();
        return {
            getItem: function (key) {
                return values.has(key) ? values.get(key) : null;
            },
            setItem: function (key, value) {
                values.set(key, String(value));
            }
        };
    })(),
    // The page loads sectors and results immediately. Leave those first
    // requests pending so they cannot race the assertions below.
    fetch: function () { return new Promise(function () {}); },
    window: {
        OOBIR_API_BASE: 'https://api.example',
        location: { origin: 'https://page.example', href: '' },
        matchMedia: function () {
            return { matches: false, addEventListener: function () {} };
        }
    }
};

vm.createContext(sandbox);
vm.runInContext(source, sandbox, { filename: 'screener.html' });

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

function settle(rounds) {
    let ready = Promise.resolve();
    for (let i = 0; i < (rounds || 6); i += 1) {
        ready = ready.then(function () {
            return new Promise(function (resolve) { setImmediate(resolve); });
        });
    }
    return ready;
}

function defer() {
    let resolve;
    let reject;
    const promise = new Promise(function (res, rej) {
        resolve = res;
        reject = rej;
    });
    return { promise: promise, resolve: resolve, reject: reject };
}

function abortError() {
    const err = new Error('aborted');
    err.name = 'AbortError';
    return err;
}

function sampleRow(overrides) {
    return Object.assign({
        ticker: 'AAPL',
        short_name: 'Apple Inc.',
        sector: 'Technology',
        current_price: 123.456,
        market_cap: 2500000000,
        trailing_pe: 28.44,
        forward_pe: 25.12,
        peg_ratio: 1.234,
        dividend_yield: 0.0055,
        return_on_equity: 0.42,
        profit_margins: -0.03,
        revenue_growth: 0.081,
        debt_to_equity: 145.6,
        recommendation_key: 'strong_buy'
    }, overrides || {});
}

(async function main() {
    // ── Formatting helpers ──
    assert.strictEqual(
        evalPage('escapeHtml(' + JSON.stringify('<b>"A&B\'</b>') + ')'),
        '&lt;b&gt;&quot;A&amp;B&#39;&lt;/b&gt;'
    );
    assert.strictEqual(evalPage('fmtCurrency(null)'), '—');
    assert.strictEqual(evalPage('fmtCurrency(undefined)'), '—');
    assert.strictEqual(evalPage('fmtCurrency(2500000000000)'), '$2.50T');
    assert.strictEqual(evalPage('fmtCurrency(3400000000)'), '$3.40B');
    assert.strictEqual(evalPage('fmtCurrency(2500000)'), '$2.5M');
    assert.strictEqual(evalPage('fmtCurrency(999)'), '$999');
    // A negative value needs the sign before the dollar mark, never "$-2.50B".
    assert.strictEqual(evalPage('fmtCurrency(-2500000000)'), '-$2.50B');
    assert.strictEqual(evalPage('fmtCurrency(-999)'), '-$999');

    assert.strictEqual(evalPage('fmtNum(null)'), '—');
    assert.strictEqual(evalPage('fmtNum(1.5)'), '1.50');
    assert.strictEqual(evalPage('fmtNum(1.55, 1)'), '1.6');

    assert.strictEqual(evalPage('fmtPct(null)'), '—');
    assert.strictEqual(evalPage('fmtPct(0.1234)'), '12.34%');
    assert.strictEqual(evalPage('fmtPct(-0.5)'), '-50.00%');

    assert.strictEqual(evalPage('fmtPrice(null)'), '—');
    assert.strictEqual(evalPage('fmtPrice(12.3)'), '$12.30');
    assert.strictEqual(evalPage('fmtPrice("12.5")'), '$12.50');
    assert.strictEqual(evalPage('fmtPct("0.5")'), '50.00%');
    assert.strictEqual(evalPage('fmtNum(undefined)'), '—');

    // Null stays an em dash, and non-finite or non-numeric input does too.
    ['null', 'undefined', 'NaN', 'Infinity', '-Infinity', '"nope"', '"NaN"', '"Infinity"'].forEach(function (input) {
        assert.strictEqual(evalPage('fmtCurrency(' + input + ')'), '—', 'fmtCurrency ' + input);
        assert.strictEqual(evalPage('fmtNum(' + input + ')'), '—', 'fmtNum ' + input);
        assert.strictEqual(evalPage('fmtPct(' + input + ')'), '—', 'fmtPct ' + input);
        assert.strictEqual(evalPage('fmtPrice(' + input + ')'), '—', 'fmtPrice ' + input);
    });
    assert.strictEqual(evalPage('fmtNum(Infinity, 1)'), '—');

    evalPage(
        'renderTable([{ticker:"INF", short_name:"Bad", sector:"Tech",'
        + ' current_price:Infinity, market_cap:NaN, trailing_pe:"nope",'
        + ' forward_pe:-Infinity, peg_ratio:Infinity, dividend_yield:NaN,'
        + ' return_on_equity:Infinity, profit_margins:-Infinity,'
        + ' revenue_growth:"bad", debt_to_equity:NaN, recommendation_key:null}])'
    );
    const nonFiniteHtml = node('table-container').innerHTML;
    assert.ok(nonFiniteHtml.indexOf('data-ticker="INF"') !== -1, nonFiniteHtml);
    assert.strictEqual(nonFiniteHtml.indexOf('Infinity'), -1, nonFiniteHtml);
    assert.strictEqual(nonFiniteHtml.indexOf('NaN'), -1, nonFiniteHtml);
    assert.ok(nonFiniteHtml.indexOf('>—</td>') !== -1, nonFiniteHtml);

    assert.strictEqual(
        evalPage("recBadge('strong_buy')"),
        '<span class="badge badge-buy">strong buy</span>'
    );
    assert.strictEqual(
        evalPage("recBadge('strong_sell')"),
        '<span class="badge badge-sell">strong sell</span>'
    );
    assert.strictEqual(
        evalPage("recBadge('HOLD')"),
        '<span class="badge badge-hold">HOLD</span>'
    );
    assert.strictEqual(evalPage('recBadge(null)'), '');
    assert.strictEqual(
        evalPage('recBadge(' + JSON.stringify('buy<img src=x onerror="alert(1)">') + ')'),
        '<span class="badge badge-buy">buy&lt;img src=x onerror=&quot;alert(1)&quot;&gt;</span>'
    );

    assert.strictEqual(evalPage('valClass(null, true)'), 'muted');
    assert.strictEqual(evalPage('valClass(1, true)'), 'positive');
    assert.strictEqual(evalPage('valClass(1, false)'), 'negative');

    // ── Query builder ──
    let query = new URLSearchParams(evalPage('buildQuery()'));
    assert.strictEqual(query.get('sort_by'), 'market_cap');
    assert.strictEqual(query.get('sort_dir'), 'desc');
    assert.strictEqual(query.get('limit'), '100');
    assert.strictEqual(query.get('sector'), null);

    node('f-sector').value = 'Technology';
    node('f-market-cap').value = '10000000000';
    node('f-max-pe').value = '25';
    node('f-min-div').value = '0.02';
    node('f-min-roe').value = '0.15';
    node('f-max-de').value = '100';
    query = new URLSearchParams(evalPage('buildQuery()'));
    assert.strictEqual(query.get('sector'), 'Technology');
    assert.strictEqual(query.get('min_market_cap'), '10000000000');
    assert.strictEqual(query.get('max_pe'), '25');
    assert.strictEqual(query.get('min_dividend_yield'), '0.02');
    assert.strictEqual(query.get('min_roe'), '0.15');
    assert.strictEqual(query.get('max_debt_to_equity'), '100');

    // ── Empty and populated renders ──
    evalPage('renderTable([])');
    assert.ok(
        node('table-container').innerHTML.indexOf('No stocks match your filters') !== -1,
        node('table-container').innerHTML
    );
    assert.strictEqual(node('results-count').textContent, '0 results');

    evalPage('renderTable(' + JSON.stringify([sampleRow()]) + ')');
    const tableHtml = node('table-container').innerHTML;
    assert.ok(tableHtml.indexOf('<tr data-ticker="AAPL">') !== -1);
    assert.ok(tableHtml.indexOf('$2.50B') !== -1, tableHtml);
    assert.ok(tableHtml.indexOf('$123.46') !== -1, tableHtml);
    assert.ok(tableHtml.indexOf('8.10%') !== -1, tableHtml);
    assert.ok(tableHtml.indexOf('badge-buy') !== -1, tableHtml);
    assert.ok(tableHtml.indexOf('strong buy') !== -1, tableHtml);
    assert.strictEqual(
        node('results-count').innerHTML,
        '<span class="results-count">1</span> stocks found'
    );

    // Only columns the API accepts may advertise a sort key. The company,
    // sector, and rating headers used to send keys the backend silently
    // replaced with market_cap, so their arrows lied about the order.
    assert.ok(tableHtml.indexOf('data-col="ticker"') !== -1, tableHtml);
    assert.ok(tableHtml.indexOf('data-col="market_cap"') !== -1, tableHtml);
    assert.strictEqual(tableHtml.indexOf('data-col="short_name"'), -1, tableHtml);
    assert.strictEqual(tableHtml.indexOf('data-col="sector"'), -1, tableHtml);
    assert.strictEqual(tableHtml.indexOf('data-col="recommendation_key"'), -1, tableHtml);
    const headers = node('table-container').querySelectorAll('th[data-col]');
    assert.ok(headers.length > 0);
    headers.forEach(function (th) {
        assert.notStrictEqual(th.dataset.col, 'short_name');
        assert.notStrictEqual(th.dataset.col, 'sector');
        assert.notStrictEqual(th.dataset.col, 'recommendation_key');
    });

    // Row clicks navigate to the stock page with an encoded ticker.
    const rows = node('table-container').querySelectorAll('tr[data-ticker]');
    assert.strictEqual(rows.length, 1);
    rows[0].listeners.click[0]();
    assert.strictEqual(sandbox.window.location.href, 'index.html?ticker=AAPL');

    // ── Sort handlers only request supported keys and toggle direction ──
    let requested = null;
    sandbox.fetch = function (url) {
        requested = url;
        return Promise.resolve(response({ results: [] }));
    };
    const tickerHeader = headers.filter(function (th) {
        return th.dataset.col === 'ticker';
    })[0];
    assert.ok(tickerHeader, 'ticker header should be sortable');
    tickerHeader.listeners.click[0]();
    await settle();
    assert.ok(requested.indexOf('/api/fundamentals-db?') !== -1, requested);
    assert.ok(requested.indexOf('sort_by=ticker') !== -1, requested);
    assert.ok(requested.indexOf('sort_dir=desc') !== -1, requested);
    tickerHeader.listeners.click[0]();
    await settle();
    assert.ok(requested.indexOf('sort_by=ticker') !== -1, requested);
    assert.ok(requested.indexOf('sort_dir=asc') !== -1, requested);

    // ── Filter submit and reset ──
    requested = null;
    let prevented = false;
    node('filter-form').listeners.submit[0]({
        preventDefault: function () { prevented = true; }
    });
    await settle();
    assert.strictEqual(prevented, true);
    assert.ok(requested.indexOf('sector=Technology') !== -1, requested);
    assert.ok(requested.indexOf('max_pe=25') !== -1, requested);
    assert.ok(requested.indexOf('sort_by=ticker') !== -1, requested);

    evalPage("currentSort = 'ticker'; currentDir = 'asc'");
    requested = null;
    node('reset-btn').listeners.click[0]();
    await settle();
    assert.strictEqual(node('f-sector').value, '');
    assert.strictEqual(node('f-max-pe').value, '');
    assert.ok(requested.indexOf('sort_by=market_cap') !== -1, requested);
    assert.ok(requested.indexOf('sort_dir=desc') !== -1, requested);

    // ── Request fallbacks ──
    sandbox.fetch = function () {
        return Promise.resolve(response({ detail: 'nope' }, 500));
    };
    await evalPage('fetchData()');
    assert.ok(
        node('table-container').innerHTML.indexOf('Error loading data') !== -1,
        node('table-container').innerHTML
    );
    assert.ok(
        node('table-container').innerHTML.indexOf('HTTP 500') !== -1,
        node('table-container').innerHTML
    );

    sandbox.fetch = function () {
        return Promise.reject(new Error('offline'));
    };
    await evalPage('fetchData()');
    assert.ok(
        node('table-container').innerHTML.indexOf('offline') !== -1,
        node('table-container').innerHTML
    );

    sandbox.fetch = function () {
        return Promise.reject(new Error('bad "<script>" & \'quote\''));
    };
    await evalPage('fetchData()');
    const errorHtml = node('table-container').innerHTML;
    assert.ok(errorHtml.indexOf('bad &quot;&lt;script&gt;&quot; &amp; &#39;quote&#39;') !== -1, errorHtml);
    assert.strictEqual(errorHtml.indexOf('<script>'), -1, errorHtml);

    sandbox.fetch = function () {
        return Promise.resolve(response({ results: [] }));
    };
    await evalPage('fetchData()');
    assert.ok(
        node('table-container').innerHTML.indexOf('No stocks match your filters') !== -1,
        node('table-container').innerHTML
    );

    sandbox.fetch = function () {
        return Promise.resolve(response({ results: [sampleRow({ ticker: 'MSFT' })] }));
    };
    await evalPage('fetchData()');
    assert.ok(
        node('table-container').innerHTML.indexOf('<tr data-ticker="MSFT">') !== -1,
        node('table-container').innerHTML
    );

    // A later search wins. The earlier payload and its error must not replace
    // the table, and aborting that earlier search must not show an error.
    let slots = [];
    sandbox.fetch = function (_url, init) {
        const slot = defer();
        slot.signal = init && init.signal;
        slots.push(slot);
        return slot.promise;
    };
    let olderTable = evalPage('fetchData()');
    let newerTable = evalPage('fetchData()');
    assert.strictEqual(slots.length, 2);
    assert.strictEqual(slots[0].signal.aborted, true);
    assert.strictEqual(slots[1].signal.aborted, false);
    slots[1].resolve(response({ results: [sampleRow({ ticker: 'NEW' })] }));
    await newerTable;
    assert.ok(
        node('table-container').innerHTML.indexOf('data-ticker="NEW"') !== -1,
        node('table-container').innerHTML
    );
    slots[0].resolve(response({ results: [sampleRow({ ticker: 'OLD' })] }));
    await olderTable;
    await settle();
    assert.ok(
        node('table-container').innerHTML.indexOf('data-ticker="NEW"') !== -1,
        node('table-container').innerHTML
    );
    assert.strictEqual(node('table-container').innerHTML.indexOf('data-ticker="OLD"'), -1);

    slots = [];
    const staleError = evalPage('fetchData()');
    const freshTable = evalPage('fetchData()');
    slots[1].resolve(response({ results: [sampleRow({ ticker: 'KEEP' })] }));
    await freshTable;
    const keptHtml = node('table-container').innerHTML;
    slots[0].reject(new Error('stale boom'));
    await staleError;
    await settle();
    assert.strictEqual(node('table-container').innerHTML, keptHtml);
    assert.strictEqual(keptHtml.indexOf('stale boom'), -1);
    assert.strictEqual(keptHtml.indexOf('Error loading data'), -1);

    slots = [];
    sandbox.fetch = function (_url, init) {
        const slot = defer();
        slot.signal = init && init.signal;
        slots.push(slot);
        if (init && init.signal) {
            init.signal.addEventListener('abort', function () {
                slot.reject(abortError());
            });
        }
        return slot.promise;
    };
    const abortedTable = evalPage('fetchData()');
    const liveTable = evalPage('fetchData()');
    await settle();
    assert.ok(node('table-container').innerHTML.indexOf('Searching...') !== -1);
    assert.strictEqual(node('table-container').innerHTML.indexOf('Error loading data'), -1);
    slots[1].resolve(response({ results: [sampleRow({ ticker: 'LIVE' })] }));
    await Promise.all([abortedTable, liveTable]);
    await settle();
    assert.ok(
        node('table-container').innerHTML.indexOf('data-ticker="LIVE"') !== -1,
        node('table-container').innerHTML
    );
    assert.strictEqual(node('table-container').innerHTML.indexOf('Error loading data'), -1);
    assert.strictEqual(node('table-container').innerHTML.indexOf('aborted'), -1);
    assert.strictEqual(slots[0].signal.aborted, true);

    sandbox.fetch = function () {
        return Promise.reject(abortError());
    };
    await evalPage('fetchData()');
    assert.ok(node('table-container').innerHTML.indexOf('Searching...') !== -1);
    assert.strictEqual(node('table-container').innerHTML.indexOf('Error loading data'), -1);

    evalPage('renderTable(' + JSON.stringify([sampleRow({
        ticker: 'A"B',
        short_name: '<b>Quote\'s "Co"</b>',
        sector: 'Tech & "Media"',
        recommendation_key: 'buy <img src=x>'
    })]) + ')');
    const quotedHtml = node('table-container').innerHTML;
    assert.ok(quotedHtml.indexOf('data-ticker="A&quot;B"') !== -1, quotedHtml);
    assert.ok(
        quotedHtml.indexOf('title="&lt;b&gt;Quote&#39;s &quot;Co&quot;&lt;/b&gt;"') !== -1,
        quotedHtml
    );
    assert.ok(quotedHtml.indexOf('Tech &amp; &quot;Media&quot;') !== -1, quotedHtml);
    assert.ok(quotedHtml.indexOf('buy &lt;img src=x&gt;') !== -1, quotedHtml);
    assert.strictEqual(quotedHtml.indexOf('<img'), -1, quotedHtml);
    assert.strictEqual(quotedHtml.indexOf('<b>'), -1, quotedHtml);

    // ── Sector loader and its failure fallback ──
    let sectorUrl = null;
    sandbox.fetch = function (url) {
        sectorUrl = url;
        return Promise.resolve(response({ sectors: ['Energy', 'Technology'] }));
    };
    node('f-sector').options = [];
    await evalPage('loadSectors()');
    assert.strictEqual(sectorUrl, 'https://api.example/api/fundamentals-db/sectors');
    assert.deepStrictEqual(
        node('f-sector').options.map(function (option) {
            return [option.value, option.textContent];
        }),
        [['Energy', 'Energy'], ['Technology', 'Technology']]
    );

    pageError = null;
    node('f-sector').options = [];
    sandbox.fetch = function () { return Promise.reject(new Error('sectors offline')); };
    await evalPage('loadSectors()');
    assert.strictEqual(pageError[0], 'Failed to load sectors');
    assert.strictEqual(String(pageError[1]), 'Error: sectors offline');
    assert.strictEqual(node('f-sector').options.length, 0);

    // ── Theme toggle persists the opposite of the preferred theme ──
    assert.strictEqual(
        sandbox.document.documentElement.getAttribute('data-theme'),
        'light'
    );
    node('theme-toggle').listeners.click[0]();
    assert.strictEqual(node('theme-toggle').textContent, '☀️');
    assert.strictEqual(sandbox.localStorage.getItem('oobir_theme'), 'dark');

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
        vm.runInContext(source, blocked, { filename: 'screener.html' });
    }

    sandbox.document.documentElement.setAttribute('data-theme', 'sentinel');
    bootBlockedTheme({ matchMedia: false });
    assert.strictEqual(
        sandbox.document.documentElement.getAttribute('data-theme'),
        'light'
    );
    assert.strictEqual(node('theme-toggle').textContent, '🌙');
    const blockedScreenerHandlers = node('theme-toggle').listeners.click;
    blockedScreenerHandlers[blockedScreenerHandlers.length - 1]();
    assert.strictEqual(
        sandbox.document.documentElement.getAttribute('data-theme'),
        'dark'
    );
    assert.strictEqual(node('theme-toggle').textContent, '☀️');

    bootBlockedTheme({ prefersDark: true });
    assert.strictEqual(
        sandbox.document.documentElement.getAttribute('data-theme'),
        'dark'
    );
    assert.strictEqual(node('theme-toggle').textContent, '☀️');

    process.stdout.write('screener node tests passed\n');
})().catch(function (error) {
    console.error(error);
    process.exit(1);
});
"""


@unittest.skipUnless(shutil.which("node"), "node is required for screener tests")
class TestScreenerBehaviour(unittest.TestCase):
    """Run the page script so its formatters, table, and fetches execute."""

    def test_inline_script_in_node(self):
        with tempfile.TemporaryDirectory() as tmp_dir:
            script = Path(tmp_dir) / "screener_node_test.js"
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
            "node screener tests failed:\n"
            + (result.stdout or "")
            + (result.stderr or ""),
        )


if __name__ == "__main__":
    unittest.main()
