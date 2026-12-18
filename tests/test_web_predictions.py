"""Execute the AI Predictions page scripts instead of only reading them.

``web/predictions.js`` drives the model lab on ``index.html`` and the
``predictions.html`` page: it loads the model options, builds the feature
chips, runs the explore endpoint, and renders the prediction, feature
importances, backtest, class balance, and chart. The separate inline script on
``predictions.html`` owns the theme toggle. These tests execute the real
scripts in Node with a small DOM, a fake canvas, and a stubbed ``fetch`` so the
behaviour stays offline and deterministic.
"""

import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
PREDICTIONS_JS = REPO_ROOT / "web" / "predictions.js"
PAGE = REPO_ROOT / "web" / "predictions.html"

NODE_TEST = r"""
'use strict';

const fs = require('fs');
const vm = require('vm');
const assert = require('assert');

const source = fs.readFileSync(process.argv[2], 'utf8');

function escapeHtmlText(text) {
    return String(text)
        .replace(/&/g, '&amp;')
        .replace(/</g, '&lt;')
        .replace(/>/g, '&gt;');
}

function makeContext() {
    const calls = [];
    function record(name) {
        return function () {
            calls.push([name].concat(Array.prototype.slice.call(arguments)));
        };
    }
    const ctx = {
        calls: calls,
        createLinearGradient: function () {
            return { addColorStop: function () {} };
        },
        measureText: function (text) { return { width: String(text).length * 6 }; }
    };
    [
        'clearRect', 'beginPath', 'moveTo', 'lineTo', 'stroke', 'arc', 'fill',
        'closePath', 'fillRect', 'fillText', 'setLineDash', 'save', 'restore',
        'translate', 'rotate', 'scale'
    ].forEach(function (name) { ctx[name] = record(name); });
    return ctx;
}

function Path2D() {
    this.ops = [];
}
Path2D.prototype.moveTo = function () { this.ops.push(['moveTo'].concat([].slice.call(arguments))); };
Path2D.prototype.lineTo = function () { this.ops.push(['lineTo'].concat([].slice.call(arguments))); };
Path2D.prototype.closePath = function () { this.ops.push(['closePath']); };

function makeNode(tag) {
    const attrs = new Map();
    const listeners = Object.create(null);
    const chips = [];
    const classes = new Set();
    let innerHTML = '';
    let context = null;

    const node = {
        tagName: String(tag || 'div').toUpperCase(),
        id: '',
        value: '',
        style: {},
        disabled: false,
        width: 0,
        height: 0,
        children: [],
        _attrs: attrs,
        _listeners: listeners,
        _chips: chips,
        setAttribute: function (name, value) {
            attrs.set(name, String(value));
            if (name === 'id') { node.id = String(value); }
        },
        getAttribute: function (name) {
            return attrs.has(name) ? attrs.get(name) : null;
        },
        addEventListener: function (name, handler) {
            if (!listeners[name]) { listeners[name] = []; }
            listeners[name].push(handler);
        },
        dispatch: function (name, event) {
            (listeners[name] || []).forEach(function (handler) {
                handler(event || {});
            });
        },
        querySelectorAll: function (selector) {
            return selector === '.chip' ? chips : [];
        },
        getContext: function () {
            if (!context) { context = makeContext(); }
            return context;
        },
        getBoundingClientRect: function () {
            return { left: 0, top: 0, width: 600, height: 300, right: 600, bottom: 300 };
        },
        appendChild: function (child) {
            node.children.push(child);
            return child;
        },
        removeChild: function (child) {
            const index = node.children.indexOf(child);
            if (index !== -1) { node.children.splice(index, 1); }
            return child;
        }
    };

    function syncClassNames() {
        node.className = Array.from(classes).join(' ');
    }

    node.classList = {
        add: function (name) { classes.add(name); syncClassNames(); },
        remove: function (name) { classes.delete(name); syncClassNames(); },
        contains: function (name) { return classes.has(name); },
        toggle: function (name, force) {
            const shouldAdd = force === undefined ? !classes.has(name) : Boolean(force);
            if (shouldAdd) { classes.add(name); } else { classes.delete(name); }
            syncClassNames();
            return shouldAdd;
        }
    };

    function parseChips(html) {
        chips.length = 0;
        const chipPattern = /data-group="([^"]*)"/g;
        let match;
        while ((match = chipPattern.exec(html)) !== null) {
            const chip = makeNode('button');
            chip.setAttribute('data-group', match[1]);
            if (/class="[^"]*\bactive\b[^"]*"/.test(html)) {
                chip.classList.add('active');
            }
            chips.push(chip);
        }
    }

    Object.defineProperty(node, 'textContent', {
        get: function () { return node._text; },
        set: function (value) {
            node._text = String(value);
            innerHTML = escapeHtmlText(node._text);
        }
    });
    Object.defineProperty(node, 'innerHTML', {
        get: function () { return innerHTML; },
        set: function (value) {
            innerHTML = String(value);
            node._text = '';
            parseChips(innerHTML);
        }
    });
    Object.defineProperty(node, 'className', {
        get: function () { return node._className || ''; },
        set: function (value) {
            node._className = String(value);
            classes.clear();
            String(value).split(/\s+/).forEach(function (name) {
                if (name) { classes.add(name); }
            });
        }
    });

    node._context = function () { return node.getContext('2d'); };
    return node;
}

const DEFAULT_OPTIONS = {
    models: [
        {
            name: 'hist_gbm',
            label: 'Gradient Boosting',
            description: 'Histogram gradient boosted trees'
        },
        {
            name: 'logistic',
            label: 'Logistic Regression',
            description: 'Linear probability model'
        }
    ],
    feature_groups: [
        { name: 'returns', count: 3, columns: ['r1', 'r5', 'r20'] },
        { name: 'trend', count: 2, columns: ['sma20', 'sma50'] },
        { name: 'volume', count: 1, columns: ['volume_z'] }
    ],
    defaults: {
        model_name: 'hist_gbm',
        horizon: 5,
        margin: 0.01,
        folds: 3,
        max_train: 200,
        feature_groups: ['returns', 'trend', 'volume']
    },
    bounds: {}
};

function bar(close, index) {
    return {
        Date: '2026-01-' + String((index % 28) + 1).padStart(2, '0'),
        Open: close - 0.4,
        High: close + 1.1,
        Low: close - 1.2,
        Close: close
    };
}

function risingPrices(count) {
    const rows = [];
    for (let i = 0; i < count; i += 1) {
        rows.push(bar(100 + i * 0.6, i));
    }
    return rows;
}

function defaultPrediction() {
    return {
        direction: 'UP',
        prob_up: 0.62,
        prob_flat: 0.08,
        prob_down: 0.30,
        confidence: 'HIGH',
        model_name: 'hist_gbm',
        horizon_days: 5,
        margin: 0.01,
        model_version: '7',
        features: [
            { feature: 'rsi14', importance: 0.9 },
            { feature: 'volume_z', importance: 0.45 }
        ],
        backtest: {
            n_samples: 120,
            accuracy: 0.61,
            baseline_accuracy: 0.55,
            f1: { UP: 0.6, DOWN: 0.4, FLAT: 0.2 },
            horizon_days: 5,
            majority_class: 'UP',
            folds: 3
        },
        class_balance: { UP: 50, DOWN: 40, FLAT: 10 },
        n_samples: 240,
        n_features: 12
    };
}

function response(body, status) {
    const code = status === undefined ? 200 : status;
    return {
        ok: code >= 200 && code < 300,
        status: code,
        json: function () { return Promise.resolve(body); }
    };
}

function boot(options) {
    options = options || {};
    const nodes = new Map();
    const requests = [];
    const documentListeners = Object.create(null);

    function node(id) {
        if (!nodes.has(id)) { nodes.set(id, makeNode('div')); }
        return nodes.get(id);
    }

    const document = {
        readyState: options.readyState || 'complete',
        getElementById: function (id) { return node(id); },
        createElement: function (tag) { return makeNode(tag); },
        addEventListener: function (name, handler) {
            if (!documentListeners[name]) { documentListeners[name] = []; }
            documentListeners[name].push(handler);
        },
        dispatch: function (name) {
            (documentListeners[name] || []).forEach(function (handler) { handler(); });
        }
    };

    const window = {
        OOBIR_API_BASE: options.apiBase === undefined
            ? 'https://api.example'
            : options.apiBase,
        location: { origin: 'https://page.example', pathname: '/index.html' },
        devicePixelRatio: 1,
        currentTicker: options.currentTicker || ''
    };

    function defaultFetch(url) {
        if (url.indexOf('/api/ml/options') !== -1) {
            return Promise.resolve(response(options.options || DEFAULT_OPTIONS));
        }
        if (url.indexOf('/api/price-history/') !== -1) {
            return Promise.resolve(response({
                data: options.prices || risingPrices(80)
            }));
        }
        if (url.indexOf('/api/predict/') !== -1) {
            return Promise.resolve(response(options.prediction || defaultPrediction()));
        }
        return Promise.resolve(response({}, 404));
    }

    const sandbox = {
        window: window,
        document: document,
        fetch: function (url, init) {
            const request = { url: String(url), init: init };
            requests.push(request);
            if (options.handler) {
                const handled = options.handler(request);
                if (handled !== undefined) { return handled; }
            }
            return defaultFetch(request.url);
        },
        console: {
            log: function () {},
            warn: function () {},
            error: function () {}
        },
        AbortController: AbortController,
        Path2D: Path2D,
        setTimeout: setTimeout,
        clearTimeout: clearTimeout,
        setImmediate: setImmediate
    };
    vm.createContext(sandbox);
    vm.runInContext(source, sandbox, { filename: 'predictions.js' });

    return {
        sandbox: sandbox,
        window: window,
        document: document,
        requests: requests,
        node: node,
        run: function (code) { return vm.runInContext(code, sandbox); },
        context: function (id) { return node(id)._context(); }
    };
}

function settle(rounds) {
    let promise = Promise.resolve();
    for (let i = 0; i < (rounds || 30); i += 1) {
        promise = promise.then(function () {
            return new Promise(function (resolve) { setImmediate(resolve); });
        });
    }
    return promise;
}

function predictRequests(page) {
    return page.requests.filter(function (request) {
        return request.url.indexOf('/api/predict/') !== -1;
    });
}

function priceRequests(page) {
    return page.requests.filter(function (request) {
        return request.url.indexOf('/api/price-history/') !== -1;
    });
}

async function main() {
    // Loading the page builds the model select, feature chips, and knobs.
    const page = boot();
    await settle();
    assert.strictEqual(page.requests[0].url, 'https://api.example/api/ml/options');
    assert.ok(page.node('lab-model').innerHTML.indexOf('Gradient Boosting') !== -1);
    assert.strictEqual(page.node('lab-model').value, 'hist_gbm');
    assert.ok(page.node('lab-feature-chips').innerHTML.indexOf('returns') !== -1);
    assert.ok(page.node('lab-feature-chips').innerHTML.indexOf('volume') !== -1);
    assert.strictEqual(page.node('lab-horizon').value, 5);
    assert.strictEqual(page.node('lab-margin').value, 10);
    assert.strictEqual(page.node('lab-folds').value, 3);
    assert.strictEqual(page.node('lab-max-train').value, 200);
    assert.strictEqual(page.node('lab-horizon-val').textContent, '5d');
    assert.strictEqual(page.node('lab-margin-val').textContent, '1.0%');
    assert.strictEqual(page.node('lab-folds-val').textContent, '3');
    assert.strictEqual(page.node('lab-train-val').textContent, '200');
    assert.strictEqual(page.node('lab-features-val').textContent, 'all');
    assert.strictEqual(page.node('lab-model-val').textContent, 'Gradient Boosting');
    assert.strictEqual(page.node('lab-model-desc').textContent, 'Histogram gradient boosted trees');

    // Chip clicks toggle feature groups, then restore all after the last one.
    const chips = page.node('lab-feature-chips')._chips;
    assert.strictEqual(chips.length, 3);
    chips[0].dispatch('click');
    assert.strictEqual(page.node('lab-features-val').textContent, '2 groups');
    assert.strictEqual(chips[0].classList.contains('active'), false);
    chips[1].dispatch('click');
    assert.strictEqual(page.node('lab-features-val').textContent, '1 groups');
    chips[2].dispatch('click');
    assert.strictEqual(page.node('lab-features-val').textContent, 'all');
    chips.forEach(function (chip) {
        assert.strictEqual(chip.classList.contains('active'), true);
    });

    // Sliders and the model select update their labels.
    page.node('lab-horizon').value = '10';
    page.node('lab-horizon').dispatch('input');
    page.node('lab-margin').value = '25';
    page.node('lab-margin').dispatch('input');
    page.node('lab-folds').value = '4';
    page.node('lab-folds').dispatch('input');
    page.node('lab-max-train').value = '300';
    page.node('lab-max-train').dispatch('input');
    assert.strictEqual(page.node('lab-horizon-val').textContent, '10d');
    assert.strictEqual(page.node('lab-margin-val').textContent, '2.5%');
    assert.strictEqual(page.node('lab-folds-val').textContent, '4');
    assert.strictEqual(page.node('lab-train-val').textContent, '300');
    page.node('lab-model').value = 'logistic';
    page.node('lab-model').dispatch('change');
    assert.strictEqual(page.node('lab-model-val').textContent, 'Logistic Regression');
    assert.strictEqual(page.node('lab-model-desc').textContent, 'Linear probability model');

    // Reset restores the server defaults.
    page.node('ml-lab-reset').dispatch('click');
    assert.strictEqual(page.node('lab-model').value, 'hist_gbm');
    assert.strictEqual(page.node('lab-horizon').value, 5);
    assert.strictEqual(page.node('lab-margin').value, 10);
    assert.strictEqual(page.node('lab-folds').value, 3);
    assert.strictEqual(page.node('lab-max-train').value, 200);
    assert.strictEqual(page.node('lab-status').textContent, 'Defaults restored.');

    // A run normalises the ticker, requests history and explore, and renders
    // every result panel.
    page.window.currentTicker = ' aapl ';
    page.node('ml-lab-run').dispatch('click');
    await settle();
    assert.strictEqual(predictRequests(page).length, 1);
    assert.strictEqual(priceRequests(page).length, 1);
    assert.ok(priceRequests(page)[0].url.endsWith('/api/price-history/AAPL'));
    const predictUrl = decodeURIComponent(predictRequests(page)[0].url);
    assert.ok(predictUrl.indexOf('/api/predict/AAPL/explore?') !== -1);
    assert.ok(predictUrl.indexOf('model_name=hist_gbm') !== -1);
    assert.ok(predictUrl.indexOf('horizon=5') !== -1);
    assert.ok(predictUrl.indexOf('margin=0.01') !== -1);
    assert.ok(predictUrl.indexOf('feature_groups=returns,trend,volume') !== -1);
    assert.ok(predictUrl.indexOf('folds=3') !== -1);
    assert.ok(predictUrl.indexOf('max_train=200') !== -1);

    assert.strictEqual(page.node('ml-results').style.display, 'grid');
    assert.strictEqual(page.node('ml-direction').textContent, 'UP');
    assert.strictEqual(page.node('ml-icon').textContent, '📈');
    assert.strictEqual(
        page.node('ml-meta').textContent,
        'Bullish bias · Gradient Boosting · 5d · v7'
    );
    assert.strictEqual(page.node('ml-bar-up').style.width, '62%');
    assert.strictEqual(page.node('ml-bar-flat').style.width, '8%');
    assert.strictEqual(page.node('ml-bar-down').style.width, '30%');
    assert.strictEqual(page.node('ml-pct-up').textContent, '62.0%');
    assert.strictEqual(page.node('ml-pct-flat').textContent, '8.0%');
    assert.strictEqual(page.node('ml-pct-down').textContent, '30.0%');
    assert.strictEqual(page.node('ml-conf').textContent, 'HIGH');
    assert.strictEqual(page.node('ml-conf').className, 'conf-badge conf-HIGH');
    assert.ok(page.node('ml-run-badges').innerHTML.indexOf('Gradient Boosting') !== -1);
    assert.ok(page.node('ml-run-badges').innerHTML.indexOf('5d horizon') !== -1);
    assert.ok(
        page.node('ml-run-badges').innerHTML.indexOf('±1.0% flat band') !== -1,
        page.node('ml-run-badges').innerHTML
    );
    assert.ok(page.node('ml-run-badges').innerHTML.indexOf('12 features') !== -1);
    assert.ok(page.node('ml-run-badges').innerHTML.indexOf('3 folds') !== -1);
    assert.ok(page.node('ml-features').innerHTML.indexOf('rsi14') !== -1);
    assert.ok(page.node('ml-features').innerHTML.indexOf('#1') !== -1);
    assert.ok(page.node('ml-features').innerHTML.indexOf('width:50%') !== -1);
    assert.ok(page.node('ml-backtest').innerHTML.indexOf('Accuracy') !== -1);
    assert.ok(page.node('ml-backtest').innerHTML.indexOf('61.0%') !== -1);
    assert.ok(page.node('ml-backtest').innerHTML.indexOf('metric-box good') !== -1);
    assert.ok(page.node('ml-backtest').innerHTML.indexOf('0.40') !== -1);
    assert.ok(page.node('ml-balance').innerHTML.indexOf('UP') !== -1);
    assert.ok(page.node('ml-balance').innerHTML.indexOf('50 (50.0%)') !== -1);
    assert.ok(page.node('ml-balance').innerHTML.indexOf('FLAT') !== -1);
    assert.ok(page.node('ml-compare').innerHTML.indexOf('MACHINE LEARNING') !== -1);
    assert.ok(page.node('ml-compare').innerHTML.indexOf('Signals diverge') !== -1);
    assert.strictEqual(
        page.node('lab-status').textContent,
        'Trained on 240 rows · 12 features'
    );
    assert.strictEqual(page.node('ml-chart-empty').style.display, 'none');
    assert.ok(page.node('ml-lab-overlay').classList.contains('hidden'));
    assert.strictEqual(page.node('ml-lab-run').disabled, false);

    // The chart draws the price, both SMAs, the projection cone, and the
    // hover tooltip.
    const chart = page.node('ml-chart');
    const ctx = page.context('ml-chart');
    assert.ok(chart.width > 0);
    assert.ok(chart.height > 0);
    assert.ok(ctx.calls.some(function (call) { return call[0] === 'fillRect'; }));
    assert.ok(ctx.calls.some(function (call) {
        return call[0] === 'fillText' && String(call[1]).indexOf('$') === 0;
    }));
    assert.ok(ctx.calls.some(function (call) {
        return call[0] === 'fillText' && String(call[1]).indexOf('UP $') === 0;
    }));
    assert.strictEqual(page.node('legend-proj').style.display, 'flex');
    assert.strictEqual(page.node('legend-proj-label').textContent, 'UP Projection');
    chart.onmousemove({ clientX: 300, clientY: 80 });
    assert.strictEqual(page.node('ml-chart-tooltip').style.display, 'block');
    assert.ok(page.node('ml-chart-tooltip').innerHTML.indexOf('O ') !== -1);
    assert.ok(page.node('ml-chart-tooltip').innerHTML.indexOf('C ') !== -1);
    chart.onmousemove({ clientX: 0, clientY: 80 });
    assert.strictEqual(page.node('ml-chart-tooltip').style.display, 'none');
    chart.onmousemove({ clientX: 300, clientY: 80 });
    chart.onmouseleave();
    assert.strictEqual(page.node('ml-chart-tooltip').style.display, 'none');

    // A preset applies its knobs and re-runs when a ticker is already set.
    const beforePreset = predictRequests(page).length;
    page.node('ml-lab-preset-trend').dispatch('click');
    await settle();
    assert.strictEqual(page.node('lab-model').value, 'logistic');
    assert.strictEqual(page.node('lab-horizon').value, 10);
    assert.strictEqual(page.node('lab-margin').value, 5);
    assert.strictEqual(page.node('lab-folds').value, 4);
    assert.strictEqual(page.node('lab-max-train').value, 400);
    assert.strictEqual(
        page.node('lab-status').textContent,
        'Trained on 240 rows · 12 features'
    );
    assert.strictEqual(predictRequests(page).length, beforePreset + 1);
    assert.ok(decodeURIComponent(predictRequests(page).pop().url)
        .indexOf('feature_groups=trend,returns,volume') !== -1);

    // The baseline preset restores all feature groups.
    page.node('ml-lab-preset-baseline').dispatch('click');
    await settle();
    assert.strictEqual(page.node('lab-model').value, 'hist_gbm');
    assert.strictEqual(page.node('lab-horizon').value, 5);
    assert.strictEqual(page.node('lab-margin').value, 0);
    assert.strictEqual(page.node('lab-feature-chips')._chips[0].classList.contains('active'), true);

    // A preset without a ticker only updates the knobs and status.
    const presetOnly = boot();
    await settle();
    presetOnly.node('ml-lab-preset-long').dispatch('click');
    assert.strictEqual(presetOnly.node('lab-model').value, 'random_forest');
    assert.strictEqual(presetOnly.node('lab-horizon').value, 20);
    assert.strictEqual(presetOnly.node('lab-margin').value, 20);
    assert.strictEqual(presetOnly.node('lab-folds').value, 5);
    assert.strictEqual(presetOnly.node('lab-max-train').value, 300);
    assert.strictEqual(presetOnly.node('lab-status').textContent, 'Preset "long-horizon" loaded.');
    assert.strictEqual(predictRequests(presetOnly).length, 0);

    // Without a ticker the run stops before any request.
    const noTicker = boot();
    await settle();
    const noTickerBaseline = noTicker.requests.length;
    noTicker.node('ml-lab-run').dispatch('click');
    await settle();
    assert.strictEqual(noTicker.requests.length, noTickerBaseline);
    assert.ok(noTicker.node('ml-error-slot').innerHTML.indexOf(
        'No ticker available. Search for a stock first.'
    ) !== -1);

    // The input field is used when the page has no stock context.
    const inputTicker = boot();
    await settle();
    inputTicker.node('ml-ticker-input').value = ' nvda ';
    inputTicker.node('ml-lab-run').dispatch('click');
    await settle();
    assert.ok(priceRequests(inputTicker)[0].url.endsWith('/api/price-history/NVDA'));

    // The stock page symbol is preferred over the free-text input.
    const symbolTicker = boot();
    await settle();
    symbolTicker.node('stock-symbol').textContent = ' tsla ';
    symbolTicker.node('ml-ticker-input').value = 'amd';
    symbolTicker.node('ml-lab-run').dispatch('click');
    await settle();
    assert.ok(priceRequests(symbolTicker)[0].url.endsWith('/api/price-history/TSLA'));

    // Detail errors are escaped; non-JSON errors fall back to the status.
    function failingPrediction(body, jsonRejects) {
        return function (request) {
            if (request.url.indexOf('/api/predict/') === -1) { return undefined; }
            if (jsonRejects) {
                return Promise.resolve({
                    ok: false,
                    status: 500,
                    json: function () { return Promise.reject(new Error('bad json')); }
                });
            }
            return Promise.resolve(response(body, 500));
        };
    }

    const detailed = boot({
        currentTicker: 'AAPL',
        handler: failingPrediction({ detail: '<b>bad model</b>' }, false)
    });
    await settle();
    detailed.node('ml-lab-run').dispatch('click');
    await settle();
    assert.ok(detailed.node('ml-error-slot').innerHTML.indexOf('&lt;b&gt;bad model&lt;/b&gt;') !== -1);
    assert.strictEqual(detailed.node('ml-error-slot').innerHTML.indexOf('<b>bad model</b>'), -1);
    assert.strictEqual(detailed.node('lab-status').textContent, 'Experiment failed.');
    assert.strictEqual(detailed.node('ml-results').style.display, 'none');
    assert.ok(detailed.node('ml-lab-overlay').classList.contains('hidden'));
    assert.strictEqual(detailed.node('ml-lab-run').disabled, false);

    const nonJson = boot({
        currentTicker: 'AAPL',
        handler: failingPrediction(null, true)
    });
    await settle();
    nonJson.node('ml-lab-run').dispatch('click');
    await settle();
    assert.ok(nonJson.node('ml-error-slot').innerHTML.indexOf('HTTP 500') !== -1);

    const offline = boot({
        currentTicker: 'AAPL',
        handler: function (request) {
            if (request.url.indexOf('/api/predict/') === -1) { return undefined; }
            return Promise.reject(new Error('network offline'));
        }
    });
    await settle();
    offline.node('ml-lab-run').dispatch('click');
    await settle();
    assert.ok(offline.node('ml-error-slot').innerHTML.indexOf('network offline') !== -1);

    // A failed options request is surfaced in the lab status without a crash.
    const noOptions = boot({
        handler: function (request) {
            if (request.url.indexOf('/api/ml/options') === -1) { return undefined; }
            return Promise.resolve(response({ detail: 'options down' }, 503));
        }
    });
    await settle();
    assert.ok(noOptions.node('lab-status').textContent.indexOf(
        'Could not load model options: options down'
    ) !== -1);

    // Empty result sections render their fallbacks instead of throwing.
    const sparse = boot({
        currentTicker: 'AAPL',
        prices: risingPrices(30),
        prediction: {
            direction: 'FLAT',
            prob_up: 0.2,
            prob_flat: 0.6,
            prob_down: 0.2,
            confidence: 'LOW',
            model_name: 'logistic',
            horizon_days: 10,
            model_version: '1',
            features: [],
            backtest: {},
            class_balance: {},
            n_samples: 20,
            n_features: 0
        }
    });
    await settle();
    sparse.node('ml-lab-run').dispatch('click');
    await settle();
    assert.strictEqual(sparse.node('ml-direction').textContent, 'FLAT');
    assert.strictEqual(sparse.node('ml-icon').textContent, '↔️');
    assert.strictEqual(
        sparse.node('ml-meta').textContent,
        'Range-bound · Logistic Regression · 10d · v1'
    );
    assert.strictEqual(sparse.node('ml-conf').className, 'conf-badge conf-LOW');
    assert.ok(sparse.node('ml-features').innerHTML.indexOf(
        'No feature importances available'
    ) !== -1);
    assert.ok(sparse.node('ml-backtest').innerHTML.indexOf('No samples') !== -1);
    assert.ok(sparse.node('ml-balance').innerHTML.indexOf(
        'No class balance available'
    ) !== -1);
    // A rising series makes RSI(14) 100 and MACD positive, which the
    // heuristic scores as neutral, so a FLAT forecast agrees with it.
    assert.ok(
        sparse.node('ml-compare').innerHTML.indexOf('NEUTRAL') !== -1,
        sparse.node('ml-compare').innerHTML
    );
    assert.ok(sparse.node('ml-compare').innerHTML.indexOf('Models agree') !== -1);

    // A short history shows the comparison empty state, and a missing
    // backtest error is shown when present.
    const shortHistory = boot({
        currentTicker: 'AAPL',
        prices: risingPrices(5),
        prediction: Object.assign(defaultPrediction(), {
            direction: 'DOWN',
            backtest: { error: 'Need more folds' }
        })
    });
    await settle();
    shortHistory.node('ml-lab-run').dispatch('click');
    await settle();
    assert.strictEqual(shortHistory.node('ml-direction').textContent, 'DOWN');
    assert.strictEqual(shortHistory.node('ml-icon').textContent, '📉');
    assert.ok(shortHistory.node('ml-compare').innerHTML.indexOf(
        'Insufficient data for a heuristic comparison'
    ) !== -1);
    assert.ok(shortHistory.node('ml-backtest').innerHTML.indexOf('Need more folds') !== -1);

    // The script waits for DOMContentLoaded when the document is still loading.
    const loading = boot({ readyState: 'loading' });
    assert.strictEqual(loading.requests.length, 0);
    loading.document.dispatch('DOMContentLoaded');
    await settle();
    assert.strictEqual(loading.requests.length, 1);
    assert.ok(loading.requests[0].url.endsWith('/api/ml/options'));

    process.stdout.write('predictions node tests passed\n');
}

main().catch(function (error) {
    console.error(error && error.stack ? error.stack : error);
    process.exitCode = 1;
});
"""


