"""Execute the commodities page's inline script in Node.

``web/commodities.html`` owns the SMA, EMA, and Bollinger helpers, the candle
markup and numeric coercion, the category label and trend badge, the batch
price-history loader, card click navigation, and the theme toggle. The other
offline tests only check the page markup and the request route, so none of that
browser logic ran. These tests load the real inline script in a small
deterministic DOM with a stubbed price-history batch. They use no network and
no browser.
"""

import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
PAGE = REPO_ROOT / "web" / "commodities.html"

NODE_TEST = r"""
'use strict';

const fs = require('fs');
const vm = require('vm');
const assert = require('assert');

const html = fs.readFileSync(process.argv[2], 'utf8');
const scripts = html.match(/<script>\s*([\s\S]*?)\s*<\/script>/g) || [];
assert(scripts.length > 0, 'commodities.html should contain an inline script');
const match = scripts[0].match(/<script>\s*([\s\S]*?)\s*<\/script>/);
assert(match, 'commodities.html should contain an inline script');
assert.match(match[1], /function drawCandles/);

class Element {
    constructor(tag) {
        this.tagName = tag || 'div';
        this.id = '';
        this.children = [];
        this.parentNode = null;
        this.attributes = {};
        this.style = {};
        this.listeners = {};
        this._classes = new Set();
        this._text = '';
        this._html = '';
        const self = this;
        this.classList = {
            add: function () {
                Array.prototype.forEach.call(arguments, function (name) {
                    self._classes.add(name);
                });
            },
            remove: function () {
                Array.prototype.forEach.call(arguments, function (name) {
                    self._classes.delete(name);
                });
            },
            contains: function (name) { return self._classes.has(name); },
            toggle: function (name, force) {
                if (force === undefined) force = !self._classes.has(name);
                if (force) self._classes.add(name);
                else self._classes.delete(name);
            },
        };
    }

    get className() { return Array.from(this._classes).join(' '); }
    set className(value) {
        this._classes = new Set(String(value).split(/\s+/).filter(Boolean));
    }

    get parentElement() { return this.parentNode; }

    get innerHTML() { return this._html; }
    set innerHTML(value) {
        this._html = String(value);
        this.children.length = 0;
    }

    get textContent() { return this._text; }
    set textContent(value) {
        this._text = String(value);
        this._html = '';
        this.children.length = 0;
    }

    setAttribute(name, value) {
        this.attributes[name] = String(value);
    }

    getAttribute(name) {
        return Object.prototype.hasOwnProperty.call(this.attributes, name)
            ? this.attributes[name]
            : null;
    }

    addEventListener(name, handler) {
        if (!this.listeners[name]) this.listeners[name] = [];
        this.listeners[name].push(handler);
    }

    appendChild(child) {
        child.parentNode = this;
        this.children.push(child);
        return child;
    }

    insertBefore(child, reference) {
        child.parentNode = this;
        const index = reference ? this.children.indexOf(reference) : -1;
        if (index === -1) this.children.push(child);
        else this.children.splice(index, 0, child);
        return child;
    }

    _matches(selector) {
        if (selector.charAt(0) !== '.') return false;
        return this._classes.has(selector.slice(1));
    }

    _walk(selector, found) {
        for (const child of this.children) {
            if (child._matches(selector)) found.push(child);
            child._walk(selector, found);
        }
        return found;
    }

    querySelectorAll(selector) { return this._walk(selector, []); }
    querySelector(selector) {
        const found = this.querySelectorAll(selector);
        return found.length ? found[0] : null;
    }

    closest(selector) {
        let node = this;
        while (node) {
            if (node._matches(selector)) return node;
            node = node.parentNode;
        }
        return null;
    }
}

const pie = new Element('div');
const grid = new Element('div');
grid.id = 'commodities-grid';
const themeToggle = new Element('button');
themeToggle.id = 'theme-toggle';
themeToggle.textContent = '🌙';
pie.appendChild(grid);
pie.appendChild(themeToggle);

function makeCard(ticker, category) {
    const card = new Element('div');
    card.className = 'stock-card';
    card.setAttribute('data-ticker', ticker);
    card.setAttribute('data-category', category || 'energy');
    const header = new Element('div');
    header.className = 'stock-card-header';
    const name = new Element('div');
    name.className = 'stock-name';
    name.textContent = ticker;
    header.appendChild(name);
    const chart = new Element('div');
    chart.className = 'mini-chart';
    chart.textContent = 'Loading...';
    const price = new Element('div');
    price.className = 'stock-price';
    price.textContent = '—';
    card.appendChild(header);
    card.appendChild(chart);
    card.appendChild(price);
    grid.appendChild(card);
    return card;
}

const cards = [
    makeCard('CL=F', 'energy'),
    makeCard('NG=F', 'energy'),
    makeCard('ZC=F', 'grains'),
    makeCard('USO', 'etf'),
    makeCard('XX=F', 'softs'),
];

const documentAttributes = {};
const documentListeners = {};
const localStorageValues = new Map();
const documentStub = {
    readyState: 'loading',
    documentElement: {
        setAttribute: function (name, value) {
            documentAttributes[name] = value;
        },
        getAttribute: function (name) {
            return Object.prototype.hasOwnProperty.call(documentAttributes, name)
                ? documentAttributes[name]
                : null;
        },
    },
    getElementById: function (id) {
        if (id === 'commodities-grid') return grid;
        if (id === 'theme-toggle') return themeToggle;
        return null;
    },
    createElement: function (tag) { return new Element(tag); },
    querySelectorAll: function (selector) {
        if (selector === '.stock-card') return cards.slice();
        return grid.querySelectorAll(selector);
    },
    addEventListener: function (name, handler) {
        if (!documentListeners[name]) documentListeners[name] = [];
        documentListeners[name].push(handler);
    },
};

const sandbox = {
    console: {
        log: function () {},
        warn: function () {},
        error: function () {
            sandbox.pageErrors.push(Array.prototype.slice.call(arguments));
        },
    },
    localStorage: {
        getItem: function (key) {
            return localStorageValues.has(key) ? localStorageValues.get(key) : null;
        },
        setItem: function (key, value) {
            localStorageValues.set(key, String(value));
        },
    },
    document: documentStub,
    window: {
        OOBIR_API_BASE: 'https://api.example',
        location: { origin: 'https://page.example', href: '' },
        matchMedia: function () {
            return { matches: false, addEventListener: function () {} };
        },
    },
    setImmediate: setImmediate,
};
sandbox.pageErrors = [];
vm.createContext(sandbox);
vm.runInContext(match[1], sandbox, { filename: 'commodities.html' });

function evalPage(code) {
    return vm.runInContext(code, sandbox);
}

function settle() {
    return new Promise(function (resolve) { setImmediate(resolve); });
}

function jsonPage(code) {
    return JSON.parse(JSON.stringify(evalPage(code)));
}

function series(start, step, count) {
    const rows = [];
    for (let i = 0; i < count; i++) {
        const close = start + step * i;
        rows.push({
            Open: close - 0.5,
            High: close + 1,
            Low: close - 1,
            Close: close,
        });
    }
    return rows;
}

function batchStub(rowsByTicker, requests) {
    return function (apiBase, tickers) {
        if (requests) requests.push({ apiBase: apiBase, tickers: Array.from(tickers) });
        return Promise.resolve(rowsByTicker || {});
    };
}

(async function main() {
    // ── Indicator helpers ──
    assert.deepStrictEqual(
        jsonPage('calculateSMA([{Close: 1}, {Close: 2}, {Close: 4}], 2)'),
        [null, 1.5, 3]
    );
    assert.deepStrictEqual(
        jsonPage('calculateSMA([{Close: 1}], 3)'),
        [null]
    );

    const ema = jsonPage('calculateEMA([1, 2, 3], 2)');
    assert.strictEqual(ema[0], 1);
    assert.ok(Math.abs(ema[1] - 1.6666666666666665) < 1e-9, String(ema[1]));
    assert.ok(Math.abs(ema[2] - 2.5555555555555554) < 1e-9, String(ema[2]));
    assert.deepStrictEqual(
        jsonPage('calculateEMA([1, null, 3, 4], 2)'),
        [1, null, 3, 3.6666666666666665]
    );

    const bands = jsonPage(
        'calculateBollingerBands([{Close: 1}, {Close: 2}, {Close: 4}], 2, 2)'
    );
    assert.deepStrictEqual(bands.middle, [null, 1.5, 3]);
    assert.deepStrictEqual(bands.upper, [null, 2.5, 5]);
    assert.deepStrictEqual(bands.lower, [null, 0.5, 1]);

    // ── Candle drawing: empty, malformed, and real series ──
    const firstCard = cards[0];
    const firstChart = firstCard.querySelector('.mini-chart');
    const firstPrice = firstCard.querySelector('.stock-price');
    evalPage('drawCandles').call(null, firstChart, []);
    assert.strictEqual(firstChart.textContent, 'No data');

    evalPage('drawCandles').call(null, firstChart, [{ Open: 'x', Close: 1 }]);
    assert.strictEqual(firstChart.textContent, 'No data');

    evalPage('drawCandles').call(null, firstChart, series(100, 1, 25));
    assert.ok(firstChart.innerHTML.indexOf('chart-container-inner') !== -1);
    assert.strictEqual(
        (firstChart.innerHTML.match(/flex:1; position:relative;/g) || []).length,
        25
    );
    assert.ok(firstChart.innerHTML.indexOf('background:#4ade80') !== -1);
    assert.ok(firstChart.innerHTML.indexOf('background:#f87171') === -1);
    assert.ok(firstChart.innerHTML.indexOf('background:#3b82f6') !== -1);
    assert.ok(firstChart.innerHTML.indexOf('background:#f59e0b') !== -1);
    assert.strictEqual(firstPrice.textContent, '$124.00');

    // Lower-case aliases and numeric strings are coerced; a close below one
    // uses significant digits instead of two decimal places.
    evalPage('drawCandles').call(null, firstChart, [
        { o: '0.1', h: '0.2', l: '0.05', c: '0.15' },
        { o: '0.2', h: '0.3', l: '0.1', c: '0.12' },
        { o: '0.12', h: '0.2', l: '0.08', c: '0.09' },
        { o: '0.09', h: '0.1', l: '0.05', c: '0.06' },
        { o: '0.06', h: '0.08', l: '0.04', c: '0.05' },
    ]);
    assert.strictEqual(
        (firstChart.innerHTML.match(/flex:1; position:relative;/g) || []).length,
        5
    );
    assert.ok(firstChart.innerHTML.indexOf('background:#f87171') !== -1);
    assert.strictEqual(firstPrice.textContent, '$0.05000');

    // ── Category label and trend badge ──
    evalPage('decorateCard').call(null, cards[2], 'ZC=F');
    assert.strictEqual(cards[2].getAttribute('data-category'), 'grains');
    const row = cards[2].querySelector('.stock-meta-row');
    assert.ok(row, 'decorateCard should add a meta row');
    assert.ok(row.innerHTML.indexOf('Grains') !== -1, row.innerHTML);
    assert.ok(row.innerHTML.indexOf('30d mini chart') !== -1, row.innerHTML);
    evalPage('decorateCard').call(null, cards[2], 'ZC=F');
    assert.strictEqual(cards[2].querySelectorAll('.stock-meta-row').length, 1);

    evalPage('decorateCard').call(null, cards[4], 'XX=F');
    assert.strictEqual(cards[4].getAttribute('data-category'), 'grains');
    assert.ok(
        cards[4].querySelector('.stock-meta-row').innerHTML.indexOf('Commodity')
            !== -1
    );

    evalPage('setTrendBadge').call(null, cards[2], 'up', 0.05);
    let badge = cards[2].querySelector('.trend-badge');
    assert.strictEqual(badge.className, 'trend-badge up');
    assert.strictEqual(badge.textContent, '▲ 5.0% over 5d');

    evalPage('setTrendBadge').call(null, cards[2], 'down', -0.125);
    badge = cards[2].querySelector('.trend-badge');
    assert.strictEqual(badge.className, 'trend-badge down');
    assert.strictEqual(badge.textContent, '▼ -12.5% over 5d');

    evalPage('setTrendBadge').call(null, cards[2], 'flat', 0);
    badge = cards[2].querySelector('.trend-badge');
    assert.strictEqual(badge.className, 'trend-badge flat');
    assert.strictEqual(badge.textContent, '— Flat 5d');

    // A card without a meta row still gets a badge, and NaN becomes Flat.
    const bareCard = makeCard('BARE', 'energy');
    cards.push(bareCard);
    evalPage('setTrendBadge').call(null, bareCard, 'up', NaN);
    badge = bareCard.querySelector('.trend-badge');
    assert.strictEqual(badge.textContent, '▲ Flat');
    assert.strictEqual(badge.className, 'trend-badge up');

    // ── Loader: successful batch, missing and empty rows ──
    const requests = [];
    sandbox.window.OOBIR_REQUESTS = {
        fetchPriceHistoryBatch: batchStub({
            'CL=F': series(100, 1, 35),
            'NG=F': series(10, -1, 6),
            'ZC=F': [
                { Close: 5 }, { Close: 5 }, { Close: 5 },
            ],
            'USO': [{ Close: 70 }],
            'XX=F': [],
        }, requests),
    };

    await evalPage('loadCommoditiesCharts()');

    assert.strictEqual(requests.length, 1);
    assert.strictEqual(requests[0].apiBase, 'https://api.example');
    assert.deepStrictEqual(
        requests[0].tickers,
        ['CL=F', 'NG=F', 'ZC=F', 'USO', 'XX=F', 'BARE']
    );

    assert.strictEqual(cards[0].classList.contains('trend-up'), true);
    assert.strictEqual(cards[0].classList.contains('trend-down'), false);
    assert.strictEqual(
        (cards[0].querySelector('.mini-chart').innerHTML.match(
            /flex:1; position:relative;/g
        ) || []).length,
        30
    );
    assert.strictEqual(cards[0].querySelector('.stock-price').textContent, '$134.00');
    badge = cards[0].querySelector('.trend-badge');
    assert.strictEqual(badge.className, 'trend-badge up');
    assert.strictEqual(badge.textContent, '▲ 3.1% over 5d');

    assert.strictEqual(cards[1].classList.contains('trend-down'), true);
    badge = cards[1].querySelector('.trend-badge');
    assert.strictEqual(badge.className, 'trend-badge down');
    assert.strictEqual(badge.textContent, '▼ -44.4% over 5d');

    assert.strictEqual(cards[2].classList.contains('trend-neutral'), true);
    assert.strictEqual(
        cards[2].querySelector('.trend-badge').textContent,
        '— Flat 5d'
    );

    assert.strictEqual(cards[3].classList.contains('trend-neutral'), true);
    assert.strictEqual(
        cards[3].querySelector('.trend-badge').textContent,
        '— Flat 5d'
    );

    assert.strictEqual(cards[4].querySelector('.mini-chart').textContent, 'No data');
    assert.strictEqual(cards[4].querySelector('.stock-price').textContent, '—');

    // ── Loader: rejected batch falls back to No data everywhere ──
    sandbox.pageErrors = [];
    sandbox.window.OOBIR_REQUESTS = {
        fetchPriceHistoryBatch: function () {
            return Promise.reject(new Error('offline'));
        },
    };
    await evalPage('loadCommoditiesCharts()');
    assert.strictEqual(sandbox.pageErrors[0][0], 'commodities chart error');
    assert.strictEqual(String(sandbox.pageErrors[0][1]), 'Error: offline');
    cards.forEach(function (card) {
        assert.strictEqual(card.querySelector('.mini-chart').textContent, 'No data');
        assert.strictEqual(card.querySelector('.stock-price').textContent, '—');
    });

    // ── Card click navigation ──
    sandbox.window.location.href = '';
    grid.listeners.click[0]({ target: cards[0].querySelector('.mini-chart') });
    assert.strictEqual(
        sandbox.window.location.href,
        'index.html?ticker=CL%3DF'
    );
    sandbox.window.location.href = '';
    grid.listeners.click[0]({ target: grid });
    assert.strictEqual(sandbox.window.location.href, '');

    // ── Initial load and the theme toggle ──
    assert.strictEqual(documentListeners.DOMContentLoaded.length, 1);
    sandbox.window.OOBIR_REQUESTS = {
        fetchPriceHistoryBatch: batchStub({ 'CL=F': series(1, 1, 6) }),
    };
    documentListeners.DOMContentLoaded[0]();
    await settle();
    assert.strictEqual(cards[0].classList.contains('trend-up'), true);

    assert.strictEqual(documentAttributes['data-theme'], 'light');
    assert.strictEqual(localStorageValues.get('oobir_theme'), 'light');
    assert.strictEqual(themeToggle.textContent, '🌙');
    themeToggle.listeners.click[0]();
    assert.strictEqual(documentAttributes['data-theme'], 'dark');
    assert.strictEqual(localStorageValues.get('oobir_theme'), 'dark');
    assert.strictEqual(themeToggle.textContent, '☀️');
    themeToggle.listeners.click[0]();
    assert.strictEqual(documentAttributes['data-theme'], 'light');
    assert.strictEqual(localStorageValues.get('oobir_theme'), 'light');
    assert.strictEqual(themeToggle.textContent, '🌙');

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
        vm.runInContext(match[1], blocked, { filename: 'commodities.html' });
    }

    delete documentAttributes['data-theme'];
    bootBlockedTheme({ matchMedia: false });
    assert.strictEqual(documentAttributes['data-theme'], 'light');
    assert.strictEqual(themeToggle.textContent, '🌙');
    const blockedCommodityHandlers = themeToggle.listeners.click;
    blockedCommodityHandlers[blockedCommodityHandlers.length - 1]();
    assert.strictEqual(documentAttributes['data-theme'], 'dark');
    assert.strictEqual(themeToggle.textContent, '☀️');

    bootBlockedTheme({ prefersDark: true });
    assert.strictEqual(documentAttributes['data-theme'], 'dark');
    assert.strictEqual(themeToggle.textContent, '☀️');

    process.stdout.write('commodities node tests passed\n');
})().catch(function (error) {
    console.error(error);
    process.exit(1);
});
"""


@unittest.skipUnless(shutil.which("node"), "node is required for commodities tests")
class TestCommoditiesBehaviour(unittest.TestCase):
    """Run the page script so its helpers, loader, and theme toggle execute."""

    def test_commodities_keeps_its_inline_script(self):
        page_source = PAGE.read_text(encoding="utf-8")
        self.assertRegex(
            page_source,
            r"<script>\s*[\s\S]*?function drawCandles[\s\S]*?</script>",
            "the page should keep its inline commodities script",
        )

    def test_inline_script_in_node(self):
        with tempfile.TemporaryDirectory() as tmp_dir:
            script = Path(tmp_dir) / "commodities_node_test.js"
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
            "node commodities tests failed:\n"
            + (result.stdout or "")
            + (result.stderr or ""),
        )


if __name__ == "__main__":
    unittest.main()
