"""Execute the remaining ``web/app.js`` result-panel renderers in Node.

These paths were only covered indirectly by request or static-source tests.
These tests run the real script in a deterministic DOM with in-memory storage,
a fixed clock, and fake ``fetch`` responses. They cover the technical-signal
cards, the decision summary (cached, fetched, stale, malformed, and fallback
paths), the trading-strategy panel, and the landing-page AI-buys loader. No
browser or network is used.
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

function makeElement(id, tag) {
    const listeners = {};
    const attrs = {};
    const removedClasses = [];
    const element = {
        id: id || '',
        tagName: String(tag || 'DIV').toUpperCase(),
        value: '',
        checked: false,
        disabled: false,
        isConnected: true,
        style: {},
        dataset: {},
        className: '',
        classList: {
            add: function () {},
            remove: function (name) { removedClasses.push(name); },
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
        scrollIntoView: function () {},
        getBoundingClientRect: function () {
            return { left: 0, top: 0, width: 100, height: 100, right: 100, bottom: 100 };
        },
        getContext: function () { return {}; },
        _listeners: listeners,
        _attrs: attrs,
        _removedClasses: removedClasses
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

function boot(options) {
    options = options || {};
    const local = options.localStorage || {};
    const elements = new Map();
    const fetches = [];
    const errors = [];
    const sandbox = {
        console: {
            log: function () {},
            warn: function () {},
            error: function () {
                errors.push(Array.prototype.map.call(arguments, String).join(' '));
            }
        },
        setTimeout: setTimeout,
        clearTimeout: clearTimeout,
        setInterval: setInterval,
        clearInterval: clearInterval,
        AbortController: AbortController,
        URL: URL,
        URLSearchParams: URLSearchParams,
        Date: FixedDate,
        fetch: function (url, init) {
            fetches.push(String(url));
            if (options.fetch) return options.fetch(String(url), init);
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
            documentElement: makeElement('html', 'html'),
            body: makeElement('body', 'body'),
            getElementById: function (id) {
                if (!elements.has(id)) elements.set(id, makeElement(id));
                return elements.get(id);
            },
            createElement: function (tag) { return makeElement('', tag); },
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
    return {
        page: sandbox,
        elements: elements,
        fetches: fetches,
        errors: errors,
        store: local
    };
}

function node(app, id) {
    return app.page.document.getElementById(id);
}

function setLexical(app, code) {
    vm.runInContext(code, app.page);
}

function flush() {
    return new Promise(function (resolve) { setTimeout(resolve, 0); });
}

function decodeHtml(value) {
    return String(value)
        .replace(/&lt;/g, '<')
        .replace(/&gt;/g, '>')
        .replace(/&quot;/g, '"')
        .replace(/&#39;/g, "'")
        .replace(/&amp;/g, '&');
}

function techCard(html, label) {
    const index = html.indexOf(label);
    assert.ok(index !== -1, 'missing technical indicator: ' + label);
    const start = html.lastIndexOf('<div class="tech-indicator-card">', index);
    let end = html.indexOf('<div class="tech-indicator-card">', index);
    if (end === -1) end = html.length;
    assert.ok(start !== -1 && start < index && end > index, 'malformed technical card: ' + label);
    return html.slice(start, end);
}

function withCard(container) {
    const card = makeElement('card');
    card.style.display = '';
    container.closest = function (selector) {
        return selector === '.card' ? card : null;
    };
    return card;
}

function attachAiBuyBoxes(app, container) {
    container.querySelectorAll = function (selector) {
        if (selector !== '.ai-buy-ticker[data-ticker]') return [];
        const boxes = [];
        const regex = /<div class="ai-buy-ticker" id="([^"]*)" data-ticker="([^"]*)"/g;
        let match;
        while ((match = regex.exec(container.innerHTML)) !== null) {
            const key = decodeHtml(match[1]);
            const box = makeElement(key);
            box.setAttribute('data-ticker', decodeHtml(match[2]));
            app.elements.set(key, box);
            boxes.push(box);
        }
        return boxes;
    };
}

async function run() {
    // Technical signals: empty indicators show the muted prompt, while full
    // indicator payloads render the cards, signal labels, colors, and bars.
    {
        const app = boot();
        const container = node(app, 'technical-signals');
        app.page.technicalIndicators = null;
        app.page.renderTechnicalSignals(null, container);
        assert.ok(container.innerHTML.indexOf('Load price history to see signals') !== -1);

        app.page.technicalIndicators = {};
        app.page.renderTechnicalSignals(null, container);
        assert.ok(container.innerHTML.indexOf('Load price history to see signals') !== -1);

        // Oversold/bearish momentum with a bullish moving-average stack.
        app.page.technicalIndicators = {
            rsi: 25.26,
            macd: -1.2345,
            macdHistogram: -0.05,
            stochastic: 10.5,
            adx: 30,
            sma20: 105,
            sma50: 100,
            bbUpper: 120.5,
            bbLower: 90.25
        };
        app.page.currentPrice = 110;
        app.page.renderTechnicalSignals({}, container);

        let html = container.innerHTML;
        assert.ok(html.indexOf('class="tech-indicators-grid"') !== -1);
        assert.ok(html.indexOf('class="tooltip-wrapper"') !== -1);
        assert.ok(html.indexOf('data-tooltip="Momentum indicator (0-100). &gt;70 = overbought, &lt;30 = oversold."') !== -1);

        let card = techCard(html, 'RSI (14)');
        assert.ok(card.indexOf('>25.3<') !== -1);
        assert.ok(card.indexOf('>Oversold<') !== -1);
        assert.ok(card.indexOf('color: #047857;') !== -1);
        assert.ok(card.indexOf('class="tech-bar"') !== -1);
        assert.ok(card.indexOf('#047857 0%, #047857 25.3%') !== -1);
        assert.ok(card.indexOf('rgba(16,185,129,0.1)') !== -1);

        card = techCard(html, 'MACD');
        assert.ok(card.indexOf('>-1.234<') !== -1);
        assert.ok(card.indexOf('>Bearish<') !== -1);
        assert.ok(card.indexOf('color: #b91c1c;') !== -1);
        assert.strictEqual(card.indexOf('class="tech-bar"'), -1);

        card = techCard(html, 'Stochastic');
        assert.ok(card.indexOf('>10.5<') !== -1);
        assert.ok(card.indexOf('>Oversold<') !== -1);
        assert.ok(card.indexOf('#047857 10.5%') !== -1);

        card = techCard(html, 'ADX');
        assert.ok(card.indexOf('>30.0<') !== -1);
        assert.ok(card.indexOf('>Trending<') !== -1);
        assert.ok(card.indexOf('color: #3b82f6;') !== -1);
        assert.ok(card.indexOf('#3b82f6 60%') !== -1);

        card = techCard(html, 'SMA 20');
        assert.ok(card.indexOf('>$105.00<') !== -1);
        assert.ok(card.indexOf('>Bullish<') !== -1);
        card = techCard(html, 'SMA 50');
        assert.ok(card.indexOf('>$100.00<') !== -1);
        assert.ok(card.indexOf('>Bullish<') !== -1);
        card = techCard(html, 'BB Upper');
        assert.ok(card.indexOf('>$120.50<') !== -1);
        assert.ok(card.indexOf('>-<') !== -1);
        assert.ok(card.indexOf('color: #6b7280;') !== -1);
        card = techCard(html, 'BB Lower');
        assert.ok(card.indexOf('>$90.25<') !== -1);

        // Overbought momentum, a weak trend, and a bearish moving-average stack.
        app.page.technicalIndicators = {
            rsi: 82.44,
            macd: 2.3456,
            macdHistogram: 0.123,
            stochastic: 88.8,
            adx: 15.2,
            sma20: 100,
            sma50: 110,
            bbUpper: 130,
            bbLower: 80
        };
        app.page.currentPrice = 80;
        app.page.renderTechnicalSignals(null, container);
        html = container.innerHTML;
        card = techCard(html, 'RSI (14)');
        assert.ok(card.indexOf('>82.4<') !== -1);
        assert.ok(card.indexOf('>Overbought<') !== -1);
        assert.ok(card.indexOf('#b91c1c') !== -1);
        assert.ok(card.indexOf('rgba(239,68,68,0.1)') !== -1);
        card = techCard(html, 'MACD');
        assert.ok(card.indexOf('>2.346<') !== -1);
        assert.ok(card.indexOf('>Bullish<') !== -1);
        card = techCard(html, 'Stochastic');
        assert.ok(card.indexOf('>Overbought<') !== -1);
        card = techCard(html, 'ADX');
        assert.ok(card.indexOf('>15.2<') !== -1);
        assert.ok(card.indexOf('>Weak Trend<') !== -1);
        assert.ok(card.indexOf('color: #6b7280;') !== -1);
        assert.ok(card.indexOf('#3b82f6 30.4%') !== -1);
        card = techCard(html, 'SMA 20');
        assert.ok(card.indexOf('>Bearish<') !== -1);
        assert.ok(card.indexOf('color: #b91c1c;') !== -1);

        // Neutral signals and partial indicator data.
        app.page.technicalIndicators = { rsi: 50, macd: 0.001, macdHistogram: 0, stochastic: 50, adx: 25 };
        app.page.currentPrice = 100;
        app.page.renderTechnicalSignals(null, container);
        html = container.innerHTML;
        card = techCard(html, 'RSI (14)');
        assert.ok(card.indexOf('>50.0<') !== -1);
        assert.ok(card.indexOf('>Neutral<') !== -1);
        card = techCard(html, 'MACD');
        assert.ok(card.indexOf('>0.001<') !== -1);
        assert.ok(card.indexOf('>Neutral<') !== -1);
        card = techCard(html, 'Stochastic');
        assert.ok(card.indexOf('>50.0<') !== -1);
        assert.ok(card.indexOf('>Neutral<') !== -1);
        card = techCard(html, 'ADX');
        assert.ok(card.indexOf('>Weak Trend<') !== -1);
        card = techCard(html, 'SMA 20');
        assert.ok(card.indexOf('>N/A<') !== -1);
        assert.ok(card.indexOf('>Mixed<') !== -1);
        card = techCard(html, 'SMA 50');
        assert.ok(card.indexOf('>N/A<') !== -1);
    }

    // Decision summary fallback: no ticker renders the heuristic summary,
    // including the bullish, bearish, and neutral branches and note caps.
    {
        const app = boot();
        const container = node(app, 'decision-summary-content');
        node(app, 'stock-symbol').textContent = '';
        node(app, 'error-message');

        app.page.technicalIndicators = {};
        app.page.currentPrice = 0;
        setLexical(app, 'fundamentalsData = {};');
        app.page.renderDecisionSummary();
        let html = container.innerHTML;
        assert.ok(html.indexOf('Bullish: 0') !== -1);
        assert.ok(html.indexOf('Bearish: 0') !== -1);
        assert.ok(html.indexOf('P/E: N/A') !== -1);
        assert.ok(html.indexOf('Dividend: 0.00%') !== -1);
        assert.ok(html.indexOf('Action: WAIT') !== -1);
        assert.ok(html.indexOf('style="color: #6b7280;"') !== -1);
        assert.ok(html.indexOf('Collecting additional signals...') !== -1);

        app.page.technicalIndicators = { rsi: 25, macdHistogram: 0.5 };
        app.page.currentPrice = 120;
        setLexical(app, "fundamentalsData = { trailingPE: '15', dividendYield: '0.025' };");
        app.page.renderDecisionSummary();
        html = container.innerHTML;
        assert.ok(html.indexOf('Bullish: 3') !== -1);
        assert.ok(html.indexOf('Bearish: 0') !== -1);
        assert.ok(html.indexOf('P/E: 15.0') !== -1);
        assert.ok(html.indexOf('Dividend: 2.50%') !== -1);
        assert.ok(html.indexOf('Action: CONSIDER LONG') !== -1);
        assert.ok(html.indexOf('style="color: #047857;"') !== -1);
        assert.ok(html.indexOf('RSI indicates oversold conditions') !== -1);
        assert.ok(html.indexOf('MACD momentum is positive') !== -1);
        assert.ok(html.indexOf('Valuation appears reasonable (P/E &lt; 20)') !== -1);

        app.page.technicalIndicators = {
            rsi: 80,
            macdHistogram: -0.5,
            sma20: 100,
            sma50: 110
        };
        app.page.currentPrice = 80;
        setLexical(app, "fundamentalsData = { trailing_pe: '40', dividend_yield: '0.01' };");
        app.page.renderDecisionSummary();
        html = container.innerHTML;
        assert.ok(html.indexOf('Bullish: 0') !== -1);
        assert.ok(html.indexOf('Bearish: 4') !== -1);
        assert.ok(html.indexOf('P/E: 40.0') !== -1);
        assert.ok(html.indexOf('Dividend: 1.00%') !== -1);
        assert.ok(html.indexOf('Action: REDUCE RISK') !== -1);
        assert.ok(html.indexOf('style="color: #b91c1c;"') !== -1);
        assert.ok(html.indexOf('RSI indicates overbought conditions') !== -1);
        assert.ok(html.indexOf('MACD momentum is negative') !== -1);
        assert.ok(html.indexOf('Price is below key moving averages') !== -1);
        assert.strictEqual(html.indexOf('Valuation is elevated'), -1);
    }

    // A cached decision payload renders without fetching, escapes free text,
    // clamps confidence, caps reasons and risk notes, and shows tripped gates.
    {
        const app = boot();
        const container = node(app, 'decision-summary-content');
        const payload = {
            score: 72.345,
            confidence: 0.456,
            action: 'CONSIDER_LONG',
            action_label: 'Long <b>now</b>',
            confidence_label: 'MED <i>x</i>',
            reason_codes: ['trend_up', 'value_<x>', 123, 'r4', 'r5'],
            component_scores: { momentum: 12.6, valuation: -3.2 },
            risk_notes: ['risk <1>', 'risk 2', 'risk 3'],
            risk_gates: { volatility: false, earnings_risk: true, 'event_<x>_': true }
        };
        setLexical(
            app,
            "currentTicker = 'aapl'; decisionEngineCache['AAPL'] = " + JSON.stringify(payload) + ';'
        );
        app.page.renderDecisionSummary();
        assert.strictEqual(app.fetches.length, 0);
        const html = container.innerHTML;
        assert.ok(html.indexOf('Score: 72.3') !== -1);
        assert.ok(html.indexOf('Confidence: 46% (MED &lt;i&gt;x&lt;/i&gt;)') !== -1);
        assert.ok(html.indexOf('Momentum: 13') !== -1);
        assert.ok(html.indexOf('Valuation: -3') !== -1);
        assert.ok(html.indexOf('Action: Long &lt;b&gt;now&lt;/b&gt;') !== -1);
        assert.ok(html.indexOf('style="color: #047857;"') !== -1);
        assert.ok(html.indexOf('Gate: Earnings Risk') !== -1);
        assert.ok(html.indexOf('Gate: Event &lt;X&gt;') !== -1);
        assert.strictEqual(html.indexOf('Gate: Volatility'), -1);
        assert.ok(html.indexOf('<li>trend up</li>') !== -1);
        assert.ok(html.indexOf('<li>value &lt;x&gt;</li>') !== -1);
        assert.ok(html.indexOf('<li>123</li>') !== -1);
        assert.ok(html.indexOf('<li>r4</li>') !== -1);
        assert.strictEqual(html.indexOf('r5'), -1);
        assert.ok(html.indexOf('risk &lt;1&gt; risk 2') !== -1);
        assert.strictEqual(html.indexOf('risk 3'), -1);

        app.page.renderDecisionSummaryFromPayload({
            score: -12.34,
            confidence: 0.8,
            action: 'REDUCE_RISK'
        }, container);
        let reduced = container.innerHTML;
        assert.ok(reduced.indexOf('Score: -12.3') !== -1);
        assert.ok(reduced.indexOf('Confidence: 80% (LOW)') !== -1);
        assert.ok(reduced.indexOf('Action: REDUCE_RISK') !== -1);
        assert.ok(reduced.indexOf('style="color: #b91c1c;"') !== -1);
        assert.ok(reduced.indexOf('No strong reason codes yet.') !== -1);

        app.page.renderDecisionSummaryFromPayload({
            confidence: -0.25,
            action_label: 'Default',
            action: 'wait'
        }, container);
        reduced = container.innerHTML;
        assert.ok(reduced.indexOf('Score: 0.0') !== -1);
        assert.ok(reduced.indexOf('Confidence: 0% (LOW)') !== -1);
        assert.ok(reduced.indexOf('Action: Default') !== -1);
        assert.ok(reduced.indexOf('style="color: #6b7280;"') !== -1);

        app.page.renderDecisionSummaryFromPayload({ confidence: 1.5 }, container);
        assert.ok(container.innerHTML.indexOf('Confidence: 100%') !== -1);

        app.page.renderDecisionSummaryFromPayload({
            score: Infinity,
            confidence: Infinity,
            component_scores: { momentum: Infinity, valuation: -Infinity }
        }, container);
        reduced = container.innerHTML;
        assert.ok(reduced.indexOf('Score: 0.0') !== -1);
        assert.ok(reduced.indexOf('Confidence: 0% (LOW)') !== -1);
        assert.ok(reduced.indexOf('Momentum: 0') !== -1);
        assert.ok(reduced.indexOf('Valuation: 0') !== -1);
        assert.strictEqual(reduced.indexOf('Infinity'), -1);
        assert.strictEqual(reduced.indexOf('NaN'), -1);

        app.page.renderDecisionSummaryFromPayload({
            score: 'Infinity',
            confidence: '-Infinity',
            component_scores: { momentum: 'NaN', valuation: 'not-a-number' }
        }, container);
        reduced = container.innerHTML;
        assert.ok(reduced.indexOf('Score: 0.0') !== -1);
        assert.ok(reduced.indexOf('Confidence: 0% (LOW)') !== -1);
        assert.ok(reduced.indexOf('Momentum: 0') !== -1);
        assert.ok(reduced.indexOf('Valuation: 0') !== -1);
        assert.strictEqual(reduced.indexOf('Infinity'), -1);
        assert.strictEqual(reduced.indexOf('NaN'), -1);

        app.page.renderDecisionSummaryFromPayload({
            score: NaN,
            confidence: NaN,
            component_scores: { momentum: NaN, valuation: NaN }
        }, container);
        reduced = container.innerHTML;
        assert.ok(reduced.indexOf('Score: 0.0') !== -1);
        assert.ok(reduced.indexOf('Confidence: 0% (LOW)') !== -1);
        assert.ok(reduced.indexOf('Momentum: 0') !== -1);
        assert.ok(reduced.indexOf('Valuation: 0') !== -1);
        assert.strictEqual(reduced.indexOf('NaN'), -1);

        app.page.renderDecisionSummaryFromPayload(null, container);
        assert.ok(container.innerHTML.indexOf('Action: WAIT') !== -1);
        app.page.renderDecisionSummaryFromPayload('bad', container);
        assert.ok(container.innerHTML.indexOf('Action: WAIT') !== -1);
    }

    // Decision summary fetch: ticker resolution from the header text, the
    // compare portfolio query, caching, and re-rendering from the cache.
    {
        const payload = {
            score: 5.5,
            confidence: 0.2,
            action: 'CONSIDER_LONG',
            action_label: 'Buy'
        };
        const app = boot({
            fetch: function (url) {
                assert.strictEqual(
                    url,
                    'http://example.test/api/decision-engine/AAPL?portfolio=MSFT%2CTSLA'
                );
                return Promise.resolve({
                    ok: true,
                    status: 200,
                    json: async function () { return payload; }
                });
            }
        });
        const container = node(app, 'decision-summary-content');
        node(app, 'stock-symbol').textContent = ' aapl ';
        app.page.localStorage.setItem(
            'oobir_compare_tickers',
            JSON.stringify(['MSFT', 'aapl', 'TSLA', 'MSFT'])
        );
        app.page.renderDecisionSummary();
        await flush();
        assert.strictEqual(app.fetches.length, 1);
        assert.ok(container.innerHTML.indexOf('Action: Buy') !== -1);
        assert.ok(container.innerHTML.indexOf('Score: 5.5') !== -1);
        assert.strictEqual(
            vm.runInContext('Object.keys(decisionEngineCache).join(",")', app.page),
            'AAPL'
        );

        app.page.renderDecisionSummary();
        await flush();
        assert.strictEqual(app.fetches.length, 1, 'cached response must not refetch');
        assert.ok(container.innerHTML.indexOf('Action: Buy') !== -1);

        // A response for a ticker that is no longer active is discarded.
        let resolveStale;
        const staleApp = boot({
            fetch: function () {
                return new Promise(function (resolve) { resolveStale = resolve; });
            }
        });
        const staleContainer = node(staleApp, 'decision-summary-content');
        staleContainer.innerHTML = 'stale';
        setLexical(staleApp, "currentTicker = 'AAPL';");
        staleApp.page.renderDecisionSummary();
        setLexical(staleApp, "currentTicker = 'MSFT';");
        resolveStale({
            ok: true,
            status: 200,
            json: async function () { return payload; }
        });
        await flush();
        assert.strictEqual(staleContainer.innerHTML, 'stale');
        assert.strictEqual(
            vm.runInContext('Object.keys(decisionEngineCache).length', staleApp.page),
            0
        );
    }

    // A stale decision-summary rejection must not render the fallback over the
    // active ticker's panel, even after the active ticker rendered successfully.
    {
        const pending = {};
        const app = boot({
            fetch: function (url) {
                const ticker = url.split('/api/decision-engine/')[1].split('?')[0];
                return new Promise(function (resolve, reject) {
                    pending[ticker] = { resolve: resolve, reject: reject };
                });
            }
        });
        const container = node(app, 'decision-summary-content');
        setLexical(app, "currentTicker = 'AAPL';");
        app.page.renderDecisionSummary();
        setLexical(app, "currentTicker = 'MSFT';");
        app.page.renderDecisionSummary();
        pending.MSFT.resolve({
            ok: true,
            status: 200,
            json: async function () {
                return {
                    score: 9.5,
                    confidence: 0.6,
                    action: 'CONSIDER_LONG',
                    action_label: 'MSFT Buy'
                };
            }
        });
        await flush();
        assert.ok(container.innerHTML.indexOf('Action: MSFT Buy') !== -1);
        pending.AAPL.reject(new Error('network down'));
        await flush();
        assert.ok(container.innerHTML.indexOf('Action: MSFT Buy') !== -1);
        assert.strictEqual(container.innerHTML.indexOf('Collecting additional signals...'), -1);
        assert.strictEqual(
            vm.runInContext('Object.keys(decisionEngineCache).join(",")', app.page),
            'MSFT'
        );
        assert.strictEqual(app.errors.length, 0);
    }

    // An aborted decision-summary response or rejection is ignored, even when
    // the ticker text has not changed yet.
    for (const mode of ['resolve', 'reject']) {
        let settle;
        let requestSignal;
        const app = boot({
            fetch: function (_url, init) {
                requestSignal = init && init.signal;
                return new Promise(function (resolve, reject) {
                    settle = mode === 'resolve'
                        ? function () {
                            resolve({
                                ok: true,
                                status: 200,
                                json: async function () {
                                    return {
                                        score: 5,
                                        confidence: 0.5,
                                        action: 'CONSIDER_LONG',
                                        action_label: 'Stale Buy'
                                    };
                                }
                            });
                        }
                        : function () { reject(new Error('network down')); };
                });
            }
        });
        const container = node(app, 'decision-summary-content');
        container.innerHTML = 'active panel';
        const loadSignal = app.page.beginNewLoadSession();
        setLexical(app, "currentTicker = 'AAPL';");
        app.page.renderDecisionSummary();
        assert.strictEqual(requestSignal, loadSignal, mode);
        app.page.beginNewLoadSession();
        assert.strictEqual(loadSignal.aborted, true, mode);
        settle();
        await flush();
        assert.strictEqual(container.innerHTML, 'active panel', mode);
        assert.strictEqual(
            vm.runInContext('Object.keys(decisionEngineCache).length', app.page),
            0,
            mode
        );
    }

    // Decision summary HTTP errors and network failures fall back cleanly.
    for (const failure of ['http', 'network']) {
        const app = boot({
            fetch: function () {
                if (failure === 'http') {
                    return Promise.resolve({
                        ok: false,
                        status: 503,
                        json: async function () { return {}; }
                    });
                }
                return Promise.reject(new Error('network down'));
            }
        });
        const container = node(app, 'decision-summary-content');
        setLexical(app, "currentTicker = 'AAPL';");
        app.page.renderDecisionSummary();
        await flush();
        assert.ok(container.innerHTML.indexOf('Action: WAIT') !== -1, failure);
        assert.ok(container.innerHTML.indexOf('Collecting additional signals...') !== -1, failure);
        assert.strictEqual(app.fetches.length, 1, failure);
        assert.strictEqual(
            vm.runInContext('Object.keys(decisionEngineCache).length', app.page),
            0,
            failure
        );
    }

    // Trading strategy: missing ticker, HTTP failure, network failure, and
    // malformed payloads hide the panel; strategy types render their variants.
    {
        const app = boot();
        const container = node(app, 'trading-strategy');
        container.innerHTML = 'stale';
        container.style.display = 'block';
        node(app, 'stock-symbol').textContent = '';
        await app.page.renderTradingStrategy();
        assert.strictEqual(container.style.display, 'none');
        assert.strictEqual(container.innerHTML, 'stale');
        assert.strictEqual(app.fetches.length, 0);
    }

    for (const failure of ['http', 'network']) {
        const app = boot({
            fetch: function (url) {
                assert.strictEqual(url, 'http://example.test/api/trading-strategy/AAPL');
                if (failure === 'http') {
                    return Promise.resolve({
                        ok: false,
                        status: 500,
                        json: async function () { return {}; }
                    });
                }
                return Promise.reject(new Error('network down'));
            }
        });
        const container = node(app, 'trading-strategy');
        container.innerHTML = 'stale';
        container.style.display = 'block';
        node(app, 'stock-symbol').textContent = 'AAPL';
        await app.page.renderTradingStrategy();
        assert.strictEqual(container.style.display, 'none', failure);
        assert.strictEqual(container.innerHTML, 'stale', failure);
        assert.strictEqual(app.fetches.length, 1, failure);
        assert.strictEqual(app.errors.length, 1, failure);
        assert.ok(app.errors[0].indexOf('Error fetching trading strategy') !== -1, failure);
    }

    // A late trading-strategy resolution or rejection for a previous ticker
    // must not overwrite the active ticker's panel.
    for (const mode of ['resolve', 'reject']) {
        let settle;
        const app = boot({
            fetch: function () {
                return new Promise(function (resolve, reject) {
                    settle = mode === 'resolve'
                        ? function () {
                            resolve({
                                ok: true,
                                status: 200,
                                json: async function () {
                                    return {
                                        strategy_type: 'LONG',
                                        confidence: 'HIGH',
                                        current_price: 100
                                    };
                                }
                            });
                        }
                        : function () { reject(new Error('network down')); };
                });
            }
        });
        const container = node(app, 'trading-strategy');
        container.innerHTML = 'MSFT active';
        container.style.display = 'block';
        setLexical(app, "currentTicker = 'AAPL';");
        node(app, 'stock-symbol').textContent = 'AAPL';
        const pending = app.page.renderTradingStrategy();
        setLexical(app, "currentTicker = 'MSFT';");
        node(app, 'stock-symbol').textContent = 'MSFT';
        settle();
        await pending;
        assert.strictEqual(container.innerHTML, 'MSFT active', mode);
        assert.strictEqual(container.style.display, 'block', mode);
        assert.strictEqual(app.errors.length, 0, mode);
    }

    // An aborted trading-strategy response or rejection is ignored and the
    // active load signal is forwarded to fetch even if the ticker text matches.
    for (const mode of ['resolve', 'reject']) {
        let settle;
        let requestSignal;
        const app = boot({
            fetch: function (_url, init) {
                requestSignal = init && init.signal;
                return new Promise(function (resolve, reject) {
                    settle = mode === 'resolve'
                        ? function () {
                            resolve({
                                ok: true,
                                status: 200,
                                json: async function () {
                                    return {
                                        strategy_type: 'SHORT',
                                        confidence: 'LOW',
                                        current_price: 200
                                    };
                                }
                            });
                        }
                        : function () { reject(new Error('network down')); };
                });
            }
        });
        const container = node(app, 'trading-strategy');
        container.innerHTML = 'active panel';
        container.style.display = 'block';
        node(app, 'stock-symbol').textContent = 'AAPL';
        const loadSignal = app.page.beginNewLoadSession();
        const pending = app.page.renderTradingStrategy();
        assert.strictEqual(requestSignal, loadSignal, mode);
        app.page.beginNewLoadSession();
        assert.strictEqual(loadSignal.aborted, true, mode);
        settle();
        await pending;
        assert.strictEqual(container.innerHTML, 'active panel', mode);
        assert.strictEqual(container.style.display, 'block', mode);
        assert.strictEqual(app.errors.length, 0, mode);
    }

    for (const strategy of [null, {}, { confidence: 'HIGH' }]) {
        const app = boot({
            fetch: function () {
                return Promise.resolve({
                    ok: true,
                    status: 200,
                    json: async function () { return strategy; }
                });
            }
        });
        const container = node(app, 'trading-strategy');
        container.innerHTML = 'stale';
        container.style.display = 'block';
        node(app, 'stock-symbol').textContent = 'AAPL';
        await app.page.renderTradingStrategy();
        assert.strictEqual(container.style.display, 'none', JSON.stringify(strategy));
        assert.strictEqual(container.innerHTML, 'stale', JSON.stringify(strategy));
    }

    // Full LONG strategy with escaped text, capped signals, exit targets, and
    // every price card.
    {
        const strategy = {
            strategy_type: 'LONG',
            confidence: 'HIGH',
            timeframe: '1-3 months <b>',
            signals: ['s1', 's2', 's3', 's4', 's5', 's6', '<img src=x>'],
            exit_targets: [
                { level: 'Conservative', price: 110, gain_pct: 10.5 },
                { level: 'Aggressive <x>', price: 90, gain_pct: -5 }
            ],
            current_price: 100,
            entry_target: 98.5,
            stop_loss: 92.25,
            risk_reward_ratio: 2.5
        };
        const app = boot({
            fetch: function (url) {
                assert.strictEqual(url, 'http://example.test/api/trading-strategy/AAPL');
                return Promise.resolve({
                    ok: true,
                    status: 200,
                    json: async function () { return strategy; }
                });
            }
        });
        const container = node(app, 'trading-strategy');
        node(app, 'stock-symbol').textContent = 'AAPL';
        await app.page.renderTradingStrategy();
        assert.strictEqual(container.style.display, 'block');
        assert.strictEqual(container.style.borderLeftColor, '#047857');
        assert.ok(container.style.background.indexOf('#d1fae5') !== -1);
        const html = container.innerHTML;
        assert.ok(html.indexOf('📈') !== -1);
        assert.ok(html.indexOf('LONG Strategy') !== -1);
        assert.ok(html.indexOf('HIGH CONFIDENCE') !== -1);
        assert.ok(html.indexOf('background: #047857;') !== -1);
        assert.ok(html.indexOf('Timeframe: 1-3 months &lt;b&gt;') !== -1);
        assert.ok(html.indexOf('Conservative') !== -1);
        assert.ok(html.indexOf('>$110.00<') !== -1);
        assert.ok(html.indexOf('+10.5%') !== -1);
        assert.ok(html.indexOf('Aggressive &lt;x&gt;') !== -1);
        assert.ok(html.indexOf('>$90.00<') !== -1);
        assert.ok(html.indexOf('>-5%<') !== -1);
        assert.ok(html.indexOf('color: #b91c1c;') !== -1);
        assert.ok(html.indexOf('<li>s1</li>') !== -1);
        assert.ok(html.indexOf('<li>s5</li>') !== -1);
        assert.strictEqual(html.indexOf('s6'), -1);
        assert.strictEqual(html.indexOf('<img src=x>'), -1);
        assert.ok(html.indexOf('Current Price') !== -1);
        assert.ok(html.indexOf('>$100.00<') !== -1);
        assert.ok(html.indexOf('Entry Target') !== -1);
        assert.ok(html.indexOf('>$98.50<') !== -1);
        assert.ok(html.indexOf('Stop Loss') !== -1);
        assert.ok(html.indexOf('>$92.25<') !== -1);
        assert.ok(html.indexOf('Risk/Reward') !== -1);
        assert.ok(html.indexOf('2.50:1') !== -1);
        assert.ok(html.indexOf('color: #047857;">2.50:1') !== -1);
    }

    // SHORT strategy with no optional sections and an amber risk/reward ratio.
    {
        const app = boot({
            fetch: function (url) {
                assert.strictEqual(url, 'http://example.test/api/trading-strategy/TSLA');
                return Promise.resolve({
                    ok: true,
                    status: 200,
                    json: async function () {
                        return {
                            strategy_type: 'SHORT',
                            confidence: 'MEDIUM',
                            current_price: 250,
                            risk_reward_ratio: 1.5
                        };
                    }
                });
            }
        });
        const container = node(app, 'trading-strategy');
        node(app, 'stock-symbol').textContent = 'TSLA';
        await app.page.renderTradingStrategy();
        assert.strictEqual(container.style.display, 'block');
        assert.strictEqual(container.style.borderLeftColor, '#b91c1c');
        assert.ok(container.style.background.indexOf('#fee2e2') !== -1);
        const html = container.innerHTML;
        assert.ok(html.indexOf('📉') !== -1);
        assert.ok(html.indexOf('SHORT Strategy') !== -1);
        assert.ok(html.indexOf('MEDIUM CONFIDENCE') !== -1);
        assert.ok(html.indexOf('background: #f59e0b;') !== -1);
        assert.ok(html.indexOf('color: #f59e0b;">1.50:1') !== -1);
        assert.ok(html.indexOf('Current Price') !== -1);
        assert.ok(html.indexOf('>$250.00<') !== -1);
        assert.strictEqual(html.indexOf('Entry Target'), -1);
        assert.strictEqual(html.indexOf('Stop Loss'), -1);
        assert.strictEqual(html.indexOf('Exit Targets'), -1);
        assert.strictEqual(html.indexOf('Supporting Signals'), -1);
        assert.strictEqual(html.indexOf('Timeframe:'), -1);
    }

    // Default WAIT styling plus escaping of the strategy label and confidence.
    {
        const app = boot({
            fetch: function () {
                return Promise.resolve({
                    ok: true,
                    status: 200,
                    json: async function () {
                        return {
                            strategy_type: 'WAIT <b>',
                            confidence: 'LOW <i>',
                            signals: [],
                            exit_targets: []
                        };
                    }
                });
            }
        });
        const container = node(app, 'trading-strategy');
        node(app, 'stock-symbol').textContent = 'NVDA';
        await app.page.renderTradingStrategy();
        assert.strictEqual(container.style.display, 'block');
        assert.strictEqual(container.style.borderLeftColor, '#8b5cf6');
        assert.ok(container.style.background.indexOf('#faf5ff') !== -1);
        const html = container.innerHTML;
        assert.ok(html.indexOf('⏸️') !== -1);
        assert.ok(html.indexOf('WAIT &lt;b&gt; Strategy') !== -1);
        assert.strictEqual(html.indexOf('WAIT <b> Strategy'), -1);
        assert.ok(html.indexOf('LOW &lt;i&gt; CONFIDENCE') !== -1);
        assert.strictEqual(html.indexOf('LOW <i> CONFIDENCE'), -1);
        assert.ok(html.indexOf('background: #6b7280;') !== -1);
    }

    // AI buys loader: missing container, empty/failed screener payloads, all
    // supported response shapes, deduplication, the 20-item cap, price and
    // dividend decorations, click handling, and the unexpected-error path.
    {
        const originalGetById = (function () {
            const app = boot();
            const original = app.page.document.getElementById;
            app.page.document.getElementById = function (id) {
                if (id === 'ai-buys-container') return null;
                return original(id);
            };
            return app;
        })();
        await originalGetById.page.loadAIBuys();
        assert.strictEqual(originalGetById.fetches.length, 0);
    }

    for (const payload of [null, undefined, {}, [], { stocks: [] }, { data: [] }]) {
        const app = boot({
            fetch: function (url) {
                assert.strictEqual(url, 'http://example.test/api/screen-undervalued');
                return Promise.resolve({
                    ok: true,
                    status: 200,
                    json: async function () { return payload; }
                });
            }
        });
        const container = node(app, 'ai-buys-container');
        await app.page.loadAIBuys();
        assert.ok(container.innerHTML.indexOf('No recommendations available') !== -1);
        assert.strictEqual(app.fetches.length, 1);
    }

    for (const failure of ['http', 'network']) {
        const app = boot({
            fetch: function () {
                if (failure === 'http') {
                    return Promise.resolve({
                        ok: false,
                        status: 500,
                        json: async function () { return null; }
                    });
                }
                return Promise.reject(new Error('network down'));
            }
        });
        const container = node(app, 'ai-buys-container');
        await app.page.loadAIBuys();
        assert.ok(container.innerHTML.indexOf('No recommendations available') !== -1, failure);
        assert.strictEqual(app.fetches.length, 1, failure);
    }

    const shapeCases = [
        { payload: ['aa', { ticker: 'bb' }, { symbol: 'cc' }, 'AA'], expected: ['AA', 'BB', 'CC'] },
        {
            payload: { stocks: [{ ticker: 'aa' }, { symbol: 'bb' }, 'AA'] },
            expected: ['AA', 'BB']
        },
        {
            payload: { data: ['cc', { ticker: 'dd' }, { symbol: 'cc' }] },
            expected: ['CC', 'DD']
        }
    ];
    for (const shape of shapeCases) {
        const app = boot({
            fetch: function (url) {
                if (url.indexOf('/api/screen-undervalued') !== -1) {
                    return Promise.resolve({
                        ok: true,
                        status: 200,
                        json: async function () { return shape.payload; }
                    });
                }
                return Promise.resolve({
                    ok: true,
                    status: 200,
                    json: async function () { return { currentPrice: 10 }; }
                });
            }
        });
        const container = node(app, 'ai-buys-container');
        attachAiBuyBoxes(app, container);
        await app.page.loadAIBuys();
        const html = container.innerHTML;
        for (const ticker of shape.expected) {
            assert.ok(html.indexOf('id="ticker-box-' + ticker + '"') !== -1, ticker);
            assert.ok(html.indexOf('data-ticker="' + ticker + '"') !== -1, ticker);
            assert.strictEqual(
                app.fetches.filter(function (url) {
                    return url === 'http://example.test/api/fundamentals/' + ticker;
                }).length,
                1,
                ticker
            );
        }
        assert.strictEqual(app.fetches.length, 1 + shape.expected.length);
    }

    // Plain-object responses fall back to their first ten keys.
    {
        const payload = {};
        for (let i = 0; i < 12; i += 1) {
            payload['K' + String(i).padStart(2, '0')] = {};
        }
        const app = boot({
            fetch: function (url) {
                if (url.indexOf('/api/screen-undervalued') !== -1) {
                    return Promise.resolve({
                        ok: true,
                        status: 200,
                        json: async function () { return payload; }
                    });
                }
                return Promise.resolve({
                    ok: true,
                    status: 200,
                    json: async function () { return { currentPrice: 10 }; }
                });
            }
        });
        const container = node(app, 'ai-buys-container');
        attachAiBuyBoxes(app, container);
        await app.page.loadAIBuys();
        const html = container.innerHTML;
        for (let i = 0; i < 10; i += 1) {
            const ticker = 'K' + String(i).padStart(2, '0');
            assert.ok(html.indexOf('id="ticker-box-' + ticker + '"') !== -1, ticker);
        }
        assert.strictEqual(html.indexOf('K10'), -1);
        assert.strictEqual(html.indexOf('K11'), -1);
        assert.strictEqual(app.fetches.length, 11);
    }

    // Full AI-buys render with mixed entry shapes, malformed entries filtered,
    // duplicate and 21st-item removal, escaped tickers, prices, and dividends.
    {
        const items = [' aa ', null, 42, { ticker: 'bb' }, { symbol: 'cc' }, 'AA', 'aa', { symbol: 123 }, '<img>', {}];
        for (let i = 0; i < 10; i += 1) {
            items.push({ ticker: 't' + String(i).padStart(2, '0') });
        }
        items.push('ZZ');
        const fundamentals = {
            AA: { currentPrice: 123.456, dividendYield: 0.02 },
            BB: { current_price: 50 },
            CC: { regularMarketPrice: 75, trailing_annual_dividend_rate: 1.2 },
            '123': {},
            '<IMG>': { currentPrice: 7 }
        };
        const app = boot({
            fetch: function (url) {
                if (url === 'http://example.test/api/screen-undervalued') {
                    return Promise.resolve({
                        ok: true,
                        status: 200,
                        json: async function () { return { stocks: items }; }
                    });
                }
                const ticker = decodeURIComponent(url.split('/api/fundamentals/')[1]);
                if (ticker === 'T00') {
                    return Promise.resolve({
                        ok: false,
                        status: 404,
                        json: async function () { return null; }
                    });
                }
                return Promise.resolve({
                    ok: true,
                    status: 200,
                    json: async function () {
                        return Object.prototype.hasOwnProperty.call(fundamentals, ticker)
                            ? fundamentals[ticker]
                            : { currentPrice: 10 };
                    }
                });
            }
        });
        const container = node(app, 'ai-buys-container');
        attachAiBuyBoxes(app, container);
        const selected = [];
        app.page.loadStockData = function (ticker) { selected.push(ticker); };
        await app.page.loadAIBuys();

        const html = container.innerHTML;
        const expected = ['AA', 'BB', 'CC', '123', '<IMG>'];
        for (let i = 0; i < 10; i += 1) expected.push('T' + String(i).padStart(2, '0'));
        assert.strictEqual(expected.length, 15);
        assert.strictEqual((html.match(/class="ai-buy-ticker"/g) || []).length, expected.length);
        for (const ticker of expected) {
            const escaped = ticker.replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;');
            assert.ok(html.indexOf('id="ticker-box-' + escaped + '"') !== -1, ticker);
            assert.ok(html.indexOf('data-ticker="' + escaped + '"') !== -1, ticker);
        }
        assert.strictEqual(html.indexOf('ZZ'), -1);
        assert.strictEqual(html.indexOf('<img>'), -1);
        assert.strictEqual(app.fetches.length, 1 + expected.length);

        assert.strictEqual(node(app, 'price-AA').textContent, '$123.46');
        assert.strictEqual(node(app, 'price-BB').textContent, '$50.00');
        assert.strictEqual(node(app, 'price-CC').textContent, '$75.00');
        assert.strictEqual(node(app, 'price-123').textContent, '');
        assert.strictEqual(node(app, 'price-T00').textContent, '');
        assert.strictEqual(node(app, 'price-<IMG>').textContent, '$7.00');

        const aaBox = app.elements.get('ticker-box-AA');
        assert.ok(aaBox.style.background.indexOf('#d1fae5') !== -1);
        assert.strictEqual(aaBox.style.borderLeft, '4px solid #047857');
        assert.strictEqual(node(app, 'dividend-AA').style.display, 'inline');
        const ccBox = app.elements.get('ticker-box-CC');
        assert.ok(ccBox.style.background.indexOf('#d1fae5') !== -1);
        assert.strictEqual(node(app, 'dividend-CC').style.display, 'inline');
        const bbBox = app.elements.get('ticker-box-BB');
        assert.strictEqual(bbBox.style.background, undefined);
        assert.notStrictEqual(node(app, 'dividend-BB').style.display, 'inline');
        const t00Box = app.elements.get('ticker-box-T00');
        assert.strictEqual(t00Box.style.background, undefined);
        assert.strictEqual(app.elements.get('ticker-box-<IMG>').style.background, undefined);

        const click = aaBox._listeners.click;
        assert.ok(click && click.length === 1);
        click[0]();
        assert.deepStrictEqual(selected, ['AA']);
        assert.strictEqual(node(app, 'ticker-input').value, 'AA');
        assert.strictEqual(vm.runInContext('currentTicker', app.page), 'AA');
        assert.ok(node(app, 'error-message')._removedClasses.indexOf('show') !== -1);

        app.page.handleTickerClick('');
        assert.deepStrictEqual(selected, ['AA']);
    }

    // An unexpected error while processing stocks shows the failure message.
    {
        const items = [];
        items.push({
            get ticker() { throw new Error('boom'); }
        });
        const app = boot({
            fetch: function (url) {
                if (url.indexOf('/api/screen-undervalued') !== -1) {
                    return Promise.resolve({
                        ok: true,
                        status: 200,
                        json: async function () { return { stocks: items }; }
                    });
                }
                return Promise.resolve({
                    ok: true,
                    status: 200,
                    json: async function () { return {}; }
                });
            }
        });
        const container = node(app, 'ai-buys-container');
        await app.page.loadAIBuys();
        assert.ok(container.innerHTML.indexOf('Unable to load recommendations') !== -1);
        assert.strictEqual(app.errors.length, 1);
        assert.ok(app.errors[0].indexOf('Error loading AI buys') !== -1);
    }

    console.log('app.js result-panel tests passed');
}

run().catch(function (err) {
    console.error(err && err.stack ? err.stack : err);
    process.exit(1);
});
"""


@unittest.skipUnless(shutil.which("node"), "node is required for app.js tests")
class TestAppResultPanels(unittest.TestCase):
    """Run the real app.js result-panel renderers in Node."""

    def test_result_panels_in_node(self):
        with tempfile.TemporaryDirectory() as tmp_dir:
            script = Path(tmp_dir) / "app_result_panels_node_test.js"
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
            "node app.js result-panel tests failed:\n"
            + (result.stdout or "")
            + (result.stderr or ""),
        )


if __name__ == "__main__":
    unittest.main()