NODE_THEME_TEST = r"""
'use strict';

const fs = require('fs');
const vm = require('vm');
const assert = require('assert');

const html = fs.readFileSync(process.argv[2], 'utf8');
const match = html.match(/<script>\s*([\s\S]*?)\s*<\/script>/);
assert(match, 'predictions.html should contain an inline theme script');
const source = match[1];
assert.match(source, /THEME_KEY = 'oobir_theme'/);
assert.match(source, /function getPreferredTheme/);

function boot(options) {
    options = options || {};
    const attributes = {};
    const storage = new Map(Object.entries(options.storage || {}));
    const queries = [];
    const listeners = {};
    const toggle = options.hasToggle === false ? null : {
        textContent: '',
        addEventListener: function (name, handler) {
            if (!listeners[name]) { listeners[name] = []; }
            listeners[name].push(handler);
        }
    };
    const document = {
        documentElement: {
            setAttribute: function (name, value) {
                attributes[name] = String(value);
            },
            getAttribute: function (name) {
                return Object.prototype.hasOwnProperty.call(attributes, name)
                    ? attributes[name]
                    : null;
            }
        },
        getElementById: function (id) {
            return id === 'theme-toggle' ? toggle : null;
        }
    };
    const window = {
        matchMedia: options.matchMedia === false ? undefined : function (query) {
            queries.push(query);
            return { matches: Boolean(options.prefersDark) };
        }
    };
    const sandbox = {
        window: window,
        document: document,
        localStorage: {
            getItem: function (key) {
                if (options.throwingStorage) throw new Error('storage blocked');
                return storage.has(key) ? storage.get(key) : null;
            },
            setItem: function (key, value) {
                if (options.throwingStorage) throw new Error('storage blocked');
                storage.set(key, String(value));
            }
        }
    };
    vm.createContext(sandbox);
    vm.runInContext(source, sandbox, { filename: 'predictions.html' });
    return {
        attributes: attributes,
        storage: storage,
        toggle: toggle,
        listeners: listeners,
        queries: queries
    };
}

// A stored theme wins over the OS preference and updates the button label.
const storedDark = boot({
    storage: { oobir_theme: 'dark' },
    prefersDark: false
});
assert.strictEqual(storedDark.attributes['data-theme'], 'dark');
assert.strictEqual(storedDark.toggle.textContent, '☀️');
assert.strictEqual(storedDark.storage.get('oobir_theme'), 'dark');
assert.strictEqual(storedDark.queries.length, 0);

const storedLight = boot({
    storage: { oobir_theme: 'light' },
    prefersDark: true
});
assert.strictEqual(storedLight.attributes['data-theme'], 'light');
assert.strictEqual(storedLight.toggle.textContent, '🌙');
assert.strictEqual(storedLight.storage.get('oobir_theme'), 'light');
assert.strictEqual(storedLight.queries.length, 0);

// Without a stored preference, matchMedia decides and the result is persisted.
const prefersDark = boot({ prefersDark: true });
assert.deepStrictEqual(prefersDark.queries, ['(prefers-color-scheme: dark)']);
assert.strictEqual(prefersDark.attributes['data-theme'], 'dark');
assert.strictEqual(prefersDark.toggle.textContent, '☀️');
assert.strictEqual(prefersDark.storage.get('oobir_theme'), 'dark');

const prefersLight = boot({ prefersDark: false });
assert.deepStrictEqual(prefersLight.queries, ['(prefers-color-scheme: dark)']);
assert.strictEqual(prefersLight.attributes['data-theme'], 'light');
assert.strictEqual(prefersLight.toggle.textContent, '🌙');
assert.strictEqual(prefersLight.storage.get('oobir_theme'), 'light');

// Clicking toggles the theme, label, and stored value both ways.
const toggled = boot({ prefersDark: false });
assert.strictEqual(toggled.listeners.click.length, 1);
toggled.listeners.click[0]();
assert.strictEqual(toggled.attributes['data-theme'], 'dark');
assert.strictEqual(toggled.toggle.textContent, '☀️');
assert.strictEqual(toggled.storage.get('oobir_theme'), 'dark');
toggled.listeners.click[0]();
assert.strictEqual(toggled.attributes['data-theme'], 'light');
assert.strictEqual(toggled.toggle.textContent, '🌙');
assert.strictEqual(toggled.storage.get('oobir_theme'), 'light');

// A page without the toggle still applies and stores the theme without error.
const missingToggle = boot({ hasToggle: false, prefersDark: true });
assert.strictEqual(missingToggle.toggle, null);
assert.strictEqual(missingToggle.listeners.click, undefined);
assert.strictEqual(missingToggle.attributes['data-theme'], 'dark');
assert.strictEqual(missingToggle.storage.get('oobir_theme'), 'dark');

// Blocked storage falls through to the system preference and still toggles.
const blockedDark = boot({ throwingStorage: true, prefersDark: true });
assert.strictEqual(blockedDark.attributes['data-theme'], 'dark');
assert.strictEqual(blockedDark.toggle.textContent, '☀️');
assert.strictEqual(blockedDark.storage.size, 0);
assert.strictEqual(blockedDark.listeners.click.length, 1);
blockedDark.listeners.click[0]();
assert.strictEqual(blockedDark.attributes['data-theme'], 'light');
assert.strictEqual(blockedDark.toggle.textContent, '🌙');

// With blocked storage and no matchMedia, the page falls back to light.
const blockedNoMedia = boot({ throwingStorage: true, matchMedia: false });
assert.strictEqual(blockedNoMedia.attributes['data-theme'], 'light');
assert.strictEqual(blockedNoMedia.toggle.textContent, '🌙');
assert.strictEqual(blockedNoMedia.queries.length, 0);

process.stdout.write('predictions inline theme tests passed\n');
"""


