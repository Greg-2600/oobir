"""Execute the options page's inline script in Node.

``web/options.html`` owns the normal-distribution helpers, the Black-Scholes
price and Greeks, the risk-neutral probability helpers, the strategy P&L
diagram, the leg builder, the option-chain renderer, and the snapshot/chain
request flow. Until now the offline suite only checked that the page existed,
so none of that logic ever ran. These tests extract the inline script, load it
in a small DOM with stubbed fetch and a canvas context, and assert the
calculations against hand-worked values. They use no network, no browser, and
no live market data.
"""

import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
PAGE = REPO_ROOT / "web" / "options.html"

NODE_TEST = r"""
'use strict';

const fs = require('fs');
const vm = require('vm');
const assert = require('assert');

const html = fs.readFileSync(process.argv[2], 'utf8');
const match = html.match(/<script>\s*([\s\S]*?)\s*<\/script>/);
assert.ok(match, 'options.html should contain an inline script');

const nodes = new Map();
function node(id) {
    if (!nodes.has(id)) {
        const calls = { fillText: [], fillRect: 0, stroke: 0, clearRect: 0 };
        nodes.set(id, {
            id: id,
            value: '',
            style: {},
            innerHTML: '',
            textContent: '',
            width: 0,
            height: 0,
            offsetWidth: 400,
            offsetHeight: 300,
            listeners: {},
            addEventListener: function (name, handler) {
                if (!this.listeners[name]) this.listeners[name] = [];
                this.listeners[name].push(handler);
            },
            getContext: function () {
                if (!this._context) {
                    this._context = {
                        calls: calls,
                        clearRect: function () { calls.clearRect += 1; },
                        beginPath: function () {},
                        moveTo: function () {},
                        lineTo: function () {},
                        closePath: function () {},
                        fill: function () {},
                        stroke: function () { calls.stroke += 1; },
                        fillRect: function () { calls.fillRect += 1; },
                        fillText: function (value) { calls.fillText.push(String(value)); },
                        setLineDash: function () {}
                    };
                }
                return this._context;
            }
        });
    }
    return nodes.get(id);
}

function response(body) {
    return {
        ok: true,
        status: 200,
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

function snapFor(price) {
    return response({ fundamentals: { currentPrice: price } });
}

function chainFor(strike) {
    return response({
        calls: [{
            strike: strike,
            lastPrice: 1,
            impliedVolatility: 0.2,
            bid: 1,
            ask: 1,
            volume: 1,
            openInterest: 1,
            expirationDate: '2026-06-18'
        }]
    });
}

const storage = {};
const resizeListeners = [];
const documentElement = { attributes: {}, setAttribute: function (name, value) {
    this.attributes[name] = String(value);
} };

const sandbox = {
    AbortController: AbortController,
    console: console,
    document: {
        getElementById: node,
        documentElement: documentElement,
        addEventListener: function () {}
    },
    window: {
        OOBIR_API_BASE: '',
        location: {
            origin: 'http://example.test',
            pathname: '/options.html'
        },
        matchMedia: function () {
            return { matches: false };
        },
        addEventListener: function (name, handler) {
            if (name === 'resize') resizeListeners.push(handler);
        }
    },
    localStorage: {
        getItem: function (key) {
            return Object.prototype.hasOwnProperty.call(storage, key)
                ? storage[key]
                : null;
        },
        setItem: function (key, value) {
            storage[key] = String(value);
        }
    },
    fetch: function () {
        throw new Error('fetch was not stubbed');
    }
};
vm.createContext(sandbox);
vm.runInContext(match[1], sandbox, { filename: 'options.html' });

const page = sandbox;

function closeTo(actual, expected, label, epsilon) {
    const tolerance = epsilon === undefined ? 1e-12 : epsilon;
    assert.ok(
        Math.abs(actual - expected) <= tolerance,
        label + ': ' + actual + ' != ' + expected
    );
}

function legs() {
    return vm.runInContext('legs', sandbox);
}

function setLegs(value) {
    vm.runInContext('legs = ' + JSON.stringify(value) + ';', sandbox);
}

function setState(name, value) {
    vm.runInContext(name + ' = ' + JSON.stringify(value) + ';', sandbox);
}

// ─── Normal distribution ─────────────────────────────────────────────────────

closeTo(page.normCDF(0), 0.5, 'normCDF(0)', 1e-9);
closeTo(page.normCDF(1.96), 0.9750021048517796, 'normCDF(1.96)', 1e-7);
closeTo(page.normCDF(-1.96), 1 - page.normCDF(1.96), 'normCDF symmetry', 1e-12);
closeTo(page.normPDF(0), 1 / Math.sqrt(2 * Math.PI), 'normPDF(0)');
closeTo(page.normPDF(2), page.normPDF(-2), 'normPDF symmetry');

// ─── Black-Scholes price ─────────────────────────────────────────────────────

// Expired or zero-volatility options are worth their intrinsic value.
assert.strictEqual(page.bsPrice(100, 90, 0, 0.05, 0.2, 'call'), 10);
assert.strictEqual(page.bsPrice(100, 90, 0, 0.05, 0.2, 'put'), 0);
assert.strictEqual(page.bsPrice(90, 100, 1, 0.05, 0, 'call'), 0);
assert.strictEqual(page.bsPrice(90, 100, 1, 0.05, 0, 'put'), 10);

// At-the-money calls and puts match at a zero rate.
closeTo(
    page.bsPrice(100, 100, 1, 0, 0.2, 'call'),
    7.965567455405804,
    'ATM call',
    1e-4
);
closeTo(
    page.bsPrice(100, 100, 1, 0, 0.2, 'put'),
    7.965567455405804,
    'ATM put',
    1e-4
);
// A worked example with a non-zero rate.
closeTo(
    page.bsPrice(100, 105, 0.5, 0.05, 0.25, 'call'),
    5.9884904209664285,
    'OTM call',
    1e-4
);

// Put-call parity: C - P = S - K * exp(-rT).
const parityCall = page.bsPrice(100, 105, 0.5, 0.05, 0.25, 'call');
const parityPut = page.bsPrice(100, 105, 0.5, 0.05, 0.25, 'put');
closeTo(
    parityCall - parityPut,
    100 - 105 * Math.exp(-0.05 * 0.5),
    'put-call parity',
    1e-8
);

// ─── Greeks ──────────────────────────────────────────────────────────────────

const callGreeks = page.bsGreeks(100, 100, 1, 0, 0.2, 'call');
assert.strictEqual(callGreeks.delta, '0.5398');
assert.strictEqual(callGreeks.gamma, '0.0198');
assert.strictEqual(callGreeks.vega, '0.3970');
assert.strictEqual(callGreeks.theta, '-0.0109');

const putGreeks = page.bsGreeks(100, 100, 1, 0, 0.2, 'put');
assert.strictEqual(putGreeks.delta, '-0.4602');
assert.strictEqual(putGreeks.gamma, callGreeks.gamma);
assert.strictEqual(putGreeks.vega, callGreeks.vega);

// Expired contracts return step deltas and no time value.
const expiredCall = page.bsGreeks(100, 90, 0, 0.05, 0.2, 'call');
assert.strictEqual(expiredCall.delta, 1);
assert.strictEqual(expiredCall.gamma, 0);
assert.strictEqual(expiredCall.vega, 0);
assert.strictEqual(expiredCall.theta, 0);
assert.strictEqual(page.bsGreeks(90, 100, 0, 0.05, 0.2, 'call').delta, 0);
assert.strictEqual(page.bsGreeks(90, 100, 0, 0.05, 0.2, 'put').delta, -1);

// ─── Probability helpers ─────────────────────────────────────────────────────

assert.strictEqual(page.probAbove(110, 100, 0, 0.2), 1);
assert.strictEqual(page.probAbove(90, 100, 0, 0.2), 0);
assert.strictEqual(page.probBelow(90, 100, 0, 0.2), 1);
closeTo(
    page.probAbove(100, 110, 1, 0.2),
    0.2821214382854219,
    'probAbove OTM',
    1e-7
);
closeTo(
    page.probBelow(120, 110, 1, 0.2),
    0.3687910878407232,
    'probBelow ITM',
    1e-7
);
closeTo(
    page.probAbove(100, 100, 1, 0.2) + page.probBelow(100, 100, 1, 0.2),
    1,
    'above and below probabilities sum to one'
);

// ─── Probability widgets ─────────────────────────────────────────────────────

node('prob-s').value = '100';
node('prob-k').value = '110';
node('prob-t').value = '365';
node('prob-vol').value = '20';
page.calcProb();
assert.strictEqual(node('prob-result').style.display, '');
assert.strictEqual(node('prob-pct').textContent, '28.2%');
assert.strictEqual(
    node('prob-desc').textContent,
    'P(S_T > $110.00) over 365 days'
);
assert.strictEqual(node('prob-result-itm').style.display, 'none');

// Below the strike, ITM means finishing above the strike.
page.calcProbITM();
assert.strictEqual(node('prob-result-itm').style.display, '');
assert.strictEqual(node('prob-itm-pct').textContent, '28.2%');
assert.strictEqual(node('prob-itm-desc').textContent, 'P(option expires ITM)');

// Above the strike, ITM means finishing below the strike.
node('prob-s').value = '120';
page.calcProbITM();
assert.strictEqual(node('prob-itm-pct').textContent, '36.9%');

// ─── Greeks widget ───────────────────────────────────────────────────────────

node('greek-s').value = '100';
node('greek-k').value = '100';
node('greek-t').value = '365';
node('greek-vol').value = '20';
node('greek-r').value = '0';
node('greek-type').value = 'call';
page.calcGreeks();
assert.strictEqual(node('greeks-result').style.display, '');
assert.strictEqual(node('greek-delta').textContent, '0.5398');
assert.strictEqual(node('greek-gamma').textContent, '0.0198');
assert.strictEqual(node('greek-vega').textContent, '0.3970');
assert.strictEqual(node('greek-theta').textContent, '-0.0109');

node('greek-type').value = 'put';
page.calcGreeks();
assert.strictEqual(node('greek-delta').textContent, '-0.4602');

// ─── Leg builder ─────────────────────────────────────────────────────────────

assert.strictEqual(legs().length, 0);
node('leg-type').value = 'call';
node('leg-strike').value = '';
node('leg-premium').value = '';
page.addLeg();
assert.strictEqual(legs().length, 0, 'a missing strike or premium is ignored');
node('leg-strike').value = '0';
node('leg-premium').value = '2';
page.addLeg();
assert.strictEqual(legs().length, 0, 'a zero strike is ignored');

node('leg-strike').value = '105';
node('leg-premium').value = '2.5';
node('leg-qty').value = '2';
page.addLeg();
assert.strictEqual(legs().length, 1);
assert.strictEqual(node('leg-strike').value, '');
assert.strictEqual(node('leg-premium').value, '');
assert.strictEqual(node('leg-qty').value, '1');
assert.ok(
    node('leg-list').innerHTML.indexOf('CALL') !== -1,
    'the long call is rendered'
);
assert.ok(node('leg-list').innerHTML.indexOf('$105.00') !== -1);
assert.ok(
    node('leg-list').innerHTML.indexOf('× 2 contracts @ $2.50') !== -1,
    'quantity and premium are rendered'
);

page.adjustLeg(0, -5);
assert.strictEqual(legs()[0].qty, 1, 'quantity never drops below one');
page.adjustLeg(0, 1);
assert.strictEqual(legs()[0].qty, 2);

page.removeLeg(0);
assert.strictEqual(legs().length, 0);
assert.strictEqual(node('leg-list').innerHTML, '');
assert.strictEqual(node('mpl-box').style.display, 'none');

// ─── Presets ─────────────────────────────────────────────────────────────────

setState('currentStockPrice', 0);
page.applyPreset('straddle');
assert.strictEqual(legs().length, 0, 'presets need a loaded price');

setState('currentStockPrice', 100);
page.applyPreset('vertical_call');
assert.deepStrictEqual(
    JSON.parse(JSON.stringify(legs())),
    [
        { type: 'call', strike: 100, premium: 3, qty: 1 },
        { type: 'call', strike: 105, premium: 1, qty: -1 }
    ],
    'vertical call uses the ATM and 5% OTM strikes'
);
page.applyPreset('vertical_put');
assert.strictEqual(legs().length, 2);
assert.strictEqual(legs()[0].type, 'put');
assert.strictEqual(legs()[1].type, 'put');
assert.strictEqual(legs()[0].strike, 100);
assert.strictEqual(legs()[1].strike, 105);

page.applyPreset('straddle');
assert.deepStrictEqual(
    JSON.parse(JSON.stringify(legs())),
    [
        { type: 'call', strike: 100, premium: 5, qty: 1 },
        { type: 'put', strike: 100, premium: 5, qty: 1 }
    ]
);
page.applyPreset('strangle');
assert.deepStrictEqual(
    JSON.parse(JSON.stringify(legs())),
    [
        { type: 'put', strike: 95, premium: 3, qty: 1 },
        { type: 'call', strike: 105, premium: 3, qty: 1 }
    ]
);
page.clearLegs();
assert.strictEqual(legs().length, 0);

// ─── P&L diagram ─────────────────────────────────────────────────────────────

setState('currentStockPrice', 100);
setLegs([]);
const emptyStart = node('pli-canvas').getContext().calls.fillText.length;
page.drawPLDiagram();
assert.strictEqual(
    node('pli-canvas').getContext().calls.fillText.length,
    emptyStart,
    'an empty leg list draws nothing'
);

setLegs([{ type: 'call', strike: 100, premium: 5, qty: 1 }]);
page.drawPLDiagram();
const chartCalls = node('pli-canvas').getContext().calls;
assert.ok(chartCalls.fillText.length >= 6, 'the diagram is labelled');
assert.ok(chartCalls.stroke > 0, 'the payoff curve is stroked');
assert.strictEqual(node('mpl-box').style.display, '');
assert.strictEqual(node('mpl-profit-val').textContent, '+$35');
assert.strictEqual(node('mpl-loss-val').textContent, '-$5');
assert.strictEqual(node('pli-breakeven').textContent, 'Breakeven: $105.00');
assert.strictEqual(node('pli-max-profit').textContent, 'Max Profit: +$35');
assert.strictEqual(node('pli-max-loss').textContent, 'Max Loss: -$5');

// A short-only spread has no positive premium outlay, so both boxes stay zero.
setLegs([{ type: 'call', strike: 110, premium: 2, qty: -1 }]);
page.drawPLDiagram();
assert.strictEqual(node('mpl-profit-val').textContent, '+$0');
assert.strictEqual(node('mpl-loss-val').textContent, '-$0');

// The resize handler redraws only while legs exist.
assert.strictEqual(resizeListeners.length, 1);
const beforeRedraw = chartCalls.fillText.length;
resizeListeners[0]();
assert.ok(
    chartCalls.fillText.length > beforeRedraw,
    'resize redraws the payoff diagram'
);

// ─── Option chain ────────────────────────────────────────────────────────────

const chain = [
    {
        strike: 95,
        lastPrice: 6,
        impliedVolatility: 0.25,
        bid: 5.8,
        ask: 6.2,
        volume: 1200,
        openInterest: 3400,
        expirationDate: '2026-01-16'
    },
    {
        strike: 100,
        lastPrice: 3,
        impliedVolatility: 0.2,
        bid: 2.9,
        ask: 3.1,
        volume: 500,
        openInterest: 900
    },
    {
        strike: 105,
        lastPrice: 1,
        impliedVolatility: 0.22,
        bid: 0.9,
        ask: 1.1,
        volume: 0,
        openInterest: 0
    }
];
setState('optionChain', chain);
setState('currentStockPrice', 100);
node('prob-t').value = '365';
node('prob-vol').value = '20';
node('greek-r').value = '0';
page.renderChain();

assert.ok(
    node('chain-expiry').textContent.indexOf('2026-01-16') !== -1,
    'the expiry comes from the first contract'
);
const chainMarkup = node('chain-body').innerHTML;
assert.strictEqual((chainMarkup.match(/<tr/g) || []).length, 3);
assert.ok(chainMarkup.indexOf('$95.00') !== -1);
assert.ok(chainMarkup.indexOf('25.0%') !== -1);
assert.ok(chainMarkup.indexOf('$6.00') !== -1);
assert.ok(chainMarkup.indexOf('$5.80') !== -1);
assert.ok(chainMarkup.indexOf('$6.20') !== -1);
assert.ok(chainMarkup.indexOf('0.5398') !== -1, 'Greeks are filled in');
assert.strictEqual(
    (chainMarkup.match(/class="selected"/g) || []).length,
    1,
    'only the strike within 5% of spot is highlighted'
);
const selectedRow = chainMarkup.indexOf('<tr class="selected"');
assert.ok(selectedRow !== -1, 'one row is highlighted');
assert.ok(
    chainMarkup.slice(selectedRow, selectedRow + 200).indexOf('$100.00') !== -1,
    'the highlighted row is the ATM strike'
);

// Selecting a strike drives the Greeks inputs and adds a matching leg.
page.clearLegs();
node('greek-k').value = '';
node('prob-k').value = '';
page.selectStrike(105);
assert.strictEqual(node('greek-k').value, 105);
assert.strictEqual(node('prob-k').value, 105);
assert.strictEqual(legs().length, 1);
assert.strictEqual(legs()[0].type, 'call');
assert.strictEqual(legs()[0].strike, 105);
assert.strictEqual(legs()[0].premium, 1);
assert.ok(node('leg-list').innerHTML.indexOf('CALL') !== -1);

page.selectStrike(95);
assert.strictEqual(legs().length, 2);
assert.strictEqual(legs()[1].type, 'put');
assert.strictEqual(legs()[1].strike, 95);
assert.strictEqual(legs()[1].premium, 6);
assert.ok(node('leg-list').innerHTML.indexOf('PUT') !== -1);

// A strike with no matching contract still fills the Greeks but adds no leg.
page.clearLegs();
page.selectStrike(999);
assert.strictEqual(legs().length, 0);

// ─── Request flow ────────────────────────────────────────────────────────────

const urls = [];
sandbox.fetch = function (url) {
    urls.push(url);
    if (url.indexOf('/api/stock-snapshot/') !== -1) {
        return Promise.resolve(response({
            fundamentals: { currentPrice: 250, regularMarketPrice: 240 }
        }));
    }
    return Promise.resolve(response({ calls: chain }));
};

(async function main() {
    node('opt-ticker-input').value = ' msft ';
    await page.loadOptionChain();
    assert.deepStrictEqual(urls, [
        'http://example.test/api/stock-snapshot/MSFT',
        'http://example.test/api/option-chain/MSFT'
    ]);
    assert.strictEqual(
        vm.runInContext('currentTicker', sandbox),
        'MSFT',
        'the ticker is trimmed and uppercased'
    );
    assert.strictEqual(
        vm.runInContext('currentStockPrice', sandbox),
        250,
        'currentPrice wins over regularMarketPrice'
    );
    assert.strictEqual(node('prob-s').value, '250.00');
    assert.strictEqual(node('greek-s').value, '250.00');
    assert.strictEqual(node('opt-loading').style.display, 'none');
    assert.strictEqual(node('opt-content').style.display, '');
    assert.ok(
        node('chain-body').innerHTML.indexOf('$95.00') !== -1,
        'the fetched chain is rendered'
    );

    // An empty ticker avoids both requests.
    urls.length = 0;
    node('opt-ticker-input').value = '   ';
    await page.loadOptionChain();
    assert.strictEqual(urls.length, 0);

    // The snapshot price falls back to regularMarketPrice when needed.
    sandbox.fetch = function (url) {
        urls.push(url);
        if (url.indexOf('/api/stock-snapshot/') !== -1) {
            return Promise.resolve(response({
                fundamentals: { regularMarketPrice: 310 }
            }));
        }
        return Promise.resolve(response({ calls: [] }));
    };
    node('opt-ticker-input').value = 'opts';
    await page.loadOptionChain();
    assert.strictEqual(
        vm.runInContext('currentStockPrice', sandbox),
        310,
        'regularMarketPrice is the fallback'
    );
    assert.strictEqual(node('prob-s').value, '310.00');

    // A failed request leaves a readable message in the loading slot.
    sandbox.fetch = function () {
        return Promise.reject(new Error('offline'));
    };
    node('opt-ticker-input').value = 'fail';
    await page.loadOptionChain();
    assert.strictEqual(
        node('opt-loading').textContent,
        'Failed to load options for FAIL. Try again.'
    );
    assert.strictEqual(node('opt-content').style.display, 'none');

    // A newer ticker wins across both requests. The earlier snapshot and
    // chain must not replace the price, the chain, or the failure text.
    let slots = [];
    sandbox.fetch = function (url, init) {
        const slot = defer();
        slot.url = url;
        slot.signal = init && init.signal;
        slots.push(slot);
        return slot.promise;
    };
    node('opt-ticker-input').value = 'AAPL';
    let oldChain = page.loadOptionChain();
    node('opt-ticker-input').value = 'MSFT';
    let newChain = page.loadOptionChain();
    assert.strictEqual(slots.length, 4);
    assert.ok(slots[0].url.indexOf('/api/stock-snapshot/AAPL') !== -1, slots[0].url);
    assert.ok(slots[1].url.indexOf('/api/option-chain/AAPL') !== -1, slots[1].url);
    assert.ok(slots[2].url.indexOf('/api/stock-snapshot/MSFT') !== -1, slots[2].url);
    assert.ok(slots[3].url.indexOf('/api/option-chain/MSFT') !== -1, slots[3].url);
    assert.strictEqual(slots[0].signal, slots[1].signal);
    assert.notStrictEqual(slots[0].signal, slots[2].signal);
    assert.strictEqual(slots[0].signal.aborted, true);
    assert.strictEqual(slots[2].signal.aborted, false);
    slots[2].resolve(snapFor(410));
    slots[3].resolve(chainFor(410));
    await newChain;
    assert.strictEqual(vm.runInContext('currentStockPrice', sandbox), 410);
    assert.strictEqual(vm.runInContext('currentTicker', sandbox), 'MSFT');
    assert.ok(node('chain-body').innerHTML.indexOf('$410.00') !== -1);
    const chainHtml = node('chain-body').innerHTML;
    const contentDisplay = node('opt-content').style.display;
    slots[0].resolve(snapFor(111));
    slots[1].resolve(chainFor(111));
    await oldChain;
    await settle();
    assert.strictEqual(vm.runInContext('currentStockPrice', sandbox), 410);
    assert.strictEqual(vm.runInContext('currentTicker', sandbox), 'MSFT');
    assert.strictEqual(node('chain-body').innerHTML, chainHtml);
    assert.strictEqual(node('opt-content').style.display, contentDisplay);
    assert.strictEqual(node('chain-body').innerHTML.indexOf('$111.00'), -1);
    assert.strictEqual(node('prob-s').value, '410.00');
    assert.strictEqual(node('greek-s').value, '410.00');

    // Reloading the same ticker still drops the earlier pair. A ticker check
    // alone would let that pair through.
    slots = [];
    node('opt-ticker-input').value = 'AAPL';
    const firstAapl = page.loadOptionChain();
    const secondAapl = page.loadOptionChain();
    assert.strictEqual(slots[0].signal.aborted, true);
    slots[2].resolve(snapFor(222));
    slots[3].resolve(chainFor(220));
    await secondAapl;
    slots[0].resolve(snapFor(111));
    slots[1].resolve(chainFor(110));
    await firstAapl;
    await settle();
    assert.strictEqual(vm.runInContext('currentStockPrice', sandbox), 222);
    assert.strictEqual(vm.runInContext('currentTicker', sandbox), 'AAPL');
    assert.ok(node('chain-body').innerHTML.indexOf('$220.00') !== -1);
    assert.strictEqual(node('chain-body').innerHTML.indexOf('$110.00'), -1);

    // A stale rejection must not replace the newer chain with an error.
    slots = [];
    node('opt-loading').textContent = 'loading options';
    node('opt-ticker-input').value = 'AAPL';
    const oldFail = page.loadOptionChain();
    node('opt-ticker-input').value = 'MSFT';
    const newOk = page.loadOptionChain();
    slots[2].resolve(snapFor(410));
    slots[3].resolve(chainFor(410));
    await newOk;
    slots[0].reject(new Error('offline'));
    slots[1].reject(new Error('offline'));
    await oldFail;
    await settle();
    assert.strictEqual(node('opt-loading').textContent, 'loading options');
    assert.strictEqual(vm.runInContext('currentStockPrice', sandbox), 410);
    assert.strictEqual(vm.runInContext('currentTicker', sandbox), 'MSFT');

    // Aborting the previous pair must not flash the failure message while
    // the newer load is still in flight, or after it renders.
    slots = [];
    sandbox.fetch = function (_url, init) {
        const slot = defer();
        slots.push(slot);
        if (init && init.signal) {
            init.signal.addEventListener('abort', function () {
                slot.reject(abortError());
            });
        }
        return slot.promise;
    };
    node('opt-loading').textContent = 'loading options';
    node('opt-ticker-input').value = 'AAPL';
    const abortedOpts = page.loadOptionChain();
    node('opt-ticker-input').value = 'MSFT';
    const liveOpts = page.loadOptionChain();
    await settle();
    assert.strictEqual(node('opt-loading').textContent, 'loading options');
    slots[2].resolve(snapFor(410));
    slots[3].resolve(chainFor(410));
    await Promise.all([abortedOpts, liveOpts]);
    assert.strictEqual(node('opt-loading').textContent, 'loading options');
    assert.strictEqual(vm.runInContext('currentTicker', sandbox), 'MSFT');
    assert.strictEqual(node('opt-content').style.display, '');
    assert.ok(node('chain-body').innerHTML.indexOf('$410.00') !== -1);

    sandbox.fetch = function () {
        return Promise.reject(abortError());
    };
    node('opt-loading').textContent = 'loading options';
    node('opt-ticker-input').value = 'QQQ';
    await page.loadOptionChain();
    assert.strictEqual(node('opt-loading').textContent, 'loading options');
    assert.strictEqual(node('opt-content').style.display, 'none');
    assert.strictEqual(vm.runInContext('currentTicker', sandbox), 'QQQ');

    // ─── Theme ──────────────────────────────────────────────────────────────

    assert.strictEqual(documentElement.attributes['data-theme'], 'light');
    assert.strictEqual(storage['oobir_theme'], 'light');
    assert.strictEqual(node('theme-toggle').textContent, '🌙');
    const themeHandlers = node('theme-toggle').listeners.click || [];
    assert.strictEqual(themeHandlers.length, 1);
    themeHandlers[0]();
    assert.strictEqual(documentElement.attributes['data-theme'], 'dark');
    assert.strictEqual(storage['oobir_theme'], 'dark');
    assert.strictEqual(node('theme-toggle').textContent, '☀️');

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
            fetch: function () { throw new Error('fetch was not stubbed'); }
        });
        vm.createContext(blocked);
        vm.runInContext(match[1], blocked, { filename: 'options.html' });
    }

    delete documentElement.attributes['data-theme'];
    bootBlockedTheme({ matchMedia: false });
    assert.strictEqual(documentElement.attributes['data-theme'], 'light');
    assert.strictEqual(node('theme-toggle').textContent, '🌙');
    const blockedOptionHandlers = node('theme-toggle').listeners.click;
    blockedOptionHandlers[blockedOptionHandlers.length - 1]();
    assert.strictEqual(documentElement.attributes['data-theme'], 'dark');
    assert.strictEqual(node('theme-toggle').textContent, '☀️');

    bootBlockedTheme({ prefersDark: true });
    assert.strictEqual(documentElement.attributes['data-theme'], 'dark');
    assert.strictEqual(node('theme-toggle').textContent, '☀️');

    process.stdout.write('options node tests passed\n');
})().catch(function (error) {
    console.error(error);
    process.exit(1);
});
"""


@unittest.skipUnless(shutil.which("node"), "node is required for options tests")
class TestOptionsBehaviour(unittest.TestCase):
    """Run the options page script so its math, P&L, and chain logic execute."""

    def test_inline_script_in_node(self):
        page_source = PAGE.read_text(encoding="utf-8")
        self.assertRegex(
            page_source,
            r"<script>\s*[\s\S]*?bsPrice[\s\S]*?</script>",
            "the page should keep its inline options script",
        )

        with tempfile.TemporaryDirectory() as tmp_dir:
            script = Path(tmp_dir) / "options_node_test.js"
            script.write_text(NODE_TEST, encoding="utf-8")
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
            "node options tests failed:\n"
            + (result.stdout or "")
            + (result.stderr or ""),
        )


class TestOptionsPageContract(unittest.TestCase):
    """The page must load the shared API base before its inline script."""

    def test_page_loads_config_before_inline_script(self):
        html = PAGE.read_text(encoding="utf-8")
        config = '<script src="config.js"></script>'
        inline = "<script>\n"
        self.assertIn(config, html)
        self.assertIn(inline, html)
        self.assertLess(html.index(config), html.index(inline))


if __name__ == "__main__":
    unittest.main()
