"""Execute the economic calendar page's inline script in Node.

``web/economic-calendar.html`` owns the date formatter, the future-event
filter, the impact filter, the macro-event renderer, the earnings loader, and
the theme toggle. The offline suite only checked the page markup, so none of
that logic ran. These tests extract the inline script, load it in a small
deterministic DOM with a fixed clock and stubbed fetch, and assert the rendered
output. They use no network, no browser, and no live market data.
"""

import os
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
PAGE = REPO_ROOT / "web" / "economic-calendar.html"

NODE_TEST = r"""
'use strict';

const fs = require('fs');
const vm = require('vm');
const assert = require('assert');

const html = fs.readFileSync(process.argv[2], 'utf8');
const match = html.match(/<script>\s*([\s\S]*?)\s*<\/script>/);
assert(match, 'economic-calendar.html should contain an inline script');

const nodes = new Map();
function makeNode(id) {
    return {
        id: id || '',
        innerHTML: '',
        textContent: '',
        value: '',
        style: {},
        dataset: {},
        listeners: {},
        classList: {
            _classes: new Set(),
            add: function (name) { this._classes.add(name); },
            remove: function (name) { this._classes.delete(name); },
            contains: function (name) { return this._classes.has(name); }
        },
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

['macro-events', 'impact-filters', 'earn-ticker', 'earnings-results',
 'theme-toggle'].forEach(node);
node('earnings-results').innerHTML =
    '<div class="ec-empty">Enter a ticker to see upcoming earnings dates</div>';

function makeChip(impact) {
    const chip = makeNode('');
    chip.dataset.impact = impact;
    chip.classList.add('filter-chip');
    if (impact === 'all') chip.classList.add('active');
    return chip;
}
const chips = ['all', 'high', 'medium', 'low'].map(makeChip);

const documentListeners = {};
const documentElement = { attributes: {} };
const localStorageValues = new Map();
const documentStub = {
    documentElement: {
        setAttribute: function (name, value) {
            documentElement.attributes[name] = value;
        }
    },
    getElementById: node,
    querySelectorAll: function (selector) {
        assert.strictEqual(selector, '.filter-chip');
        return chips;
    }
};

// Freeze "now" so the future-event filter and date labels stay deterministic.
const HostDate = Date;
class FakeDate extends HostDate {
    constructor(...args) {
        if (args.length === 0) super('2026-06-15T12:00:00');
        else super(...args);
    }
}

const sandbox = {
    AbortController: AbortController,
    console: console,
    Date: FakeDate,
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
        }
    },
    // Every request must be stubbed by the individual test.
    fetch: function () { return Promise.reject(new Error('unstubbed fetch')); }
};
vm.createContext(sandbox);
vm.runInContext(match[1], sandbox, { filename: 'economic-calendar.html' });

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

function defer() {
    let resolve;
    let reject;
    const promise = new Promise(function (res, rej) {
        resolve = res;
        reject = rej;
    });
    return { promise: promise, resolve: resolve, reject: reject };
}

function abortError() {
    const err = new Error('aborted');
    err.name = 'AbortError';
    return err;
}

function settle(rounds) {
    let ready = Promise.resolve();
    for (let i = 0; i < (rounds || 8); i += 1) {
        ready = ready.then(function () {
            return new Promise(function (resolve) { setImmediate(resolve); });
        });
    }
    return ready;
}

function dayHeader(name) {
    return '<div class="ec-day-header">' + name + '</div>';
}

(async function main() {
    // Date labels use the page's local-midnight parser, not a UTC instant.
    assert.strictEqual(evalPage('formatDate("2026-06-15")'), 'Mon, Jun 15');
    assert.strictEqual(evalPage('formatDate("2026-12-18")'), 'Fri, Dec 18');

    // Only today and later dates count as future; yesterday does not.
    assert.strictEqual(evalPage('isFuture("2026-06-16")'), true);
    assert.strictEqual(evalPage('isFuture("2026-06-15")'), true);
    assert.strictEqual(evalPage('isFuture("2026-06-13")'), false);

    // The initial render skips past events and groups the remaining ones by
    // day. On 15 June the first events are the 17 June retail sales and the
    // 18 June FOMC decision.
    let macro = node('macro-events').innerHTML;
    assert.ok(macro.indexOf(dayHeader('Wed, Jun 17')) !== -1);
    assert.ok(macro.indexOf('Retail Sales (MoM)') !== -1);
    assert.ok(macro.indexOf(dayHeader('Thu, Jun 18')) !== -1);
    assert.ok(macro.indexOf('FOMC Rate Decision') !== -1);
    assert.ok(macro.indexOf('Jun 5') === -1, 'past payrolls should be hidden');
    assert.ok(macro.indexOf('Jun 10') === -1, 'past CPI should be hidden');
    assert.ok(macro.indexOf('ec-impact high') !== -1);
    assert.ok(macro.indexOf('ec-impact medium') !== -1);

    // The high filter keeps only high-impact events; medium is dropped.
    page.renderMacroEvents('high');
    macro = node('macro-events').innerHTML;
    assert.ok(macro.indexOf('ec-impact high') !== -1);
    assert.ok(macro.indexOf('ec-impact medium') === -1);
    assert.ok(macro.indexOf('FOMC Rate Decision') !== -1);

    // The medium filter keeps only medium-impact events; high is dropped.
    page.renderMacroEvents('medium');
    macro = node('macro-events').innerHTML;
    assert.ok(macro.indexOf('ec-impact medium') !== -1);
    assert.ok(macro.indexOf('ec-impact high') === -1);
    assert.ok(macro.indexOf('ISM Manufacturing PMI') !== -1);
    assert.ok(macro.indexOf('Consumer Confidence') !== -1);

    // No events carry the low impact, so the empty state is rendered.
    page.renderMacroEvents('low');
    assert.strictEqual(
        node('macro-events').innerHTML,
        '<div class="ec-empty">No events match this filter</div>'
    );
    page.renderMacroEvents('unknown');
    assert.strictEqual(
        node('macro-events').innerHTML,
        '<div class="ec-empty">No events match this filter</div>'
    );

    // Impact chips move the active class and re-render through the listener.
    page.renderMacroEvents('all');
    node('impact-filters').listeners.click[0]({
        target: chips[2]
    });
    assert.ok(chips[0].classList.contains('active') === false);
    assert.ok(chips[2].classList.contains('active'));
    assert.ok(node('macro-events').innerHTML.indexOf('ec-impact medium') !== -1);
    assert.ok(node('macro-events').innerHTML.indexOf('ec-impact high') === -1);

    // A blank ticker does not issue a request or replace the placeholder.
    let requested = [];
    node('earn-ticker').value = '   ';
    sandbox.fetch = function (url) {
        requested.push(url);
        return Promise.resolve(response({}));
    };
    await page.loadEarnings();
    assert.deepStrictEqual(requested, []);
    assert.strictEqual(
        node('earnings-results').innerHTML,
        '<div class="ec-empty">Enter a ticker to see upcoming earnings dates</div>'
    );

    // Earnings rows use the date then "Earnings Date" then first-value
    // fallbacks, mark reported rows confirmed, and colour surprises.
    requested = [];
    node('earn-ticker').value = ' aapl ';
    sandbox.fetch = function (url) {
        requested.push(url);
        assert.ok(url.endsWith('/api/calendar/AAPL'), url);
        return Promise.resolve(response({
            earnings_dates: [
                {
                    date: '2026-07-15',
                    'EPS Estimate': 2.5,
                    'Reported EPS': 2.6,
                    'Surprise(%)': 1.25
                },
                {
                    'Earnings Date': '2026-07-16',
                    'EPS Estimate': '<2.0>',
                    'Surprise(%)': -0.5
                },
                {
                    future: '2026-07-17',
                    'Reported EPS': 1.1,
                    'Surprise(%)': 0
                },
                {
                    date: '2026-07-18',
                    'EPS Estimate': null,
                    'Reported EPS': null,
                    'Surprise(%)': null
                }
            ]
        }));
    };
    await page.loadEarnings();
    assert.deepStrictEqual(requested, ['http://example.test/api/calendar/AAPL']);
    const earnings = node('earnings-results').innerHTML;
    assert.ok(earnings.indexOf('<table class="earn-table">') !== -1);
    assert.strictEqual((earnings.match(/class="ticker-cell"/g) || []).length, 4);
    assert.ok(earnings.indexOf('Jul 15, 2026') !== -1);
    assert.ok(earnings.indexOf('Jul 16, 2026') !== -1);
    assert.ok(earnings.indexOf('Jul 17, 2026') !== -1);
    assert.ok(earnings.indexOf('Jul 18, 2026') !== -1);
    assert.ok(earnings.indexOf('Confirmed') !== -1);
    assert.ok(earnings.indexOf('Expected') !== -1);
    assert.ok(earnings.indexOf('&lt;2.0&gt;') !== -1);
    assert.ok(earnings.indexOf('+1.25%') !== -1);
    assert.ok(earnings.indexOf('-0.50%') !== -1);
    assert.ok(earnings.indexOf('0.00%') !== -1);
    assert.ok(earnings.indexOf('NaN') === -1);
    assert.ok(earnings.indexOf('—') !== -1);
    assert.ok(earnings.indexOf('var(--green)') !== -1);
    assert.ok(earnings.indexOf('var(--red)') !== -1);
    assert.ok(earnings.indexOf('var(--text-secondary)') !== -1);

    // An empty date list is distinct from a failed request.
    sandbox.fetch = function () {
        return Promise.resolve(response({ earnings_dates: [] }));
    };
    node('earn-ticker').value = 'msft';
    await page.loadEarnings();
    assert.strictEqual(
        node('earnings-results').innerHTML,
        '<div class="ec-empty">No upcoming earnings found for MSFT</div>'
    );

    // Missing payloads take the same empty path.
    sandbox.fetch = function () {
        return Promise.resolve(response({}));
    };
    await page.loadEarnings();
    assert.strictEqual(
        node('earnings-results').innerHTML,
        '<div class="ec-empty">No upcoming earnings found for MSFT</div>'
    );

    // Non-2xx responses render the failure state and escape the ticker.
    sandbox.fetch = function () {
        return Promise.resolve(response(null, 502));
    };
    node('earn-ticker').value = 'brk.b';
    await page.loadEarnings();
    assert.strictEqual(
        node('earnings-results').innerHTML,
        '<div class="ec-empty">Failed to load earnings for BRK.B</div>'
    );

    // A rejected fetch takes the same failure path.
    sandbox.fetch = function () {
        return Promise.reject(new Error('down'));
    };
    await page.loadEarnings();
    assert.ok(
        node('earnings-results').innerHTML.indexOf('Failed to load earnings') !== -1
    );

    // A later ticker wins, including a repeat click for the same symbol.
    // The earlier payload and its error must not replace the table, and an
    // abort must leave the loading state or the newer table alone.
    let slots = [];
    sandbox.fetch = function (url, init) {
        const slot = defer();
        slot.url = url;
        slot.signal = init && init.signal;
        slots.push(slot);
        return slot.promise;
    };
    node('earn-ticker').value = 'AAPL';
    let oldEarn = page.loadEarnings();
    node('earn-ticker').value = 'MSFT';
    let newEarn = page.loadEarnings();
    assert.strictEqual(slots.length, 2);
    assert.ok(slots[0].url.endsWith('/api/calendar/AAPL'), slots[0].url);
    assert.ok(slots[1].url.endsWith('/api/calendar/MSFT'), slots[1].url);
    assert.strictEqual(slots[0].signal.aborted, true);
    assert.strictEqual(slots[1].signal.aborted, false);
    slots[1].resolve(response({
        earnings_dates: [{ date: '2026-07-20', 'EPS Estimate': 1.5 }]
    }));
    await newEarn;
    let latestEarnings = node('earnings-results').innerHTML;
    assert.ok(latestEarnings.indexOf('MSFT') !== -1, latestEarnings);
    assert.ok(latestEarnings.indexOf('Jul 20, 2026') !== -1, latestEarnings);
    assert.strictEqual(latestEarnings.indexOf('AAPL'), -1, latestEarnings);
    slots[0].resolve(response({
        earnings_dates: [{ date: '2026-07-15', 'EPS Estimate': 9 }]
    }));
    await oldEarn;
    await settle();
    assert.strictEqual(node('earnings-results').innerHTML, latestEarnings);
    assert.strictEqual(node('earnings-results').innerHTML.indexOf('Jul 15, 2026'), -1);

    slots = [];
    node('earn-ticker').value = 'AAPL';
    const firstAapl = page.loadEarnings();
    const secondAapl = page.loadEarnings();
    assert.strictEqual(slots[0].signal.aborted, true);
    slots[1].resolve(response({
        earnings_dates: [{ date: '2026-08-01', 'EPS Estimate': 3 }]
    }));
    await secondAapl;
    latestEarnings = node('earnings-results').innerHTML;
    slots[0].resolve(response({
        earnings_dates: [{ date: '2026-07-01', 'EPS Estimate': 1 }]
    }));
    await firstAapl;
    await settle();
    assert.strictEqual(node('earnings-results').innerHTML, latestEarnings);
    assert.ok(latestEarnings.indexOf('Aug 1, 2026') !== -1, latestEarnings);
    assert.strictEqual(latestEarnings.indexOf('Jul 1, 2026'), -1, latestEarnings);

    slots = [];
    node('earn-ticker').value = 'AAPL';
    const staleError = page.loadEarnings();
    node('earn-ticker').value = 'MSFT';
    const freshEarn = page.loadEarnings();
    slots[1].resolve(response({
        earnings_dates: [{ date: '2026-07-20', 'EPS Estimate': 1.5 }]
    }));
    await freshEarn;
    const keptEarnings = node('earnings-results').innerHTML;
    slots[0].reject(new Error('down'));
    await staleError;
    await settle();
    assert.strictEqual(node('earnings-results').innerHTML, keptEarnings);
    assert.strictEqual(keptEarnings.indexOf('Failed to load earnings'), -1);
    assert.ok(keptEarnings.indexOf('MSFT') !== -1, keptEarnings);

    slots = [];
    sandbox.fetch = function (_url, init) {
        const slot = defer();
        slot.signal = init && init.signal;
        slots.push(slot);
        if (init && init.signal) {
            init.signal.addEventListener('abort', function () {
                slot.reject(abortError());
            });
        }
        return slot.promise;
    };
    node('earn-ticker').value = 'AAPL';
    const abortedEarn = page.loadEarnings();
    node('earn-ticker').value = 'MSFT';
    const liveEarn = page.loadEarnings();
    await settle();
    assert.strictEqual(
        node('earnings-results').innerHTML,
        '<div class="ec-loading">Loading...</div>'
    );
    slots[1].resolve(response({
        earnings_dates: [{ date: '2026-07-20', 'EPS Estimate': 1.5 }]
    }));
    await Promise.all([abortedEarn, liveEarn]);
    assert.ok(node('earnings-results').innerHTML.indexOf('MSFT') !== -1);
    assert.strictEqual(
        node('earnings-results').innerHTML.indexOf('Failed to load earnings'),
        -1
    );
    assert.strictEqual(slots[0].signal.aborted, true);

    node('earnings-results').innerHTML = '<div class="ec-loading">Loading...</div>';
    sandbox.fetch = function () {
        return Promise.reject(abortError());
    };
    node('earn-ticker').value = 'QQQ';
    await page.loadEarnings();
    assert.strictEqual(
        node('earnings-results').innerHTML,
        '<div class="ec-loading">Loading...</div>'
    );

    // Markup is escaped by the shared helper.
    assert.strictEqual(
        evalPage('escapeHtml(\'<&>"\')'),
        '&lt;&amp;&gt;&quot;'
    );
    assert.strictEqual(evalPage('escapeHtml("it\'s")'), 'it&#39;s');
    assert.strictEqual(evalPage('escapeHtml(null)'), '');

    // The theme starts from the light preference and persists each toggle.
    assert.strictEqual(documentElement.attributes['data-theme'], 'light');
    assert.strictEqual(node('theme-toggle').textContent, '🌙');
    node('theme-toggle').listeners.click[0]();
    assert.strictEqual(documentElement.attributes['data-theme'], 'dark');
    assert.strictEqual(localStorageValues.get('oobir_theme'), 'dark');
    assert.strictEqual(node('theme-toggle').textContent, '☀️');
    node('theme-toggle').listeners.click[0]();
    assert.strictEqual(documentElement.attributes['data-theme'], 'light');
    assert.strictEqual(localStorageValues.get('oobir_theme'), 'light');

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
        vm.runInContext(match[1], blocked, { filename: 'economic-calendar.html' });
    }

    delete documentElement.attributes['data-theme'];
    bootBlockedTheme({ matchMedia: false });
    assert.strictEqual(documentElement.attributes['data-theme'], 'light');
    assert.strictEqual(node('theme-toggle').textContent, '🌙');
    const blockedEconomicHandlers = node('theme-toggle').listeners.click;
    blockedEconomicHandlers[blockedEconomicHandlers.length - 1]();
    assert.strictEqual(documentElement.attributes['data-theme'], 'dark');
    assert.strictEqual(node('theme-toggle').textContent, '☀️');

    bootBlockedTheme({ prefersDark: true });
    assert.strictEqual(documentElement.attributes['data-theme'], 'dark');
    assert.strictEqual(node('theme-toggle').textContent, '☀️');

    process.stdout.write('economic calendar node tests passed\n');
})().catch(function (error) {
    console.error(error);
    process.exit(1);
});
"""


@unittest.skipUnless(
    shutil.which("node"), "node is required for economic calendar tests"
)
class TestEconomicCalendarBehaviour(unittest.TestCase):
    """Run the page script so its filters and renderers execute."""

    def test_economic_calendar_keeps_its_inline_script(self):
        page_source = PAGE.read_text(encoding="utf-8")
        self.assertRegex(
            page_source,
            r"<script>\s*[\s\S]*?renderMacroEvents[\s\S]*?</script>",
            "the page should keep its inline calendar script",
        )

    def test_inline_script_in_node(self):
        with tempfile.TemporaryDirectory() as tmp_dir:
            script = Path(tmp_dir) / "economic_calendar_node_test.js"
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
            "node economic calendar tests failed:\n"
            + (result.stdout or "")
            + (result.stderr or ""),
        )


if __name__ == "__main__":
    unittest.main()
