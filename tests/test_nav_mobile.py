"""Run the shared mobile nav instead of only reading its source.

``web/nav.js`` builds one link list and collapses it under 768px. These tests
execute that script in Node with a small DOM so the narrow-screen menu, the
Escape key, and a resize back to the wide layout are observed.
"""

import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
NAV_JS = REPO_ROOT / "web" / "nav.js"

NODE_TEST = r"""
'use strict';

const fs = require('fs');
const vm = require('vm');
const assert = require('assert');

const source = fs.readFileSync(process.argv[2], 'utf8');

function createDocument() {
    const listeners = new Map();
    const doc = {
        readyState: 'complete',
        activeElement: null,
        body: null,
        childNodes: [],
        nodeType: 9,
        addEventListener: function (type, fn) {
            const list = listeners.get(type) || [];
            list.push(fn);
            listeners.set(type, list);
        }
    };

    function detach(node) {
        const parent = node.parentNode;
        if (!parent) {
            return;
        }
        const index = parent.childNodes.indexOf(node);
        if (index >= 0) {
            parent.childNodes.splice(index, 1);
        }
        node.parentNode = null;
    }

    function adopt(parent, node, before) {
        if (node.nodeType === 11) {
            while (node.childNodes.length) {
                adopt(parent, node.childNodes[0], before);
            }
            return node;
        }
        detach(node);
        node.parentNode = parent;
        const index = before ? parent.childNodes.indexOf(before) : -1;
        if (index >= 0) {
            parent.childNodes.splice(index, 0, node);
        } else {
            parent.childNodes.push(node);
        }
        return node;
    }

    function makeNode(tag) {
        const attrs = new Map();
        const node = {
            nodeType: tag ? 1 : 11,
            tagName: tag ? tag.toUpperCase() : '#document-fragment',
            id: '',
            className: '',
            type: '',
            textContent: '',
            parentNode: null,
            childNodes: [],
            classList: null,
            appendChild: function (child) { return adopt(node, child, null); },
            insertBefore: function (child, before) { return adopt(node, child, before); },
            setAttribute: function (name, value) {
                attrs.set(name, String(value));
                if (name === 'id') {
                    node.id = String(value);
                }
                if (name === 'class') {
                    node.className = String(value);
                }
            },
            getAttribute: function (name) {
                if (name === 'id' && node.id && !attrs.has('id')) {
                    return node.id;
                }
                return attrs.has(name) ? attrs.get(name) : null;
            },
            querySelector: function (selector) {
                return walk(node).find(function (item) {
                    return item.nodeType === 1 && item.tagName === selector.toUpperCase();
                }) || null;
            },
            closest: function (selectorList) {
                const wanted = selectorList.split(',').map(function (part) {
                    return part.trim().replace(/^\./, '');
                });
                let current = node;
                while (current) {
                    const classes = String(current.className || '').split(/\s+/);
                    if (wanted.some(function (name) { return classes.indexOf(name) >= 0; })) {
                        return current;
                    }
                    current = current.parentNode;
                }
                return null;
            },
            focus: function () { doc.activeElement = node; },
            addEventListener: function (type, fn) {
                const list = listeners.get(node) || {};
                list[type] = list[type] || [];
                list[type].push(fn);
                listeners.set(node, list);
            },
            dispatch: function (type, event) {
                const list = (listeners.get(node) || {})[type] || [];
                list.forEach(function (fn) { fn(event || { type: type }); });
            }
        };
        Object.defineProperty(node, 'nextSibling', {
            get: function () {
                if (!node.parentNode) {
                    return null;
                }
                const kids = node.parentNode.childNodes;
                const index = kids.indexOf(node);
                return index >= 0 ? kids[index + 1] || null : null;
            }
        });
        const classes = new Set();
        node.classList = {
            add: function (name) { classes.add(name); },
            remove: function (name) { classes.delete(name); },
            toggle: function (name, force) {
                const on = force === undefined ? !classes.has(name) : Boolean(force);
                if (on) {
                    classes.add(name);
                } else {
                    classes.delete(name);
                }
                return on;
            },
            contains: function (name) { return classes.has(name); }
        };
        return node;
    }

    function walk(root) {
        const found = [];
        (root.childNodes || []).forEach(function (child) {
            found.push(child);
            walk(child).forEach(function (item) { found.push(item); });
        });
        return found;
    }

    doc.createElement = function (tag) { return makeNode(tag); };
    doc.createDocumentFragment = function () { return makeNode(null); };
    doc.querySelectorAll = function (selector) {
        assert.strictEqual(selector, '[data-nav]');
        return walk(doc).filter(function (node) {
            return node.getAttribute && node.getAttribute('data-nav') !== null;
        });
    };
    doc._make = makeNode;
    doc.body = makeNode('body');
    doc.childNodes.push(doc.body);
    doc.body.parentNode = doc;
    return doc;
}

function chain(value) {
    if (value && typeof value.then === 'function') {
        return value;
    }
    return {
        then: function (onFulfilled, onRejected) {
            try {
                const next = onFulfilled ? onFulfilled(value) : value;
                return chain(next);
            } catch (error) {
                if (onRejected) {
                    return chain(onRejected(error));
                }
                throw error;
            }
        },
        catch: function (onRejected) {
            return this.then(null, onRejected);
        }
    };
}

function boot(pathname, mobile, extras) {
    const doc = createDocument();
    const mediaListeners = [];
    const media = {
        matches: mobile,
        addEventListener: function (type, fn) {
            assert.strictEqual(type, 'change');
            mediaListeners.push(fn);
        }
    };
    const header = doc._make('header');
    header.className = 'app-header';
    const nav = doc._make('nav');
    nav.className = 'app-nav';
    nav.setAttribute('data-nav', '');
    header.appendChild(nav);
    doc.body.appendChild(header);

    const sandbox = {
        window: {
            location: { pathname: pathname },
            matchMedia: function (query) {
                assert.strictEqual(query, '(max-width: 768px)');
                return media;
            }
        },
        document: doc
    };
    if (extras) {
        Object.keys(extras).forEach(function (key) {
            sandbox.window[key] = extras[key];
        });
    }
    vm.createContext(sandbox);
    vm.runInContext(source, sandbox, { filename: 'nav.js' });
    return { doc: doc, nav: nav, media: media, mediaListeners: mediaListeners };
}

function footerText(doc) {
    const footer = doc.body.childNodes.find(function (node) {
        return node.tagName === 'FOOTER';
    });
    assert.ok(footer);
    assert.strictEqual(footer.className, 'app-version');
    assert.strictEqual(footer.getAttribute('data-app-version'), '');
    return footer.querySelector('p');
}

function linksOf(nav) {
    return nav.childNodes.filter(function (node) { return node.tagName === 'A'; });
}

function shellOf(nav) {
    return nav.parentNode;
}

function toggleOf(nav) {
    return shellOf(nav).childNodes.find(function (node) {
        return node.tagName === 'BUTTON';
    });
}

const mobile = boot('/dividends.html', true);
const links = linksOf(mobile.nav);
assert.strictEqual(links.length, 24);
assert.strictEqual(links[0].getAttribute('href') || links[0].href, 'search.html');
assert.strictEqual(links[links.length - 1].textContent, 'Briefing');
assert.strictEqual(links[links.length - 1].href, 'dashboard.html');
const active = links.find(function (link) { return link.classList.contains('active'); });
assert.strictEqual(active.href, 'dividends.html');
assert.strictEqual(active.getAttribute('aria-current'), 'page');

const toggle = toggleOf(mobile.nav);
assert.strictEqual(toggle.getAttribute('aria-expanded'), 'false');
assert.strictEqual(toggle.getAttribute('aria-label'), 'Toggle navigation menu');
assert.strictEqual(mobile.nav.getAttribute('aria-hidden'), 'true');
assert.strictEqual(shellOf(mobile.nav).classList.contains('is-open'), false);
assert.strictEqual(mobile.doc.body.childNodes[0].className, 'app-header');
assert.strictEqual(mobile.doc.body.childNodes[1], shellOf(mobile.nav));

toggle.dispatch('click');
assert.strictEqual(toggle.getAttribute('aria-expanded'), 'true');
assert.strictEqual(mobile.nav.getAttribute('aria-hidden'), 'false');
assert.strictEqual(shellOf(mobile.nav).classList.contains('is-open'), true);
assert.strictEqual(mobile.doc.activeElement, links[0]);

shellOf(mobile.nav).dispatch('keydown', { key: 'Escape' });
assert.strictEqual(toggle.getAttribute('aria-expanded'), 'false');
assert.strictEqual(mobile.nav.getAttribute('aria-hidden'), 'true');
assert.strictEqual(shellOf(mobile.nav).classList.contains('is-open'), false);
assert.strictEqual(mobile.doc.activeElement, toggle);

toggle.dispatch('click');
mobile.media.matches = false;
mobile.mediaListeners.forEach(function (fn) { fn({ matches: false }); });
assert.strictEqual(shellOf(mobile.nav).classList.contains('is-open'), false);
assert.strictEqual(toggle.getAttribute('aria-expanded'), 'false');
assert.strictEqual(mobile.nav.getAttribute('aria-hidden'), 'false');

const alias = boot('/economic-calendar.html', false);
const calendar = linksOf(alias.nav).find(function (link) {
    return link.href === 'calendar.html';
});
assert.strictEqual(calendar.classList.contains('active'), true);
assert.strictEqual(alias.nav.getAttribute('aria-hidden'), 'false');
alias.media.matches = true;
alias.mediaListeners.forEach(function (fn) { fn({ matches: true }); });
assert.strictEqual(alias.nav.getAttribute('aria-hidden'), 'true');

const rotation = boot('/sector-rotation.html', true);
const compare = linksOf(rotation.nav).find(function (link) {
    return link.href === 'compare-sectors.html';
});
assert.strictEqual(compare.classList.contains('active'), true);
assert.strictEqual(compare.textContent, 'Compare');

const footer = footerText(mobile.doc);
assert.strictEqual(footer.textContent, 'OOBIR');
assert.strictEqual(mobile.doc.body.getAttribute('data-app-version-ready'), 'true');
assert.strictEqual(mobile.doc.body.childNodes[0].className, 'app-header');
assert.strictEqual(mobile.doc.body.childNodes[1], shellOf(mobile.nav));
assert.strictEqual(mobile.doc.body.childNodes[2].tagName, 'FOOTER');

let fileFetches = 0;
const filePage = boot('/index.html', false, {
    location: { pathname: '/index.html', protocol: 'file:', origin: 'null' },
    fetch: function () {
        fileFetches += 1;
        throw new Error('file pages must not request /api/version');
    }
});
assert.strictEqual(fileFetches, 0);
assert.strictEqual(footerText(filePage.doc).textContent, 'OOBIR');

const calls = [];
const versioned = boot('/search.html', false, {
    location: {
        pathname: '/search.html',
        protocol: 'http:',
        origin: 'http://ui.example'
    },
    fetch: function (url, options) {
        calls.push({
            url: url,
            accept: options.headers.Accept,
            cache: options.cache
        });
        return chain({
            ok: true,
            json: function () {
                return { version: '1.0.0', commit: 'abc1234' };
            }
        });
    }
});
assert.deepStrictEqual(calls, [{
    url: 'http://ui.example/api/version',
    accept: 'application/json',
    cache: 'no-store'
}]);
assert.strictEqual(footerText(versioned.doc).textContent, 'OOBIR 1.0.0 (abc1234)');

const rejected = boot('/markets.html', false, {
    location: {
        pathname: '/markets.html',
        protocol: 'http:',
        origin: 'http://ui.example'
    },
    fetch: function () {
        return chain({ ok: false });
    }
});
assert.strictEqual(footerText(rejected.doc).textContent, 'OOBIR');
"""


@unittest.skipUnless(shutil.which("node"), "node is required for nav behavior tests")
class TestMobileNavBehaviour(unittest.TestCase):
    """The shared nav collapses under 768px and restores the wide link list."""

    def test_narrow_menu_opens_closes_and_survives_resize(self):
        with tempfile.TemporaryDirectory() as tmp_dir:
            script = Path(tmp_dir) / "nav_mobile_node_test.js"
            script.write_text(NODE_TEST, encoding="utf-8")
            result = subprocess.run(
                [shutil.which("node"), str(script), str(NAV_JS)],
                cwd=REPO_ROOT,
                capture_output=True,
                text=True,
                check=False,
            )

        self.assertEqual(
            result.returncode,
            0,
            "node nav tests failed:\n" + (result.stdout or "") + (result.stderr or ""),
        )
