"""Execute the ``web/app.js`` news and sentiment renderers in Node.

These renderers on the results page were only checked by source-string
assertions in ``tests/test_ui_static_files.py``. These tests run the real
script in a small deterministic DOM with in-memory storage, a fixed clock, and
a fake ``fetch``. They cover empty and malformed article payloads, nested Yahoo
article shapes, escaping, the five-article display cap, chart marker storage,
the sentiment labels, and the ``applyNewsSentiment`` / ``renderNewsSentiment``
handoff. No browser or network is used.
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

function run() {
    // Missing, malformed, and empty article lists hide the enclosing card
    // without overwriting the container or the chart marker store.
    {
        const app = boot();
        const container = node(app, 'news-data');
        const card = withCard(container);
        app.newsArticles = [{
            dateStr: '2026-12-01',
            title: 'Keep me',
            link: 'https://example.test/keep',
            sentiment: 'neutral'
        }];
        for (const payload of [
            null,
            undefined,
            [],
            { result: [] },
            { news: [] },
            ['no title'],
            [{ content: {} }]
        ]) {
            card.style.display = '';
            container.innerHTML = 'stale';
            app.renderNews(payload, container);
            assert.strictEqual(card.style.display, 'none');
            assert.strictEqual(container.innerHTML, 'stale');
            assert.strictEqual(app.newsArticles.length, 1);
            assert.strictEqual(app.newsArticles[0].title, 'Keep me');
        }
    }

    // Nested Yahoo stories and flat stories render with escaped text, source
    // and date metadata, a five-article cap, and dated chart markers.
    {
        const app = boot();
        const container = node(app, 'news-data');
        const card = withCard(container);
        let priceRefreshCalls = [];
        let lastPriceData = { symbol: 'AAPL', data: [{ Close: 100 }] };
        app.lastPriceData = lastPriceData;
        app.renderPriceHistory = function (data, target) {
            priceRefreshCalls.push([data, target]);
        };
        app.newsArticles = [{ title: 'old', dateStr: '2026-12-01', sentiment: 'neutral' }];

        const datedMs = Date.UTC(2026, 11, 14, 12, 0, 0);
        const datedLabel = new Date(datedMs).toLocaleDateString();
        const datedId = datedLabel.replace(/\//g, '-');

        const articles = [
            {
                content: {
                    title: '<script> & "Nested"',
                    provider: { displayName: 'Yahoo Finance' },
                    canonicalUrl: { url: 'https://example.test/a?x=1&y=2' },
                    pubDate: '2026-12-14T12:00:00Z'
                }
            },
            { content: {} },
            {
                title: 'Flat string provider',
                provider: 'Reuters',
                link: 'https://example.test/b',
                publish_time: Math.floor(datedMs / 1000)
            },
            {
                headline: 'Publisher fallback',
                publisher: 'MarketWatch',
                url: 'https://example.test/c',
                providerPublishTime: Math.floor(datedMs / 1000)
            },
            {
                title: 'Source fallback',
                source: 'Barron\'s',
                link: 'https://example.test/d',
                pubDate: 'not-a-date'
            },
            {
                title: 'Undated but valid',
                link: 'https://example.test/e'
            },
            {
                title: 'Article Six',
                link: 'https://example.test/f',
                pubDate: '2026-12-13T12:00:00Z'
            }
        ];

        app.renderNews({ news: articles }, container);

        assert.strictEqual(card.style.display, '');
        const html = container.innerHTML;
        assert.strictEqual((html.match(/class="news-item"/g) || []).length, 5);
        assert.strictEqual((html.match(/class="news-title"/g) || []).length, 5);
        assert.strictEqual((html.match(/target="_blank"/g) || []).length, 5);
        assert.strictEqual(
            (html.match(/target="_blank" rel="noopener noreferrer"/g) || []).length,
            5
        );

        assert.ok(html.indexOf('&lt;script&gt; &amp; &quot;Nested&quot;') !== -1);
        assert.ok(html.indexOf('<script>') === -1);
        assert.ok(html.indexOf('href="https://example.test/a?x=1&amp;y=2"') !== -1);
        assert.ok(html.indexOf('Yahoo Finance') !== -1);
        assert.ok(html.indexOf(' • ' + datedLabel) !== -1);
        assert.ok(html.indexOf('id="news-' + datedId + '-0"') !== -1);

        assert.ok(html.indexOf('Flat string provider') !== -1);
        assert.ok(html.indexOf('Reuters') !== -1);
        assert.ok(html.indexOf('Publisher fallback') !== -1);
        assert.ok(html.indexOf('MarketWatch') !== -1);
        assert.ok(html.indexOf('Source fallback') !== -1);
        assert.ok(html.indexOf('Barron') !== -1);
        assert.ok(html.indexOf('Undated but valid') !== -1);
        assert.ok(html.indexOf('id="news-undated-3"') !== -1);
        assert.ok(html.indexOf('id="news-undated-4"') !== -1);
        assert.ok(html.indexOf('Article Six') === -1);

        // Chart markers keep every dated article, including the sixth one
        // that the five-item display cap leaves out.
        assert.strictEqual(app.newsArticles.length, 4);
        assert.deepStrictEqual(
            app.newsArticles.map(article => article.dateStr),
            ['2026-12-14', '2026-12-14', '2026-12-14', '2026-12-13']
        );
        assert.strictEqual(app.newsArticles[3].title, 'Article Six');
        for (const marker of app.newsArticles) {
            assert.strictEqual(marker.sentiment, 'neutral');
            assert.strictEqual(marker.title.length > 0, true);
            assert.ok(typeof marker.link === 'string');
        }
        assert.ok(app.newsArticles.some(marker => marker.title === '<script> & "Nested"'));

        assert.strictEqual(priceRefreshCalls.length, 1);
        assert.strictEqual(priceRefreshCalls[0][0], lastPriceData);
        assert.strictEqual(priceRefreshCalls[0][1].id, 'price-history-data');

        // Without chart data the renderer does not trigger a chart redraw.
        priceRefreshCalls = [];
        app.lastPriceData = null;
        app.renderNews([articles[0]], container);
        assert.strictEqual(priceRefreshCalls.length, 0);
    }

    // Provider links become anchors only for http(s); hostile or missing
    // schemes keep the escaped article title as plain text.
    {
        const app = boot();
        const container = node(app, 'news-data');
        app.renderNews([
            {
                title: 'Safe HTTPS',
                link: 'https://example.test/safe?a=1&b=2',
                pubDate: '2026-12-14T12:00:00Z'
            },
            {
                title: 'Safe HTTP',
                link: 'http://example.test/plain',
                pubDate: '2026-12-14T12:00:00Z'
            },
            {
                title: 'JS Scheme',
                link: 'javascript:alert(1)',
                pubDate: '2026-12-14T12:00:00Z'
            },
            {
                title: 'Data Scheme',
                link: 'data:text/html,<script>alert(1)</script>',
                pubDate: '2026-12-14T12:00:00Z'
            },
            {
                title: 'Missing Link',
                pubDate: '2026-12-14T12:00:00Z'
            }
        ], container);
        const html = container.innerHTML;
        assert.strictEqual((html.match(/<a /g) || []).length, 2);
        assert.strictEqual((html.match(/target="_blank"/g) || []).length, 2);
        assert.ok(html.indexOf('href="https://example.test/safe?a=1&amp;b=2"') !== -1);
        assert.ok(html.indexOf('href="http://example.test/plain"') !== -1);
        assert.strictEqual(html.indexOf('href="javascript:'), -1);
        assert.strictEqual(html.indexOf('href="data:'), -1);
        assert.strictEqual(html.indexOf('<script>'), -1);
        assert.ok(html.indexOf('>Safe HTTPS</a>') !== -1);
        assert.ok(html.indexOf('>Safe HTTP</a>') !== -1);
        assert.ok(html.indexOf('<span class="news-title">JS Scheme</span>') !== -1);
        assert.ok(html.indexOf('<span class="news-title">Data Scheme</span>') !== -1);
        assert.ok(html.indexOf('<span class="news-title">Missing Link</span>') !== -1);
        assert.strictEqual(app.newsArticles.length, 5);
        assert.strictEqual(app.newsArticles[0].link, 'https://example.test/safe?a=1&b=2');
        assert.strictEqual(app.newsArticles[1].link, 'http://example.test/plain');
        assert.strictEqual(app.newsArticles[2].link, '');
        assert.strictEqual(app.newsArticles[3].link, '');
        assert.strictEqual(app.newsArticles[4].link, '');
    }

    // applyNewsSentiment maps the AI text to one overall label for every
    // stored article, defaulting to neutral.
    {
        const app = boot();
        const cases = [
            ['Positive outlook', 'positive'],
            ['GOOD results for the quarter', 'positive'],
            [{ analysis: 'Mixed but bullish trend' }, 'positive'],
            ['positive and negative mentions', 'positive'],
            ['Negative pressure', 'negative'],
            ['BAD news from the sector', 'negative'],
            [{ result: 'Clearly bearish' }, 'negative'],
            ['neutral trading range', 'neutral'],
            [{ result: 'No clear direction' }, 'neutral']
        ];
        for (const [payload, expected] of cases) {
            app.newsArticles = [
                { dateStr: '2026-12-14', title: 'A', link: '#', sentiment: 'neutral' },
                { dateStr: '2026-12-13', title: 'B', link: '#', sentiment: 'neutral' }
            ];
            app.applyNewsSentiment(payload);
            assert.strictEqual(app.newsArticles[0].sentiment, expected, JSON.stringify(payload));
            assert.strictEqual(app.newsArticles[1].sentiment, expected, JSON.stringify(payload));
        }

        // A missing marker store is ignored rather than throwing.
        app.newsArticles = undefined;
        app.applyNewsSentiment('positive');
        assert.strictEqual(app.newsArticles, undefined);
    }

    // renderNewsSentiment applies the sentiment to stored articles before
    // rendering the labelled banner, and escapes the AI text it displays.
    {
        const app = boot();
        const container = node(app, 'news-sentiment-data');
        app.newsArticles = [
            { dateStr: '2026-12-14', title: 'A', link: '#', sentiment: 'neutral' }
        ];

        app.renderNewsSentiment({
            result: 'Strong positive outlook with <script> & "quotes"'
        }, container);
        let html = container.innerHTML;
        assert.strictEqual(app.newsArticles[0].sentiment, 'positive');
        assert.ok(html.indexOf('Positive Sentiment') !== -1);
        assert.ok(html.indexOf('🟢') !== -1);
        assert.ok(html.indexOf('#047857') !== -1);
        assert.ok(html.indexOf('border-left: 4px solid #047857') !== -1);
        assert.ok(html.indexOf('&lt;script&gt; &amp;') !== -1);
        assert.ok(html.indexOf('quotes') !== -1);
        assert.ok(html.indexOf('<script>') === -1);

        app.newsArticles = [
            { dateStr: '2026-12-14', title: 'A', link: '#', sentiment: 'neutral' }
        ];
        app.renderNewsSentiment('Bearish report', container);
        html = container.innerHTML;
        assert.strictEqual(app.newsArticles[0].sentiment, 'negative');
        assert.ok(html.indexOf('Negative Sentiment') !== -1);
        assert.ok(html.indexOf('🔴') !== -1);
        assert.ok(html.indexOf('#b91c1c') !== -1);

        app.newsArticles = [
            { dateStr: '2026-12-14', title: 'A', link: '#', sentiment: 'positive' }
        ];
        app.renderNewsSentiment({ result: 'No clear direction' }, container);
        html = container.innerHTML;
        assert.strictEqual(app.newsArticles[0].sentiment, 'neutral');
        assert.ok(html.indexOf('Neutral Sentiment') !== -1);
        assert.ok(html.indexOf('⚪') !== -1);
        assert.ok(html.indexOf('#4b5563') !== -1);

        // Rendering without a marker store still produces the banner.
        app.newsArticles = undefined;
        app.renderNewsSentiment('Positive', container);
        assert.ok(container.innerHTML.indexOf('Positive Sentiment') !== -1);
    }

    console.log('app.js news and sentiment tests passed');
}

run();
"""


@unittest.skipUnless(shutil.which("node"), "node is required for app.js tests")
class TestAppNewsSentiment(unittest.TestCase):
    """Run the real app.js news and sentiment renderers in Node."""

    def test_news_and_sentiment_in_node(self):
        with tempfile.TemporaryDirectory() as tmp_dir:
            script = Path(tmp_dir) / "app_news_sentiment_node_test.js"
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
            "node app.js news/sentiment tests failed:\n"
            + (result.stdout or "")
            + (result.stderr or ""),
        )


if __name__ == "__main__":
    unittest.main()
