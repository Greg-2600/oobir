"""Execute the news-timeline page's inline script in Node.

``web/news-timeline.html`` owns the deterministic sentiment lexicon, the news
date parser, article normalisation and rendering, the sentiment chart, the load
flow, and the theme toggle. The other offline tests only check the page markup,
so none of that browser logic ran. These tests load the real inline script in a
small deterministic DOM with stubbed ``fetch``. They use no network, no browser,
and no live market data.
"""

import os
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
PAGE = REPO_ROOT / "web" / "news-timeline.html"

NODE_TEST = r"""
'use strict';

const fs = require('fs');
const vm = require('vm');
const assert = require('assert');

const html = fs.readFileSync(process.argv[2], 'utf8');
const match = html.match(/<script>\s*([\s\S]*?)\s*<\/script>/);
assert(match, 'news-timeline.html should contain an inline script');

const nodes = new Map();
const canvasCalls = [];
const canvasContext = {
    fillStyle: '',
    strokeStyle: '',
    lineWidth: 1,
    font: '',
    textAlign: '',
    clearRect: function (x, y, w, h) { canvasCalls.push(['clearRect', x, y, w, h]); },
    beginPath: function () { canvasCalls.push(['beginPath']); },
    moveTo: function (x, y) { canvasCalls.push(['moveTo', x, y]); },
    lineTo: function (x, y) { canvasCalls.push(['lineTo', x, y]); },
    stroke: function () { canvasCalls.push(['stroke']); },
    fillText: function (text, x, y) { canvasCalls.push(['fillText', text, x, y]); },
    setLineDash: function (dash) { canvasCalls.push(['setLineDash', dash]); },
    fillRect: function (x, y, w, h) {
        canvasCalls.push(['fillRect', this.fillStyle, x, y, w, h]);
    }
};

function makeNode(id) {
    return {
        id: id || '',
        innerHTML: '',
        textContent: '',
        value: '',
        style: {},
        dataset: {},
        width: 0,
        height: 0,
        offsetWidth: 600,
        offsetHeight: 280,
        listeners: {},
        classList: {
            _classes: new Set(),
            add: function (name) { this._classes.add(name); },
            remove: function (name) { this._classes.delete(name); },
            contains: function (name) { return this._classes.has(name); },
            toggle: function (name, force) {
                if (force === undefined) {
                    if (this._classes.has(name)) this._classes.delete(name);
                    else this._classes.add(name);
                } else if (force) {
                    this._classes.add(name);
                } else {
                    this._classes.delete(name);
                }
            }
        },
        getContext: function () { return canvasContext; },
        addEventListener: function (name, handler) {
            if (!this.listeners[name]) this.listeners[name] = [];
            this.listeners[name].push(handler);
        }
    };
}

function node(id) {
    if (!nodes.has(id)) nodes.set(id, makeNode(id));
    return nodes.get(id);
}

['news-ticker', 'news-loading', 'news-content', 'news-empty', 'news-canvas',
 'news-articles', 'theme-toggle']
    .forEach(node);
node('news-ticker').value = 'AAPL';

const documentAttributes = {};
const localStorageValues = new Map();
const documentStub = {
    documentElement: {
        setAttribute: function (name, value) {
            documentAttributes[name] = value;
        }
    },
    getElementById: node,
    addEventListener: function () {}
};

const windowListeners = {};
const sandbox = {
    console: console,
    localStorage: {
        getItem: function (key) {
            return localStorageValues.has(key) ? localStorageValues.get(key) : null;
        },
        setItem: function (key, value) { localStorageValues.set(key, value); }
    },
    document: documentStub,
    window: {
        OOBIR_API_BASE: '',
        location: { origin: 'http://example.test' },
        matchMedia: function () {
            return { matches: false };
        },
        addEventListener: function (name, handler) {
            if (!windowListeners[name]) windowListeners[name] = [];
            windowListeners[name].push(handler);
        }
    },
    // Every request must be stubbed by the individual test.
    fetch: function () { return Promise.reject(new Error('unstubbed fetch')); }
};
vm.createContext(sandbox);
vm.runInContext(match[1], sandbox, { filename: 'news-timeline.html' });

const page = sandbox;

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

function flush() {
    return new Promise(function (resolve) { setImmediate(resolve); });
}

(async function main() {
    // The label thresholds are inclusive at the neutral edges.
    assert.strictEqual(evalPage('sentimentLabel(0.21)'), 'Bullish');
    assert.strictEqual(evalPage('sentimentLabel(0.2)'), 'Neutral');
    assert.strictEqual(evalPage('sentimentLabel(0)'), 'Neutral');
    assert.strictEqual(evalPage('sentimentLabel(-0.2)'), 'Neutral');
    assert.strictEqual(evalPage('sentimentLabel(-0.21)'), 'Bearish');

    // The lexicon averages matched word weights and rounds to four decimals.
    const positive = evalPage(
        'scoreSentiment("Apple beats estimates as stock surges to record high", "")'
    );
    assert.strictEqual(positive.label, 'Bullish');
    assert.strictEqual(positive.score, 0.5333);

    const negative = evalPage(
        'scoreSentiment("Shares plunge after lawsuit and weak guidance", "")'
    );
    assert.strictEqual(negative.label, 'Bearish');
    assert.strictEqual(negative.score, -0.6);

    const neutral = evalPage('scoreSentiment("Quarterly update", "")');
    assert.deepStrictEqual({ score: neutral.score, label: neutral.label },
        { score: 0, label: 'Neutral' });

    // A negator in the previous three tokens flips a matched weight. Curly
    // apostrophes are normalised before tokenising.
    const negated = evalPage('scoreSentiment("didn\'t miss", "")');
    assert.strictEqual(negated.score, 0.6);
    assert.strictEqual(negated.label, 'Bullish');
    const curly = evalPage('scoreSentiment("didn\u2019t miss", "")');
    assert.strictEqual(curly.score, 0.6);
    const noProfit = evalPage('scoreSentiment("No profit reported", "")');
    assert.strictEqual(noProfit.score, -0.4);
    assert.strictEqual(noProfit.label, 'Bearish');

    // Multi-word phrases add one extra weighted match.
    const calledOff = evalPage('scoreSentiment("company called off the merger", "")');
    assert.strictEqual(calledOff.score, -0.75);
    const fellApart = evalPage('scoreSentiment("the deal fell apart", "")');
    assert.strictEqual(fellApart.score, -0.55);

    // firstText trims the first non-empty string and ignores non-strings.
    assert.strictEqual(evalPage('firstText("  hi  ", "no")'), 'hi');
    assert.strictEqual(evalPage('firstText(1, "", null, "fallback")'), 'fallback');
    assert.strictEqual(evalPage('firstText()'), null);
    assert.strictEqual(evalPage('firstText("   ")'), null);

    // The date parser accepts ISO strings and Unix seconds, and rejects junk.
    assert.strictEqual(evalPage('parseNewsDate("")'), null);
    assert.strictEqual(evalPage('parseNewsDate(null)'), null);
    assert.strictEqual(evalPage('parseNewsDate("not-a-date")'), null);
    assert.strictEqual(
        evalPage('parseNewsDate(1704067200)').toISOString(),
        '2024-01-01T00:00:00.000Z'
    );
    assert.strictEqual(
        evalPage('parseNewsDate("2024-01-05T12:00:00Z")').toISOString(),
        '2024-01-05T12:00:00.000Z'
    );

    // Null and title-less payloads are dropped.
    assert.strictEqual(evalPage('normalizeArticle(null)'), null);
    assert.strictEqual(evalPage('normalizeArticle("title")'), null);
    assert.strictEqual(evalPage('normalizeArticle({summary: "no title"})'), null);

    // A flat payload keeps the known fields and the provided sentiment.
    const article = evalPage(`normalizeArticle({
        title: '  Apple beats  ',
        summary: 'Profits surge',
        link: 'https://example.test/a?x=1&y=2',
        publishedAt: 1704067200,
        source: 'Wire',
        sentimentScore: 0.42,
        sentimentLabel: 'Custom'
    })`);
    assert.strictEqual(article.title, 'Apple beats');
    assert.strictEqual(article.source, 'Wire');
    assert.strictEqual(article.summary, 'Profits surge');
    assert.strictEqual(article.link, 'https://example.test/a?x=1&y=2');
    assert.strictEqual(article.date.toISOString(), '2024-01-01T00:00:00.000Z');
    assert.strictEqual(article.sentimentScore, 0.42);
    assert.strictEqual(article.sentimentLabel, 'Custom');

    // A nested provider payload maps title, provider, summary, link, and date.
    const nested = evalPage(`normalizeArticle({
        content: {
            title: 'Nested headline',
            provider: {displayName: 'Provider X'},
            summary: 'Nested summary',
            description: 'ignored',
            canonicalUrl: {url: 'https://nested.test/a'},
            pubDate: '2024-01-02T00:00:00Z'
        }
    })`);
    assert.strictEqual(nested.title, 'Nested headline');
    assert.strictEqual(nested.source, 'Provider X');
    assert.strictEqual(nested.summary, 'Nested summary');
    assert.strictEqual(nested.link, 'https://nested.test/a');
    assert.strictEqual(nested.date.toISOString(), '2024-01-02T00:00:00.000Z');
    assert.strictEqual(nested.sentimentScore, 0);
    assert.strictEqual(nested.sentimentLabel, 'Neutral');

    // A string provider and headline fallback are also accepted.
    const stringProvider = evalPage(`normalizeArticle({
        headline: 'Headline only',
        content: {provider: 'String Source'}
    })`);
    assert.strictEqual(stringProvider.title, 'Headline only');
    assert.strictEqual(stringProvider.source, 'String Source');
    assert.strictEqual(stringProvider.summary, '');
    assert.strictEqual(stringProvider.link, null);
    assert.strictEqual(stringProvider.date, null);

    // Without a provided score the lexicon scores the title and summary.
    const derived = evalPage('normalizeArticle({title: "beats", summary: "surge"})');
    assert.strictEqual(derived.sentimentScore, 0.625);
    assert.strictEqual(derived.sentimentLabel, 'Bullish');

    // escapeHtml covers the markup and quote characters.
    assert.strictEqual(
        evalPage('escapeHtml(\'<&>"\')'),
        '&lt;&amp;&gt;&quot;'
    );
    assert.strictEqual(evalPage('escapeHtml("it\'s")'), 'it&#39;s');
    assert.strictEqual(evalPage('escapeHtml(null)'), '');

    // safeExternalUrl accepts only absolute http(s) links, trims outer
    // whitespace, and rejects missing, relative, or hostile schemes.
    assert.strictEqual(
        evalPage('safeExternalUrl("  https://example.test/a?x=1&y=2  ")'),
        'https://example.test/a?x=1&y=2'
    );
    assert.strictEqual(evalPage('safeExternalUrl("http://example.test")'), 'http://example.test');
    for (const unsafe of [
        '', '   ', null, undefined, 42,
        'javascript:alert(1)', 'JavaScript:alert(1)', 'data:text/html,<script>x</script>',
        'vbscript:msgbox(1)', 'file:///etc/passwd', 'ftp://example.test',
        '//example.test', '/relative', 'http://', 'https:///path',
        'java\nscript:alert(1)'
    ]) {
        assert.strictEqual(evalPage('safeExternalUrl(' + JSON.stringify(unsafe) + ')'), '');
    }

    const hostileArticle = evalPage(`normalizeArticle({
        title: 'Hostile link',
        link: 'javascript:alert(1)'
    })`);
    assert.strictEqual(hostileArticle.link, null);
    const missingLinkArticle = evalPage(`normalizeArticle({title: 'Missing link'})`);
    assert.strictEqual(missingLinkArticle.link, null);

    // The article renderer escapes titles, links, summaries, and metadata,
    // classes each sentiment, and links only safe http(s) URLs.
    evalPage(`newsItems = [
        {title: '<b>Good</b>', source: 'Wire & Co', summary: '<script>x</script>',
         link: 'https://x.test/?a=1&b=2', date: new Date('2024-01-05T12:00:00Z'),
         sentimentScore: 0.5, sentimentLabel: 'Bullish'},
        {title: 'Bad news', source: null, summary: '', link: null, date: null,
         sentimentScore: -0.5, sentimentLabel: 'Bearish'},
        {title: 'Flat news', source: 'S', summary: '', link: null,
         date: new Date('2024-01-06T12:00:00Z'), sentimentScore: 0,
         sentimentLabel: 'Neutral'},
        {title: 'Script scheme', source: 'S', summary: '', link: 'javascript:alert(1)',
         date: null, sentimentScore: 0, sentimentLabel: 'Neutral'},
        {title: 'Data scheme', source: 'S', summary: '',
         link: 'data:text/html,<script>alert(1)</script>',
         date: null, sentimentScore: 0, sentimentLabel: 'Neutral'},
        {title: 'Safe HTTP', source: 'S', summary: '', link: 'http://example.test/plain',
         date: null, sentimentScore: 0, sentimentLabel: 'Neutral'}
    ]`);
    page.renderArticles();
    const rendered = node('news-articles').innerHTML;
    assert.strictEqual((rendered.match(/class="news-article"/g) || []).length, 6);
    assert.strictEqual((rendered.match(/<a class="article-title"/g) || []).length, 2);
    assert.strictEqual((rendered.match(/target="_blank" rel="noopener noreferrer"/g) || []).length, 2);
    assert.strictEqual(rendered.indexOf('href="javascript:'), -1);
    assert.strictEqual(rendered.indexOf('href="data:'), -1);
    assert.strictEqual(rendered.indexOf('javascript:'), -1);
    assert.ok(rendered.indexOf('article-sentiment pos') !== -1);
    assert.ok(rendered.indexOf('article-sentiment neg') !== -1);
    assert.ok(rendered.indexOf('article-sentiment neu') !== -1);
    assert.ok(rendered.indexOf('&lt;b&gt;Good&lt;/b&gt;') !== -1);
    assert.ok(rendered.indexOf('&lt;script&gt;x&lt;/script&gt;') !== -1);
    assert.ok(rendered.indexOf('<script>') === -1);
    assert.ok(rendered.indexOf('https://x.test/?a=1&amp;b=2') !== -1);
    assert.ok(rendered.indexOf('http://example.test/plain') !== -1);
    assert.ok(rendered.indexOf('target="_blank" rel="noopener noreferrer"') !== -1);
    assert.ok(rendered.indexOf('Jan 5, 2024 · Wire &amp; Co') !== -1);
    assert.ok(rendered.indexOf('<span class="article-title">Bad news</span>') !== -1);
    assert.ok(rendered.indexOf('<span class="article-title">Script scheme</span>') !== -1);
    assert.ok(rendered.indexOf('<span class="article-title">Data scheme</span>') !== -1);

    // The article list is capped at ten rows and an empty list has its own state.
    evalPage(`newsItems = Array.from({length: 12}, function (_, i) {
        return {title: 'Article ' + i, source: null, summary: '', link: null,
                date: null, sentimentScore: 0, sentimentLabel: 'Neutral'};
    })`);
    page.renderArticles();
    assert.strictEqual(
        (node('news-articles').innerHTML.match(/class="news-article"/g) || []).length,
        10
    );
    evalPage('newsItems = []');
    page.renderArticles();
    assert.strictEqual(
        node('news-articles').innerHTML,
        '<div class="empty-state"><h2>No articles to display</h2></div>'
    );

    // A blank ticker makes no request.
    let requested = [];
    node('news-ticker').value = '   ';
    sandbox.fetch = function (url) {
        requested.push(url);
        return Promise.resolve(response({ articles: [] }));
    };
    await page.loadNews();
    assert.deepStrictEqual(requested, []);

    // Loading normalises the ticker, requests news and price history, and
    // reveals the content with a rendered article and chart.
    canvasCalls.length = 0;
    requested = [];
    node('news-ticker').value = ' aapl ';
    node('news-loading').style.display = '';
    node('news-content').style.display = 'none';
    node('news-empty').style.display = '';
    sandbox.fetch = function (url) {
        requested.push(url);
        if (url.indexOf('/api/news/') !== -1) {
            return Promise.resolve(response({
                articles: [{title: 'Beat', publishedAt: 1704067200, sentimentScore: 0.7}]
            }));
        }
        return Promise.resolve(response({
            data: [
                {Date: '2024-01-01', Close: 100},
                {Date: '2024-01-08', Close: 102}
            ]
        }));
    };
    await page.loadNews();
    assert.deepStrictEqual(requested, [
        'http://example.test/api/news/AAPL',
        'http://example.test/api/price-history/AAPL?days=90'
    ]);
    assert.strictEqual(evalPage('newsItems.length'), 1);
    assert.strictEqual(node('news-loading').style.display, 'none');
    assert.strictEqual(node('news-content').style.display, '');
    assert.strictEqual(node('news-empty').style.display, 'none');
    assert.ok(node('news-articles').innerHTML.indexOf('Beat') !== -1);
    assert.strictEqual(node('news-canvas').width, 1200);
    assert.strictEqual(node('news-canvas').height, 560);
    assert.ok(canvasCalls.some(function (call) { return call[0] === 'stroke'; }));

    // A bare news array and a bare price array are accepted, and invalid rows
    // are filtered out.
    requested = [];
    sandbox.fetch = function (url) {
        requested.push(url);
        if (url.indexOf('/api/news/') !== -1) {
            return Promise.resolve(response([
                null,
                {summary: 'no title'},
                {headline: 'From headline'},
                {title: 'Second story'}
            ]));
        }
        return Promise.resolve(response([
            {Date: '2024-01-01', Close: 100},
            {Date: '2024-01-02', Close: 101}
        ]));
    };
    await page.loadNews();
    assert.strictEqual(evalPage('newsItems.length'), 2);
    assert.ok(node('news-articles').innerHTML.indexOf('From headline') !== -1);

    // No articles is the empty state, not an error.
    node('news-loading').style.display = '';
    node('news-content').style.display = '';
    node('news-empty').style.display = 'none';
    sandbox.fetch = function () {
        return Promise.resolve(response({ articles: [] }));
    };
    await page.loadNews();
    assert.strictEqual(node('news-loading').style.display, 'none');
    assert.strictEqual(node('news-content').style.display, 'none');
    assert.strictEqual(node('news-empty').style.display, '');
    assert.strictEqual(evalPage('newsItems.length'), 0);

    // A non-2xx news response reports the ticker error and keeps content hidden.
    node('news-ticker').value = 'msft';
    node('news-loading').textContent = '';
    sandbox.fetch = function (url) {
        if (url.indexOf('/api/news/') !== -1) {
            return Promise.resolve(response(null, 503));
        }
        return Promise.resolve(response({ data: [] }));
    };
    await page.loadNews();
    assert.strictEqual(node('news-loading').textContent, 'Error loading news for MSFT');
    assert.strictEqual(node('news-content').style.display, 'none');

    // A rejected request shares the error state.
    sandbox.fetch = function () {
        return Promise.reject(new Error('down'));
    };
    node('news-ticker').value = 'tsla';
    await page.loadNews();
    assert.strictEqual(node('news-loading').textContent, 'Error loading news for TSLA');

    // An unavailable price series still renders the articles; the chart only
    // clears the canvas.
    canvasCalls.length = 0;
    node('news-ticker').value = 'spy';
    sandbox.fetch = function (url) {
        if (url.indexOf('/api/news/') !== -1) {
            return Promise.resolve(response({articles: [{title: 'Still here'}]}));
        }
        return Promise.resolve(response(null, 502));
    };
    await page.loadNews();
    assert.strictEqual(evalPage('priceHistory.length'), 0);
    assert.ok(node('news-articles').innerHTML.indexOf('Still here') !== -1);
    assert.deepStrictEqual(
        canvasCalls.map(function (call) { return call[0]; }),
        ['clearRect']
    );

    // The chart normalises the first close, draws a zero line, five grid
    // labels, and one bullish and one bearish weekly bar.
    canvasCalls.length = 0;
    node('news-canvas').offsetWidth = 600;
    node('news-canvas').offsetHeight = 280;
    evalPage(`priceHistory = [
        {Date: '2024-01-01', Close: 100},
        {Date: '2024-01-08', Close: 98},
        {Date: '2024-01-15', Close: 103}
    ]`);
    evalPage(`newsItems = [
        {date: new Date('2024-01-02T12:00:00Z'), sentimentScore: 0.5},
        {date: new Date('2024-01-03T12:00:00Z'), sentimentScore: -0.5},
        {date: new Date('2024-01-09T12:00:00Z'), sentimentScore: 0.1},
        {date: null, sentimentScore: 0.9}
    ]`);
    page.drawSentimentChart();
    assert.strictEqual(node('news-canvas').width, 1200);
    assert.strictEqual(node('news-canvas').height, 560);
    assert.strictEqual(
        canvasCalls.filter(function (call) { return call[0] === 'fillText'; }).length,
        5
    );
    assert.ok(canvasCalls.some(function (call) {
        return call[0] === 'setLineDash' && call[1].length === 2;
    }));
    const bars = canvasCalls.filter(function (call) { return call[0] === 'fillRect'; });
    assert.strictEqual(bars.length, 2);
    assert.ok(bars.some(function (call) { return call[1] === 'rgba(16,128,61,0.4)'; }));
    assert.ok(bars.some(function (call) { return call[1] === 'rgba(239,68,68,0.4)'; }));

    // An empty price series clears the canvas and stops before the axes.
    canvasCalls.length = 0;
    evalPage('priceHistory = []');
    page.drawSentimentChart();
    assert.deepStrictEqual(
        canvasCalls.map(function (call) { return call[0]; }),
        ['clearRect']
    );

    // The theme starts from the light preference and persists each toggle.
    assert.strictEqual(documentAttributes['data-theme'], 'light');
    assert.strictEqual(node('theme-toggle').textContent, '🌙');
    node('theme-toggle').listeners.click[0]();
    assert.strictEqual(documentAttributes['data-theme'], 'dark');
    assert.strictEqual(localStorageValues.get('oobir_theme'), 'dark');
    assert.strictEqual(node('theme-toggle').textContent, '☀️');
    node('theme-toggle').listeners.click[0]();
    assert.strictEqual(documentAttributes['data-theme'], 'light');
    assert.strictEqual(localStorageValues.get('oobir_theme'), 'light');

    // DOMContentLoaded reloads only when the ticker field already has a value.
    assert.strictEqual(windowListeners.DOMContentLoaded.length, 1);
    let domFetches = 0;
    sandbox.fetch = function () {
        domFetches++;
        return Promise.resolve(response({ articles: [], data: [] }));
    };
    node('news-ticker').value = '';
    windowListeners.DOMContentLoaded[0]();
    await flush();
    assert.strictEqual(domFetches, 0);
    node('news-ticker').value = 'msft';
    windowListeners.DOMContentLoaded[0]();
    await flush();
    assert.strictEqual(domFetches, 2);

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
                },
                addEventListener: function () {}
            }),
            fetch: function () { return new Promise(function () {}); }
        });
        vm.createContext(blocked);
        vm.runInContext(match[1], blocked, { filename: 'news-timeline.html' });
    }

    delete documentAttributes['data-theme'];
    bootBlockedTheme({ matchMedia: false });
    assert.strictEqual(documentAttributes['data-theme'], 'light');
    assert.strictEqual(node('theme-toggle').textContent, '🌙');
    const blockedNewsHandlers = node('theme-toggle').listeners.click;
    blockedNewsHandlers[blockedNewsHandlers.length - 1]();
    assert.strictEqual(documentAttributes['data-theme'], 'dark');
    assert.strictEqual(node('theme-toggle').textContent, '☀️');

    bootBlockedTheme({ prefersDark: true });
    assert.strictEqual(documentAttributes['data-theme'], 'dark');
    assert.strictEqual(node('theme-toggle').textContent, '☀️');

    process.stdout.write('news-timeline node tests passed\n');
})().catch(function (error) {
    console.error(error);
    process.exit(1);
});
"""


@unittest.skipUnless(
    shutil.which("node"), "node is required for news-timeline page tests"
)
class TestNewsTimelineBehaviour(unittest.TestCase):
    """Run the page script so its parsers, renderers, and loaders execute."""

    def test_news_timeline_keeps_its_inline_script(self):
        page_source = PAGE.read_text(encoding="utf-8")
        self.assertRegex(
            page_source,
            r"<script>\s*[\s\S]*?scoreSentiment[\s\S]*?</script>",
            "the page should keep its inline news-timeline script",
        )

    def test_inline_script_in_node(self):
        with tempfile.TemporaryDirectory() as tmp_dir:
            script = Path(tmp_dir) / "news_timeline_node_test.js"
            script.write_text(NODE_TEST, encoding="utf-8")
            env = dict(os.environ, TZ="UTC")
            result = subprocess.run(
                [shutil.which("node"), str(script), str(PAGE)],
                cwd=REPO_ROOT,
                capture_output=True,
                text=True,
                env=env,
                check=False,
            )

        self.assertEqual(
            result.returncode,
            0,
            "node news-timeline tests failed:\n"
            + (result.stdout or "")
            + (result.stderr or ""),
        )


if __name__ == "__main__":
    unittest.main()
