"""Execute the ``web/app.js`` news-sentiment loaders in Node.

The results page renders the news-sentiment button and performs the on-demand
and background AI requests through ``initializeNewsSentiment``,
``loadNewsSentiment``, and ``loadNewsSentimentBackground``. These tests run the
real script in a small deterministic DOM with in-memory storage and a fake
``fetch``. They cover the initial button wiring, ticker encoding, the loading
state, success rendering with escaping, HTTP and network failures, the retry
button, background sentiment application and chart refresh, the silent
HTTP-failure and abort paths, missing button or chart guards, and malformed
JSON. No browser or network is used.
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

const NOW = Date.UTC(2026, 11, 17, 12, 0, 0);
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
    const classes = new Set();
    const classOps = [];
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
            add: function (name) {
                classes.add(name);
                classOps.push(['add', name]);
            },
            remove: function (name) {
                classes.delete(name);
                classOps.push(['remove', name]);
            },
            contains: function (name) { return classes.has(name); },
            toggle: function (name) {
                if (classes.has(name)) {
                    classes.delete(name);
                } else {
                    classes.add(name);
                }
            }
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
        _attrs: attrs,
        _classes: classes,
        _classOps: classOps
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
    element.click = function () {
        (listeners.click || []).forEach(function (handler) {
            handler({
                currentTarget: element,
                target: element,
                preventDefault: function () {},
                stopPropagation: function () {}
            });
        });
    };
    return element;
}

function boot(options) {
    options = options || {};
    const local = {};
    const elements = new Map();
    const missingIds = new Set(options.missingIds || []);
    const fetches = [];
    const errors = [];
    const fetchImpl = options.fetch || function () {
        return Promise.resolve({
            ok: true,
            status: 200,
            json: async function () { return { result: 'Positive outlook' }; }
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
        Date: FixedDate,
        fetch: function (url, fetchOptions) {
            fetches.push({ url: String(url), options: fetchOptions });
            return fetchImpl(String(url), fetchOptions);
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
                if (missingIds.has(id)) return null;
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

    sandbox._fetches = fetches;
    sandbox._errors = errors;
    sandbox._elements = elements;
    return sandbox;
}

function flush() {
    return new Promise(function (resolve) {
        setTimeout(resolve, 0);
    });
}

async function main() {
    // The initial button is written into the container and its click handler
    // loads the encoded ticker, renders the sentiment, and clears the loading
    // class.
    {
        const app = boot();
        const container = app.document.getElementById('news-sentiment-data');
        const button = app.document.getElementById('news-sentiment-button');
        app.initializeNewsSentiment('BRK/B');

        assert.ok(container.innerHTML.indexOf('id="news-sentiment-button"') !== -1);
        assert.ok(container.innerHTML.indexOf('Get News &amp; Sentiment') !== -1
            || container.innerHTML.indexOf('Get News & Sentiment') !== -1);
        assert.strictEqual((button._listeners.click || []).length, 1);

        button.click();
        await flush();

        assert.strictEqual(app._fetches.length, 1);
        assert.strictEqual(
            app._fetches[0].url,
            'http://example.test/api/ai/news-sentiment/BRK%2FB'
        );
        assert.strictEqual(app._fetches[0].options, undefined);
        assert.strictEqual(button._classes.has('loading'), false);
        assert.ok(button._classOps.some(function (op) {
            return op[0] === 'add' && op[1] === 'loading';
        }));
        assert.ok(button._classOps.some(function (op) {
            return op[0] === 'remove' && op[1] === 'loading';
        }));
        assert.ok(container.innerHTML.indexOf('Positive Sentiment') !== -1);
    }

    // Success renders escaped AI text, handles a missing loading button, and
    // never crashes when the container has no button element.
    {
        const app = boot({
            missingIds: ['news-sentiment-button'],
            fetch: async function () {
                return {
                    ok: true,
                    status: 200,
                    json: async function () {
                        return { result: 'Bullish <script> & "quotes"' };
                    }
                };
            }
        });
        const container = app.document.getElementById('news-sentiment-data');
        await app.loadNewsSentiment('AAPL');

        assert.strictEqual(app._fetches.length, 1);
        assert.strictEqual(
            app._fetches[0].url,
            'http://example.test/api/ai/news-sentiment/AAPL'
        );
        const html = container.innerHTML;
        assert.ok(html.indexOf('Positive Sentiment') !== -1);
        assert.ok(html.indexOf('&lt;script&gt;') !== -1);
        assert.ok(html.indexOf('&amp;') !== -1);
        assert.ok(html.indexOf('&quot;quotes') !== -1);
        assert.ok(html.indexOf('quotes') !== -1);
        assert.strictEqual(html.indexOf('<script>'), -1);
        assert.strictEqual(app._errors.length, 0);

        // initializeNewsSentiment tolerates a missing button element.
        const noButtonApp = boot({ missingIds: ['news-sentiment-button'] });
        const noButtonContainer = noButtonApp.document.getElementById('news-sentiment-data');
        noButtonApp.initializeNewsSentiment('MSFT');
        assert.ok(noButtonContainer.innerHTML.indexOf('news-sentiment-button') !== -1);
    }

    // An HTTP failure shows the error and retry button, logs once, clears the
    // loading class, and the retry button issues a fresh request that renders.
    {
        let attempt = 0;
        const app = boot({
            fetch: async function () {
                attempt += 1;
                if (attempt === 1) {
                    return {
                        ok: false,
                        status: 503,
                        json: async function () { return null; }
                    };
                }
                return {
                    ok: true,
                    status: 200,
                    json: async function () { return { result: 'Positive retry' }; }
                };
            }
        });
        const container = app.document.getElementById('news-sentiment-data');
        const button = app.document.getElementById('news-sentiment-button');
        await app.loadNewsSentiment('MSFT');

        assert.strictEqual(attempt, 1);
        assert.strictEqual(button._classes.has('loading'), false);
        assert.ok(container.innerHTML.indexOf('Failed to load news sentiment') !== -1);
        assert.ok(container.innerHTML.indexOf('news-sentiment-retry') !== -1);
        assert.strictEqual(app._errors.length, 1);
        assert.strictEqual(app._errors[0][0], 'Error fetching news sentiment:');
        assert.ok(String(app._errors[0][1]).indexOf('HTTP 503') !== -1);

        const retryButton = app.document.getElementById('news-sentiment-retry');
        assert.strictEqual((retryButton._listeners.click || []).length, 1);
        retryButton.click();
        await flush();

        assert.strictEqual(attempt, 2);
        assert.strictEqual(app._fetches.length, 2);
        assert.strictEqual(app._fetches[1].url, app._fetches[0].url);
        assert.ok(container.innerHTML.indexOf('Positive Sentiment') !== -1);
    }

    // A network rejection takes the same error/retry path.
    {
        const app = boot({
            fetch: function () {
                return Promise.reject(new Error('offline'));
            }
        });
        const container = app.document.getElementById('news-sentiment-data');
        const button = app.document.getElementById('news-sentiment-button');
        await app.loadNewsSentiment('TSLA');

        assert.strictEqual(button._classes.has('loading'), false);
        assert.ok(container.innerHTML.indexOf('Failed to load news sentiment') !== -1);
        assert.ok(container.innerHTML.indexOf('news-sentiment-retry') !== -1);
        assert.strictEqual(app._errors.length, 1);
        assert.strictEqual(app._errors[0][0], 'Error fetching news sentiment:');
    }

    // Background success forwards the abort signal, applies the sentiment to
    // every stored article, and redraws the price chart with the last data.
    {
        const app = boot({
            fetch: async function () {
                return {
                    ok: true,
                    status: 200,
                    json: async function () { return { result: 'Good quarter' }; }
                };
            }
        });
        app.newsArticles = [
            { dateStr: '2026-12-17', title: 'A', link: '#', sentiment: 'neutral' },
            { dateStr: '2026-12-16', title: 'B', link: '#', sentiment: 'neutral' }
        ];
        const lastPriceData = { symbol: 'AAPL', data: [{ Close: 100 }] };
        app.lastPriceData = lastPriceData;
        const rendered = [];
        app.renderPriceHistory = function (data, target) {
            rendered.push([data, target]);
        };

        const controller = new AbortController();
        await app.loadNewsSentimentBackground('AAPL', controller.signal);

        assert.strictEqual(app._fetches.length, 1);
        assert.strictEqual(
            app._fetches[0].url,
            'http://example.test/api/ai/news-sentiment/AAPL'
        );
        assert.strictEqual(app._fetches[0].options.signal, controller.signal);
        assert.deepStrictEqual(
            app.newsArticles.map(function (article) { return article.sentiment; }),
            ['positive', 'positive']
        );
        assert.strictEqual(rendered.length, 1);
        assert.strictEqual(rendered[0][0], lastPriceData);
        assert.strictEqual(rendered[0][1].id, 'price-history-data');
        assert.strictEqual(app._errors.length, 0);
    }

    // Background HTTP failures return silently without applying sentiment or
    // redrawing the chart.
    {
        const app = boot({
            fetch: async function () {
                return {
                    ok: false,
                    status: 500,
                    json: async function () { return null; }
                };
            }
        });
        app.newsArticles = [
            { dateStr: '2026-12-17', title: 'A', link: '#', sentiment: 'negative' }
        ];
        app.lastPriceData = { symbol: 'AAPL', data: [{ Close: 100 }] };
        let renderCalls = 0;
        app.renderPriceHistory = function () { renderCalls += 1; };

        await app.loadNewsSentimentBackground('AAPL');

        assert.strictEqual(app.newsArticles[0].sentiment, 'negative');
        assert.strictEqual(renderCalls, 0);
        assert.strictEqual(app._errors.length, 0);
    }

    // Background success without chart data, and with a missing chart
    // container, still applies sentiment but skips the redraw.
    {
        const app = boot({
            fetch: async function () {
                return {
                    ok: true,
                    status: 200,
                    json: async function () { return { result: 'Bullish' }; }
                };
            }
        });
        app.newsArticles = [
            { dateStr: '2026-12-17', title: 'A', link: '#', sentiment: 'neutral' }
        ];
        app.lastPriceData = null;
        let renderCalls = 0;
        app.renderPriceHistory = function () { renderCalls += 1; };

        await app.loadNewsSentimentBackground('AAPL');
        assert.strictEqual(app.newsArticles[0].sentiment, 'positive');
        assert.strictEqual(renderCalls, 0);

        const noChartApp = boot({
            missingIds: ['price-history-data'],
            fetch: async function () {
                return {
                    ok: true,
                    status: 200,
                    json: async function () { return { result: 'Bullish' }; }
                };
            }
        });
        noChartApp.newsArticles = [
            { dateStr: '2026-12-17', title: 'A', link: '#', sentiment: 'neutral' }
        ];
        noChartApp.lastPriceData = { symbol: 'AAPL', data: [{ Close: 100 }] };
        let noChartRenderCalls = 0;
        noChartApp.renderPriceHistory = function () { noChartRenderCalls += 1; };

        await noChartApp.loadNewsSentimentBackground('AAPL');
        assert.strictEqual(noChartApp.newsArticles[0].sentiment, 'positive');
        assert.strictEqual(noChartRenderCalls, 0);
        assert.strictEqual(noChartApp._errors.length, 0);
    }

    // Abort errors are ignored silently; other failures and malformed JSON
    // are logged and resolve without redrawing.
    {
        const abortError = new Error('aborted');
        abortError.name = 'AbortError';
        const app = boot({
            fetch: function () { return Promise.reject(abortError); }
        });
        app.newsArticles = [
            { dateStr: '2026-12-17', title: 'A', link: '#', sentiment: 'neutral' }
        ];
        let renderCalls = 0;
        app.renderPriceHistory = function () { renderCalls += 1; };

        await app.loadNewsSentimentBackground('AAPL');
        assert.strictEqual(app.newsArticles[0].sentiment, 'neutral');
        assert.strictEqual(renderCalls, 0);
        assert.strictEqual(app._errors.length, 0);

        const networkError = new Error('network down');
        const networkApp = boot({
            fetch: function () { return Promise.reject(networkError); }
        });
        await networkApp.loadNewsSentimentBackground('AAPL');
        assert.strictEqual(networkApp._errors.length, 1);
        assert.strictEqual(
            networkApp._errors[0][0],
            'Background sentiment fetch failed:'
        );
        assert.strictEqual(networkApp._errors[0][1], networkError);

        const malformedApp = boot({
            fetch: async function () {
                return {
                    ok: true,
                    status: 200,
                    json: async function () { throw new SyntaxError('bad json'); }
                };
            }
        });
        malformedApp.newsArticles = [
            { dateStr: '2026-12-17', title: 'A', link: '#', sentiment: 'neutral' }
        ];
        await malformedApp.loadNewsSentimentBackground('AAPL');
        assert.strictEqual(malformedApp.newsArticles[0].sentiment, 'neutral');
        assert.strictEqual(malformedApp._errors.length, 1);
        assert.strictEqual(
            malformedApp._errors[0][0],
            'Background sentiment fetch failed:'
        );
    }

    process.stdout.write('app.js news-sentiment loader tests passed\n');
}

main().catch(function (error) {
    console.error(error);
    process.exit(1);
});
"""


@unittest.skipUnless(shutil.which("node"), "node is required for app.js tests")
class TestAppNewsLoaders(unittest.TestCase):
    """Run the real app.js news-sentiment loaders in Node."""

    def test_news_sentiment_loaders_in_node(self):
        with tempfile.TemporaryDirectory() as tmp_dir:
            script = Path(tmp_dir) / "app_news_loaders_node_test.js"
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
            "node app.js news-sentiment loader tests failed:\n"
            + (result.stdout or "")
            + (result.stderr or ""),
        )


if __name__ == "__main__":
    unittest.main()
