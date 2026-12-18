"""Execute the ``web/app.js`` search and stock-load helpers in Node.

The landing page submits tickers through ``handleSearch``, fills its stock grid
through ``loadAllStocks``, and opens a ticker through ``loadStockData``. These
tests run the real script in Node with a deterministic DOM, in-memory storage,
and stubbed ``fetch`` so search validation, landing-page loading, results-page
rendering, snapshot fallbacks, request failures, and aborted loads are covered
offline. No browser or network is used.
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

function makeElement(id, tagName) {
    const attrs = {};
    const listeners = {};
    const classes = new Set();
    const element = {
        id: id || '',
        tagName: tagName || 'DIV',
        innerHTML: '',
        textContent: '',
        value: '',
        checked: false,
        style: {},
        dataset: {},
        className: '',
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
        setAttribute: function (name, value) { attrs[name] = String(value); },
        getAttribute: function (name) {
            return Object.prototype.hasOwnProperty.call(attrs, name)
                ? attrs[name]
                : null;
        },
        removeAttribute: function (name) { delete attrs[name]; },
        focus: function () {},
        blur: function () {},
        select: function () {},
        remove: function () {},
        getBoundingClientRect: function () {
            return { left: 0, top: 0, width: 100, height: 100, right: 100, bottom: 100 };
        },
        getContext: function () { return {}; },
        _listeners: listeners,
        _attrs: attrs,
        _classes: classes
    };
    element.classList = {
        add: function (name) { classes.add(name); },
        remove: function (name) { classes.delete(name); },
        contains: function (name) { return classes.has(name); },
        toggle: function (name, force) {
            const shouldAdd = force === undefined ? !classes.has(name) : Boolean(force);
            if (shouldAdd) classes.add(name); else classes.delete(name);
            return shouldAdd;
        }
    };
    return element;
}

function plain(value) {
    return JSON.parse(JSON.stringify(value));
}

function boot(options) {
    options = options || {};
    const local = Object.assign({}, options.local || {});
    const session = Object.assign({}, options.session || {});
    const elements = new Map();
    const missingIds = new Set(options.missingIds || []);
    const errors = [];
    const fetches = [];
    const history = [];
    const documentListeners = {};
    const fetchImpl = options.fetch || function () {
        return Promise.resolve({
            ok: true,
            status: 200,
            json: async function () { return {}; }
        });
    };

    const sandbox = {
        console: {
            log: function () {},
            warn: function () {},
            error: function (...args) { errors.push(args); }
        },
        setTimeout: setTimeout,
        clearTimeout: clearTimeout,
        setInterval: setInterval,
        clearInterval: clearInterval,
        AbortController: AbortController,
        URL: URL,
        URLSearchParams: URLSearchParams,
        fetch: function (url, init) {
            fetches.push({ url: String(url), init: init });
            return fetchImpl(String(url), init);
        },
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
            documentElement: makeElement('html', 'HTML'),
            body: makeElement('body', 'BODY'),
            activeElement: null,
            getElementById: function (id) {
                if (missingIds.has(id)) return null;
                if (!elements.has(id)) elements.set(id, makeElement(id));
                return elements.get(id);
            },
            createElement: function (tag) { return makeElement('', tag); },
            querySelector: function () { return null; },
            querySelectorAll: function () { return []; },
            addEventListener: function (type, callback) {
                if (!documentListeners[type]) documentListeners[type] = [];
                documentListeners[type].push(callback);
            },
            removeEventListener: function () {}
        },
        navigator: { userAgent: 'node' },
        alert: function () {}
    };

    sandbox.window = sandbox;
    sandbox.window.location = {
        origin: 'http://example.test',
        pathname: '/stocks.html',
        search: '',
        href: 'http://example.test/stocks.html'
    };
    sandbox.window.history = {
        pushState: function (state, title, url) {
            history.push({ type: 'pushState', state: state, title: title, url: url });
        },
        replaceState: function (state, title, url) {
            history.push({ type: 'replaceState', state: state, title: title, url: url });
        }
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

    vm.createContext(sandbox);
    vm.runInContext(source, sandbox, { filename: 'app.js' });

    return {
        page: sandbox,
        local: local,
        session: session,
        elements: elements,
        errors: errors,
        fetches: fetches,
        history: history,
        element: function (id) { return sandbox.document.getElementById(id); },
        run: function (code) { return vm.runInContext(code, sandbox); }
    };
}

function flush() {
    return new Promise(function (resolve) { setTimeout(resolve, 0); });
}

function okResponse(payload) {
    return Promise.resolve({
        ok: true,
        status: 200,
        json: async function () { return payload; }
    });
}

function readCurrentTicker(app) {
    return vm.runInContext('currentTicker', app.page);
}

function installStockStubs(app, options) {
    options = options || {};
    const calls = {
        exploration: [],
        compare: [],
        newsInit: [],
        snapshot: [],
        priceHistory: [],
        fundamentals: [],
        decision: [],
        related: [],
        news: [],
        analyst: [],
        options: [],
        calendar: [],
        technical: [],
        background: [],
        fetchData: []
    };

    app.page.renderExplorationRail = function (ticker) { calls.exploration.push(ticker); };
    app.page.renderComparePanel = function (ticker) { calls.compare.push(ticker); };
    app.page.initializeNewsSentiment = function (ticker) { calls.newsInit.push(ticker); };
    app.page.renderPriceHistory = function (data, container) {
        calls.priceHistory.push([data, container]);
    };
    app.page.renderFundamentals = function (data, container) {
        calls.fundamentals.push([data, container]);
    };
    app.page.renderDecisionSummary = function (data) { calls.decision.push(data); };
    app.page.renderRelatedStocks = function (data, container) {
        calls.related.push([data, container]);
    };
    app.page.renderNews = function (data, container) { calls.news.push([data, container]); };
    app.page.renderAnalystTargets = function (data, container) {
        calls.analyst.push([data, container]);
    };
    app.page.renderOptionChain = function (data, container) {
        calls.options.push([data, container]);
    };
    app.page.renderCalendar = function (data, container) {
        calls.calendar.push([data, container]);
    };
    app.page.renderTechnicalSignals = function (data, container) {
        calls.technical.push([data, container]);
    };
    app.page.loadNewsSentimentBackground = function (ticker, signal) {
        calls.background.push([ticker, signal]);
        return Promise.resolve();
    };
    if (options.fetchData) {
        app.page.fetchData = function (...args) {
            calls.fetchData.push(args);
            return options.fetchData(...args);
        };
    }
    if (options.snapshot) {
        app.page.fetchStockSnapshot = function (...args) {
            calls.snapshot.push(args);
            return options.snapshot(...args);
        };
    }
    return calls;
}

async function main() {
    // handleSearch validates the active input, rejects blank and malformed
    // tickers, clears previous errors on success, and opens normalized tickers.
    {
        const app = boot();
        const searchForm = app.element('search-form');
        const searchFormCompact = app.element('search-form-compact');
        const tickerInput = app.element('ticker-input');
        const tickerInputCompact = app.element('ticker-input-compact');
        const errorMessage = app.element('error-message');
        const loads = [];

        app.page.loadStockData = function (ticker) {
            loads.push([ticker, readCurrentTicker(app)]);
        };

        let prevented = 0;
        tickerInput.value = ' aapl ';
        errorMessage.classList.add('show');
        app.page.handleSearch({
            target: searchForm,
            preventDefault: function () { prevented += 1; }
        });
        assert.strictEqual(prevented, 1);
        assert.deepStrictEqual(loads, [['AAPL', 'AAPL']]);
        assert.strictEqual(errorMessage.classList.contains('show'), false);

        const invalidCases = [
            { value: '   ', message: 'Please enter a stock ticker' },
            {
                value: 'AAPL!',
                message: 'Please enter a valid stock ticker (1-10 characters, letters, numbers, -, ^, =)'
            },
            {
                value: 'ABCDEFGHIJK',
                message: 'Please enter a valid stock ticker (1-10 characters, letters, numbers, -, ^, =)'
            }
        ];
        for (const testCase of invalidCases) {
            tickerInputCompact.value = testCase.value;
            prevented = 0;
            app.page.handleSearch({
                target: searchFormCompact,
                preventDefault: function () { prevented += 1; }
            });
            assert.strictEqual(prevented, 1);
            assert.strictEqual(loads.length, 1, 'invalid ticker must not load: ' + testCase.value);
            assert.strictEqual(errorMessage.textContent, testCase.message);
            assert.strictEqual(errorMessage.classList.contains('show'), true);
            assert.strictEqual(readCurrentTicker(app), 'AAPL');
        }

        tickerInputCompact.value = ' brk-b ';
        prevented = 0;
        app.page.handleSearch({
            target: searchFormCompact,
            preventDefault: function () { prevented += 1; }
        });
        assert.strictEqual(prevented, 1);
        assert.deepStrictEqual(loads[1], ['BRK-B', 'BRK-B']);
        assert.strictEqual(errorMessage.classList.contains('show'), false);
    }

    // loadAllStocks extracts strings and object tickers from screen results,
    // normalizes and deduplicates them, ignores malformed entries, fetches only
    // fundamentals with a current price, and renders the shared stock list.
    {
        const screenPayload = [
            { ticker: ' aapl ' },
            { symbol: 'msft' },
            'nvda',
            'AAPL',
            null,
            undefined,
            42,
            { ticker: 123 },
            { symbol: '' }
        ];
        const app = boot({
            fetch: function (url) {
                if (url === 'http://example.test/api/screen-undervalued') {
                    return okResponse(screenPayload);
                }
                if (url.indexOf('/api/fundamentals/') !== -1) {
                    const ticker = decodeURIComponent(url.split('/').pop());
                    if (ticker === 'AAPL') {
                        return okResponse({ currentPrice: 200, shortName: 'Apple' });
                    }
                    if (ticker === 'MSFT') {
                        return okResponse({ currentPrice: 400, shortName: 'Microsoft' });
                    }
                    if (ticker === 'NVDA') {
                        return okResponse({ shortName: 'No Price' });
                    }
                    return okResponse({ shortName: 'Number Ticker' });
                }
                return okResponse({});
            }
        });
        const rendered = { radar: [], grid: [] };
        app.page.renderMarketRadar = function (stocks) { rendered.radar.push(stocks); };
        app.page.renderStocksGrid = function (stocks) { rendered.grid.push(stocks); };
        app.element('error-message').classList.add('show');

        await app.page.loadAllStocks();

        assert.strictEqual(app.fetches.length, 5,
            'one screen request plus four deduplicated fundamentals requests');
        assert.strictEqual(
            app.fetches[0].url,
            'http://example.test/api/screen-undervalued'
        );
        assert.deepStrictEqual(
            app.fetches.slice(1).map(function (request) { return request.url; }),
            [
                'http://example.test/api/fundamentals/AAPL',
                'http://example.test/api/fundamentals/MSFT',
                'http://example.test/api/fundamentals/NVDA',
                'http://example.test/api/fundamentals/123'
            ]
        );
        const expectedStocks = [
            { ticker: 'AAPL', currentPrice: 200, shortName: 'Apple' },
            { ticker: 'MSFT', currentPrice: 400, shortName: 'Microsoft' }
        ];
        assert.deepStrictEqual(plain(rendered.radar), [expectedStocks]);
        assert.deepStrictEqual(plain(rendered.grid), [expectedStocks]);
        assert.strictEqual(app.element('error-message').classList.contains('show'), false);
        assert.strictEqual(app.errors.length, 0);
    }

    // The stock list is capped at 12 unique tickers. Object envelopes with
    // ``stocks`` and ``data`` arrays are both accepted.
    {
        const capApp = boot({
            fetch: function (url) {
                if (url.indexOf('/api/screen-undervalued') !== -1) {
                    const tickers = [];
                    for (let i = 0; i < 14; i += 1) tickers.push('T' + i);
                    return okResponse({ stocks: tickers });
                }
                if (url.indexOf('/api/fundamentals/') !== -1) {
                    return okResponse({ currentPrice: 10 });
                }
                return okResponse({});
            }
        });
        const capRendered = [];
        capApp.page.renderMarketRadar = function (stocks) { capRendered.push(['radar', stocks]); };
        capApp.page.renderStocksGrid = function (stocks) { capRendered.push(['grid', stocks]); };
        await capApp.page.loadAllStocks();
        assert.strictEqual(capApp.fetches.length, 13,
            'only the first 12 tickers should be fetched');
        assert.strictEqual(capRendered[0][1].length, 12);
        assert.deepStrictEqual(
            plain(capRendered[0][1].map(function (stock) { return stock.ticker; })),
            ['T0', 'T1', 'T2', 'T3', 'T4', 'T5', 'T6', 'T7', 'T8', 'T9', 'T10', 'T11']
        );

        const dataApp = boot({
            fetch: function (url) {
                if (url.indexOf('/api/screen-undervalued') !== -1) {
                    return okResponse({ data: ['aaa', { ticker: 'bbb' }] });
                }
                if (url.indexOf('/api/fundamentals/') !== -1) {
                    return okResponse({ currentPrice: 5 });
                }
                return okResponse({});
            }
        });
        let dataStocks = null;
        dataApp.page.renderMarketRadar = function () {};
        dataApp.page.renderStocksGrid = function (stocks) { dataStocks = stocks; };
        await dataApp.page.loadAllStocks();
        assert.deepStrictEqual(
            plain(dataStocks.map(function (stock) { return stock.ticker; })),
            ['AAA', 'BBB']
        );
    }

    // A missing grid skips loading, a failed screener renders the empty state,
    // and a renderer failure reports the landing-page error.
    {
        const missing = boot({ missingIds: ['stocks-grid'] });
        let missingRenders = 0;
        missing.page.renderMarketRadar = function () { missingRenders += 1; };
        missing.page.renderStocksGrid = function () { missingRenders += 1; };
        await missing.page.loadAllStocks();
        assert.strictEqual(missing.fetches.length, 0);
        assert.strictEqual(missingRenders, 0);

        const failed = boot({
            fetch: function () { return Promise.reject(new Error('offline')); }
        });
        const rendered = [];
        failed.page.renderMarketRadar = function (stocks) { rendered.push(stocks); };
        failed.page.renderStocksGrid = function (stocks) { rendered.push(stocks); };
        await failed.page.loadAllStocks();
        assert.strictEqual(failed.fetches.length, 1);
        assert.deepStrictEqual(plain(rendered), [[], []]);
        assert.strictEqual(failed.errors.length, 0);
        assert.strictEqual(failed.element('error-message').classList.contains('show'), false);

        const broken = boot();
        broken.page.renderMarketRadar = function () {};
        broken.page.renderStocksGrid = function () { throw new Error('grid broken'); };
        await broken.page.loadAllStocks();
        assert.strictEqual(broken.errors.length, 1);
        assert.strictEqual(broken.errors[0][0], 'Error loading stocks:');
        assert.strictEqual(
            broken.element('error-message').textContent,
            'Failed to load stocks. Please try again.'
        );
        assert.strictEqual(broken.element('error-message').classList.contains('show'), true);
    }

    // loadStockData pushes a results history entry, resets loading placeholders,
    // renders the snapshot payload, registers deferred section loaders, and
    // shows the results view without issuing fallback requests.
    {
        const snapshot = {
            price_history: [{ Close: 100 }],
            fundamentals: { shortName: 'Apple' },
            decision_engine: { signal: 'BUY' },
            news: [{ title: 'News' }],
            analyst_targets: { targets: [1] },
            option_chain: { calls: [] },
            related_stocks: [{ ticker: 'MSFT' }],
            calendar: [{ event: 'Earnings' }]
        };
        const app = boot({
            local: {
                oobir_visited_tickers: JSON.stringify(['TSLA']),
                oobir_compare_tickers: JSON.stringify(['msft', 'AAPL'])
            }
        });
        const calls = installStockStubs(app, {
            snapshot: function () { return Promise.resolve(snapshot); }
        });
        const resultsContainer = app.element('results-container');
        const loadingSpinner = app.element('loading-spinner');
        const unifiedPage = app.element('unified-page');
        const resultsPage = app.element('results-page');
        const sinceLastView = app.element('since-last-view');
        sinceLastView.innerHTML = 'old marker';

        await app.page.loadStockData('AAPL');

        assert.strictEqual(app.history.length, 1);
        assert.strictEqual(app.history[0].type, 'pushState');
        assert.deepStrictEqual(plain(app.history[0].state), { page: 'results', ticker: 'AAPL' });
        assert.strictEqual(app.history[0].title, 'AAPL - OOBIR');
        assert.strictEqual(app.history[0].url, '?ticker=AAPL');
        assert.strictEqual(unifiedPage.classList.contains('hidden'), true);
        assert.strictEqual(resultsPage.classList.contains('hidden'), false);
        assert.strictEqual(loadingSpinner.classList.contains('hidden'), true);
        assert.strictEqual(resultsContainer.classList.contains('hidden'), false);
        assert.strictEqual(app.element('ticker-input-compact').value, 'AAPL');
        assert.strictEqual(app.element('loading-ticker').textContent, 'AAPL');
        assert.strictEqual(app.element('stock-symbol').textContent, 'AAPL');
        assert.strictEqual(sinceLastView.innerHTML, '');
        assert.strictEqual(app.run('currentViewToken').indexOf('AAPL:'), 0);
        assert.strictEqual(app.run('persistedSnapshotToken'), '');
        assert.strictEqual(app.run('latestRelatedData'), null);
        assert.deepStrictEqual(
            JSON.parse(app.local.oobir_visited_tickers),
            ['AAPL', 'TSLA']
        );

        for (const containerId of [
            'price-history-data',
            'fundamentals-data',
            'news-data',
            'analyst-targets-data',
            'calendar-data',
            'option-chain-data',
            'related-stocks-data',
            'technical-signals-data'
        ]) {
            assert.ok(
                app.element(containerId).innerHTML.indexOf('loading-placeholder') !== -1,
                'expected loading placeholder in ' + containerId
            );
        }

        assert.strictEqual(calls.exploration[0], 'AAPL');
        assert.strictEqual(calls.compare[0], 'AAPL');
        assert.strictEqual(calls.newsInit[0], 'AAPL');
        assert.strictEqual(calls.snapshot.length, 1);
        assert.strictEqual(calls.snapshot[0][0], 'AAPL');
        assert.strictEqual(calls.snapshot[0][1], 'AAPL%2CTSLA');
        assert.strictEqual(calls.snapshot[0][2], 'MSFT');
        const signal = calls.snapshot[0][3];
        assert.ok(signal && typeof signal.aborted === 'boolean');
        assert.strictEqual(calls.priceHistory.length, 1);
        assert.strictEqual(calls.priceHistory[0][0], snapshot.price_history);
        assert.strictEqual(calls.priceHistory[0][1], app.element('price-history-data'));
        assert.strictEqual(calls.fundamentals.length, 1);
        assert.strictEqual(calls.fundamentals[0][0], snapshot.fundamentals);
        assert.strictEqual(calls.fundamentals[0][1], app.element('fundamentals-data'));
        assert.strictEqual(calls.related.length, 1);
        assert.strictEqual(calls.related[0][0], snapshot.related_stocks);
        assert.strictEqual(calls.related[0][1], app.element('related-stocks-data'));
        assert.strictEqual(calls.decision.length, 2);
        assert.strictEqual(calls.technical.length, 1);
        assert.strictEqual(calls.technical[0][0], null);
        assert.strictEqual(calls.technical[0][1], app.element('technical-signals-data'));
        assert.strictEqual(calls.background.length, 1);
        assert.strictEqual(calls.background[0][0], 'AAPL');
        assert.strictEqual(calls.background[0][1], signal);
        assert.strictEqual(calls.fetchData.length, 0);
        assert.strictEqual(app.fetches.length, 0);
        assert.strictEqual(app.errors.length, 0);
        assert.deepStrictEqual(
            plain(app.run('Array.from(deferredSectionLoaders.keys())')),
            ['section-news', 'section-analyst-targets', 'section-options', 'section-fundamentals']
        );

        for (const sectionId of [
            'section-news',
            'section-analyst-targets',
            'section-options',
            'section-fundamentals'
        ]) {
            app.run("triggerDeferredSectionLoader('" + sectionId + "')");
        }
        await flush();
        assert.strictEqual(calls.news.length, 1);
        assert.strictEqual(calls.news[0][0], snapshot.news);
        assert.strictEqual(calls.news[0][1], app.element('news-data'));
        assert.strictEqual(calls.analyst.length, 1);
        assert.strictEqual(calls.analyst[0][0], snapshot.analyst_targets);
        assert.strictEqual(calls.options.length, 1);
        assert.strictEqual(calls.options[0][0], snapshot.option_chain);
        assert.strictEqual(calls.calendar.length, 1);
        assert.strictEqual(calls.calendar[0][0], snapshot.calendar);
        assert.strictEqual(app.fetches.length, 0);
    }

    // replaceHistory rewrites the current history entry and the stock header
    // tolerates a missing element.
    {
        const app = boot({ missingIds: ['stock-symbol'] });
        const snapshot = { price_history: [], fundamentals: {} };
        const calls = installStockStubs(app, {
            snapshot: function () { return Promise.resolve(snapshot); }
        });
        await app.page.loadStockData('BRK/B', true);
        assert.strictEqual(app.history.length, 1);
        assert.strictEqual(app.history[0].type, 'replaceState');
        assert.deepStrictEqual(
            plain(app.history[0].state),
            { page: 'results', ticker: 'BRK/B' }
        );
        assert.strictEqual(app.history[0].title, 'BRK/B - OOBIR');
        assert.strictEqual(app.history[0].url, '?ticker=BRK/B');
        assert.strictEqual(calls.exploration[0], 'BRK/B');
        assert.strictEqual(app.errors.length, 0);
    }

    // A failed snapshot request logs once and falls back to per-section
    // fetches: price history renders, fundamentals shows its request error, and
    // all deferred section loaders are registered.
    {
        const app = boot({
            fetch: function (url) {
                if (url.indexOf('/api/stock-snapshot/AAPL') !== -1) {
                    return Promise.resolve({
                        ok: false,
                        status: 503,
                        json: async function () { throw new Error('must not parse'); }
                    });
                }
                if (url.indexOf('/api/price-history/AAPL') !== -1) {
                    return okResponse([{ Close: 101 }]);
                }
                if (url.indexOf('/api/fundamentals/AAPL') !== -1) {
                    return Promise.resolve({
                        ok: false,
                        status: 500,
                        json: async function () { throw new Error('must not parse'); }
                    });
                }
                return okResponse({});
            }
        });
        const calls = installStockStubs(app);

        await app.page.loadStockData('AAPL');

        assert.strictEqual(app.fetches.length, 3);
        assert.strictEqual(
            app.fetches[0].url,
            'http://example.test/api/stock-snapshot/AAPL'
                + '?related_limit=3&exclude=AAPL&portfolio='
        );
        assert.strictEqual(
            app.fetches[1].url,
            'http://example.test/api/price-history/AAPL'
        );
        assert.strictEqual(
            app.fetches[2].url,
            'http://example.test/api/fundamentals/AAPL'
        );
        assert.strictEqual(calls.priceHistory.length, 1);
        assert.deepStrictEqual(plain(calls.priceHistory[0][0]), [{ Close: 101 }]);
        assert.strictEqual(calls.fundamentals.length, 0);
        assert.strictEqual(
            app.element('fundamentals-data').innerHTML,
            '<p class="text-danger">❌ Failed to load data</p>'
        );
        assert.strictEqual(calls.decision.length, 1);
        assert.strictEqual(calls.technical.length, 1);
        assert.strictEqual(calls.background.length, 1);
        assert.strictEqual(app.errors.length, 2);
        assert.strictEqual(app.errors[0][0], 'Snapshot load failed, using per-section fallback:');
        assert.strictEqual(app.errors[0][1].message, 'HTTP 503');
        assert.strictEqual(app.errors[1][0], 'Error fetching %s:');
        assert.strictEqual(app.errors[1][1], '/api/fundamentals/AAPL');
        assert.strictEqual(app.errors[1][2].message, 'HTTP 500');
        assert.deepStrictEqual(
            plain(app.run('Array.from(deferredSectionLoaders.keys())')),
            [
                'section-news',
                'section-analyst-targets',
                'section-fundamentals',
                'section-options',
                'section-related-stocks'
            ]
        );
        assert.strictEqual(app.element('loading-spinner').classList.contains('hidden'), true);
        assert.strictEqual(app.element('results-container').classList.contains('hidden'), false);
    }

    // Aborted snapshot and fallback requests return silently, leave the
    // loading placeholders in place, and do not log.
    {
        const abortError = new Error('aborted');
        abortError.name = 'AbortError';
        const app = boot({
            fetch: function () { return Promise.reject(abortError); }
        });
        const calls = installStockStubs(app);

        await app.page.loadStockData('AAPL');

        assert.strictEqual(app.fetches.length, 3);
        assert.strictEqual(app.errors.length, 0);
        assert.strictEqual(calls.priceHistory.length, 0);
        assert.strictEqual(calls.fundamentals.length, 0);
        assert.ok(
            app.element('price-history-data').innerHTML.indexOf('loading-placeholder') !== -1
        );
        assert.ok(
            app.element('fundamentals-data').innerHTML.indexOf('loading-placeholder') !== -1
        );
        assert.strictEqual(app.element('loading-spinner').classList.contains('hidden'), true);
        assert.strictEqual(app.element('results-container').classList.contains('hidden'), false);
    }

    process.stdout.write('app.js search and stock-loader tests passed\n');
}

main().catch(function (error) {
    console.error(error && error.stack ? error.stack : error);
    process.exit(1);
});
"""


@unittest.skipUnless(shutil.which("node"), "node is required for app.js tests")
class TestAppSearchStockLoaders(unittest.TestCase):
    """Run the real app.js search and stock-load helpers in Node."""

    def test_search_and_stock_loaders_in_node(self):
        with tempfile.TemporaryDirectory() as tmp_dir:
            script = Path(tmp_dir) / "app_search_stock_node_test.js"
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
            "node app.js search and stock-loader tests failed:\n"
            + (result.stdout or "")
            + (result.stderr or ""),
        )


if __name__ == "__main__":
    unittest.main()