@unittest.skipUnless(shutil.which("node"), "node is required for predictions.js tests")
class TestPredictionsBehaviour(unittest.TestCase):
    """Run predictions.js so its requests, state, and renderers execute offline."""

    def test_predictions_js_in_node(self):
        with tempfile.TemporaryDirectory() as tmp_dir:
            script = Path(tmp_dir) / "predictions_node_test.js"
            script.write_text(NODE_TEST, encoding="utf-8")
            result = subprocess.run(
                [shutil.which("node"), str(script), str(PREDICTIONS_JS)],
                cwd=REPO_ROOT,
                capture_output=True,
                text=True,
                check=False,
            )

        self.assertEqual(
            result.returncode,
            0,
            "node predictions.js tests failed:\n"
            + (result.stdout or "")
            + (result.stderr or ""),
        )


@unittest.skipUnless(
    shutil.which("node"), "node is required for predictions inline script tests"
)
class TestPredictionsThemeToggleBehaviour(unittest.TestCase):
    """Run the predictions.html inline theme toggle in Node offline."""

    def test_inline_theme_toggle_in_node(self):
        with tempfile.TemporaryDirectory() as tmp_dir:
            script = Path(tmp_dir) / "predictions_theme_node_test.js"
            script.write_text(NODE_THEME_TEST, encoding="utf-8")
            result = subprocess.run(
                [shutil.which("node"), str(script), str(PAGE)],
                cwd=REPO_ROOT,
                capture_output=True,
                text=True,
                check=False,
            )

        self.assertEqual(
            result.returncode,
            0,
            "node predictions.html theme toggle tests failed:\n"
            + (result.stdout or "")
            + (result.stderr or ""),
        )


class TestPredictionsPageContract(unittest.TestCase):
    """The page must load the shared API base before the predictions script."""

    def test_page_loads_config_before_predictions(self):
        html = PAGE.read_text(encoding="utf-8")
        config = '<script src="config.js"></script>'
        predictions = '<script src="predictions.js'
        self.assertIn(config, html)
        self.assertIn(predictions, html)
        self.assertLess(html.index(config), html.index(predictions))

    def test_page_keeps_theme_toggle_inline_script(self):
        html = PAGE.read_text(encoding="utf-8")
        self.assertRegex(
            html,
            r"<script>\s*[\s\S]*?THEME_KEY = 'oobir_theme'[\s\S]*?</script>",
            "the page should keep its inline theme-toggle script",
        )


if __name__ == "__main__":
    unittest.main()
