"""Execute the ``web/app.js`` fundamentals, related-stock and format helpers.

Those renderers and number formatters on the results page were only checked by
source-string assertions in ``tests/test_ui_static_files.py``. These tests run
the real script in a small deterministic DOM with in-memory storage, a fixed
clock, and a fake ``fetch``. They cover the fundamentals header and stat bar,
the metric table's quality indicators, escaping in the company summary,
related-stock cards and their click handlers, and the currency/number/percent
formatters. No browser or network is used.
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
const COMPARE_KEY = 'oobir_compare_tickers';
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
    return parseMarkupNodes(root, root.innerHTML || '')
        .filter((node) => matchesSelector(node, selector));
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
    const elements = new Map();
    const calls = { fetch: [], loadStockData: [] };

    function fetchStub(url) {
        calls.fetch.push(String(url));
        const normalized = String(url).split('/').pop().split('?')[0];
        const ticker = decodeURIComponent(normalized).toUpperCase();
        const payload = options.histories && options.histories[ticker];
        return Promise.resolve({
            ok: payload !== undefined,
            json: async function () { return payload === undefined ? [] : payload; }
        });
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
            await new Promise((resolve) => setImmediate(resolve));
        }
    };
}

function node(app, id) {
    return app.page.document.getElementById(id);
}

async function run() {
    // Currency, number, percent, and large-number formatters share one guard
    // and keep their fixed precision.
    {
        const page = boot().page;
        assert.strictEqual(page.formatCurrency(12.3), '$12.30');
        assert.strictEqual(page.formatCurrency('45.678'), '$45.68');
        assert.strictEqual(page.formatCurrency(null), 'N/A');
        assert.strictEqual(page.formatCurrency(undefined), 'N/A');
        assert.strictEqual(page.formatCurrency('nope'), 'N/A');
        assert.strictEqual(page.formatCurrency(NaN), 'N/A');
        assert.strictEqual(page.formatCurrency(Infinity), 'N/A');
        assert.strictEqual(page.formatCurrency(-Infinity), 'N/A');

        assert.strictEqual(page.formatNumber(3.14159), '3.14');
        assert.strictEqual(page.formatNumber('7'), '7.00');
        assert.strictEqual(page.formatNumber(undefined), 'N/A');
        assert.strictEqual(page.formatNumber(NaN), 'N/A');
        assert.strictEqual(page.formatNumber(Infinity), 'N/A');
        assert.strictEqual(page.formatNumber(-Infinity), 'N/A');
        assert.strictEqual(page.formatNumber('not-a-number'), 'N/A');

        assert.strictEqual(page.formatPercent(0.1234), '12.34%');
        assert.strictEqual(page.formatPercent('1'), '100.00%');
        assert.strictEqual(page.formatPercent(null), 'N/A');
        assert.strictEqual(page.formatPercent('bad'), 'N/A');
        assert.strictEqual(page.formatPercent(NaN), 'N/A');
        assert.strictEqual(page.formatPercent(Infinity), 'N/A');
        assert.strictEqual(page.formatPercent(-Infinity), 'N/A');

        assert.strictEqual(page.formatLargeNumber(999999), '$999,999');
        assert.strictEqual(page.formatLargeNumber(1000000), '$1.00M');
        assert.strictEqual(page.formatLargeNumber(2500000000), '$2.50B');
        assert.strictEqual(page.formatLargeNumber(1000000000000), '$1.00T');
        assert.strictEqual(page.formatLargeNumber(0), '$0');
        assert.strictEqual(page.formatLargeNumber(undefined), 'N/A');
        assert.strictEqual(page.formatLargeNumber('x'), 'N/A');
        assert.strictEqual(page.formatLargeNumber(NaN), 'N/A');
        assert.strictEqual(page.formatLargeNumber(Infinity), 'N/A');
        assert.strictEqual(page.formatLargeNumber(-Infinity), 'N/A');
    }

    // escapeHtml neutralises markup, attribute-breaking quotes, and nullish
    // input, and tooltip only wraps known metric names with escaped help text.
    {
        const page = boot().page;
        const escaped = page.escapeHtml('<script>alert("x") & more</script>');
        assert.ok(escaped.indexOf('<script>') === -1);
        assert.ok(escaped.indexOf('&lt;script&gt;') !== -1);
        assert.ok(escaped.indexOf('&quot;x&quot;') !== -1);
        assert.ok(escaped.indexOf('&amp; more') !== -1);
        assert.strictEqual(page.escapeHtml(`"quoted" & 'single'`), '&quot;quoted&quot; &amp; &#39;single&#39;');
        assert.strictEqual(page.escapeHtml(null), '');
        assert.strictEqual(page.escapeHtml(undefined), '');

        // safeExternalUrl accepts only absolute http(s) URLs, trimming outer
        // whitespace and rejecting missing, relative, or hostile schemes.
        assert.strictEqual(
            page.safeExternalUrl('  https://example.test/path?a=1&b=2  '),
            'https://example.test/path?a=1&b=2'
        );
        assert.strictEqual(page.safeExternalUrl('http://example.test'), 'http://example.test');
        assert.strictEqual(page.safeExternalUrl('HTTPS://EXAMPLE.TEST'), 'HTTPS://EXAMPLE.TEST');
        for (const unsafe of [
            '', '   ', null, undefined, 42,
            'javascript:alert(1)', 'JavaScript:alert(1)', 'data:text/html,<script>x</script>',
            'vbscript:msgbox(1)', 'file:///etc/passwd', 'ftp://example.test',
            '//example.test', '/relative', 'http://', 'https:///path',
            'java\nscript:alert(1)', 'https://example.test/\npath'
        ]) {
            assert.strictEqual(page.safeExternalUrl(unsafe), '', JSON.stringify(unsafe));
        }

        const wrapped = page.tooltip('P/E Ratio');
        assert.ok(wrapped.indexOf('class="tooltip-wrapper"') !== -1);
        assert.ok(wrapped.indexOf('data-tooltip="Price relative to earnings.') !== -1);
        assert.ok(wrapped.indexOf('>P/E Ratio</span>') !== -1);
        assert.strictEqual(page.tooltip('Unknown metric'), 'Unknown metric');
    }

    // Invalid fundamentals hide the enclosing card instead of rendering.
    {
        const app = boot();
        const container = node(app, 'fundamentals');
        const card = makeElement('card');
        container.closest = function (selector) {
            return selector === '.card' ? card : null;
        };

        app.page.renderFundamentals(null, container);
        assert.strictEqual(card.style.display, 'none');

        const data = node(app, 'fundamentals-data');
        app.page.renderFundamentals('not an object', data);
        assert.strictEqual(data.innerHTML, '');
    }

    // A full fundamentals payload fills the header, stat bar, summary box, and
    // metric table, and escapes every free-text field.
    {
        const app = boot();
        const page = app.page;
        const container = node(app, 'fundamentals');

        page.renderFundamentals({
            longName: 'Acme <Holdings>',
            sector: 'Technology',
            industry: 'Consumer <Electronics> & More',
            regularMarketPrice: 110,
            fiftyTwoWeekHigh: 120,
            fiftyTwoWeekLow: 90,
            beta: 1.3,
            averageVolume: 1500000000,
            marketCap: 2500000000000,
            averageDailyVolume10Day: 1200000,
            recommendationKey: 'strongBuy',
            longBusinessSummary: '<b>Builds</b> things & more.',
            website: 'https://example.test/?a=1&b=2',
            fullTimeEmployees: 999,
            companyOfficers: [{ name: 'Jane <Doe>' }],
            city: 'New York',
            state: 'NY',
            country: 'USA',
            trailingPE: 12.5,
            forwardPE: 30,
            pegRatio: 2,
            priceToBook: 4,
            dividendYield: 0.02
        }, container);

        const name = node(app, 'company-name');
        assert.strictEqual(name.textContent, 'Acme <Holdings>');
        assert.ok(name.innerHTML.indexOf('&lt;Holdings&gt;') !== -1);

        const summary = node(app, 'company-summary');
        assert.ok(summary.innerHTML.indexOf('Technology') !== -1);
        assert.ok(summary.innerHTML.indexOf('(XLK)') !== -1);
        assert.ok(summary.innerHTML.indexOf('sectors.html') !== -1);
        assert.ok(summary.innerHTML.indexOf('Consumer &lt;Electronics&gt; &amp; More') !== -1);
        assert.ok(summary.innerHTML.indexOf('<Electronics>') === -1);

        const stats = node(app, 'stock-key-stats');
        assert.ok(stats.innerHTML.indexOf('52w Range:') !== -1);
        assert.ok(stats.innerHTML.indexOf('90 – 120') !== -1);
        assert.ok(stats.innerHTML.indexOf('(67%现在的位置)') !== -1);
        assert.ok(stats.innerHTML.indexOf('Beta:') !== -1);
        assert.ok(stats.innerHTML.indexOf('1.30') !== -1);
        assert.ok(stats.innerHTML.indexOf('color:#b91c1c') !== -1);
        assert.ok(stats.innerHTML.indexOf('$1.5B') !== -1);
        assert.ok(stats.innerHTML.indexOf('$2.5T') !== -1);
        assert.ok(stats.innerHTML.indexOf('1.2M') !== -1);
        assert.ok(stats.innerHTML.indexOf('Rec:') !== -1);
        assert.ok(stats.innerHTML.indexOf('strong Buy') !== -1);

        const summaryBox = node(app, 'summary-content');
        assert.ok(summaryBox.innerHTML.indexOf('&lt;b&gt;Builds&lt;/b&gt;') !== -1);
        assert.ok(summaryBox.innerHTML.indexOf('&amp; more') !== -1);
        assert.ok(summaryBox.innerHTML.indexOf('<b>Builds</b>') === -1);
        assert.ok(summaryBox.innerHTML.indexOf('href="https://example.test/?a=1&amp;b=2"') !== -1);
        assert.ok(
            summaryBox.innerHTML.indexOf('target="_blank" rel="noopener noreferrer"') !== -1
        );
        assert.ok(summaryBox.innerHTML.indexOf('Employees:</strong> 999') !== -1);
        assert.ok(summaryBox.innerHTML.indexOf('Jane &lt;Doe&gt;') !== -1);
        assert.ok(summaryBox.innerHTML.indexOf('New York, NY, USA') !== -1);

        assert.ok(container.innerHTML.indexOf('<table') !== -1);
        assert.ok(container.innerHTML.indexOf('$2.50T') !== -1);
        assert.ok(container.innerHTML.indexOf('12.50') !== -1);
        assert.ok(container.innerHTML.indexOf('30.00') !== -1);
        assert.ok(container.innerHTML.indexOf('2.00%') !== -1);
        assert.ok(container.innerHTML.indexOf('$120.00') !== -1);
        assert.ok(container.innerHTML.indexOf('$90.00') !== -1);
        // P/E 12.5 is good, PEG 2 and Price/Book 4 are bad, missing metrics neutral.
        assert.ok(container.innerHTML.indexOf('background-color: #f0f8f4') !== -1);
        assert.ok(container.innerHTML.indexOf('background-color: #fef3f2') !== -1);
        assert.ok(container.innerHTML.indexOf('✓') !== -1);
        assert.ok(container.innerHTML.indexOf('✗') !== -1);
        assert.ok(container.innerHTML.indexOf('◯') !== -1);
        assert.ok(container.innerHTML.indexOf('data-tooltip=') !== -1);

        // An unknown sector stays plain text, and a sparse payload falls back.
        page.renderFundamentals({
            shortName: 'Sparse',
            sector: 'Unlisted',
            industry: '',
            longBusinessSummary: '',
            website: '',
            city: '',
            state: '',
            country: ''
        }, node(app, 'fundamentals-sparse'));
        assert.ok(node(app, 'company-name').textContent === 'Sparse');
        assert.ok(node(app, 'company-summary').innerHTML.indexOf('Unlisted') !== -1);
        assert.ok(node(app, 'company-summary').innerHTML.indexOf('(XL') === -1);
        assert.ok(
            node(app, 'summary-content').innerHTML.indexOf('No company information available') !== -1
        );

        // Website links stay clickable only for http(s); hostile schemes are
        // rendered as escaped plain text, and missing values are omitted.
        page.renderFundamentals({
            shortName: 'Safe Website',
            website: 'http://example.test/company?a=1&b=2'
        }, node(app, 'fundamentals-website-safe'));
        let websiteBox = node(app, 'summary-content').innerHTML;
        assert.ok(
            websiteBox.indexOf('href="http://example.test/company?a=1&amp;b=2"') !== -1
        );
        assert.ok(
            websiteBox.indexOf('target="_blank" rel="noopener noreferrer"') !== -1
        );

        for (const hostile of [
            'javascript:alert(1)',
            'data:text/html,<script>alert(1)</script>',
            'vbscript:msgbox(1)'
        ]) {
            page.renderFundamentals({
                shortName: 'Hostile Website',
                website: hostile
            }, node(app, 'fundamentals-website-hostile'));
            websiteBox = node(app, 'summary-content').innerHTML;
            assert.strictEqual(websiteBox.indexOf('<a '), -1, hostile);
            assert.strictEqual(websiteBox.indexOf('href='), -1, hostile);
            assert.strictEqual(websiteBox.indexOf('<script>'), -1, hostile);
            assert.ok(websiteBox.indexOf('Website:</strong>') !== -1, hostile);
        }

        page.renderFundamentals({
            shortName: 'Missing Website',
            longBusinessSummary: 'No link here'
        }, node(app, 'fundamentals-website-missing'));
        websiteBox = node(app, 'summary-content').innerHTML;
        assert.strictEqual(websiteBox.indexOf('<a '), -1);
        assert.strictEqual(websiteBox.indexOf('Website:</strong>'), -1);

        page.renderFundamentals({
            shortName: 'Escaped Recommendation',
            recommendationKey: '<img src=x onerror=alert(1)>'
        }, node(app, 'fundamentals-escape'));
        const escapedStats = node(app, 'stock-key-stats').innerHTML;
        assert.strictEqual(escapedStats.indexOf('<img'), -1);
        assert.ok(escapedStats.indexOf('&lt;img src=x onerror=alert(1)&gt;') !== -1);

        const table = node(app, 'metric-table-escape');
        page.renderTableWithIndicators(
            { 'P/E Ratio': '<img src=x onerror=alert(1)>' },
            table,
            function () { return { status: 'neutral', icon: '◯', color: '#4b5563' }; }
        );
        assert.strictEqual(table.innerHTML.indexOf('<img'), -1);
        assert.ok(table.innerHTML.indexOf('&lt;img src=x onerror=alert(1)&gt;') !== -1);
    }

    // The header formatter keeps finite scales, including a zero beta, and
    // falls back instead of painting Infinity or NaN into the stat bar.
    {
        const app = boot();
        const page = app.page;
        const stats = node(app, 'stock-key-stats');

        page.renderFundamentals({
            shortName: 'Low Beta',
            beta: 0.5
        }, node(app, 'fundamentals-beta-low'));
        assert.ok(stats.innerHTML.indexOf('Beta:') !== -1);
        assert.ok(stats.innerHTML.indexOf('0.50') !== -1);
        assert.ok(stats.innerHTML.indexOf('color:#047857') !== -1);

        page.renderFundamentals({
            shortName: 'Zero Beta',
            beta: 0
        }, node(app, 'fundamentals-beta-zero'));
        assert.ok(stats.innerHTML.indexOf('0.00') !== -1);
        assert.ok(stats.innerHTML.indexOf('color:#047857') !== -1);

        page.renderFundamentals({
            shortName: 'Flat Beta',
            beta: 1
        }, node(app, 'fundamentals-beta-flat'));
        assert.ok(stats.innerHTML.indexOf('1.00') !== -1);
        assert.strictEqual(stats.innerHTML.indexOf('color:#'), -1);

        page.renderFundamentals({
            shortName: 'String Beta',
            beta: '1.25',
            averageVolume: 2500,
            marketCap: 1500,
            averageDailyVolume10Day: 900
        }, node(app, 'fundamentals-beta-string'));
        assert.ok(stats.innerHTML.indexOf('1.25') !== -1);
        assert.ok(stats.innerHTML.indexOf('color:#b91c1c') !== -1);
        assert.ok(stats.innerHTML.indexOf('2.5K') !== -1);
        assert.ok(stats.innerHTML.indexOf('1.5K') !== -1);
        assert.ok(stats.innerHTML.indexOf('>900<') !== -1);

        page.renderFundamentals({
            shortName: 'Non Finite',
            regularMarketPrice: Infinity,
            fiftyTwoWeekHigh: 120,
            fiftyTwoWeekLow: 90,
            beta: Infinity,
            averageVolume: Infinity,
            marketCap: 'NaN',
            averageDailyVolume10Day: -Infinity
        }, node(app, 'fundamentals-nonfinite'));
        const nonFinite = stats.innerHTML;
        assert.strictEqual(nonFinite.indexOf('Infinity'), -1, nonFinite);
        assert.strictEqual(nonFinite.indexOf('NaN'), -1, nonFinite);
        assert.strictEqual(nonFinite.indexOf('52w Range:'), -1, nonFinite);
        assert.strictEqual(nonFinite.indexOf('Beta:'), -1, nonFinite);
        assert.ok(nonFinite.indexOf('Vol:') !== -1, nonFinite);
        assert.ok(nonFinite.indexOf('Mkt Cap:') !== -1, nonFinite);
        assert.ok(nonFinite.indexOf('10d Avg:') !== -1, nonFinite);
        assert.ok(nonFinite.indexOf('—') !== -1, nonFinite);

        page.renderFundamentals({
            shortName: 'Flat Range',
            regularMarketPrice: 10,
            fiftyTwoWeekHigh: 10,
            fiftyTwoWeekLow: 10,
            beta: 'nope'
        }, node(app, 'fundamentals-flat-range'));
        const flat = stats.innerHTML;
        assert.strictEqual(flat.indexOf('52w Range:'), -1, flat);
        assert.strictEqual(flat.indexOf('Beta:'), -1, flat);
        assert.strictEqual(flat.indexOf('Infinity'), -1, flat);
        assert.strictEqual(flat.indexOf('NaN'), -1, flat);
        assert.strictEqual(flat.indexOf('nope'), -1, flat);
    }

    // Related stocks render pills, escape free text, explain the fallback
    // reason, and expose working open and compare actions.
    {
        const app = boot({ histories: { MSFT: [1, 2, 3] } });
        const page = app.page;
        const container = node(app, 'related-stocks');

        page.renderRelatedStocks(null, null);
        assert.strictEqual(node(app, 'related-stocks').innerHTML, '');

        page.renderRelatedStocks({ related: [] }, container);
        assert.ok(container.innerHTML.indexOf('No related stocks available yet') !== -1);

        page.renderRelatedStocks({ related: 'nope' }, container);
        assert.ok(container.innerHTML.indexOf('No related stocks available yet') !== -1);

        page.renderRelatedStocks({
            related: [
                {
                    ticker: 'msft',
                    name: 'Micro<soft>',
                    reason: 'r&d profile',
                    change_pct: 2.5,
                    price: 123.456,
                    has_dividend: true
                },
                {
                    ticker: 'KO',
                    name: '',
                    reason: '',
                    change_pct: -1.2,
                    price: 0,
                    has_dividend: false
                }
            ]
        }, container);
        await app.flush();

        assert.ok(container.innerHTML.indexOf('Micro&lt;soft&gt;') !== -1);
        assert.ok(container.innerHTML.indexOf('r&amp;d profile') !== -1);
        assert.ok(container.innerHTML.indexOf('$123.46') !== -1);
        assert.ok(container.innerHTML.indexOf('▲ 2.50%') !== -1);
        assert.ok(container.innerHTML.indexOf('▼ 1.20%') !== -1);
        assert.ok(container.innerHTML.indexOf('>Dividend<') !== -1);
        assert.ok(container.innerHTML.indexOf('>No dividend<') !== -1);
        assert.ok(container.innerHTML.indexOf('Why: similar price/volume profile') !== -1);
        assert.ok(container.innerHTML.indexOf('Open to analyze KO') !== -1);

        const cards = container.querySelectorAll('.related-stock-item[data-ticker]');
        assert.deepStrictEqual(
            cards.map((card) => card.getAttribute('data-ticker')),
            ['msft', 'KO']
        );
        const sparklines = container.querySelectorAll('[data-sparkline-ticker]');
        assert.ok(sparklines[0].innerHTML.indexOf('mini-sparkline-svg') !== -1);
        assert.ok(sparklines[1].innerHTML.indexOf('No trend') !== -1);

        fire(cards[0], 'click');
        assert.strictEqual(node(app, 'ticker-input').value, 'msft');
        assert.deepStrictEqual(app.calls.loadStockData, [['msft', undefined]]);

        const compare = container.querySelectorAll('[data-compare-ticker]')[1];
        fire(compare, 'click');
        await app.flush();
        assert.deepStrictEqual(JSON.parse(app.local[COMPARE_KEY]), ['KO']);
    }

    console.log('app.js fundamentals and related-stock tests passed');
}

run().catch((error) => {
    console.error(error && error.stack ? error.stack : error);
    process.exit(1);
});
"""


@unittest.skipUnless(shutil.which("node"), "node is required for app.js tests")
class TestAppFundamentalsRelatedHelpers(unittest.TestCase):
    """Run the real app.js fundamentals and related-stock code in Node."""

    def test_fundamentals_related_and_format_in_node(self):
        with tempfile.TemporaryDirectory() as tmp_dir:
            script = Path(tmp_dir) / "app_fundamentals_related_node_test.js"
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
            "node app.js fundamentals/related tests failed:\n"
            + (result.stdout or "")
            + (result.stderr or ""),
        )


if __name__ == "__main__":
    unittest.main()
