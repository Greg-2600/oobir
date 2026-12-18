"""Execute the ``web/app.js`` deferred section loaders and load sessions in Node.

The stock results page registers section loaders, starts them when each
section scrolls near the viewport, and falls back to loading everything when
``IntersectionObserver`` is unavailable. These tests run the real script in
Node with deterministic DOM and observer stubs, so registration, one-shot
triggering, error reporting, observer cleanup, reset behavior, and the
new-load-session abort guard are covered offline. No browser or network is
used.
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

function makeElement(id) {
    const attrs = {};
    const element = {
        id: id || '',
        tagName: 'DIV',
        innerHTML: '',
        textContent: '',
        value: '',
        style: {},
        dataset: {},
        className: '',
        classList: {
            add: function () {},
            remove: function () {},
            contains: function () { return false; },
            toggle: function () {}
        },
        addEventListener: function () {},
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
        remove: function () {},
        getBoundingClientRect: function () {
            return { left: 0, top: 0, width: 100, height: 100, right: 100, bottom: 100 };
        },
        getContext: function () { return {}; }
    };
    return element;
}

function flush() {
    return new Promise(function (resolve) { setImmediate(resolve); });
}

function boot(options) {
    options = options || {};
    const elements = new Map((options.elementIds || []).map(function (id) {
        return [id, makeElement(id)];
    }));
    const errors = [];
    const observers = [];

    const sandbox = {
        console: {
            log: console.log,
            warn: console.warn,
            error: function () { errors.push(Array.from(arguments)); }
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
            getItem: function () { return null; },
            setItem: function () {},
            removeItem: function () {}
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
            activeElement: null,
            getElementById: function (id) {
                if (elements.has(id)) return elements.get(id);
                if (String(id).indexOf('section-') === 0) return null;
                const element = makeElement(id);
                elements.set(id, element);
                return element;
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
    sandbox.window.scrollY = 0;
    sandbox.window.innerWidth = 1200;
    sandbox.window.innerHeight = 800;

    if (options.observer !== false) {
        sandbox.IntersectionObserver = class {
            constructor(callback, observerOptions) {
                this.callback = callback;
                this.options = observerOptions;
                this.observed = [];
                this.unobserved = [];
                this.disconnectCount = 0;
                observers.push(this);
            }

            observe(target) { this.observed.push(target); }
            unobserve(target) { this.unobserved.push(target); }
            disconnect() { this.disconnectCount += 1; }
            emit(entries) { this.callback(entries); }
        };
    }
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
    return { page: sandbox, errors: errors, observers: observers };
}

async function run() {
    // Registration ignores empty ids and non-function loaders, and a later
    // registration for the same section replaces the earlier loader.
    {
        const app = boot();
        app.page.registerDeferredSectionLoader('', function () {});
        app.page.registerDeferredSectionLoader('section-a', null);
        app.page.registerDeferredSectionLoader('section-a', 'not-a-function');
        app.page.triggerDeferredSectionLoader('section-a');
        await flush();
        assert.strictEqual(app.errors.length, 0);

        let firstCalls = 0;
        let secondCalls = 0;
        app.page.registerDeferredSectionLoader('section-a', function () { firstCalls += 1; });
        app.page.registerDeferredSectionLoader('section-a', function () { secondCalls += 1; });
        app.page.triggerDeferredSectionLoader('section-a');
        await flush();
        assert.strictEqual(firstCalls, 0);
        assert.strictEqual(secondCalls, 1);
    }

    // Triggering is asynchronous, one-shot, and safe for unknown sections.
    {
        const app = boot();
        let calls = 0;
        app.page.registerDeferredSectionLoader('section-news', function () {
            calls += 1;
            return Promise.resolve('done');
        });
        app.page.triggerDeferredSectionLoader('missing-section');
        app.page.triggerDeferredSectionLoader('section-news');
        assert.strictEqual(calls, 0, 'loader must be scheduled on a microtask');
        app.page.triggerDeferredSectionLoader('section-news');
        await flush();
        assert.strictEqual(calls, 1);
        app.page.triggerDeferredSectionLoader('section-news');
        await flush();
        assert.strictEqual(calls, 1);
        assert.strictEqual(app.errors.length, 0);
    }

    // Loader failures are reported with the section id and do not reject.
    {
        const app = boot();
        const failure = new Error('section request failed');
        app.page.registerDeferredSectionLoader('section-options', function () {
            return Promise.reject(failure);
        });
        app.page.triggerDeferredSectionLoader('section-options');
        await flush();
        assert.strictEqual(app.errors.length, 1);
        assert.strictEqual(
            app.errors[0][0],
            'Deferred section load failed for section-options:'
        );
        assert.strictEqual(app.errors[0][1], failure);

        let syncCalls = 0;
        app.page.registerDeferredSectionLoader('section-sync', function () {
            syncCalls += 1;
            throw new Error('sync failure');
        });
        app.page.triggerDeferredSectionLoader('section-sync');
        await flush();
        assert.strictEqual(syncCalls, 1);
        assert.strictEqual(app.errors.length, 2);
        assert.strictEqual(
            app.errors[1][0],
            'Deferred section load failed for section-sync:'
        );
    }

    // Observer mode observes only existing sections and triggers intersecting
    // ones once. Non-intersecting entries and blank ids are ignored.
    {
        const app = boot({
            elementIds: ['section-news', 'section-options', 'section-related-stocks'],
            observer: true
        });
        let newsCalls = 0;
        let optionCalls = 0;
        let missingCalls = 0;
        app.page.registerDeferredSectionLoader('section-news', function () {
            newsCalls += 1;
        });
        app.page.registerDeferredSectionLoader('section-options', function () {
            optionCalls += 1;
        });
        app.page.registerDeferredSectionLoader('section-missing', function () {
            missingCalls += 1;
        });
        app.page.initializeDeferredSectionLoading();

        assert.strictEqual(app.observers.length, 1);
        const observer = app.observers[0];
        assert.strictEqual(observer.options.rootMargin, '220px 0px 220px 0px');
        assert.strictEqual(observer.options.threshold, 0.01);
        assert.deepStrictEqual(
            observer.observed.map(function (target) { return target.id; }),
            ['section-news', 'section-options']
        );

        observer.emit([
            { isIntersecting: false, target: app.page.document.getElementById('section-news') },
            { isIntersecting: true, target: { id: '' } },
            { isIntersecting: true, target: app.page.document.getElementById('section-missing') }
        ]);
        await flush();
        assert.strictEqual(newsCalls, 0);
        assert.strictEqual(optionCalls, 0);
        assert.strictEqual(missingCalls, 0);

        observer.emit([
            { isIntersecting: true, target: app.page.document.getElementById('section-news') },
            { isIntersecting: false, target: app.page.document.getElementById('section-options') }
        ]);
        await flush();
        assert.strictEqual(newsCalls, 1);
        assert.strictEqual(optionCalls, 0);
        assert.strictEqual(missingCalls, 0);
        assert.strictEqual(observer.unobserved.length, 1);
        assert.strictEqual(observer.unobserved[0].id, 'section-news');

        // A section triggered directly also stops being observed.
        app.page.triggerDeferredSectionLoader('section-options');
        await flush();
        assert.strictEqual(optionCalls, 1);
        assert.strictEqual(observer.unobserved.length, 2);
        assert.strictEqual(observer.unobserved[1].id, 'section-options');

        // Reinitializing disconnects the previous observer and observes the
        // remaining registered section with a fresh observer.
        let relatedCalls = 0;
        app.page.registerDeferredSectionLoader('section-related-stocks', function () {
            relatedCalls += 1;
        });
        app.page.initializeDeferredSectionLoading();
        assert.strictEqual(observer.disconnectCount, 1);
        assert.strictEqual(app.observers.length, 2);
        const replacement = app.observers[1];
        assert.deepStrictEqual(
            replacement.observed.map(function (target) { return target.id; }),
            ['section-related-stocks']
        );
        assert.deepStrictEqual(
            replacement.observed[0],
            app.page.document.getElementById('section-related-stocks')
        );
        replacement.emit([
            { isIntersecting: true, target: app.page.document.getElementById('section-related-stocks') }
        ]);
        await flush();
        assert.strictEqual(relatedCalls, 1);
    }

    // Without IntersectionObserver every registered loader is started at once.
    {
        const app = boot({ observer: false });
        const order = [];
        app.page.registerDeferredSectionLoader('section-a', function () { order.push('a'); });
        app.page.registerDeferredSectionLoader('section-b', function () { order.push('b'); });
        app.page.initializeDeferredSectionLoading();
        assert.deepStrictEqual(order, []);
        await flush();
        assert.deepStrictEqual(order, ['a', 'b']);
        app.page.triggerDeferredSectionLoader('section-a');
        await flush();
        assert.deepStrictEqual(order, ['a', 'b']);
    }

    // Initializing with no loaders disconnects an old observer and creates none.
    {
        const app = boot({ elementIds: ['section-news'], observer: true });
        app.page.registerDeferredSectionLoader('section-news', function () {});
        app.page.initializeDeferredSectionLoading();
        assert.strictEqual(app.observers.length, 1);
        app.page.triggerDeferredSectionLoader('section-news');
        await flush();
        app.page.initializeDeferredSectionLoading();
        assert.strictEqual(app.observers[0].disconnectCount, 1);
        assert.strictEqual(app.observers.length, 1);
    }

    // Reset clears pending loaders and disconnects the active observer.
    {
        const app = boot({ elementIds: ['section-news'], observer: true });
        let calls = 0;
        app.page.registerDeferredSectionLoader('section-news', function () { calls += 1; });
        app.page.initializeDeferredSectionLoading();
        const observer = app.observers[0];
        app.page.resetDeferredSectionLoaders();
        assert.strictEqual(observer.disconnectCount, 1);
        app.page.triggerDeferredSectionLoader('section-news');
        await flush();
        assert.strictEqual(calls, 0);
        app.page.initializeDeferredSectionLoading();
        assert.strictEqual(app.observers.length, 1, 'reset should leave no loaders');
    }

    // beginNewLoadSession aborts the previous controller and returns a fresh
    // signal; an abort error from an old controller is ignored.
    {
        const app = boot();
        const first = app.page.beginNewLoadSession();
        assert.strictEqual(first.aborted, false);
        const second = app.page.beginNewLoadSession();
        assert.strictEqual(first.aborted, true);
        assert.strictEqual(second.aborted, false);
        const third = app.page.beginNewLoadSession();
        assert.strictEqual(second.aborted, true);
        assert.strictEqual(third.aborted, false);

        vm.runInContext(
            'activeLoadController = { abort: function () { throw new Error("abort failed"); } };',
            app.page
        );
        const fourth = app.page.beginNewLoadSession();
        assert.strictEqual(fourth.aborted, false);
        assert.strictEqual(fourth instanceof AbortSignal, true);
    }

    console.log('app.js deferred section loader tests passed');
}

run().catch(function (err) {
    console.error(err && err.stack ? err.stack : err);
    process.exit(1);
});
"""


@unittest.skipUnless(shutil.which("node"), "node is required for app.js tests")
class TestAppDeferredSectionLoaders(unittest.TestCase):
    """Run the real app.js deferred loader and load-session code in Node."""

    def test_deferred_section_loaders_in_node(self):
        with tempfile.TemporaryDirectory() as tmp_dir:
            script = Path(tmp_dir) / "app_deferred_loaders_node_test.js"
            script.write_text(NODE_TEST, encoding="utf-8")
            result = subprocess.run(
                [shutil.which("node") or "node", str(script), str(APP_JS)],
                cwd=REPO_ROOT,
                capture_output=True,
                text=True,
                check=False,
            )

        self.assertEqual(
            result.returncode,
            0,
            "node app.js deferred loader tests failed:\n"
            + (result.stdout or "")
            + (result.stderr or ""),
        )


if __name__ == "__main__":
    unittest.main()
