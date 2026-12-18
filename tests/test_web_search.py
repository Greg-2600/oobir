"""Execute the search page's inline script in Node.

``web/search.html`` owns the recent-ticker persistence, the search form and
button handlers, the "Surprise me" picker, the ``/`` keyboard shortcut, and the
theme toggle. The rest of the offline suite only checks the page markup, so
none of that browser logic ran. These tests unwrap the real inline script and
load it in a small deterministic DOM. They use no network, no browser, and no
live market data.
"""

import os
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
PAGE = REPO_ROOT / "web" / "search.html"

NODE_TEST = r"""
'use strict';

const fs = require('fs');
const vm = require('vm');
const assert = require('assert');

const html = fs.readFileSync(process.argv[2], 'utf8');
const match = html.match(/<script>\s*([\s\S]*?)\s*<\/script>/);
assert(match, 'search.html should contain an inline script');

// The page wraps its work in an IIFE. Unwrap it so the pure helpers can be
// called directly; all page state is still the real script's.
let source = match[1];
const open = source.indexOf('(function () {');
assert(open !== -1, 'search.html should keep its IIFE');
source = source.slice(0, open) + source.slice(open + '(function () {'.length);
const close = source.lastIndexOf('})();');
assert(close !== -1, 'search.html IIFE should be closed');
source = source.slice(0, close) + source.slice(close + '})();'.length);

const TAG_NAMES = {
    'search-form': 'FORM',
    'q': 'INPUT',
    'search-btn': 'BUTTON',
    'lucky-btn': 'BUTTON',
    'recent-wrap': 'DIV',
    'theme-toggle': 'BUTTON'
};

function decodeEntities(value) {
    return value
        .replace(/&lt;/g, '<')
        .replace(/&gt;/g, '>')
        .replace(/&quot;/g, '"')
        .replace(/&#39;/g, "'")
        .replace(/&amp;/g, '&');
}

function makeNode(id) {
    const attrs = {};
    const listeners = {};
    let innerHTML = '';
    const parsed = { html: null, chips: [] };

    const element = {
        id: id || '',
        tagName: TAG_NAMES[id] || '',
        textContent: '',
        value: '',
        style: {},
        dataset: {},
        focusCalls: 0,
        listeners: listeners,
        addEventListener: function (name, handler) {
            if (!listeners[name]) listeners[name] = [];
            listeners[name].push(handler);
        },
        focus: function () { this.focusCalls += 1; },
        getAttribute: function (name) {
            return Object.prototype.hasOwnProperty.call(attrs, name)
                ? attrs[name]
                : null;
        },
        setAttribute: function (name, value) {
            attrs[name] = String(value);
        },
        querySelectorAll: function (selector) {
            if (selector !== '.recent-chip[data-ticker]') return [];
            if (parsed.html === innerHTML) return parsed.chips;
            const chips = [];
            const pattern = /<button[^>]*data-ticker="([^"]*)"[^>]*>/g;
            let found;
            while ((found = pattern.exec(innerHTML)) !== null) {
                const chip = makeNode('');
                chip.tagName = 'BUTTON';
                chip.setAttribute('data-ticker', decodeEntities(found[1]));
                chips.push(chip);
            }
            parsed.html = innerHTML;
            parsed.chips = chips;
            return chips;
        }
    };
    Object.defineProperty(element, 'innerHTML', {
        get: function () { return innerHTML; },
        set: function (value) { innerHTML = String(value); }
    });
    return element;
}

function loadPage(options) {
    options = options || {};
    const nodes = new Map();
    const documentListeners = {};
    const storageValues = new Map(
        Object.entries(options.storage || {})
    );
    const documentElement = makeNode('html');
    const skipped = options.skip || [];

    function node(id) {
        if (!nodes.has(id)) nodes.set(id, makeNode(id));
        return nodes.get(id);
    }

    const documentStub = {
        documentElement: documentElement,
        activeElement: null,
        getElementById: function (id) {
            if (skipped.indexOf(id) !== -1) return null;
            return node(id);
        },
        addEventListener: function (name, handler) {
            if (!documentListeners[name]) documentListeners[name] = [];
            documentListeners[name].push(handler);
        }
    };

    const localStorage = {
        getItem: function (key) {
            if (options.throwingStorage) throw new Error('storage blocked');
            return storageValues.has(key) ? storageValues.get(key) : null;
        },
        setItem: function (key, value) {
            if (options.throwingStorage) throw new Error('storage blocked');
            storageValues.set(key, String(value));
        }
    };

    const math = Object.create(Math);
    math.random = typeof options.random === 'function'
        ? options.random
        : function () { return options.random || 0; };

    const location = { href: 'about:blank' };
    const sandbox = {
        console: console,
        Math: math,
        document: documentStub,
        localStorage: localStorage,
        window: {
            localStorage: localStorage,
            location: location,
            matchMedia: options.matchMedia === false ? undefined : function () {
                return { matches: Boolean(options.matchDark) };
            }
        }
    };
    vm.createContext(sandbox);
    vm.runInContext(source, sandbox, { filename: 'search.html' });

    return {
        sandbox: sandbox,
        math: math,
        location: location,
        storageValues: storageValues,
        document: documentStub,
        documentListeners: documentListeners,
        node: node,
        evalPage: function (code) {
            return vm.runInContext(code, sandbox);
        }
    };
}

function evalPage(page, code) {
    return page.evalPage(code);
}

function click(node) {
    assert(node.listeners.click && node.listeners.click.length,
        'expected a click listener');
    node.listeners.click[0]();
}

function submit(page, value) {
    let prevented = false;
    page.node('q').value = value;
    const listener = page.node('search-form').listeners.submit[0];
    listener({ preventDefault: function () { prevented = true; } });
    return prevented;
}

function keydown(page, key, activeElement) {
    let prevented = false;
    page.document.activeElement = activeElement;
    page.documentListeners.keydown[0]({
        key: key,
        preventDefault: function () { prevented = true; }
    });
    return prevented;
}

// ── Empty state, escaping, and stored-ticker parsing ───────────────────────

let page = loadPage();

assert.strictEqual(page.node('recent-wrap').innerHTML, '');
assert.strictEqual(
    page.document.documentElement.getAttribute('data-theme'),
    'light'
);
assert.strictEqual(page.node('theme-toggle').textContent, '🌙');
assert.strictEqual(page.storageValues.get('oobir_theme'), 'light');
assert.strictEqual(JSON.stringify(evalPage(page, 'getRecentTickers()')), '[]');

assert.strictEqual(
    evalPage(page, "escapeHtml('<&>\"')"),
    '&lt;&amp;&gt;&quot;'
);
assert.strictEqual(evalPage(page, 'escapeHtml("it\'s")'), 'it&#39;s');
assert.strictEqual(evalPage(page, 'escapeHtml(null)'), '');
assert.strictEqual(evalPage(page, 'escapeHtml(undefined)'), '');

page.storageValues.set('oobir_recent_tickers', 'not json');
assert.strictEqual(JSON.stringify(evalPage(page, 'getRecentTickers()')), '[]');

page.storageValues.set('oobir_recent_tickers', '"AAPL"');
assert.strictEqual(JSON.stringify(evalPage(page, 'getRecentTickers()')), '[]');

page.storageValues.set('oobir_recent_tickers', '{"ticker":"AAPL"}');
assert.strictEqual(JSON.stringify(evalPage(page, 'getRecentTickers()')), '[]');

page.storageValues.set(
    'oobir_recent_tickers',
    JSON.stringify(['AAPL', 'MSFT'])
);
assert.strictEqual(
    JSON.stringify(evalPage(page, 'getRecentTickers()')),
    '["AAPL","MSFT"]'
);

// Stored values are escaped in both the chip label and its data attribute.
page.storageValues.set(
    'oobir_recent_tickers',
    JSON.stringify(['<img src=x>', 'A"B'])
);
evalPage(page, 'renderRecentTickers()');
const riskyMarkup = page.node('recent-wrap').innerHTML;
assert.ok(riskyMarkup.indexOf('&lt;img src=x&gt;') !== -1, riskyMarkup);
assert.ok(riskyMarkup.indexOf('A&quot;B') !== -1, riskyMarkup);
assert.ok(riskyMarkup.indexOf('<img src=x>') === -1, riskyMarkup);

// Only the first eight stored tickers are rendered.
const manyTickers = [];
for (let i = 0; i < 10; i += 1) manyTickers.push('T' + i);
page.storageValues.set('oobir_recent_tickers', JSON.stringify(manyTickers));
evalPage(page, 'renderRecentTickers()');
assert.strictEqual(
    (page.node('recent-wrap').innerHTML.match(/class="recent-chip"/g) || []).length,
    8
);

// ── Recent-ticker persistence ──────────────────────────────────────────────

page.storageValues.set('oobir_recent_tickers', JSON.stringify(['AAPL']));
evalPage(page, "pushRecentTicker('aapl')");
assert.deepStrictEqual(
    JSON.parse(page.storageValues.get('oobir_recent_tickers')),
    ['AAPL']
);

evalPage(page, "pushRecentTicker('MSFT')");
assert.deepStrictEqual(
    JSON.parse(page.storageValues.get('oobir_recent_tickers')),
    ['MSFT', 'AAPL']
);

const beforeBlank = page.storageValues.get('oobir_recent_tickers');
evalPage(page, "pushRecentTicker('')");
evalPage(page, 'pushRecentTicker(null)');
assert.strictEqual(page.storageValues.get('oobir_recent_tickers'), beforeBlank);

page.storageValues.set(
    'oobir_recent_tickers',
    JSON.stringify(['T1', 'T2', 'T3', 'T4', 'T5', 'T6', 'T7', 'T8', 'T9', 'T10'])
);
evalPage(page, "pushRecentTicker('T11')");
const capped = JSON.parse(page.storageValues.get('oobir_recent_tickers'));
assert.strictEqual(capped.length, 10);
assert.strictEqual(capped[0], 'T11');
assert.strictEqual(capped[capped.length - 1], 'T9');

// ── Chip clicks and direct navigation ──────────────────────────────────────

page.storageValues.set(
    'oobir_recent_tickers',
    JSON.stringify(['AAPL', 'MSFT'])
);
evalPage(page, 'renderRecentTickers()');
const chips = page.node('recent-wrap').querySelectorAll(
    '.recent-chip[data-ticker]'
);
assert.strictEqual(chips.length, 2);
page.location.href = 'about:blank';
click(chips[1]);
assert.strictEqual(page.location.href, 'index.html?ticker=MSFT');
assert.deepStrictEqual(
    JSON.parse(page.storageValues.get('oobir_recent_tickers')),
    ['MSFT', 'AAPL']
);

// A chip with no ticker value is inert.
page.storageValues.set('oobir_recent_tickers', JSON.stringify(['']));
evalPage(page, 'renderRecentTickers()');
const emptyChip = page.node('recent-wrap').querySelectorAll(
    '.recent-chip[data-ticker]'
)[0];
page.location.href = 'about:blank';
click(emptyChip);
assert.strictEqual(page.location.href, 'about:blank');

// goToTicker ignores a blank value and URL-encodes the rest.
page.storageValues.set('oobir_recent_tickers', JSON.stringify([]));
page.location.href = 'about:blank';
evalPage(page, "goToTicker('')");
assert.strictEqual(page.location.href, 'about:blank');
evalPage(page, "goToTicker('a&b')");
assert.strictEqual(page.location.href, 'index.html?ticker=a%26b');
assert.deepStrictEqual(
    JSON.parse(page.storageValues.get('oobir_recent_tickers')),
    ['A&B']
);

// ── Form and button handlers ───────────────────────────────────────────────

page.storageValues.set('oobir_recent_tickers', JSON.stringify([]));
page.location.href = 'about:blank';
assert.strictEqual(submit(page, '  tsla  '), true);
assert.strictEqual(page.location.href, 'index.html?ticker=tsla');
assert.deepStrictEqual(
    JSON.parse(page.storageValues.get('oobir_recent_tickers')),
    ['TSLA']
);

const afterFirstSubmit = page.storageValues.get('oobir_recent_tickers');
page.location.href = 'about:blank';
assert.strictEqual(submit(page, '   '), true);
assert.strictEqual(page.location.href, 'about:blank');
assert.strictEqual(
    page.storageValues.get('oobir_recent_tickers'),
    afterFirstSubmit
);

page.node('q').value = ' nvda ';
page.location.href = 'about:blank';
click(page.node('search-btn'));
assert.strictEqual(page.location.href, 'index.html?ticker=nvda');
assert.strictEqual(
    JSON.parse(page.storageValues.get('oobir_recent_tickers'))[0],
    'NVDA'
);

page.node('q').value = '   ';
page.location.href = 'about:blank';
click(page.node('search-btn'));
assert.strictEqual(page.location.href, 'about:blank');

// ── Surprise me picks a deterministic sample ──────────────────────────────

page.math.random = function () { return 0; };
page.node('q').value = 'IGNORED';
page.location.href = 'about:blank';
click(page.node('lucky-btn'));
assert.strictEqual(page.location.href, 'index.html?ticker=AAPL');
assert.strictEqual(
    JSON.parse(page.storageValues.get('oobir_recent_tickers'))[0],
    'AAPL'
);

page.math.random = function () { return 0.999999; };
page.location.href = 'about:blank';
click(page.node('lucky-btn'));
assert.strictEqual(page.location.href, 'index.html?ticker=CVX');

// ── Slash focuses the search input unless a field already has focus ───────

page.node('q').focusCalls = 0;
assert.strictEqual(keydown(page, '/', null), true);
assert.strictEqual(page.node('q').focusCalls, 1);

assert.strictEqual(keydown(page, '/', page.node('q')), false);
assert.strictEqual(page.node('q').focusCalls, 1);

assert.strictEqual(keydown(page, '/', page.node('search-btn')), true);
assert.strictEqual(page.node('q').focusCalls, 2);

assert.strictEqual(keydown(page, 'a', page.node('search-btn')), false);
assert.strictEqual(page.node('q').focusCalls, 2);

// An element without a tag name behaves like no active element.
assert.strictEqual(keydown(page, '/', {}), true);
assert.strictEqual(page.node('q').focusCalls, 3);

// ── Theme preference, persistence, and toggling ───────────────────────────

assert.strictEqual(page.node('theme-toggle').textContent, '🌙');
click(page.node('theme-toggle'));
assert.strictEqual(
    page.document.documentElement.getAttribute('data-theme'),
    'dark'
);
assert.strictEqual(page.storageValues.get('oobir_theme'), 'dark');
assert.strictEqual(page.node('theme-toggle').textContent, '☀️');
click(page.node('theme-toggle'));
assert.strictEqual(
    page.document.documentElement.getAttribute('data-theme'),
    'light'
);
assert.strictEqual(page.storageValues.get('oobir_theme'), 'light');
assert.strictEqual(page.node('theme-toggle').textContent, '🌙');

// A stored preference wins over the OS preference.
const storedDark = loadPage({ storage: { oobir_theme: 'dark' } });
assert.strictEqual(
    storedDark.document.documentElement.getAttribute('data-theme'),
    'dark'
);
assert.strictEqual(storedDark.node('theme-toggle').textContent, '☀️');
assert.strictEqual(storedDark.storageValues.get('oobir_theme'), 'dark');

// With no stored value, the OS dark preference is used.
const mediaDark = loadPage({ matchDark: true });
assert.strictEqual(
    mediaDark.document.documentElement.getAttribute('data-theme'),
    'dark'
);
assert.strictEqual(mediaDark.node('theme-toggle').textContent, '☀️');
assert.strictEqual(mediaDark.storageValues.get('oobir_theme'), 'dark');

// The page still applies a theme when the toggle button is absent.
const noToggle = loadPage({ skip: ['theme-toggle'] });
assert.strictEqual(
    noToggle.document.documentElement.getAttribute('data-theme'),
    'light'
);
assert.strictEqual(noToggle.storageValues.get('oobir_theme'), 'light');

// Blocked storage and a missing matchMedia do not abort initialization,
// recent-ticker writes, theme toggling, or navigation.
const blocked = loadPage({ throwingStorage: true, matchMedia: false });
assert.strictEqual(
    blocked.document.documentElement.getAttribute('data-theme'),
    'light'
);
assert.strictEqual(blocked.node('theme-toggle').textContent, '🌙');
click(blocked.node('theme-toggle'));
assert.strictEqual(
    blocked.document.documentElement.getAttribute('data-theme'),
    'dark'
);
assert.strictEqual(blocked.node('theme-toggle').textContent, '☀️');
assert.strictEqual(JSON.stringify(evalPage(blocked, 'getRecentTickers()')), '[]');
blocked.location.href = 'about:blank';
assert.strictEqual(submit(blocked, ' msft '), true);
assert.strictEqual(blocked.location.href, 'index.html?ticker=msft');

// With storage blocked but matchMedia available, the OS preference still wins.
const blockedDark = loadPage({ throwingStorage: true, matchDark: true });
assert.strictEqual(
    blockedDark.document.documentElement.getAttribute('data-theme'),
    'dark'
);
assert.strictEqual(blockedDark.node('theme-toggle').textContent, '☀️');

// A missing recent-search container does not stop the form from working.
const noRecent = loadPage({ skip: ['recent-wrap'] });
assert.strictEqual(noRecent.documentListeners.keydown.length, 1);
noRecent.location.href = 'about:blank';
assert.strictEqual(submit(noRecent, ' msft '), true);
assert.strictEqual(noRecent.location.href, 'index.html?ticker=msft');

process.stdout.write('search node tests passed\n');
"""


@unittest.skipUnless(shutil.which("node"), "node is required for search tests")
class TestSearchBehaviour(unittest.TestCase):
    """Run the page script so its persistence and handlers execute."""

    def test_search_keeps_its_inline_script(self):
        page_source = PAGE.read_text(encoding="utf-8")
        self.assertRegex(
            page_source,
            r"<script>\s*[\s\S]*?goToTicker[\s\S]*?</script>",
            "the page should keep its inline search script",
        )

    def test_inline_script_in_node(self):
        with tempfile.TemporaryDirectory() as tmp_dir:
            script = Path(tmp_dir) / "search_node_test.js"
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
            "node search tests failed:\n"
            + (result.stdout or "")
            + (result.stderr or ""),
        )


if __name__ == "__main__":
    unittest.main()
