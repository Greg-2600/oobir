"""Execute the ``web/app.js`` revisit-marker and compare-state storage helpers.

The revisit-marker flag, last-view snapshots, compare tickers, and saved compare
sets are stored as JSON or ``'0'``/``'1'`` flags in browser storage. These tests
run the real script in Node with a deterministic DOM and in-memory storage, so
defaults, local/session fallbacks, malformed stored JSON, the saved-set cap, and
storage round trips are covered offline. No browser or network is used.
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

const REVISIT_KEY = 'oobir_show_revisit_markers';
const LAST_VIEW_KEY = 'oobir_last_view_snapshots';
const COMPARE_KEY = 'oobir_compare_tickers';
const COMPARE_SETS_KEY = 'oobir_compare_sets';

function makeElement(id) {
    const attrs = {};
    const listeners = {};
    const element = {
        id: id || '',
        tagName: 'DIV',
        innerHTML: '',
        textContent: '',
        value: '',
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
        getContext: function () { return {}; }
    };
    element.classList = {
        add: function () {},
        remove: function () {},
        contains: function () { return false; },
        toggle: function () { return false; }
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
    const errors = {};

    const sandbox = {
        console: {
            log: function () {},
            warn: function () {},
            error: function () {}
        },
        setTimeout: setTimeout,
        clearTimeout: clearTimeout,
        setInterval: setInterval,
        clearInterval: clearInterval,
        AbortController: AbortController,
        URL: URL,
        URLSearchParams: URLSearchParams,
        fetch: function () {
            return Promise.resolve({
                ok: true,
                status: 200,
                json: async function () { return {}; }
            });
        },
        localStorage: {
            getItem: function (key) {
                if (errors.localGet) throw new Error('local read blocked');
                return Object.prototype.hasOwnProperty.call(local, key) ? local[key] : null;
            },
            setItem: function (key, value) {
                if (errors.localSet) throw new Error('local write blocked');
                local[key] = String(value);
            },
            removeItem: function (key) { delete local[key]; }
        },
        sessionStorage: {
            getItem: function (key) {
                if (errors.sessionGet) throw new Error('session read blocked');
                return Object.prototype.hasOwnProperty.call(session, key) ? session[key] : null;
            },
            setItem: function (key, value) {
                if (errors.sessionSet) throw new Error('session write blocked');
                session[key] = String(value);
            },
            removeItem: function (key) { delete session[key]; }
        },
        document: {
            readyState: 'complete',
            hidden: false,
            documentElement: makeElement('html'),
            body: makeElement('body'),
            activeElement: null,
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

    vm.createContext(sandbox);
    vm.runInContext(source, sandbox, { filename: 'app.js' });

    return { page: sandbox, local: local, session: session, errors: errors };
}

// Empty storage yields the documented defaults: revisit markers on, no last
// view snapshots, and no compare tickers.
{
    const app = boot();
    assert.strictEqual(app.page.isRevisitMarkersEnabled(), true);
    assert.deepStrictEqual(plain(app.page.getLastViewSnapshots()), {});
    assert.deepStrictEqual(plain(app.page.getCompareTickers()), []);
}

// The revisit-marker flag reads local storage first, falls back to session
// storage, ignores unrecognized values, and still defaults to enabled.
{
    assert.strictEqual(boot({ local: { [REVISIT_KEY]: '1' } }).page.isRevisitMarkersEnabled(), true);
    assert.strictEqual(boot({ local: { [REVISIT_KEY]: '0' } }).page.isRevisitMarkersEnabled(), false);
    assert.strictEqual(
        boot({ session: { [REVISIT_KEY]: '0' } }).page.isRevisitMarkersEnabled(),
        false
    );
    assert.strictEqual(
        boot({ local: { [REVISIT_KEY]: '0' }, session: { [REVISIT_KEY]: '1' } })
            .page.isRevisitMarkersEnabled(),
        false
    );
    assert.strictEqual(
        boot({ local: { [REVISIT_KEY]: 'maybe' }, session: { [REVISIT_KEY]: '0' } })
            .page.isRevisitMarkersEnabled(),
        false
    );
    assert.strictEqual(
        boot({ local: { [REVISIT_KEY]: '' }, session: { [REVISIT_KEY]: '1' } })
            .page.isRevisitMarkersEnabled(),
        true
    );
    assert.strictEqual(
        boot({ local: { [REVISIT_KEY]: 'maybe' } }).page.isRevisitMarkersEnabled(),
        true
    );
    {
        const app = boot();
        app.errors.localGet = true;
        assert.strictEqual(app.page.isRevisitMarkersEnabled(), true);
    }
    {
        const app = boot({ session: { [REVISIT_KEY]: '0' } });
        app.errors.localGet = true;
        assert.strictEqual(app.page.isRevisitMarkersEnabled(), false);
    }
}

// Enabling and disabling revisit markers writes a flag round trip to both
// storages that isRevisitMarkersEnabled reads back.
{
    const app = boot();
    app.page.setRevisitMarkersEnabled(false);
    assert.strictEqual(app.local[REVISIT_KEY], '0');
    assert.strictEqual(app.session[REVISIT_KEY], '0');
    assert.strictEqual(app.page.isRevisitMarkersEnabled(), false);

    app.page.setRevisitMarkersEnabled(true);
    assert.strictEqual(app.local[REVISIT_KEY], '1');
    assert.strictEqual(app.session[REVISIT_KEY], '1');
    assert.strictEqual(app.page.isRevisitMarkersEnabled(), true);
}

// Last-view snapshots come from local storage when it holds an object, fall
// back to session storage for missing, malformed, or non-object local values,
// and return an empty object when neither side is usable.
{
    const snapshots = { AAPL: { price: 100, updatedAt: 1234 } };
    assert.deepStrictEqual(
        plain(boot({ local: { [LAST_VIEW_KEY]: JSON.stringify(snapshots) } })
            .page.getLastViewSnapshots()),
        snapshots
    );
    assert.deepStrictEqual(
        plain(boot({
            local: { [LAST_VIEW_KEY]: '{not json' },
            session: { [LAST_VIEW_KEY]: JSON.stringify(snapshots) }
        }).page.getLastViewSnapshots()),
        snapshots
    );
    assert.deepStrictEqual(
        plain(boot({
            local: { [LAST_VIEW_KEY]: '[1,2]' },
            session: { [LAST_VIEW_KEY]: JSON.stringify(snapshots) }
        }).page.getLastViewSnapshots()),
        snapshots
    );
    assert.deepStrictEqual(
        plain(boot({
            local: { [LAST_VIEW_KEY]: 'null' },
            session: { [LAST_VIEW_KEY]: JSON.stringify(snapshots) }
        }).page.getLastViewSnapshots()),
        snapshots
    );
    assert.deepStrictEqual(
        plain(boot({
            local: { [LAST_VIEW_KEY]: '"text"' },
            session: { [LAST_VIEW_KEY]: JSON.stringify(snapshots) }
        }).page.getLastViewSnapshots()),
        snapshots
    );
    assert.deepStrictEqual(
        plain(boot({ local: { [LAST_VIEW_KEY]: '{not json' } }).page.getLastViewSnapshots()),
        {}
    );
    assert.deepStrictEqual(
        plain(boot({
            local: { [LAST_VIEW_KEY]: '[1,2]' },
            session: { [LAST_VIEW_KEY]: 'false' }
        }).page.getLastViewSnapshots()),
        {}
    );
    {
        const app = boot();
        app.errors.localGet = true;
        app.errors.sessionGet = true;
        assert.deepStrictEqual(plain(app.page.getLastViewSnapshots()), {});
    }
}

// Compare tickers come from local storage when it holds an array, fall back to
// session storage for missing, malformed, or non-array local values, and round
// trip through saveCompareTickers.
{
    assert.deepStrictEqual(
        plain(boot({ local: { [COMPARE_KEY]: JSON.stringify(['AAPL', 'MSFT']) } })
            .page.getCompareTickers()),
        ['AAPL', 'MSFT']
    );
    assert.deepStrictEqual(
        plain(boot({
            local: { [COMPARE_KEY]: '{not json' },
            session: { [COMPARE_KEY]: JSON.stringify(['NVDA']) }
        }).page.getCompareTickers()),
        ['NVDA']
    );
    assert.deepStrictEqual(
        plain(boot({
            local: { [COMPARE_KEY]: '{"AAPL":1}' },
            session: { [COMPARE_KEY]: JSON.stringify(['KO']) }
        }).page.getCompareTickers()),
        ['KO']
    );
    assert.deepStrictEqual(
        plain(boot({ local: { [COMPARE_KEY]: '{not json' } }).page.getCompareTickers()),
        []
    );
    assert.deepStrictEqual(
        plain(boot({
            local: { [COMPARE_KEY]: '{}' },
            session: { [COMPARE_KEY]: '"AAPL"' }
        }).page.getCompareTickers()),
        []
    );
    {
        const app = boot();
        app.errors.localGet = true;
        app.errors.sessionGet = true;
        assert.deepStrictEqual(plain(app.page.getCompareTickers()), []);
    }

    const app = boot();
    app.page.saveCompareTickers(['aapl', 'MSFT']);
    assert.deepStrictEqual(plain(app.page.getCompareTickers()), ['aapl', 'MSFT']);
    assert.deepStrictEqual(
        plain(boot({ local: { [COMPARE_KEY]: app.local[COMPARE_KEY] } })
            .page.getCompareTickers()),
        ['aapl', 'MSFT']
    );
}

// saveCompareSets writes at most twelve sets to both storages without mutating
// or normalizing them, round trips through fresh storage, and keeps saving to
// session storage when local storage is unavailable.
{
    const sets = [];
    for (let index = 0; index < 14; index += 1) {
        sets.push({
            name: 'Set ' + index,
            tickers: ['T' + index + 'A', 'T' + index + 'B'],
            updatedAt: index
        });
    }

    const app = boot();
    app.page.saveCompareSets(sets);
    assert.deepStrictEqual(JSON.parse(app.local[COMPARE_SETS_KEY]), sets.slice(0, 12));
    assert.deepStrictEqual(JSON.parse(app.session[COMPARE_SETS_KEY]), sets.slice(0, 12));
    assert.strictEqual(sets.length, 14);

    const reloaded = boot({ local: { [COMPARE_SETS_KEY]: app.local[COMPARE_SETS_KEY] } });
    assert.deepStrictEqual(JSON.parse(reloaded.local[COMPARE_SETS_KEY]), sets.slice(0, 12));
    assert.strictEqual(reloaded.page.getCompareSets().length, 12);

    const withDangerousName = [
        { name: ' A & B ', tickers: ['aapl', 'MSFT'], updatedAt: 10 }
    ];
    const raw = boot();
    raw.page.saveCompareSets(withDangerousName);
    assert.deepStrictEqual(JSON.parse(raw.local[COMPARE_SETS_KEY]), withDangerousName);

    const empty = boot();
    empty.page.saveCompareSets([]);
    assert.strictEqual(empty.local[COMPARE_SETS_KEY], '[]');
    assert.strictEqual(empty.session[COMPARE_SETS_KEY], '[]');

    const localBlocked = boot();
    localBlocked.errors.localSet = true;
    localBlocked.page.saveCompareSets(sets);
    assert.strictEqual(localBlocked.local[COMPARE_SETS_KEY], undefined);
    assert.deepStrictEqual(
        JSON.parse(localBlocked.session[COMPARE_SETS_KEY]),
        sets.slice(0, 12)
    );

    const bothBlocked = boot();
    bothBlocked.errors.localSet = true;
    bothBlocked.errors.sessionSet = true;
    bothBlocked.page.saveCompareSets(sets);
    assert.strictEqual(bothBlocked.local[COMPARE_SETS_KEY], undefined);
    assert.strictEqual(bothBlocked.session[COMPARE_SETS_KEY], undefined);
}
"""


@unittest.skipUnless(shutil.which("node"), "node is required for app.js tests")
class TestAppStateStorageHelpers(unittest.TestCase):
    """Run app.js so revisit-marker and compare-state storage executes offline."""

    def test_state_storage_helpers_in_node(self):
        with tempfile.TemporaryDirectory() as tmp_dir:
            script = Path(tmp_dir) / "app_state_storage_node_test.js"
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
            "node app.js state storage tests failed:\n"
            + (result.stdout or "")
            + (result.stderr or ""),
        )


if __name__ == "__main__":
    unittest.main()
