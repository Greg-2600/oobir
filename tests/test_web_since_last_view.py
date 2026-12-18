"""Execute the since-last-view and revisit-marker helpers in ``web/app.js``.

The since-last-view badge and the related-cards revisit marker were only
checked by the manual Selenium smoke tests. These tests run the real script in
Node with a small DOM, a fixed clock, and in-memory storage, so the snapshot
schema, relative-time wording, badge markup, storage fallbacks, revisit toggle,
and marker rendering are covered offline and deterministically. No browser or
network is required.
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

const NOW = Date.UTC(2026, 11, 12, 12, 0, 0);
const LAST_VIEW_KEY = 'oobir_last_view_snapshots';
const REVISIT_KEY = 'oobir_show_revisit_markers';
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

function assertSnapshot(actual, price, updatedAt, label) {
    assert.ok(actual, label + ': expected a snapshot');
    assert.strictEqual(actual.price, price, label + ': price');
    assert.strictEqual(actual.updatedAt, updatedAt, label + ': updatedAt');
}

function escapeText(value) {
    return String(value)
        .replace(/&/g, '&amp;')
        .replace(/</g, '&lt;')
        .replace(/>/g, '&gt;');
}

function makeElement(id) {
    const listeners = {};
    const element = {
        id: id,
        innerHTML: '',
        checked: false,
        value: '',
        style: {},
        children: [],
        dataset: {},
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
        setAttribute: function () {},
        getAttribute: function () { return null; },
        removeAttribute: function () {},
        focus: function () {},
        blur: function () {},
        remove: function () {},
        getBoundingClientRect: function () {
            return { left: 0, top: 0, width: 100, height: 100, right: 100, bottom: 100 };
        },
        getContext: function () { return {}; },
        _listeners: listeners
    };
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

function boot() {
    const local = {};
    const session = {};
    const elements = new Map();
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
        fetch: function () {
            return Promise.resolve({
                ok: true,
                status: 200,
                json: async function () { return {}; }
            });
        },
        localStorage: {
            getItem: function (key) {
                return Object.prototype.hasOwnProperty.call(local, key)
                    ? local[key]
                    : null;
            },
            setItem: function (key, value) { local[key] = String(value); },
            removeItem: function (key) { delete local[key]; }
        },
        sessionStorage: {
            getItem: function (key) {
                return Object.prototype.hasOwnProperty.call(session, key)
                    ? session[key]
                    : null;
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
    sandbox.requestAnimationFrame = function (callback) {
        return setTimeout(callback, 0);
    };
    sandbox.alert = function () {};

    vm.createContext(sandbox);
    vm.runInContext(source, sandbox, { filename: 'app.js' });
    return { page: sandbox, local: local, session: session, elements: elements };
}

// Relative-time labels clamp future timestamps and cover each unit boundary.
{
    const app = boot();
    assert.strictEqual(app.page.formatElapsedSince(0), 'recently');
    assert.strictEqual(app.page.formatElapsedSince(NOW - 30 * 1000), '1m ago');
    assert.strictEqual(app.page.formatElapsedSince(NOW - 5 * 60 * 1000), '5m ago');
    assert.strictEqual(app.page.formatElapsedSince(NOW - 59 * 60 * 1000), '59m ago');
    assert.strictEqual(app.page.formatElapsedSince(NOW - 60 * 60 * 1000), '1h ago');
    assert.strictEqual(app.page.formatElapsedSince(NOW - 5 * 60 * 60 * 1000), '5h ago');
    assert.strictEqual(app.page.formatElapsedSince(NOW - 24 * 60 * 60 * 1000), '1d ago');
    assert.strictEqual(app.page.formatElapsedSince(NOW - 3 * 24 * 60 * 60 * 1000), '3d ago');
    assert.strictEqual(app.page.formatElapsedSince(NOW + 60 * 1000), '1m ago');
    assert.strictEqual(app.page.formatElapsedSince(undefined), 'recently');
    assert.strictEqual(app.page.formatElapsedSince(NaN), 'recently');
    assert.strictEqual(app.page.formatElapsedSince(Infinity), 'recently');
    assert.strictEqual(app.page.formatElapsedSince(-Infinity), 'recently');
    assert.strictEqual(app.page.formatElapsedSince('not-a-timestamp'), 'recently');

    assert.strictEqual(app.page.formatSnapshotTimestamp(0), 'unknown time');
    assert.strictEqual(app.page.formatSnapshotTimestamp(null), 'unknown time');
    assert.strictEqual(app.page.formatSnapshotTimestamp(undefined), 'unknown time');
    assert.strictEqual(app.page.formatSnapshotTimestamp(NaN), 'unknown time');
    assert.strictEqual(app.page.formatSnapshotTimestamp(Infinity), 'unknown time');
    assert.strictEqual(app.page.formatSnapshotTimestamp(-Infinity), 'unknown time');
    assert.strictEqual(app.page.formatSnapshotTimestamp('not-a-timestamp'), 'unknown time');
    assert.strictEqual(app.page.formatSnapshotTimestamp(8.64e15 + 1), 'unknown time');
    assert.notStrictEqual(app.page.formatSnapshotTimestamp(NOW), 'unknown time');
}

// Snapshots use the normalized ticker, a numeric price, and the current time.
{
    const app = boot();
    app.page.persistLastViewSnapshot(' aapl ', '123.456');
    assertSnapshot(app.page.getLastViewSnapshot('aapl'), 123.456, NOW, 'normalized ticker');
    assert.deepStrictEqual(
        JSON.parse(app.local[LAST_VIEW_KEY]),
        { AAPL: { price: 123.456, updatedAt: NOW } }
    );
    assert.deepStrictEqual(
        JSON.parse(app.session[LAST_VIEW_KEY]),
        { AAPL: { price: 123.456, updatedAt: NOW } }
    );
    assert.strictEqual(app.page.getLastViewSnapshot(''), null);
    assert.strictEqual(app.page.getLastViewSnapshot('missing'), null);

    app.page.writeStoredObject(LAST_VIEW_KEY, {
        AAPL: { price: 0, updatedAt: NOW },
        MSFT: { price: 10, updatedAt: 0 },
        TSLA: { price: 10 },
        NVDA: null
    });
    ['AAPL', 'MSFT', 'TSLA', 'NVDA'].forEach(function (ticker) {
        assert.strictEqual(
            app.page.getLastViewSnapshot(ticker),
            null,
            ticker + ' should be rejected when price or time is missing'
        );
    });

    // A corrupt local entry falls back to session storage instead of throwing.
    app.local[LAST_VIEW_KEY] = '{not json';
    app.session[LAST_VIEW_KEY] = JSON.stringify({
        NVDA: { price: 5, updatedAt: NOW }
    });
    assertSnapshot(app.page.getLastViewSnapshot('nvda'), 5, NOW, 'session fallback');

    assert.strictEqual(app.page.readStoredFlag('missing-flag', true), true);
    app.local.broken = 'maybe';
    assert.strictEqual(app.page.readStoredFlag('broken', false), false);
}

// The first view renders the new badge and records the snapshot.
{
    const app = boot();
    const badge = app.page.document.getElementById('since-last-view');
    app.page.renderSinceLastViewBadge('msft', 100, '');
    assert.ok(badge.innerHTML.indexOf('First tracked view') !== -1);
    assert.ok(badge.innerHTML.indexOf('since-last-view-new') !== -1);
    assert.ok(badge.innerHTML.indexOf('Saved in your browser') !== -1);
    assert.deepStrictEqual(
        JSON.parse(app.local[LAST_VIEW_KEY]).MSFT,
        { price: 100, updatedAt: NOW }
    );

    // A higher price gives the up badge, delta, elapsed time, and old price.
    app.page.writeStoredObject(LAST_VIEW_KEY, {
        AAPL: { price: 100, updatedAt: NOW - 2 * 60 * 60 * 1000 }
    });
    app.page.renderSinceLastViewBadge('AAPL', 110, '');
    assert.ok(badge.innerHTML.indexOf('since-last-view-up') !== -1);
    assert.ok(badge.innerHTML.indexOf('\u25b2 10.00% since last view') !== -1);
    assert.ok(badge.innerHTML.indexOf('2h ago') !== -1);
    assert.ok(badge.innerHTML.indexOf('$100.00') !== -1);
    assert.deepStrictEqual(
        JSON.parse(app.local[LAST_VIEW_KEY]).AAPL,
        { price: 110, updatedAt: NOW }
    );

    // A lower price gives the down badge and the absolute delta.
    app.page.writeStoredObject(LAST_VIEW_KEY, {
        AAPL: { price: 200, updatedAt: NOW - 60 * 60 * 1000 }
    });
    app.page.renderSinceLastViewBadge('AAPL', 150, '');
    assert.ok(badge.innerHTML.indexOf('since-last-view-down') !== -1);
    assert.ok(badge.innerHTML.indexOf('\u25bc 25.00% since last view') !== -1);
    assert.ok(badge.innerHTML.indexOf('1h ago') !== -1);
}

// Missing or invalid prices clear the badge instead of rendering a stale one.
{
    const app = boot();
    const badge = app.page.document.getElementById('since-last-view');
    [
        ['', 100],
        ['AAPL', null],
        ['AAPL', 0],
        ['AAPL', NaN]
    ].forEach(function (entry) {
        badge.innerHTML = 'stale';
        app.page.renderSinceLastViewBadge(entry[0], entry[1], '');
        assert.strictEqual(badge.innerHTML, '');
    });
}

// Re-rendering with the same view token is a no-op, even when the price moved.
{
    const app = boot();
    const badge = app.page.document.getElementById('since-last-view');
    app.page.renderSinceLastViewBadge('TSLA', 100, 'view-1');
    badge.innerHTML = 'unchanged token sentinel';
    app.page.renderSinceLastViewBadge('TSLA', 200, 'view-1');
    assert.strictEqual(badge.innerHTML, 'unchanged token sentinel');
    assert.strictEqual(JSON.parse(app.local[LAST_VIEW_KEY]).TSLA.price, 100);

    app.page.renderSinceLastViewBadge('TSLA', 200, 'view-2');
    assert.ok(badge.innerHTML.indexOf('\u25b2 100.00% since last view') !== -1);
    assert.strictEqual(JSON.parse(app.local[LAST_VIEW_KEY]).TSLA.price, 200);
}

// The revisit marker follows the stored flag, and the toggle persists it.
{
    const app = boot();
    app.page.writeStoredObject(LAST_VIEW_KEY, {
        AAPL: { price: 100, updatedAt: NOW - 3 * 60 * 60 * 1000 }
    });
    assert.strictEqual(
        app.page.renderSeenMarker('AAPL'),
        '<span class="seen-marker">\u21ba Seen 3h ago</span>'
    );
    assert.strictEqual(app.page.renderSeenMarker('MSFT'), '');

    app.page.writeStoredFlag(REVISIT_KEY, false);
    assert.strictEqual(app.page.renderSeenMarker('AAPL'), '');
    assert.strictEqual(app.local[REVISIT_KEY], '0');
    assert.strictEqual(app.session[REVISIT_KEY], '0');

    const toggle = app.page.document.getElementById('revisit-marker-toggle');
    const status = app.page.document.getElementById('revisit-marker-toggle-status');
    app.page.updateRevisitMarkerToggleLabel(true);
    assert.strictEqual(status.textContent, 'On');
    app.page.updateRevisitMarkerToggleLabel(false);
    assert.strictEqual(status.textContent, 'Off');

    app.page.initializeRevisitMarkerToggle();
    assert.strictEqual(toggle.checked, false);
    assert.strictEqual(status.textContent, 'Off');

    const onChange = toggle._listeners.change[0];
    onChange({ target: { checked: true } });
    assert.strictEqual(app.local[REVISIT_KEY], '1');
    assert.strictEqual(app.session[REVISIT_KEY], '1');
    assert.strictEqual(status.textContent, 'On');
    assert.strictEqual(
        app.page.renderSeenMarker('AAPL'),
        '<span class="seen-marker">\u21ba Seen 3h ago</span>'
    );

    app.page.initializeRevisitMarkerToggle();
    assert.strictEqual(toggle.checked, true);
    assert.strictEqual(status.textContent, 'On');

    onChange({ target: { checked: false } });
    assert.strictEqual(app.local[REVISIT_KEY], '0');
    assert.strictEqual(status.textContent, 'Off');
    assert.strictEqual(app.page.renderSeenMarker('AAPL'), '');
}
"""


@unittest.skipUnless(shutil.which("node"), "node is required for app.js tests")
class TestSinceLastViewHelpers(unittest.TestCase):
    """Run app.js so the revisit and since-last-view UI logic executes offline."""

    def test_since_last_view_and_revisit_markers_in_node(self):
        with tempfile.TemporaryDirectory() as tmp_dir:
            script = Path(tmp_dir) / "app_since_last_view_node_test.js"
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
            "node app.js since-last-view tests failed:\n"
            + (result.stdout or "")
            + (result.stderr or ""),
        )


if __name__ == "__main__":
    unittest.main()
