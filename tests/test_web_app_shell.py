"""Execute the shared ``web/app.js`` theme and active-nav shell in Node.

``web/app.js`` applies the stored or system theme on every data page, wires the
theme-toggle button, and marks the current page in the top navigation. These
tests run the real script in Node with a deterministic DOM and in-memory
storage, so the theme priority, persistence, toggle, missing-button fallback,
DOMContentLoaded path, and active-link highlighting are covered offline. No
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

function makeElement(id) {
    const attrs = {};
    const classes = new Set();
    const listeners = {};

    function syncClassNames() {
        element.className = Array.from(classes).join(' ');
    }

    const element = {
        id: id || '',
        tagName: 'DIV',
        textContent: '',
        value: '',
        style: {},
        dataset: {},
        className: '',
        children: [],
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
        },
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
        _attrs: attrs,
        _listeners: listeners
    };

    element.classList = {
        add: function (name) {
            classes.add(name);
            syncClassNames();
        },
        remove: function (name) {
            classes.delete(name);
            syncClassNames();
        },
        contains: function (name) { return classes.has(name); },
        toggle: function (name, force) {
            const shouldAdd = force === undefined ? !classes.has(name) : Boolean(force);
            if (shouldAdd) { classes.add(name); } else { classes.delete(name); }
            syncClassNames();
            return shouldAdd;
        }
    };

    return element;
}

function boot(options) {
    options = options || {};
    const local = Object.assign({}, options.storage || {});
    const session = {};
    const elements = new Map();
    const documentListeners = {};
    const windowListeners = {};
    const documentElement = makeElement('html');
    const toggle = makeElement('theme-toggle');
    const links = (options.links || []).map(function (spec) {
        const link = makeElement('');
        link.setAttribute('href', spec.href);
        return link;
    });

    const documentStub = {
        readyState: options.readyState || 'complete',
        hidden: false,
        documentElement: documentElement,
        body: makeElement('body'),
        activeElement: null,
        getElementById: function (id) {
            if (id === 'theme-toggle') {
                return options.withToggle === false ? null : toggle;
            }
            if (!elements.has(id)) elements.set(id, makeElement(id));
            return elements.get(id);
        },
        createElement: function (tag) { return makeElement(tag); },
        querySelector: function () { return null; },
        querySelectorAll: function (selector) {
            return selector === '.results-top-nav a, .app-nav a' ? links : [];
        },
        addEventListener: function (type, handler) {
            if (!documentListeners[type]) documentListeners[type] = [];
            documentListeners[type].push(handler);
        },
        removeEventListener: function () {}
    };

    const sandbox = {
        console: console,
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
                if (options.throwingStorage) throw new Error('storage blocked');
                return Object.prototype.hasOwnProperty.call(local, key)
                    ? local[key]
                    : null;
            },
            setItem: function (key, value) {
                if (options.throwingStorage) throw new Error('storage blocked');
                local[key] = String(value);
            },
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
        document: documentStub,
        navigator: { userAgent: 'node' }
    };

    sandbox.window = sandbox;
    sandbox.window.location = {
        origin: 'http://example.test',
        pathname: options.pathname || '/stocks.html',
        search: '',
        href: 'http://example.test' + (options.pathname || '/stocks.html')
    };
    if (options.matchMedia === false) {
        sandbox.window.matchMedia = undefined;
    } else {
        sandbox.window.matchMedia = function (query) {
            assert.strictEqual(query, '(prefers-color-scheme: dark)');
            return {
                matches: !!options.prefersDark,
                addEventListener: function () {}
            };
        };
    }
    sandbox.window.addEventListener = function (type, handler) {
        if (!windowListeners[type]) windowListeners[type] = [];
        windowListeners[type].push(handler);
    };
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
    return {
        page: sandbox,
        local: local,
        documentElement: documentElement,
        toggle: toggle,
        links: links,
        documentListeners: documentListeners
    };
}

// A stored theme wins over the system preference and marks the active link.
{
    const app = boot({
        storage: { oobir_theme: 'light' },
        prefersDark: true,
        pathname: '/stocks.html',
        links: [{ href: 'stocks.html' }, { href: 'search.html' }]
    });
    assert.strictEqual(app.documentElement.getAttribute('data-theme'), 'light');
    assert.strictEqual(app.local.oobir_theme, 'light');
    assert.strictEqual(app.toggle.textContent, '🌙');
    assert.strictEqual(app.links[0].classList.contains('active'), true);
    assert.strictEqual(app.links[1].classList.contains('active'), false);

    const clickHandlers = app.toggle._listeners.click || [];
    assert.strictEqual(clickHandlers.length, 1);
    clickHandlers[0]();
    assert.strictEqual(app.documentElement.getAttribute('data-theme'), 'dark');
    assert.strictEqual(app.local.oobir_theme, 'dark');
    assert.strictEqual(app.toggle.textContent, '☀️');
    clickHandlers[0]();
    assert.strictEqual(app.documentElement.getAttribute('data-theme'), 'light');
    assert.strictEqual(app.local.oobir_theme, 'light');
    assert.strictEqual(app.toggle.textContent, '🌙');
}

// Without a saved theme, the system preference decides, then light by default.
{
    const systemDark = boot({ prefersDark: true });
    assert.strictEqual(systemDark.documentElement.getAttribute('data-theme'), 'dark');
    assert.strictEqual(systemDark.local.oobir_theme, 'dark');
    assert.strictEqual(systemDark.toggle.textContent, '☀️');

    const systemLight = boot({ prefersDark: false });
    assert.strictEqual(systemLight.documentElement.getAttribute('data-theme'), 'light');
    assert.strictEqual(systemLight.local.oobir_theme, 'light');
    assert.strictEqual(systemLight.toggle.textContent, '🌙');

    const emptySaved = boot({ storage: { oobir_theme: '' }, prefersDark: true });
    assert.strictEqual(emptySaved.documentElement.getAttribute('data-theme'), 'dark');
    assert.strictEqual(emptySaved.local.oobir_theme, 'dark');

    const noMediaQuery = boot({ matchMedia: false, prefersDark: true });
    assert.strictEqual(noMediaQuery.documentElement.getAttribute('data-theme'), 'light');
    assert.strictEqual(noMediaQuery.local.oobir_theme, 'light');
}

// Blocked storage still uses the system preference, then falls back to light.
{
    const blockedDark = boot({ throwingStorage: true, prefersDark: true });
    assert.strictEqual(blockedDark.documentElement.getAttribute('data-theme'), 'dark');
    assert.strictEqual(blockedDark.toggle.textContent, '☀️');
    const blockedHandlers = blockedDark.toggle._listeners.click || [];
    assert.strictEqual(blockedHandlers.length, 1);
    blockedHandlers[0]();
    assert.strictEqual(blockedDark.documentElement.getAttribute('data-theme'), 'light');
    assert.strictEqual(blockedDark.toggle.textContent, '🌙');

    const blockedNoMedia = boot({
        throwingStorage: true,
        matchMedia: false,
        prefersDark: true
    });
    assert.strictEqual(blockedNoMedia.documentElement.getAttribute('data-theme'), 'light');
    assert.strictEqual(blockedNoMedia.toggle.textContent, '🌙');
}

// Toggling without a current data-theme falls back to the preferred theme.
{
    const app = boot({ prefersDark: true });
    app.documentElement.removeAttribute('data-theme');
    app.page.toggleTheme();
    assert.strictEqual(app.documentElement.getAttribute('data-theme'), 'light');
    assert.strictEqual(app.local.oobir_theme, 'light');
}

// A page without the toggle still applies and stores the theme.
{
    const app = boot({
        withToggle: false,
        storage: { oobir_theme: 'dark' } });
    assert.strictEqual(app.documentElement.getAttribute('data-theme'), 'dark');
    assert.strictEqual(app.local.oobir_theme, 'dark');
    app.page.applyTheme('light');
    assert.strictEqual(app.documentElement.getAttribute('data-theme'), 'light');
    assert.strictEqual(app.local.oobir_theme, 'light');
}

// The root path falls back to index.html, and unmatched pages stay inactive.
{
    const root = boot({
        pathname: '/',
        links: [{ href: 'index.html' }, { href: 'stocks.html' }]
    });
    assert.strictEqual(root.links[0].classList.contains('active'), true);
    assert.strictEqual(root.links[1].classList.contains('active'), false);

    const other = boot({
        pathname: '/portfolio.html',
        links: [{ href: 'stocks.html' }]
    });
    assert.strictEqual(other.links[0].classList.contains('active'), false);
}

// When the document is still loading, initTheme waits for DOMContentLoaded.
{
    const app = boot({
        readyState: 'loading',
        storage: { oobir_theme: 'dark' },
        links: [{ href: 'stocks.html' }]
    });
    assert.strictEqual(app.documentElement.getAttribute('data-theme'), null);
    const listeners = app.documentListeners.DOMContentLoaded || [];
    assert.ok(listeners.length >= 1, 'expected a DOMContentLoaded listener');
    listeners[0]();
    assert.strictEqual(app.documentElement.getAttribute('data-theme'), 'dark');
    assert.strictEqual(app.local.oobir_theme, 'dark');
    assert.strictEqual(app.toggle.textContent, '☀️');
    assert.strictEqual(app.links[0].classList.contains('active'), true);
}

process.stdout.write('app.js shell theme and nav tests passed\n');
"""


@unittest.skipUnless(shutil.which("node"), "node is required for app.js tests")
class TestAppShellThemeAndNav(unittest.TestCase):
    """Run app.js so the shared theme and active-nav shell executes offline."""

    def test_theme_and_active_nav_shell_in_node(self):
        with tempfile.TemporaryDirectory() as tmp_dir:
            script = Path(tmp_dir) / "app_shell_node_test.js"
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
            "node app.js shell tests failed:\n"
            + (result.stdout or "")
            + (result.stderr or ""),
        )


if __name__ == "__main__":
    unittest.main()
