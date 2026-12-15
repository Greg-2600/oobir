"""Execute the landing-page stock grid and mini chart helpers in ``web/app.js``.

The landing page renders undervalued-stock cards with ``renderStocksGrid`` and
draws their small candlestick charts with ``drawMiniStockChart``. These tests
load the real script in Node with a deterministic DOM, in-memory storage, and a
fake canvas context. They cover the empty state, populated cards, price and
dividend formatting, model-field fallbacks, click selection, and the chart
helper's empty, short, and flat series paths. No browser or network is used.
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

function escapeText(value) {
    return String(value)
        .replace(/&/g, '&amp;')
        .replace(/</g, '&lt;')
        .replace(/>/g, '&gt;');
}

function parseAttributes(raw) {
    const attrs = {};
    const pattern = /\s([A-Za-z0-9_:.-]+)(?:="([^"]*)")?/g;
    let match;
    while ((match = pattern.exec(raw)) !== null) {
        attrs[match[1]] = match[2] === undefined ? '' : match[2];
    }
    return attrs;
}

function makeContext() {
    const events = [];
    let fillStyle = '';
    let strokeStyle = '';
    let lineWidth = 1;
    const record = function (op, args) {
        events.push({
            op: op,
            args: args,
            fillStyle: fillStyle,
            strokeStyle: strokeStyle,
            lineWidth: lineWidth
        });
    };
    const ctx = {
        get fillStyle() { return fillStyle; },
        set fillStyle(value) { fillStyle = value; },
        get strokeStyle() { return strokeStyle; },
        set strokeStyle(value) { strokeStyle = value; },
        get lineWidth() { return lineWidth; },
        set lineWidth(value) { lineWidth = value; },
        beginPath: function () { record('beginPath', []); },
        moveTo: function (x, y) { record('moveTo', [x, y]); },
        lineTo: function (x, y) { record('lineTo', [x, y]); },
        stroke: function () { record('stroke', []); },
        fillRect: function (x, y, width, height) { record('fillRect', [x, y, width, height]); },
        strokeRect: function (x, y, width, height) { record('strokeRect', [x, y, width, height]); }
    };
    Object.defineProperty(ctx, '_events', { value: events });
    return ctx;
}

function makeElement(id) {
    const listeners = {};
    const attrs = {};
    const classSet = new Set();
    const element = {
        id: id || '',
        tagName: 'DIV',
        value: '',
        checked: false,
        disabled: false,
        isConnected: true,
        width: 800,
        height: 240,
        style: {},
        dataset: {},
        addEventListener: function (type, handler) {
            if (!listeners[type]) listeners[type] = [];
            listeners[type].push(handler);
        },
        appendChild: function () {},
        removeChild: function () {},
        insertBefore: function () {},
        querySelector: function () { return null; },
        querySelectorAll: function (selector) {
            return queryMarkup(this, selector);
        },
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
        getContext: function () {
            if (!element._context) element._context = makeContext();
            return element._context;
        },
        _listeners: listeners,
        _attrs: attrs,
        _markupNodes: null,
        _children: new Map(),
        _context: null,
        parentElement: null,
        children: []
    };
    element.classList = {
        add: function (name) { classSet.add(name); },
        remove: function (name) { classSet.delete(name); },
        contains: function (name) { return classSet.has(name); },
        toggle: function (name, force) {
            const next = force === undefined ? !classSet.has(name) : !!force;
            if (next) classSet.add(name); else classSet.delete(name);
            return next;
        }
    };
    Object.defineProperty(element, 'className', {
        get: function () { return Array.from(classSet).join(' '); },
        set: function (value) {
            classSet.clear();
            String(value).trim().split(/\s+/).filter(Boolean).forEach(function (name) {
                classSet.add(name);
            });
        }
    });
    let html = '';
    Object.defineProperty(element, 'innerHTML', {
        get: function () { return html; },
        set: function (value) {
            html = String(value);
            element._markupNodes = null;
            element._children = new Map();
            element.children = [];
        }
    });
    let text = '';
    Object.defineProperty(element, 'textContent', {
        get: function () { return text; },
        set: function (value) {
            text = String(value);
            element.innerHTML = escapeText(text);
        }
    });
    return element;
}

function matchesSelector(element, selector) {
    const trimmed = selector.trim();
    if (trimmed.charAt(0) === '#') return element.id === trimmed.slice(1);
    const match = trimmed.match(
        /^([A-Za-z0-9-]*)(?:\.([A-Za-z0-9_-]+))?(?:\[([A-Za-z0-9_:.-]+)(?:="([^"]*)")?\])?$/
    );
    if (!match) return false;
    const tag = match[1];
    const className = match[2];
    const attr = match[3];
    const attrValue = match[4];
    if (tag && element.tagName.toLowerCase() !== tag.toLowerCase()) return false;
    if (className && !element.classList.contains(className)) return false;
    if (attr) {
        const actual = element.getAttribute(attr);
        if (actual === null) return false;
        if (attrValue !== undefined && actual !== attrValue) return false;
    }
    return true;
}

function parseMarkupNodes(root, html) {
    if (root._markupNodes && root._markupNodes.html === html) {
        return root._markupNodes.nodes;
    }
    const nodes = [];
    const tagPattern = /<([A-Za-z][A-Za-z0-9-]*)((?:\s[^<>]*?)?)\s*>/g;
    let tagMatch;
    while ((tagMatch = tagPattern.exec(html)) !== null) {
        const attrs = parseAttributes(tagMatch[2]);
        const node = makeElement(attrs.id || '');
        node.tagName = tagMatch[1].toUpperCase();
        node.className = attrs.class || '';
        if (node.tagName === 'CANVAS') {
            node.width = Number(attrs.width) || 800;
            node.height = Number(attrs.height) || 240;
        }
        Object.entries(attrs).forEach(function (entry) {
            const name = entry[0];
            const value = entry[1];
            node._attrs[name] = value;
            if (name.indexOf('data-') === 0) {
                const key = name.slice(5).replace(/-([a-z])/g, function (_all, letter) {
                    return letter.toUpperCase();
                });
                node.dataset[key] = value;
            }
        });
        nodes.push(node);
    }
    root._markupNodes = { html: html, nodes: nodes };
    const cards = nodes.filter(function (node) {
        return node.classList.contains('stock-card');
    });
    root.children = cards;
    cards.forEach(function (card) {
        card.parentElement = root;
    });
    return nodes;
}

function queryMarkup(root, selector) {
    const html = root.innerHTML || '';
    const nodes = parseMarkupNodes(root, html)
        .filter(function (node) { return matchesSelector(node, selector); });
    for (const child of (root._children || new Map()).values()) {
        queryMarkup(child, selector).forEach(function (node) { nodes.push(node); });
    }
    return nodes;
}

function fire(node, type, extra) {
    const handlers = (node._listeners && node._listeners[type]) || [];
    assert.ok(handlers.length, 'expected a ' + type + ' listener');
    const event = Object.assign({
        type: type,
        target: node,
        currentTarget: node,
        preventDefault: function () {},
        stopPropagation: function () {}
    }, extra || {});
    handlers.forEach(function (handler) { handler(event); });
}

function boot(options) {
    options = options || {};
    const local = Object.assign({}, options.storage || {});
    const session = {};
    const elements = new Map();
    const calls = { fetch: [], loadStockData: [] };

    function fetchStub(url) {
        calls.fetch.push(String(url));
        const normalized = String(url).split('/').pop().split('?')[0];
        const ticker = decodeURIComponent(normalized).toUpperCase();
        if (String(url).indexOf('/api/price-history/') !== -1) {
            const payload = options.histories && options.histories[ticker];
            return Promise.resolve({
                ok: payload !== undefined,
                json: async function () { return payload === undefined ? [] : payload; }
            });
        }
        return Promise.resolve({ ok: true, json: async function () { return {}; } });
    }

    const document = {
        readyState: 'complete',
        hidden: false,
        documentElement: makeElement('html'),
        body: makeElement('body'),
        getElementById: function (id) {
            if (elements.has(id)) return elements.get(id);
            for (const root of elements.values()) {
                if (!root.innerHTML) continue;
                const found = parseMarkupNodes(root, root.innerHTML).find(function (node) {
                    return node.id === id;
                });
                if (found) {
                    if (!root._children) root._children = new Map();
                    root._children.set(id, found);
                    return found;
                }
            }
            const created = makeElement(id);
            elements.set(id, created);
            return created;
        },
        createElement: function (tag) {
            const element = makeElement('');
            element.tagName = String(tag).toUpperCase();
            return element;
        },
        querySelector: function () { return null; },
        querySelectorAll: function (selector) {
            const matches = [];
            for (const root of elements.values()) {
                if (!root.innerHTML) continue;
                parseMarkupNodes(root, root.innerHTML)
                    .filter(function (node) { return matchesSelector(node, selector); })
                    .forEach(function (node) { matches.push(node); });
            }
            return matches;
        },
        addEventListener: function () {},
        removeEventListener: function () {}
    };

    const sandbox = {
        console: console,
        setTimeout: setTimeout,
        clearTimeout: clearTimeout,
        setInterval: setInterval,
        clearInterval: clearInterval,
        AbortController: AbortController,
        URL: URL,
        URLSearchParams: URLSearchParams,
        fetch: fetchStub,
        localStorage: {
            getItem: function (key) {
                return Object.prototype.hasOwnProperty.call(local, key) ? local[key] : null;
            },
            setItem: function (key, value) { local[key] = String(value); },
            removeItem: function (key) { delete local[key]; }
        },
        sessionStorage: {
            getItem: function (key) {
                return Object.prototype.hasOwnProperty.call(session, key) ? session[key] : null;
            },
            setItem: function (key, value) { session[key] = String(value); },
            removeItem: function (key) { delete session[key]; }
        },
        document: document,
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
    sandbox.loadStockData = function (ticker, force) {
        calls.loadStockData.push([ticker, force]);
    };
    return {
        page: sandbox,
        local: local,
        elements: elements,
        calls: calls,
        flush: async function () {
            await Promise.resolve();
            await new Promise(function (resolve) { setImmediate(resolve); });
        }
    };
}

function node(app, id) {
    return app.page.document.getElementById(id);
}

function finiteNumbers(values, label) {
    values.forEach(function (value) {
        assert.ok(Number.isFinite(value), label + ': expected finite number, got ' + value);
    });
}

function bars(count, value) {
    return Array.from({ length: count }, function () {
        return { Open: value, High: value, Low: value, Close: value };
    });
}

async function run() {
    // Empty input renders the empty state and never requests chart data.
    {
        const app = boot();
        const grid = node(app, 'stocks-grid');
        await app.page.renderStocksGrid([]);
        assert.ok(grid.innerHTML.indexOf('No stocks to display') !== -1);
        assert.strictEqual(app.calls.fetch.length, 0);

        await app.page.renderStocksGrid(null);
        assert.ok(grid.innerHTML.indexOf('No stocks to display') !== -1);
        await app.page.renderStocksGrid(undefined);
        assert.ok(grid.innerHTML.indexOf('No stocks to display') !== -1);
        assert.strictEqual(app.calls.fetch.length, 0);
    }

    // Populated cards format price changes, market cap, P/E, dividends, escape
    // names, fall back across model field aliases, and wire click selection.
    {
        const shortHistory = [
            { Open: 10, High: 12, Low: 9, Close: 11 },
            { Open: 11, High: 13, Low: 10, Close: 10 }
        ];
        const app = boot({
            histories: {
                AAPL: shortHistory,
                MSFT: { data: shortHistory },
                'BRK.B': { prices: shortHistory }
            }
        });
        const page = app.page;
        const grid = node(app, 'stocks-grid');

        await page.renderStocksGrid([
            {
                ticker: 'AAPL',
                currentPrice: 150.5,
                regularMarketPreviousClose: 145,
                trailingPE: 28.126,
                forwardPE: 25,
                marketCap: 2500000000000,
                dividendYield: 0.015,
                shortName: 'Apple Inc.'
            },
            {
                ticker: 'MSFT',
                regularMarketPrice: 200,
                previousClose: 210,
                forwardPE: 30.5,
                marketCap: 3000000000,
                companyName: 'Microsoft & <Corp>'
            },
            {
                ticker: 'BRK.B',
                companyName: 'Berkshire Hathaway'
            }
        ]);

        const html = grid.innerHTML;
        assert.ok(html.indexOf('<h3 class="stock-ticker">AAPL</h3>') !== -1);
        assert.ok(html.indexOf('$150.50') !== -1);
        assert.ok(html.indexOf('↑ 3.79%') !== -1);
        assert.ok(html.indexOf('positive') !== -1);
        assert.ok(html.indexOf('Apple Inc.') !== -1);
        assert.ok(html.indexOf('$2.50T') !== -1);
        assert.ok(html.indexOf('28.13') !== -1);
        assert.ok(html.indexOf('1.50%') !== -1);
        assert.ok(html.indexOf('id="chart-AAPL"') !== -1);
        assert.ok(html.indexOf('id="indicator-AAPL"') !== -1);

        assert.ok(html.indexOf('<h3 class="stock-ticker">MSFT</h3>') !== -1);
        assert.ok(html.indexOf('$200.00') !== -1);
        assert.ok(html.indexOf('↓ 4.76%') !== -1);
        assert.ok(html.indexOf('negative') !== -1);
        assert.ok(html.indexOf('Microsoft &amp; &lt;Corp&gt;') !== -1);
        assert.ok(html.indexOf('$3.00B') !== -1);
        assert.ok(html.indexOf('30.50') !== -1);
        assert.ok(html.indexOf('id="chart-MSFT"') !== -1);

        assert.ok(html.indexOf('<h3 class="stock-ticker">BRK.B</h3>') !== -1);
        assert.ok(html.indexOf('$0.00') !== -1);
        assert.ok(html.indexOf('↑ 0.00%') !== -1);
        assert.ok(html.indexOf('Berkshire Hathaway') !== -1);
        assert.ok(html.indexOf('id="chart-BRK_B"') !== -1);
        assert.ok(html.indexOf('id="indicator-BRK_B"') !== -1);
        assert.ok(html.indexOf('Dividend:') !== -1);
        assert.strictEqual((html.match(/Dividend:/g) || []).length, 1);

        assert.deepStrictEqual(
            app.calls.fetch.map(function (url) { return url.split('/').pop(); }),
            ['AAPL', 'MSFT', 'BRK.B']
        );
        const aaplCanvas = node(app, 'chart-AAPL');
        assert.ok(aaplCanvas._context._events.length > 0, 'short history should draw candles');
        assert.ok(
            node(app, 'indicator-AAPL').innerHTML.indexOf('Insufficient data') !== -1
        );
        assert.ok(
            node(app, 'indicator-MSFT').innerHTML.indexOf('Insufficient data') !== -1
        );

        const cards = grid.querySelectorAll('.stock-card[data-ticker]');
        assert.deepStrictEqual(
            cards.map(function (card) { return card.getAttribute('data-ticker'); }),
            ['AAPL', 'MSFT', 'BRK.B']
        );
        cards.forEach(function (card, index) {
            assert.ok(card.classList.contains('reveal'));
            assert.strictEqual(card.style.animationDelay, (index * 28) + 'ms');
        });

        app.calls.loadStockData.length = 0;
        fire(cards[1], 'click');
        assert.deepStrictEqual(app.calls.loadStockData, [['MSFT', false]]);
    }

    // The click guard ignores a card that lost its ticker attribute.
    {
        const app = boot();
        const grid = node(app, 'stocks-grid');
        await app.page.renderStocksGrid([{ ticker: 'AAPL', currentPrice: 100 }]);
        const card = grid.querySelectorAll('.stock-card[data-ticker]')[0];
        card.removeAttribute('data-ticker');
        app.calls.loadStockData.length = 0;
        fire(card, 'click');
        assert.deepStrictEqual(app.calls.loadStockData, []);
    }

    // drawMiniStockChart returns quietly for missing or empty input.
    {
        const app = boot();
        const canvas = app.page.document.createElement('canvas');
        app.page.drawMiniStockChart(canvas, []);
        assert.strictEqual(canvas.getContext('2d')._events.length, 0);
        app.page.drawMiniStockChart(null, bars(1, 10));
        app.page.drawMiniStockChart(canvas, null);
        assert.strictEqual(canvas.getContext('2d')._events.length, 0);
    }

    // A short series has no Bollinger warm-up but still draws every candle.
    {
        const app = boot();
        const canvas = app.page.document.createElement('canvas');
        canvas.width = 400;
        canvas.height = 120;
        const ctx = canvas.getContext('2d');
        const shortSeries = [
            { Open: 10, High: 12, Low: 9, Close: 11 },
            { Open: 11, High: 13, Low: 10, Close: 10 },
            { Open: 10, High: 11, Low: 8, Close: 9 }
        ];
        app.page.drawMiniStockChart(canvas, shortSeries);
        const events = ctx._events;
        assert.deepStrictEqual(events[0], {
            op: 'fillRect',
            args: [0, 0, 400, 120],
            fillStyle: 'white',
            strokeStyle: '',
            lineWidth: 1
        });
        assert.strictEqual(
            events.filter(function (event) { return event.op === 'fillRect'; }).length,
            4
        );
        assert.strictEqual(
            events.filter(function (event) { return event.op === 'strokeRect'; }).length,
            3
        );
        assert.strictEqual(
            events.filter(function (event) { return event.op === 'moveTo'; }).length,
            3
        );
        assert.strictEqual(
            events.filter(function (event) { return event.op === 'lineTo'; }).length,
            3
        );
        events.forEach(function (event) {
            finiteNumbers(event.args, event.op);
        });

        const bodies = events.filter(function (event) { return event.op === 'fillRect'; }).slice(1);
        assert.deepStrictEqual(
            bodies.map(function (event) { return event.fillStyle; }),
            ['#047857', '#b91c1c', '#b91c1c']
        );
        const outlines = events.filter(function (event) { return event.op === 'strokeRect'; });
        assert.deepStrictEqual(
            outlines.map(function (event) { return event.strokeStyle; }),
            ['#059669', '#dc2626', '#dc2626']
        );
        assert.strictEqual(outlines[0].lineWidth, 0.5);
    }

    // A flat, long-enough series draws Bollinger lines and doji bodies without
    // NaN coordinates or a zero-height rectangle.
    {
        const app = boot();
        const canvas = app.page.document.createElement('canvas');
        canvas.width = 600;
        canvas.height = 200;
        const ctx = canvas.getContext('2d');
        app.page.drawMiniStockChart(canvas, bars(25, 100));
        const events = ctx._events;
        assert.deepStrictEqual(events[0].args, [0, 0, 600, 200]);
        events.forEach(function (event) {
            finiteNumbers(event.args, event.op);
        });
        const lineTo = events.filter(function (event) { return event.op === 'lineTo'; });
        // Six upper and six lower Bollinger points at index 19..24, plus one
        // horizontal wick line per candle.
        assert.strictEqual(lineTo.length, 12 + 25);
        const bodies = events.filter(function (event) { return event.op === 'fillRect'; }).slice(1);
        assert.strictEqual(bodies.length, 25);
        bodies.forEach(function (event) {
            assert.strictEqual(event.fillStyle, '#047857');
            assert.strictEqual(event.args[3], 2);
        });
    }
}

run().then(
    function () { process.exit(0); },
    function (error) {
        console.error(error && error.stack ? error.stack : error);
        process.exit(1);
    }
);
"""


@unittest.skipUnless(shutil.which("node"), "node is required for app.js tests")
class TestAppLandingGrid(unittest.TestCase):
    """Run the real app.js landing grid and mini-chart code in Node."""

    def test_landing_grid_and_mini_chart_in_node(self):
        with tempfile.TemporaryDirectory() as tmp_dir:
            script = Path(tmp_dir) / "app_landing_grid_node_test.js"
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
            "node app.js landing grid tests failed:\n"
            + (result.stdout or "")
            + (result.stderr or ""),
        )


if __name__ == "__main__":
    unittest.main()
