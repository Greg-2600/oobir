"""Run the shared version footer instead of only reading its source.

``web/nav.js`` appends a footer that requests ``GET /api/version`` on the page
origin, which the web proxy forwards and authenticates. These tests execute the
script in Node with a small DOM and a stubbed ``fetch`` so the request URL,
cache policy, payload validation, and failure fallbacks are covered offline.
The manual Selenium tests are unchanged.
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

function makeNode(tag) {
    const attrs = new Map();
    const node = {
        tagName: String(tag).toUpperCase(),
        nodeType: 1,
        className: '',
        id: '',
        textContent: '',
        parentNode: null,
        childNodes: [],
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
            return attrs.has(name) ? attrs.get(name) : null;
        },
        appendChild: function (child) {
            child.parentNode = node;
            node.childNodes.push(child);
            return child;
        },
        insertBefore: function (child) {
            return node.appendChild(child);
        },
        querySelector: function () {
            return null;
        },
        closest: function () {
            return null;
        },
        addEventListener: function () {},
        classList: {
            add: function () {},
            remove: function () {},
            toggle: function () {},
            contains: function () { return false; }
        }
    };
    return node;
}

function boot(options) {
    const opts = options || {};
    const location = Object.assign({
        pathname: '/dashboard.html',
        protocol: 'https:',
        origin: 'https://app.example'
    }, opts.location || {});
    const requests = [];
    const body = makeNode('body');
    const document = {
        readyState: 'complete',
        body: body,
        createDocumentFragment: function () { return makeNode('#fragment'); },
        createElement: function (tag) { return makeNode(tag); },
        querySelectorAll: function () { return []; },
        addEventListener: function () {}
    };
    const window = {
        location: location,
        matchMedia: function () {
            return {
                matches: false,
                addEventListener: function () {},
                addListener: function () {}
            };
        }
    };
    if (opts.fetch === null) {
        // Older browsers have no fetch at all.
    } else {
        window.fetch = function (url, init) {
            requests.push({ url: url, init: init });
            if (opts.fetch) {
                return opts.fetch(url, init);
            }
            return Promise.resolve({
                ok: true,
                json: function () {
                    return Promise.resolve({ version: '1.2.3', commit: 'abc1234' });
                }
            });
        };
    }
    const sandbox = { window: window, document: document, Promise: Promise };
    vm.createContext(sandbox);
    vm.runInContext(source, sandbox, { filename: 'nav.js' });
    return { body: body, requests: requests };
}

function footerText(body) {
    const footer = body.childNodes.find(function (node) {
        return node.className === 'app-version';
    });
    assert(footer, 'footer was not appended to the body');
    const text = footer.childNodes.find(function (node) {
        return node.className === 'app-version-text';
    });
    assert(text, 'footer text was not appended');
    return text.textContent;
}

function settle() {
    return new Promise(function (resolve) { setImmediate(resolve); });
}

function response(payload) {
    return Promise.resolve({
        ok: true,
        json: function () { return Promise.resolve(payload); }
    });
}

async function main() {
    // A page on the proxy origin requests the version route with no caching.
    const ok = boot();
    assert.strictEqual(ok.requests.length, 1);
    assert.strictEqual(ok.requests[0].url, 'https://app.example/api/version');
    assert.strictEqual(ok.requests[0].init.cache, 'no-store');
    assert.strictEqual(ok.requests[0].init.headers.Accept, 'application/json');
    await settle();
    assert.strictEqual(footerText(ok.body), 'OOBIR 1.2.3 (abc1234)');

    // Trailing slashes on the origin do not create a double slash.
    const trailing = boot({
        location: { origin: 'https://app.example///' }
    });
    assert.strictEqual(trailing.requests[0].url, 'https://app.example/api/version');

    // Version strings outside the safe token set are ignored.
    for (const version of ['', 'not a version', '<script>alert(1)</script>', 'a'.repeat(33)]) {
        const badVersion = boot({ fetch: function () { return response({ version: version }); } });
        await settle();
        assert.strictEqual(footerText(badVersion.body), 'OOBIR', version);
    }

    // A missing or unsafe commit still renders the version with "unknown".
    for (const commit of [undefined, null, 42, 'not a sha', 'a'.repeat(65)]) {
        const badCommit = boot({
            fetch: function () {
                return response({ version: 'v1.2.3-beta+1', commit: commit });
            }
        });
        await settle();
        assert.strictEqual(footerText(badCommit.body), 'OOBIR v1.2.3-beta+1 (unknown)');
    }

    // The accepted token characters keep their value.
    const dotted = boot({
        fetch: function () {
            return response({ version: '2.0.0-rc.1', commit: 'v2.0.0-12-gabc_def.1' });
        }
    });
    await settle();
    assert.strictEqual(footerText(dotted.body), 'OOBIR 2.0.0-rc.1 (v2.0.0-12-gabc_def.1)');

    // A non-2xx response leaves the placeholder in place.
    const notOk = boot({
        fetch: function () {
            return Promise.resolve({ ok: false, json: function () { return Promise.resolve({}); } });
        }
    });
    await settle();
    assert.strictEqual(footerText(notOk.body), 'OOBIR');

    // A broken JSON body falls back like a network failure.
    const badJson = boot({
        fetch: function () {
            return Promise.resolve({
                ok: true,
                json: function () { return Promise.reject(new Error('bad json')); }
            });
        }
    });
    await settle();
    assert.strictEqual(footerText(badJson.body), 'OOBIR');

    // A network rejection leaves the placeholder without throwing.
    const rejected = boot({
        fetch: function () { return Promise.reject(new Error('offline')); }
    });
    await settle();
    assert.strictEqual(footerText(rejected.body), 'OOBIR');

    // A file page has no web proxy, so no request is attempted.
    const filePage = boot({
        location: { protocol: 'file:', origin: 'null' }
    });
    await settle();
    assert.strictEqual(filePage.requests.length, 0);
    assert.strictEqual(footerText(filePage.body), 'OOBIR');

    // Older browsers without fetch keep the placeholder and do not throw.
    const noFetch = boot({ fetch: null });
    await settle();
    assert.strictEqual(footerText(noFetch.body), 'OOBIR');

    // A payload that is not an object is ignored.
    for (const payload of [null, 'hello', 42, []]) {
        const badPayload = boot({ fetch: function () { return response(payload); } });
        await settle();
        assert.strictEqual(footerText(badPayload.body), 'OOBIR');
    }
}

main().then(function () {
    process.stdout.write('version footer node tests passed\n');
}).catch(function (error) {
    console.error(error && error.stack ? error.stack : error);
    process.exitCode = 1;
});
"""


@unittest.skipUnless(shutil.which("node"), "node is required for nav.js tests")
class TestVersionFooterBehaviour(unittest.TestCase):
    """Execute nav.js so the shared footer is covered without a browser."""

    def test_version_footer_in_node(self):
        with tempfile.TemporaryDirectory() as tmp_dir:
            script = Path(tmp_dir) / "version_footer_node_test.js"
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
            "node nav.js footer tests failed:\n"
            + (result.stdout or "")
            + (result.stderr or ""),
        )


if __name__ == "__main__":
    unittest.main()
