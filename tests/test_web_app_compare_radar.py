"""Execute the ``web/app.js`` compare, radar, sparkline and rail helpers in Node.

Those helpers on the results page were only checked by the source-string
assertions in ``tests/test_ui_static_files.py``. These tests run the real script
in a small deterministic DOM with in-memory storage, a fixed clock, and a fake
``fetch``. They cover the radar snapshot and ranking maths, sparkline drawing,
saved compare sets, the compare table and its click handlers, and the
exploration rail. No browser or network is used.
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
const VISITED_KEY = 'oobir_visited_tickers';
const COMPARE_KEY = 'oobir_compare_tickers';
const COMPARE_SETS_KEY = 'oobir_compare_sets';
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

function makeElement(id) {
    const listeners = {};
    const attrs = {};
    const element = {
        id: id || '',
        tagName: 'DIV',
        textContent: '',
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
        getContext: function () { return {}; },
        _listeners: listeners,
        _attrs: attrs,
        _markupNodes: null,
        _children: new Map()
    };
    let html = '';
    Object.defineProperty(element, 'innerHTML', {
        get: function () { return html; },
        set: function (value) {
            html = String(value);
            element._markupNodes = null;
            element._children = new Map();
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
    const [, tag, className, attr, attrValue] = match;
    if (tag && element.tagName.toLowerCase() !== tag.toLowerCase()) return false;
    if (className && !element.className.split(/\s+/).includes(className)) return false;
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
        Object.entries(attrs).forEach(([name, value]) => {
            node._attrs[name] = value;
            if (name.indexOf('data-') === 0) {
                const key = name.slice(5).replace(/-([a-z])/g, (_all, letter) => letter.toUpperCase());
                node.dataset[key] = value;
            }
        });
        nodes.push(node);
    }
    root._markupNodes = { html: html, nodes: nodes };
    return nodes;
}

function queryMarkup(root, selector) {
    const html = root.innerHTML || '';
    const nodes = parseMarkupNodes(root, html)
        .filter((node) => matchesSelector(node, selector));
    for (const child of (root._children || new Map()).values()) {
        queryMarkup(child, selector).forEach((node) => nodes.push(node));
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
    handlers.forEach((handler) => handler(event));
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
        if (String(url).indexOf('/api/fundamentals/') !== -1) {
            const payload = options.fundamentals && options.fundamentals[ticker];
            return Promise.resolve({
                ok: payload !== undefined,
                json: async function () { return payload === undefined ? {} : payload; }
            });
        }
        if (String(url).indexOf('/api/price-history/') !== -1) {
            const payload = options.histories && options.histories[ticker];
            return Promise.resolve({
                ok: payload !== undefined,
                json: async function () { return payload === undefined ? [] : payload; }
            });
        }
        return Promise.resolve({ ok: true, json: async function () { return {}; } });
    }

    const sandbox = {
        console: console,
        setTimeout: setTimeout,
        clearTimeout: clearTimeout,
        setInterval: setInterval,
        clearInterval: clearInterval,
        AbortController: AbortController,
        URL: URL,
        URLSearchParams: URLSearchParams,
        Date: FixedDate,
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
        document: {
            readyState: 'complete',
            hidden: false,
            documentElement: makeElement('html'),
            body: makeElement('body'),
            getElementById: function (id) {
                // Rendered markup creates real descendants, so an id inside the
                // compare panel resolves to the freshly parsed node.
                for (const [key, root] of elements) {
                    if (key === id || !root.innerHTML) continue;
                    const found = queryMarkup(root, '#' + id);
                    if (found.length) {
                        const child = found[0];
                        if (!root._children) root._children = new Map();
                        root._children.set(id, child);
                        return child;
                    }
                }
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
    sandbox.loadStockData = function (ticker, force) {
        calls.loadStockData.push([ticker, force]);
    };
    return {
        page: sandbox,
        local: local,
        session: session,
        elements: elements,
        calls: calls,
        flush: async function () {
            await Promise.resolve();
            await new Promise((resolve) => setImmediate(resolve));
        }
    };
}

function node(app, id) {
    return app.page.document.getElementById(id);
}

function store(app, key, value) {
    app.local[key] = JSON.stringify(value);
}

function setCurrentTicker(app, ticker) {
    node(app, 'ticker-input').value = ticker;
    app.page.handleSearch({
        preventDefault: function () {},
        target: node(app, 'search-form')
    });
    app.calls.loadStockData.length = 0;
}

async function run() {
    // buildRadarSnapshot normalizes aliases, ticker, and computed day change.
    {
        const app = boot();
        const page = app.page;
        assert.deepStrictEqual(
            JSON.parse(JSON.stringify(page.buildRadarSnapshot({
                ticker: 'aapl',
                currentPrice: 110,
                regularMarketPreviousClose: 100,
                volume: 1000,
                dividendYield: 0.01,
                shortName: 'Apple'
            }))),
            {
                ticker: 'AAPL',
                name: 'Apple',
                price: 110,
                changePct: 10,
                volume: 1000,
                dividendYield: 0.01
            }
        );
        assert.deepStrictEqual(
            JSON.parse(JSON.stringify(page.buildRadarSnapshot({
                ticker: 'msft',
                current_price: '50',
                previous_close: 40,
                average_volume: '250',
                dividend_yield: '0.02',
                companyName: 'Microsoft'
            }))),
            {
                ticker: 'MSFT',
                name: 'Microsoft',
                price: 50,
                changePct: 25,
                volume: 250,
                dividendYield: 0.02
            }
        );
        const fallback = page.buildRadarSnapshot({ ticker: 'NVDA' });
        assert.strictEqual(fallback.name, 'NVDA');
        assert.strictEqual(fallback.changePct, 0);
        assert.strictEqual(fallback.price, 0);
        assert.strictEqual(fallback.volume, 0);
    }

    // radarReason names the metric and rank for each radar group.
    {
        const app = boot();
        const page = app.page;
        assert.strictEqual(
            page.radarReason('moves', { changePct: -4.25 }, 2),
            '4.25% move today, rank #2 by absolute move in this screen.'
        );
        assert.strictEqual(
            page.radarReason('volume', { volume: 1250000000 }, 1),
            '$1.25B traded, rank #1 by activity in this screen.'
        );
        assert.strictEqual(
            page.radarReason('dividend', { dividendYield: 0.031 }, 3),
            '3.10% yield, rank #3 among dividend-paying names here.'
        );
        assert.strictEqual(
            page.radarReason('other', {}, 1),
            'Flagged by current radar rules.'
        );
    }

    // Sparklines reject empty series, draw both directions, and escape no data.
    {
        const app = boot();
        const page = app.page;
        assert.strictEqual(page.buildSparklineSvg([]), '<div class="mini-sparkline-empty">No trend</div>');
        assert.strictEqual(page.buildSparklineSvg([12]), '<div class="mini-sparkline-empty">No trend</div>');
        assert.strictEqual(page.buildSparklineSvg(null), '<div class="mini-sparkline-empty">No trend</div>');

        const up = page.buildSparklineSvg([10, 12, 14]);
        assert.ok(up.indexOf('class="mini-sparkline-svg"') !== -1);
        assert.ok(up.indexOf('stroke="#16a34a"') !== -1);
        assert.ok(up.indexOf('fill="rgba(22, 163, 74, 0.12)"') !== -1);
        // Three line points plus the two area edges and three area points.
        assert.strictEqual((up.match(/[0-9.]+,[0-9.]+/g) || []).length, 8);

        const down = page.buildSparklineSvg([14, 12, 10]);
        assert.ok(down.indexOf('stroke="#dc2626"') !== -1);
        assert.ok(down.indexOf('fill="rgba(220, 38, 38, 0.12)"') !== -1);

        // A flat series uses the range fallback instead of dividing by zero.
        const flat = page.buildSparklineSvg([5, 5, 5]);
        assert.ok(flat.indexOf('NaN') === -1);

        assert.deepStrictEqual(
            JSON.parse(JSON.stringify(page.extractPriceSeries(
                [1, '2', null, { Close: 3 }, { close: 4 }, { price: 5 }, { value: 6 }, { nope: 1 }]
            ))),
            [1, 3, 4, 5, 6]
        );
        assert.deepStrictEqual(JSON.parse(JSON.stringify(page.extractPriceSeries(null))), []);
        const longSeries = Array.from({ length: 40 }, (_value, index) => index + 1);
        assert.deepStrictEqual(
            JSON.parse(JSON.stringify(page.extractPriceSeries(longSeries))),
            longSeries.slice(-30)
        );
    }

    // renderMarketRadar ranks moves by absolute change, adds gainer/loser classes
    // from the snapshot changePct, and falls back cleanly on empty input.
    {
        const app = boot({
            histories: {
                AAPL: [1, 2, 3],
                MSFT: [3, 2, 1],
                NVDA: [2, 2, 2],
                KO: [1, 1]
            }
        });
        const page = app.page;
        const radar = node(app, 'market-radar-grid');
        page.renderMarketRadar([
            { ticker: 'AAPL', currentPrice: 104, regularMarketPreviousClose: 100, volume: 100, dividendYield: 0 },
            { ticker: 'MSFT', currentPrice: 90, regularMarketPreviousClose: 100, volume: 500, dividendYield: 0.01 },
            { ticker: 'NVDA', currentPrice: 100, regularMarketPreviousClose: 100, volume: 900, dividendYield: 0.02 },
            { ticker: 'KO', currentPrice: 101, regularMarketPreviousClose: 100, volume: 200, dividendYield: 0.03 }
        ]);
        await app.flush();

        assert.ok(radar.innerHTML.indexOf('Biggest Moves') !== -1);
        assert.ok(radar.innerHTML.indexOf('Volume Radar') !== -1);
        assert.ok(radar.innerHTML.indexOf('Dividend Radar') !== -1);
        assert.ok(radar.innerHTML.indexOf('10.00% move today, rank #1') !== -1);
        assert.ok(radar.innerHTML.indexOf('4.00% move today, rank #2') !== -1);
        assert.ok(radar.innerHTML.indexOf('$900 traded, rank #1') !== -1);
        assert.ok(radar.innerHTML.indexOf('3.00% yield, rank #1') !== -1);

        const cards = radar.querySelectorAll('.market-radar-item[data-ticker]');
        assert.deepStrictEqual(
            cards.map((card) => card.getAttribute('data-ticker')),
            ['MSFT', 'AAPL', 'KO', 'NVDA', 'MSFT', 'KO', 'KO', 'NVDA', 'MSFT']
        );
        const classes = cards.map((card) => card.className);
        assert.ok(classes[0].indexOf('loser') !== -1, 'MSFT is a loser');
        assert.ok(classes[1].indexOf('gainer') !== -1, 'AAPL is a gainer');
        assert.ok(classes[2].indexOf('gainer') !== -1, 'KO is a gainer');
        assert.ok(classes[3].indexOf('highlight') !== -1, 'NVDA is flat');

        const sparklines = radar.querySelectorAll('[data-sparkline-ticker]');
        assert.ok(sparklines.length >= 4);
        assert.ok(sparklines[0].innerHTML.indexOf('mini-sparkline-svg') !== -1);
        assert.ok(sparklines[0].innerHTML.indexOf('Loading trend') === -1);

        let clicked = '';
        page.renderMarketRadar([
            { ticker: 'tsla', currentPrice: 100, regularMarketPreviousClose: 90, volume: 1, dividendYield: 0 }
        ]);
        const clickable = radar.querySelectorAll('.market-radar-item[data-ticker]')[0];
        fire(clickable, 'click');
        clicked = node(app, 'ticker-input').value;
        assert.strictEqual(clicked, 'TSLA');
        assert.deepStrictEqual(app.calls.loadStockData, [['TSLA', undefined]]);

        page.renderMarketRadar([]);
        assert.ok(radar.innerHTML.indexOf('Market radar is warming up') !== -1);
        page.renderMarketRadar(undefined);
        assert.ok(radar.innerHTML.indexOf('Market radar is warming up') !== -1);
        page.renderMarketRadar([{ ticker: '', currentPrice: 100 }, { ticker: 'BAD', currentPrice: 0 }]);
        assert.ok(radar.innerHTML.indexOf('Market radar is warming up') !== -1);
        page.renderMarketRadar([{ ticker: 'OK', currentPrice: 100, regularMarketPreviousClose: 100 }]);
        assert.ok(radar.innerHTML.indexOf('No names match this radar yet.') !== -1);
    }

    // getCompareSets tolerates malformed storage, normalizes and sorts entries.
    {
        const app = boot({
            storage: {
                [COMPARE_SETS_KEY]: JSON.stringify([
                    null,
                    { name: '', tickers: ['AAPL', 'MSFT'] },
                    { name: 'No tickers', tickers: [] },
                    { name: 'One only', tickers: ['AAPL'] },
                    { name: '  AI   leaders ', tickers: [' aapl ', 'MSFT', 'aapl', 'NVDA', 'AMD', 'TSLA'], updatedAt: 10 },
                    { name: 'Older', tickers: ['KO', 'PEP'], updatedAt: 5 }
                ])
            }
        });
        assert.deepStrictEqual(
            JSON.parse(JSON.stringify(app.page.getCompareSets())),
            [
                { name: 'AI leaders', tickers: ['AAPL', 'MSFT', 'NVDA', 'AMD'], updatedAt: 10 },
                { name: 'Older', tickers: ['KO', 'PEP'], updatedAt: 5 }
            ]
        );
        const broken = boot({ storage: { [COMPARE_SETS_KEY]: '{not json' } });
        assert.deepStrictEqual(JSON.parse(JSON.stringify(broken.page.getCompareSets())), []);
    }

    // saveCurrentCompareSet rejects short input and replaces names case-insensitively.
    {
        const app = boot();
        const page = app.page;
        assert.strictEqual(page.saveCurrentCompareSet('', ['AAPL', 'MSFT']), false);
        assert.strictEqual(page.saveCurrentCompareSet('One', ['AAPL']), false);
        assert.strictEqual(app.local[COMPARE_SETS_KEY], undefined);

        assert.strictEqual(
            page.saveCurrentCompareSet('  Tech   picks ', [' aapl ', 'MSFT', 'aapl', 'NVDA', 'AMD', 'TSLA']),
            true
        );
        let sets = JSON.parse(app.local[COMPARE_SETS_KEY]);
        assert.deepStrictEqual(sets[0].tickers, ['AAPL', 'MSFT', 'NVDA', 'AMD']);
        assert.strictEqual(sets[0].name, 'Tech picks');
        assert.strictEqual(sets[0].updatedAt, NOW);

        assert.strictEqual(page.saveCurrentCompareSet('tech PICKS', ['KO', 'PEP']), true);
        sets = JSON.parse(app.local[COMPARE_SETS_KEY]);
        assert.strictEqual(sets.length, 1);
        assert.strictEqual(sets[0].name, 'tech PICKS');
        assert.deepStrictEqual(sets[0].tickers, ['KO', 'PEP']);

        for (let index = 0; index < 14; index += 1) {
            page.saveCurrentCompareSet('Set ' + index, ['T' + index, 'U' + index]);
        }
        sets = JSON.parse(app.local[COMPARE_SETS_KEY]);
        assert.strictEqual(sets.length, 12);
        assert.strictEqual(sets[0].name, 'Set 13');

        page.deleteCompareSet('set 0');
        sets = JSON.parse(app.local[COMPARE_SETS_KEY]);
        assert.ok(sets.every((item) => item.name.toLowerCase() !== 'set 0'));
    }

    // applyCompareSet drops the active ticker, caps extras at three, and stores picks.
    {
        const app = boot({
            storage: {
                [COMPARE_SETS_KEY]: JSON.stringify([
                    { name: 'Sector', tickers: ['AAPL', 'MSFT', 'NVDA', 'KO', 'PEP'] }
                ])
            }
        });
        app.page.applyCompareSet('sector', 'msft');
        assert.deepStrictEqual(JSON.parse(app.local[COMPARE_KEY]), ['AAPL', 'NVDA', 'KO']);
        app.page.applyCompareSet('missing', 'MSFT');
        assert.deepStrictEqual(JSON.parse(app.local[COMPARE_KEY]), ['AAPL', 'NVDA', 'KO']);
    }

    // The empty compare panel pins the current ticker, suggests recent names, and
    // wires add, clear and saved-set clicks.
    {
        const app = boot({
            storage: {
                [VISITED_KEY]: JSON.stringify(['AAPL', 'MSFT', 'NVDA', 'GOOG', 'TSLA', 'AMZN', 'META']),
                [COMPARE_SETS_KEY]: JSON.stringify([
                    { name: 'Core', tickers: ['MSFT', 'NVDA'], updatedAt: 1 }
                ])
            }
        });
        const page = app.page;
        setCurrentTicker(app, 'AAPL');
        const panel = node(app, 'compare-panel');
        await page.renderComparePanel('AAPL');

        assert.ok(panel.innerHTML.indexOf('Add one more ticker') !== -1);
        assert.ok(panel.innerHTML.indexOf('Compare mode') !== -1);
        assert.ok(panel.innerHTML.indexOf('id="compare-clear-button" disabled') !== -1);
        assert.ok(panel.innerHTML.indexOf('data-compare-add="MSFT"') !== -1);
        assert.ok(panel.innerHTML.indexOf('data-compare-add="TSLA"') !== -1);
        assert.ok(panel.innerHTML.indexOf('data-compare-add="AMZN"') === -1);
        assert.ok(panel.innerHTML.indexOf('data-compare-add="META"') === -1);
        assert.ok(panel.innerHTML.indexOf('Core') !== -1);
        assert.ok(panel.innerHTML.indexOf('data-compare-set-load="Core"') !== -1);

        const add = panel.querySelectorAll('[data-compare-add]')[0];
        fire(add, 'click');
        await app.flush();
        assert.deepStrictEqual(JSON.parse(app.local[COMPARE_KEY]), ['MSFT']);
        assert.ok(panel.innerHTML.indexOf('Compare up to three extras') !== -1);

        // Loading a saved set replaces the picks, excluding the active ticker.
        const load = panel.querySelectorAll('[data-compare-set-load]')[0];
        fire(load, 'click');
        await app.flush();
        assert.deepStrictEqual(JSON.parse(app.local[COMPARE_KEY]), ['MSFT', 'NVDA']);

        // Deleting the saved set persists and the re-render drops its row.
        const removeSet = panel.querySelectorAll('[data-compare-set-delete]')[0];
        fire(removeSet, 'click');
        await app.flush();
        assert.deepStrictEqual(JSON.parse(app.local[COMPARE_SETS_KEY]), []);
        assert.ok(panel.innerHTML.indexOf('No saved compare sets yet.') !== -1);

        // The clear button stores an empty selection and returns to the empty state.
        const clear = node(app, 'compare-clear-button');
        fire(clear, 'click');
        await app.flush();
        assert.deepStrictEqual(JSON.parse(app.local[COMPARE_KEY]), []);
    }

    // The full compare table renders every metric row from real fetch payloads.
    {
        const app = boot({
            storage: {
                [COMPARE_KEY]: JSON.stringify(['MSFT', 'NVDA']),
                [VISITED_KEY]: JSON.stringify(['AAPL', 'MSFT', 'NVDA'])
            },
            fundamentals: {
                AAPL: {
                    currentPrice: 110,
                    previousClose: 100,
                    marketCap: 2500000000000,
                    trailingPE: 25,
                    dividendYield: 0.015,
                    sector: 'Technology',
                    industry: 'Consumer Electronics',
                    fiftyTwoWeekLow: 90,
                    fiftyTwoWeekHigh: 120
                },
                MSFT: {
                    current_price: 220,
                    previous_close: 200,
                    market_cap: 3000000000000,
                    trailing_pe: 30,
                    dividend_yield: 0.02,
                    Sector: 'Technology',
                    Industry: 'Software',
                    fifty_two_week_low: 180,
                    fifty_two_week_high: 250
                },
                NVDA: {
                    price: 50,
                    percentChange: 5.5,
                    marketCap: 1000000000,
                    forwardPE: 40,
                    sector: 'Technology',
                    industry: 'Semiconductors'
                }
            },
            histories: {
                AAPL: [1, 2, 3],
                MSFT: [3, 2],
                NVDA: []
            }
        });
        const page = app.page;
        setCurrentTicker(app, 'AAPL');
        const panel = node(app, 'compare-panel');
        await page.renderComparePanel('aapl');

        const tray = node(app, 'compare-tray');
        const wrap = node(app, 'compare-table-wrap');
        assert.ok(tray.innerHTML.indexOf('AAPL (current)') !== -1);
        assert.ok(tray.innerHTML.indexOf('data-compare-remove="MSFT"') !== -1);
        assert.ok(wrap.innerHTML.indexOf('Metric') !== -1);
        assert.ok(wrap.innerHTML.indexOf('<th>AAPL</th>') !== -1);
        assert.ok(wrap.innerHTML.indexOf('<th>MSFT</th>') !== -1);
        assert.ok(wrap.innerHTML.indexOf('<th>NVDA</th>') !== -1);
        assert.ok(wrap.innerHTML.indexOf('$110.00') !== -1);
        assert.ok(wrap.innerHTML.indexOf('10.00%') !== -1);
        assert.ok(wrap.innerHTML.indexOf('$2.50T') !== -1);
        assert.ok(wrap.innerHTML.indexOf('25.00') !== -1);
        assert.ok(wrap.innerHTML.indexOf('1.50%') !== -1);
        assert.ok(wrap.innerHTML.indexOf('$90.00 - $120.00') !== -1);
        assert.ok(wrap.innerHTML.indexOf('Consumer Electronics') !== -1);
        assert.ok(wrap.innerHTML.indexOf('Software') !== -1);
        assert.ok(wrap.innerHTML.indexOf('Semiconductors') !== -1);
        assert.ok(wrap.innerHTML.indexOf('N/A') !== -1);
        assert.ok(wrap.innerHTML.indexOf('mini-sparkline') !== -1);
        assert.ok(wrap.innerHTML.indexOf('No trend') !== -1);

        // Removing the current ticker is ignored; removing an extra persists.
        const chips = panel.querySelectorAll('[data-compare-remove]');
        fire(chips[0], 'click');
        await app.flush();
        assert.deepStrictEqual(JSON.parse(app.local[COMPARE_KEY]), ['MSFT', 'NVDA']);
        const refreshed = panel.querySelectorAll('[data-compare-remove]');
        fire(refreshed[1], 'click');
        await app.flush();
        assert.deepStrictEqual(JSON.parse(app.local[COMPARE_KEY]), ['NVDA']);

        // Saving through the button stores the pinned ticker and extras.
        store(app, COMPARE_KEY, ['MSFT', 'NVDA']);
        await page.renderComparePanel('AAPL');
        const input = node(app, 'compare-set-name');
        input.value = '  My   picks ';
        const save = node(app, 'compare-save-button');
        fire(save, 'click');
        await app.flush();
        assert.deepStrictEqual(
            JSON.parse(app.local[COMPARE_SETS_KEY])[0],
            { name: 'My picks', tickers: ['AAPL', 'MSFT', 'NVDA'], updatedAt: NOW }
        );

        // An unnamed save keeps the panel and shows the placeholder hint.
        await page.renderComparePanel('AAPL');
        const badInput = node(app, 'compare-set-name');
        badInput.value = '   ';
        fire(node(app, 'compare-save-button'), 'click');
        assert.strictEqual(badInput.value, '');
        assert.strictEqual(badInput.placeholder, 'Name required (2+ tickers)');

        // Enter in the name input saves too.
        const enterInput = node(app, 'compare-set-name');
        enterInput.value = 'Enter set';
        fire(enterInput, 'keydown', { key: 'Enter' });
        await app.flush();
        assert.ok(JSON.parse(app.local[COMPARE_SETS_KEY]).some((item) => item.name === 'Enter set'));
    }

    // Fewer than two usable compare payloads leaves the waiting message.
    {
        const app = boot({
            storage: { [COMPARE_KEY]: JSON.stringify(['MSFT']) },
            fundamentals: {
                AAPL: { currentPrice: 100, previousClose: 90 }
            }
        });
        const page = app.page;
        await page.renderComparePanel('AAPL');
        assert.ok(node(app, 'compare-table-wrap').innerHTML.indexOf('Waiting for comparison data.') !== -1);
    }

    // buildCompareRows supplies aliases, computes a change, and leaves gaps null.
    {
        const app = boot();
        const rows = app.page.buildCompareRows({
            current_price: 50,
            previous_close: 40,
            market_cap: 1000,
            forward_pe: 12,
            dividend_yield: 0.01,
            Sector: 'Energy',
            Industry: 'Oil',
            fifty_two_week_low: 10,
            fifty_two_week_high: 20
        });
        assert.deepStrictEqual(JSON.parse(JSON.stringify(rows)), {
            price: 50,
            changePct: 25,
            marketCap: 1000,
            peRatio: 12,
            dividendYield: 0.01,
            sector: 'Energy',
            industry: 'Oil',
            range: { low: 10, high: 20 }
        });
        const explicit = app.page.buildCompareRows({ price: 10, percentChange: '-2.5' });
        assert.strictEqual(explicit.changePct, '-2.5');
        const missing = app.page.buildCompareRows({});
        assert.strictEqual(missing.price, 0);
        assert.strictEqual(missing.changePct, null);
        assert.strictEqual(missing.range.low, undefined);
    }

    // The exploration rail links back to the previous recent ticker and wires
    // quick picks to a forced stock load.
    {
        const app = boot({
            storage: {
                [VISITED_KEY]: JSON.stringify(['AAPL', 'MSFT', 'NVDA', 'GOOG', 'TSLA', 'AMZN'])
            }
        });
        const page = app.page;
        const rail = node(app, 'exploration-rail');
        page.renderExplorationRail('AAPL');

        assert.ok(rail.innerHTML.indexOf('Continue exploring') !== -1);
        assert.ok(rail.innerHTML.indexOf('Back to MSFT') !== -1);
        assert.ok(rail.innerHTML.indexOf('data-ticker="NVDA"') !== -1);
        assert.ok(rail.innerHTML.indexOf('data-ticker="AMZN"') !== -1);
        assert.ok(rail.innerHTML.indexOf('data-ticker="META"') === -1);

        const chips = rail.querySelectorAll('[data-ticker]');
        assert.deepStrictEqual(
            chips.map((chip) => chip.getAttribute('data-ticker')),
            ['MSFT', 'NVDA', 'GOOG', 'TSLA', 'AMZN']
        );
        fire(chips[1], 'click');
        assert.strictEqual(node(app, 'ticker-input').value, 'NVDA');
        assert.strictEqual(node(app, 'ticker-input-compact').value, 'NVDA');
        assert.deepStrictEqual(app.calls.loadStockData, [['NVDA', true]]);

        page.renderExplorationRail('AAPL');
        const same = rail.querySelectorAll('[data-ticker]')[0];
        fire(same, 'click', { currentTarget: { getAttribute: function () { return 'AAPL'; } } });
        assert.deepStrictEqual(app.calls.loadStockData, [['NVDA', true]]);

        const empty = boot();
        const emptyRail = node(empty, 'exploration-rail');
        empty.page.renderExplorationRail('AAPL');
        assert.ok(emptyRail.innerHTML.indexOf('Explore a related stock to build your path') !== -1);
        assert.ok(emptyRail.innerHTML.indexOf('data-ticker=') === -1);
    }
}

run().then(
    () => process.exit(0),
    (error) => {
        console.error(error && error.stack ? error.stack : error);
        process.exit(1);
    }
);
"""


@unittest.skipUnless(shutil.which("node"), "node is required for app.js tests")
class TestAppCompareRadarHelpers(unittest.TestCase):
    """Run the real app.js compare, radar, sparkline and rail code in Node."""

    def test_compare_radar_sparkline_and_rail_in_node(self):
        with tempfile.TemporaryDirectory() as tmp_dir:
            script = Path(tmp_dir) / "app_compare_radar_node_test.js"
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
            "node app.js compare/radar tests failed:\n"
            + (result.stdout or "")
            + (result.stderr or ""),
        )


if __name__ == "__main__":
    unittest.main()
