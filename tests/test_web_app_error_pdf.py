"""Execute the ``web/app.js`` error banner and PDF export helpers in Node.

The stock results page shows inline errors with ``showError`` and ``hideError``
and exports the results container to a paginated PDF with
``exportResultsToPdf``. These tests run the real script in Node with
deterministic DOM and library stubs, so the error banner classes, the
missing-library and missing-container notices, single- and multi-page canvas
slicing, empty AI-card removal, filename sanitization, wrapper cleanup, and the
failure alert are covered offline. No browser or network is used.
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

function makeElement(id, tagName) {
    const attrs = {};
    const classes = new Set();
    const listeners = {};
    const children = [];
    const element = {
        id: id || '',
        tagName: tagName || 'DIV',
        innerHTML: '',
        textContent: '',
        value: '',
        checked: false,
        style: {},
        dataset: {},
        className: '',
        offsetWidth: 0,
        width: 0,
        height: 0,
        parentNode: null,
        children: children,
        _removed: false,
        addEventListener: function (type, handler) {
            if (!listeners[type]) listeners[type] = [];
            listeners[type].push(handler);
        },
        appendChild: function (child) {
            child.parentNode = element;
            children.push(child);
            return child;
        },
        removeChild: function (child) {
            const index = children.indexOf(child);
            if (index >= 0) children.splice(index, 1);
            child.parentNode = null;
            return child;
        },
        insertBefore: function (child) {
            child.parentNode = element;
            children.unshift(child);
            return child;
        },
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
        remove: function () {
            element._removed = true;
            if (element.parentNode) element.parentNode.removeChild(element);
        },
        getBoundingClientRect: function () {
            return { left: 0, top: 0, width: 100, height: 100, right: 100, bottom: 100 };
        },
        getContext: function () { return {}; }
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

function makeCanvas(width, height, dataURL) {
    const canvas = makeElement('', 'canvas');
    canvas.width = width;
    canvas.height = height;
    canvas.dataURL = dataURL;
    canvas.drawOps = [];
    canvas.exports = [];
    canvas.getContext = function (contextName) {
        assert.strictEqual(contextName, '2d');
        return {
            drawImage: function () {
                canvas.drawOps.push(Array.from(arguments));
            }
        };
    };
    canvas.toDataURL = function (type, quality) {
        canvas.exports.push({ type: type, quality: quality });
        return canvas.dataURL;
    };
    return canvas;
}

function makeResultContainer(options) {
    options = options || {};
    const container = makeElement('results-container', 'DIV');
    container.offsetWidth = options.offsetWidth || 640;
    const clone = makeElement('', 'DIV');
    const placeholder = makeElement('', 'SPAN');
    clone.appendChild(placeholder);

    const card = makeElement('', 'DIV');
    const cloneRoot = makeElement('', 'DIV');
    cloneRoot.appendChild(card);

    const ai = makeElement('news-sentiment-data', 'DIV');
    ai.textContent = options.aiText === undefined ? '' : options.aiText;
    let closestCalls = 0;
    ai.closest = function (selector) {
        closestCalls += 1;
        return selector === '.card' && !options.aiWithoutCard ? card : null;
    };
    if (options.includeAi !== false && !options.aiWithoutCard) {
        cloneRoot.appendChild(ai);
    }
    clone.appendChild(cloneRoot);

    clone.querySelectorAll = function (selector) {
        if (selector === '.loading-placeholder') return [placeholder];
        return [];
    };
    clone.querySelector = function (selector) {
        if (selector === '#news-sentiment-data') {
            if (options.includeAi === false) return null;
            return ai;
        }
        return null;
    };
    container.cloneNode = function (deep) {
        assert.strictEqual(deep, true);
        return clone;
    };

    return {
        container: container,
        clone: clone,
        cloneRoot: cloneRoot,
        card: card,
        ai: ai,
        placeholder: placeholder,
        closestCalls: function () { return closestCalls; }
    };
}

function boot(options) {
    options = options || {};
    const elements = new Map();
    const alerts = [];
    const errors = [];
    const body = makeElement('body', 'BODY');

    const documentStub = {
        readyState: 'complete',
        hidden: false,
        documentElement: makeElement('html', 'HTML'),
        body: body,
        activeElement: null,
        getElementById: function (id) {
            if (options.missingResultsContainer && id === 'results-container') {
                return null;
            }
            if (options.elements && Object.prototype.hasOwnProperty.call(options.elements, id)) {
                return options.elements[id];
            }
            if (!elements.has(id)) elements.set(id, makeElement(id));
            return elements.get(id);
        },
        createElement: function (tag) {
            if (tag === 'canvas') {
                return makeCanvas(
                    options.pageCanvasWidth || 1000,
                    options.pageCanvasHeight || 500,
                    'data:image/jpeg;base64,page-' + (options._pageCount = (options._pageCount || 0) + 1)
                );
            }
            return makeElement('', tag);
        },
        querySelector: function () { return null; },
        querySelectorAll: function () { return []; },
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
        alert: function (message) { alerts.push(message); }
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

    if (options.html2canvas) sandbox.html2canvas = options.html2canvas;
    if (options.jspdf !== undefined) sandbox.window.jspdf = options.jspdf;
    if (options.installJsPDF) {
        options.installJsPDF(sandbox);
    }

    vm.createContext(sandbox);
    vm.runInContext(source, sandbox, { filename: 'app.js' });
    return {
        page: sandbox,
        elements: elements,
        alerts: alerts,
        errors: errors,
        body: body
    };
}

function pdfLog() {
    return { pdfArgs: [], images: [], addPageCount: 0, saved: [] };
}

function installJsPDF(log) {
    return function (sandbox) {
        sandbox.window.jspdf = {
            jsPDF: function () {
                log.pdfArgs.push(Array.from(arguments));
                this.internal = {
                    pageSize: {
                        getWidth: function () { return 210; },
                        getHeight: function () { return 297; }
                    }
                };
                this.addPage = function () { log.addPageCount += 1; };
                this.addImage = function (data, format, x, y, width, height) {
                    log.images.push({
                        data: data,
                        format: format,
                        x: x,
                        y: y,
                        width: width,
                        height: height
                    });
                };
                this.save = function (filename) { log.saved.push(filename); };
            }
        };
    };
}

function installHtml2Canvas(calls, canvas) {
    return function (element, canvasOptions) {
        calls.push({ element: element, options: canvasOptions });
        if (canvas instanceof Error) return Promise.reject(canvas);
        return Promise.resolve(canvas);
    };
}

function approx(actual, expected) {
    assert.ok(
        Math.abs(actual - expected) < 1e-9,
        'expected ' + actual + ' to be close to ' + expected
    );
}

async function run() {
    // showError sets text and shows the banner; hideError only removes the class.
    {
        const app = boot();
        const banner = app.elements.get('error-message');
        assert.ok(banner, 'error-message element is created at load');
        app.page.showError('Rate limit reached');
        assert.strictEqual(banner.textContent, 'Rate limit reached');
        assert.strictEqual(banner.classList.contains('show'), true);

        app.page.showError('Second problem');
        assert.strictEqual(banner.textContent, 'Second problem');
        assert.strictEqual(banner.classList.contains('show'), true);

        app.page.hideError();
        assert.strictEqual(banner.classList.contains('show'), false);
        assert.strictEqual(banner.textContent, 'Second problem');

        app.page.hideError();
        assert.strictEqual(banner.classList.contains('show'), false);
    }

    // Missing libraries are reported without touching the results container.
    {
        const cases = [
            {
                name: 'both libraries missing',
                options: {},
                message: 'Export requires html2canvas and jsPDF. Please ensure they are loaded.'
            },
            {
                name: 'jsPDF missing',
                options: {
                    html2canvas: installHtml2Canvas([], makeCanvas(1000, 500, 'data:x'))
                },
                message: 'Export requires html2canvas and jsPDF. Please ensure they are loaded.'
            },
            {
                name: 'jspdf object empty',
                options: {
                    html2canvas: installHtml2Canvas([], makeCanvas(1000, 500, 'data:x')),
                    jspdf: {}
                },
                message: 'jsPDF not available.'
            },
            {
                name: 'jspdf constructor null',
                options: {
                    html2canvas: installHtml2Canvas([], makeCanvas(1000, 500, 'data:x')),
                    jspdf: { jsPDF: null }
                },
                message: 'jsPDF not available.'
            }
        ];
        for (const item of cases) {
            const app = boot(item.options);
            await app.page.exportResultsToPdf();
            assert.deepStrictEqual(app.alerts, [item.message], item.name);
            assert.strictEqual(app.errors.length, 0, item.name);
            assert.strictEqual(app.body.children.length, 0, item.name);
        }
    }

    // A missing results container reports the notice and never renders.
    {
        const calls = [];
        const log = pdfLog();
        const app = boot({
            missingResultsContainer: true,
            html2canvas: installHtml2Canvas(calls, makeCanvas(1000, 500, 'data:x')),
            installJsPDF: installJsPDF(log)
        });
        await app.page.exportResultsToPdf();
        assert.deepStrictEqual(app.alerts, [
            'Nothing to export. Open a ticker results page first.'
        ]);
        assert.strictEqual(calls.length, 0);
        assert.strictEqual(log.pdfArgs.length, 0);
        assert.strictEqual(app.body.children.length, 0);
    }

    // Single-page export removes loading placeholders and empty AI cards,
    // renders an offscreen clone, and cleans up the wrapper.
    {
        const fixture = makeResultContainer({ offsetWidth: 640, aiText: '' });
        const calls = [];
        const log = pdfLog();
        const canvas = makeCanvas(1000, 1000, 'data:image/jpeg;base64,canvas');
        const app = boot({
            elements: { 'results-container': fixture.container },
            html2canvas: installHtml2Canvas(calls, canvas),
            installJsPDF: installJsPDF(log)
        });

        await app.page.exportResultsToPdf();

        assert.deepStrictEqual(app.alerts, []);
        assert.strictEqual(app.errors.length, 0);
        assert.strictEqual(fixture.placeholder._removed, true);
        assert.strictEqual(fixture.clone.children.includes(fixture.cloneRoot), true);
        assert.strictEqual(fixture.cloneRoot.children.includes(fixture.card), false);
        assert.strictEqual(fixture.card.parentNode, null);

        assert.strictEqual(calls.length, 1);
        const wrapper = calls[0].element;
        assert.strictEqual(wrapper.children[0], fixture.clone);
        assert.strictEqual(wrapper.style.background, '#ffffff');
        assert.strictEqual(wrapper.style.padding, '20px');
        assert.strictEqual(wrapper.style.width, '640px');
        assert.strictEqual(wrapper.style.boxSizing, 'border-box');
        assert.strictEqual(wrapper.style.position, 'absolute');
        assert.strictEqual(wrapper.style.left, '-10000px');
        assert.deepStrictEqual(
            JSON.parse(JSON.stringify(calls[0].options)),
            {
                scale: 1,
                useCORS: true,
                backgroundColor: '#ffffff'
            }
        );

        assert.deepStrictEqual(canvas.exports, [
            { type: 'image/jpeg', quality: 0.75 }
        ]);
        assert.deepStrictEqual(log.pdfArgs, [['p', 'mm', 'a4']]);
        assert.strictEqual(log.addPageCount, 0);
        assert.strictEqual(log.images.length, 1);
        assert.strictEqual(log.images[0].data, 'data:image/jpeg;base64,canvas');
        assert.strictEqual(log.images[0].format, 'JPEG');
        assert.strictEqual(log.images[0].x, 0);
        assert.strictEqual(log.images[0].y, 0);
        approx(log.images[0].width, 210);
        approx(log.images[0].height, 1000 / (1000 / 210));
        assert.deepStrictEqual(log.saved, ['oobir-report.pdf']);

        assert.strictEqual(app.body.children.length, 0);
        assert.strictEqual(wrapper.parentNode, null);
    }

    // AI boxes with useful content and missing cards follow the removal rules.
    {
        const useful = makeResultContainer({ aiText: 'Positive sentiment' });
        const calls = [];
        const log = pdfLog();
        const app = boot({
            elements: { 'results-container': useful.container },
            html2canvas: installHtml2Canvas(calls, makeCanvas(1000, 500, 'data:x')),
            installJsPDF: installJsPDF(log)
        });
        await app.page.exportResultsToPdf();
        assert.strictEqual(useful.closestCalls(), 0);
        assert.strictEqual(useful.ai.parentNode, useful.cloneRoot);
        assert.strictEqual(useful.cloneRoot.children.includes(useful.card), true);
        assert.strictEqual(app.errors.length, 0);

        const loading = makeResultContainer({ aiText: 'Analyzing news...' });
        const loadingCalls = [];
        const loadingApp = boot({
            elements: { 'results-container': loading.container },
            html2canvas: installHtml2Canvas(
                loadingCalls,
                makeCanvas(1000, 500, 'data:x')
            ),
            installJsPDF: installJsPDF(pdfLog())
        });
        await loadingApp.page.exportResultsToPdf();
        assert.strictEqual(loading.closestCalls(), 1);
        assert.strictEqual(loading.card.parentNode, null);

        const noCard = makeResultContainer({
            aiText: 'Loading',
            aiWithoutCard: true
        });
        const noCardCalls = [];
        const noCardApp = boot({
            elements: { 'results-container': noCard.container },
            html2canvas: installHtml2Canvas(
                noCardCalls,
                makeCanvas(1000, 500, 'data:x')
            ),
            installJsPDF: installJsPDF(pdfLog())
        });
        await noCardApp.page.exportResultsToPdf();
        assert.strictEqual(noCard.ai.parentNode, null);
        assert.strictEqual(noCard.cloneRoot.children.includes(noCard.ai), false);
    }

    // Multi-page export slices the canvas, adds pages, and sanitizes the
    // current ticker in the filename.
    {
        const fixture = makeResultContainer({ includeAi: false });
        const calls = [];
        const log = pdfLog();
        const canvas = makeCanvas(1000, 3000, 'data:image/jpeg;base64,canvas');
        const app = boot({
            elements: { 'results-container': fixture.container },
            html2canvas: installHtml2Canvas(calls, canvas),
            installJsPDF: installJsPDF(log)
        });
        vm.runInContext("currentTicker = 'BRK.B/weird ticker';", app.page);

        await app.page.exportResultsToPdf();

        assert.deepStrictEqual(app.alerts, []);
        assert.strictEqual(app.errors.length, 0);
        assert.deepStrictEqual(log.saved, ['BRK_B_weird_ticker-report.pdf']);
        assert.strictEqual(log.addPageCount, 2);
        assert.strictEqual(log.images.length, 3);

        const pxPerMm = 1000 / 210;
        const pageHeightPx = Math.floor(297 * pxPerMm);
        const expectedSlices = [pageHeightPx, pageHeightPx, 3000 - 2 * pageHeightPx];
        expectedSlices.forEach(function (slice, index) {
            const image = log.images[index];
            assert.strictEqual(image.format, 'JPEG');
            assert.strictEqual(image.x, 0);
            assert.strictEqual(image.y, 0);
            approx(image.width, 210);
            approx(image.height, slice / pxPerMm);
            assert.strictEqual(
                image.data,
                'data:image/jpeg;base64,page-' + (index + 1)
            );
        });
        assert.strictEqual(app.body.children.length, 0);
        assert.strictEqual(calls[0].element.parentNode, null);
    }

    // Render failures show the alert, report to console, and still clean up.
    {
        const fixture = makeResultContainer({ includeAi: false });
        const calls = [];
        const failure = new Error('canvas failed');
        const app = boot({
            elements: { 'results-container': fixture.container },
            html2canvas: installHtml2Canvas(calls, failure),
            installJsPDF: installJsPDF(pdfLog())
        });

        await app.page.exportResultsToPdf();

        assert.deepStrictEqual(app.alerts, [
            'Failed to export PDF. See console for details.'
        ]);
        assert.strictEqual(app.errors.length, 1);
        assert.strictEqual(app.errors[0][0], 'Export to PDF failed:');
        assert.strictEqual(app.errors[0][1], failure);
        assert.strictEqual(app.body.children.length, 0);
        assert.strictEqual(calls[0].element.parentNode, null);
    }

    process.stdout.write('app.js error and PDF export tests passed\n');
}

run().catch(function (error) {
    console.error(error && error.stack ? error.stack : error);
    process.exit(1);
});
"""


@unittest.skipUnless(shutil.which("node"), "node is required for app.js tests")
class TestAppErrorAndPdfExport(unittest.TestCase):
    """Run app.js error banner and PDF export helpers offline."""

    def test_error_banner_and_pdf_export_in_node(self):
        with tempfile.TemporaryDirectory() as tmp_dir:
            script = Path(tmp_dir) / "app_error_pdf_node_test.js"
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
            "node app.js error/PDF export tests failed:\n"
            + (result.stdout or "")
            + (result.stderr or ""),
        )


if __name__ == "__main__":
    unittest.main()
