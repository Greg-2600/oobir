"""Execute the ``web/app.js`` results section navigation in Node.

The stock results page wires its section chips to deferred section loaders,
scrolling, active-chip state, and an ``IntersectionObserver`` that follows the
visible results section. These tests run the real script in Node with a
deterministic DOM and observer stubs, so chip clicks, loader triggering, the
scroll offset, active state, and intersection updates are covered offline. No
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

function makeElement(id, options) {
    options = options || {};
    const attrs = Object.assign({}, options.attrs || {});
    const classes = new Set(options.classes || []);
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
            const rect = options.rect || {};
            return {
                left: rect.left || 0,
                top: rect.top || 0,
                width: rect.width || 100,
                height: rect.height || 100,
                right: rect.right || 100,
                bottom: rect.bottom || 100
            };
        },
        getContext: function () { return {}; },
        click: function () {
            const handlers = listeners.click || [];
            handlers.forEach(function (handler) {
                handler({
                    currentTarget: element,
                    target: element,
                    preventDefault: function () {},
                    stopPropagation: function () {}
                });
            });
        },
        _classes: classes
    };

    element.classList = {
        add: function (name) { classes.add(name); },
        remove: function (name) { classes.delete(name); },
        contains: function (name) { return classes.has(name); },
        toggle: function (name, force) {
            const shouldAdd = force === undefined ? !classes.has(name) : Boolean(force);
            if (shouldAdd) { classes.add(name); } else { classes.delete(name); }
            return shouldAdd;
        }
    };

    return element;
}

function flush() {
    return new Promise(function (resolve) { setImmediate(resolve); });
}

function boot(options) {
    options = options || {};
    const elements = new Map();
    const scrollCalls = [];
    const observers = [];
    const errors = [];

    const requiredIds = [
        'unified-page', 'results-page', 'search-form', 'search-form-compact',
        'ticker-input', 'ticker-input-compact', 'back-button', 'error-message',
        'stocks-grid', 'loading-spinner', 'loading-ticker', 'results-container'
    ];
    requiredIds.forEach(function (id) {
        elements.set(id, makeElement(id));
    });

    const targets = options.targets || {};
    Object.keys(targets).forEach(function (id) {
        elements.set(id, makeElement(id, {
            rect: { top: targets[id] }
        }));
    });

    const scroller = makeElement('scrolling-element');
    scroller.scrollTo = function (scrollOptions) {
        scrollCalls.push(scrollOptions);
    };

    const chips = (options.chips || []).map(function (spec) {
        const attrs = {};
        if (Object.prototype.hasOwnProperty.call(spec, 'target')) {
            attrs['data-target'] = spec.target;
        }
        return makeElement('', {
            attrs: attrs,
            classes: spec.active ? ['active'] : []
        });
    });

    const documentStub = {
        readyState: 'complete',
        hidden: false,
        documentElement: makeElement('html'),
        body: makeElement('body'),
        scrollingElement: options.scrollingElement === false ? null : scroller,
        activeElement: null,
        getElementById: function (id) {
            return elements.has(id) ? elements.get(id) : null;
        },
        createElement: function (tag) { return makeElement(tag); },
        querySelector: function () { return null; },
        querySelectorAll: function (selector) {
            if (selector === '.section-chip[data-target]') return chips;
            return [];
        },
        addEventListener: function () {},
        removeEventListener: function () {}
    };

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
        document: documentStub,
        navigator: { userAgent: 'node' },
        alert: function () {}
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
    sandbox.window.scrollY = options.scrollY === undefined ? 0 : options.scrollY;
    sandbox.window.innerWidth = 1200;
    sandbox.window.innerHeight = 800;

    if (options.observer !== false) {
        sandbox.IntersectionObserver = class {
            constructor(callback, observerOptions) {
                this.callback = callback;
                this.options = observerOptions;
                this.observed = [];
                this.disconnected = false;
                observers.push(this);
            }

            observe(target) { this.observed.push(target); }
            unobserve() {}
            disconnect() { this.disconnected = true; }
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
    return {
        page: sandbox,
        chips: chips,
        elements: elements,
        scroller: scroller,
        scrollCalls: scrollCalls,
        observers: observers,
        errors: errors
    };
}

function chipState(chips) {
    return chips.map(function (chip) {
        return {
            target: chip.getAttribute('data-target'),
            active: chip.classList.contains('active')
        };
    });
}

async function run() {
    // No section chips: initialization does not create an observer.
    {
        const app = boot({ chips: [] });
        app.page.initializeResultsSectionNav();
        assert.strictEqual(app.observers.length, 0);
        assert.strictEqual(app.errors.length, 0);
    }

    // Chip clicks trigger registered deferred loaders once, scroll to the
    // target with the 120px offset, and move the active class.
    {
        const app = boot({
            scrollY: 137,
            chips: [
                { target: 'section-overview', active: true },
                { target: 'section-news' }
            ],
            targets: {
                'section-overview': 40,
                'section-news': 650
            }
        });

        let overviewLoads = 0;
        let newsLoads = 0;
        app.page.registerDeferredSectionLoader('section-overview', function () {
            overviewLoads += 1;
        });
        app.page.registerDeferredSectionLoader('section-news', function () {
            newsLoads += 1;
        });

        app.page.initializeResultsSectionNav();

        assert.strictEqual(app.observers.length, 1);
        const observer = app.observers[0];
        assert.strictEqual(observer.options.rootMargin, '-35% 0px -50% 0px');
        assert.deepStrictEqual(
            Array.from(observer.options.threshold),
            [0.2, 0.4, 0.6]
        );
        assert.deepStrictEqual(
            Array.from(
                observer.observed,
                function (target) { return target.id; }
            ),
            ['section-overview', 'section-news']
        );
        assert.deepStrictEqual(chipState(app.chips), [
            { target: 'section-overview', active: true },
            { target: 'section-news', active: false }
        ]);

        app.chips[1].click();
        assert.strictEqual(newsLoads, 0, 'deferred loader should run asynchronously');
        await flush();
        assert.strictEqual(newsLoads, 1);
        assert.strictEqual(overviewLoads, 0);
        assert.deepStrictEqual(
            app.scrollCalls.map(function (call) {
                return { top: call.top, behavior: call.behavior };
            }),
            [{ top: 650 + 137 - 120, behavior: 'auto' }]
        );
        assert.strictEqual(app.scrollCalls[0].top, 667);
        assert.deepStrictEqual(chipState(app.chips), [
            { target: 'section-overview', active: false },
            { target: 'section-news', active: true }
        ]);

        // A repeated click does not rerun the one-shot loader but still
        // scrolls and keeps the chip active.
        app.chips[1].click();
        await flush();
        assert.strictEqual(newsLoads, 1);
        assert.strictEqual(app.scrollCalls.length, 2);
        assert.strictEqual(app.scrollCalls[1].top, 667);

        app.chips[0].click();
        await flush();
        assert.strictEqual(overviewLoads, 1);
        assert.strictEqual(app.scrollCalls.length, 3);
        assert.strictEqual(app.scrollCalls[2].top, 40 + 137 - 120);
        assert.deepStrictEqual(chipState(app.chips), [
            { target: 'section-overview', active: true },
            { target: 'section-news', active: false }
        ]);
        assert.strictEqual(app.errors.length, 0);
    }

    // Chips with a missing target still trigger their deferred loader but do
    // not scroll or change the active state; empty targets do nothing.
    {
        const app = boot({
            chips: [
                { target: 'section-overview', active: true },
                { target: 'section-missing' },
                { target: '' }
            ],
            targets: {
                'section-overview': 10
            }
        });

        let overviewLoads = 0;
        let missingLoads = 0;
        app.page.registerDeferredSectionLoader('section-overview', function () {
            overviewLoads += 1;
        });
        app.page.registerDeferredSectionLoader('section-missing', function () {
            missingLoads += 1;
        });

        app.page.initializeResultsSectionNav();

        assert.strictEqual(app.observers.length, 1);
        assert.deepStrictEqual(
            Array.from(
                app.observers[0].observed,
                function (target) { return target.id; }
            ),
            ['section-overview']
        );

        app.chips[1].click();
        await flush();
        assert.strictEqual(missingLoads, 1);
        assert.strictEqual(overviewLoads, 0);
        assert.deepStrictEqual(app.scrollCalls, []);
        assert.deepStrictEqual(chipState(app.chips), [
            { target: 'section-overview', active: true },
            { target: 'section-missing', active: false },
            { target: '', active: false }
        ]);

        app.chips[2].click();
        await flush();
        assert.strictEqual(missingLoads, 1);
        assert.deepStrictEqual(app.scrollCalls, []);
        assert.strictEqual(app.errors.length, 0);
    }

    // Intersection updates follow the most visible intersecting section,
    // ignoring non-intersecting entries and entries without an id.
    {
        const app = boot({
            chips: [
                { target: 'section-overview', active: true },
                { target: 'section-news' },
                { target: 'section-options' }
            ],
            targets: {
                'section-overview': 0,
                'section-news': 300,
                'section-options': 600
            }
        });

        app.page.initializeResultsSectionNav();
        const observer = app.observers[0];
        const overview = app.elements.get('section-overview');
        const news = app.elements.get('section-news');
        const options = app.elements.get('section-options');

        observer.emit([
            { isIntersecting: false, intersectionRatio: 0.9, target: options },
            { isIntersecting: true, intersectionRatio: 0.2, target: overview },
            { isIntersecting: true, intersectionRatio: 0.6, target: news }
        ]);
        assert.deepStrictEqual(chipState(app.chips), [
            { target: 'section-overview', active: false },
            { target: 'section-news', active: true },
            { target: 'section-options', active: false }
        ]);

        // No intersecting entries leave the active chip unchanged.
        observer.emit([
            { isIntersecting: false, intersectionRatio: 1, target: options }
        ]);
        assert.deepStrictEqual(chipState(app.chips), [
            { target: 'section-overview', active: false },
            { target: 'section-news', active: true },
            { target: 'section-options', active: false }
        ]);

        // Blank target ids are ignored.
        observer.emit([
            { isIntersecting: true, intersectionRatio: 1, target: { id: '' } }
        ]);
        assert.deepStrictEqual(chipState(app.chips), [
            { target: 'section-overview', active: false },
            { target: 'section-news', active: true },
            { target: 'section-options', active: false }
        ]);

        observer.emit([
            { isIntersecting: true, intersectionRatio: 0.3, target: news },
            { isIntersecting: true, intersectionRatio: 0.8, target: options }
        ]);
        assert.deepStrictEqual(chipState(app.chips), [
            { target: 'section-overview', active: false },
            { target: 'section-news', active: false },
            { target: 'section-options', active: true }
        ]);
        assert.strictEqual(app.errors.length, 0);
    }

    console.log('app.js results section nav tests passed');
}

run().catch(function (err) {
    console.error(err && err.stack ? err.stack : err);
    process.exit(1);
});
"""


@unittest.skipUnless(shutil.which("node"), "node is required for app.js tests")
class TestAppResultsSectionNav(unittest.TestCase):
    """Run the real app.js results section navigation in Node."""

    def test_results_section_nav_in_node(self):
        with tempfile.TemporaryDirectory() as tmp_dir:
            script = Path(tmp_dir) / "app_section_nav_node_test.js"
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
            "node app.js results section nav tests failed:\n"
            + (result.stdout or "")
            + (result.stderr or ""),
        )


if __name__ == "__main__":
    unittest.main()
