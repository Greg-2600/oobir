"""Execute the calendar page's inline script in Node.

``web/calendar.html`` owns the macro-event window, the date labels, the event
and reaction renderers, the earnings loader, the price chart, the detail modal,
and the theme toggle. The other offline tests only check the page markup, so
none of that browser logic ran. These tests load the real inline script in a
small deterministic DOM with a fixed clock and stubbed ``fetch``. They use no
network, no browser, and no live market data.
"""

import os
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
PAGE = REPO_ROOT / "web" / "calendar.html"

NODE_TEST = r"""
'use strict';

const fs = require('fs');
const vm = require('vm');
const assert = require('assert');

const html = fs.readFileSync(process.argv[2], 'utf8');
const match = html.match(/<script>\s*([\s\S]*?)\s*<\/script>/);
assert(match, 'calendar.html should contain an inline script');

const nodes = new Map();
const canvasCalls = [];
const canvasContext = {
    clearRect: function () { canvasCalls.push(['clearRect']); },
    beginPath: function () { canvasCalls.push(['beginPath']); },
    moveTo: function (x, y) { canvasCalls.push(['moveTo', x, y]); },
    lineTo: function (x, y) { canvasCalls.push(['lineTo', x, y]); },
    stroke: function () { canvasCalls.push(['stroke']); },
    fillText: function (text, x, y) { canvasCalls.push(['fillText', text, x, y]); },
    setLineDash: function (dash) { canvasCalls.push(['setLineDash', dash]); },
    arc: function (x, y, radius) { canvasCalls.push(['arc', x, y, radius]); },
    fill: function () { canvasCalls.push(['fill']); }
};

function makeNode(id) {
    return {
        id: id || '',
        innerHTML: '',
        textContent: '',
        value: '',
        style: {},
        dataset: {},
        width: 0,
        height: 0,
        offsetWidth: 600,
        offsetHeight: 240,
        listeners: {},
        classList: {
            _classes: new Set(),
            add: function (name) { this._classes.add(name); },
            remove: function (name) { this._classes.delete(name); },
            contains: function (name) { return this._classes.has(name); },
            toggle: function (name, force) {
                if (force === undefined) {
                    if (this._classes.has(name)) this._classes.delete(name);
                    else this._classes.add(name);
                } else if (force) {
                    this._classes.add(name);
                } else {
                    this._classes.delete(name);
                }
            }
        },
        getContext: function () { return canvasContext; },
        addEventListener: function (name, handler) {
            if (!this.listeners[name]) this.listeners[name] = [];
            this.listeners[name].push(handler);
        }
    };
}

function node(id) {
    if (!nodes.has(id)) nodes.set(id, makeNode(id));
    return nodes.get(id);
}

['cal-ticker', 'cal-placeholder', 'cal-content', 'fed-events', 'macro-events',
 'earnings-events', 'reaction-summary', 'cal-canvas', 'modal-event-name',
 'modal-event-desc', 'modal-reaction', 'event-modal', 'theme-toggle']
    .forEach(node);
node('event-modal').classList.add('hidden');
node('cal-ticker').value = 'SPY';

const documentListeners = {};
const documentAttributes = {};
const localStorageValues = new Map();
const documentStub = {
    documentElement: {
        setAttribute: function (name, value) {
            documentAttributes[name] = value;
        }
    },
    getElementById: node,
    addEventListener: function (name, handler) {
        if (!documentListeners[name]) documentListeners[name] = [];
        documentListeners[name].push(handler);
    }
};

// Freeze "now" so the 60-day window and date labels stay deterministic. The
// tests move the clock later to reach the no-upcoming-events states.
let nowIso = '2024-01-02T12:00:00';
const HostDate = Date;
class FakeDate extends HostDate {
    constructor(...args) {
        if (args.length === 0) super(nowIso);
        else super(...args);
    }
}

const sandbox = {
    AbortController: AbortController,
    console: console,
    Date: FakeDate,
    localStorage: {
        getItem: function (key) {
            return localStorageValues.has(key) ? localStorageValues.get(key) : null;
        },
        setItem: function (key, value) { localStorageValues.set(key, value); }
    },
    document: documentStub,
    window: {
        OOBIR_API_BASE: '',
        location: { origin: 'http://example.test' },
        matchMedia: function () {
            return { matches: false };
        }
    },
    // Every request must be stubbed by the individual test.
    fetch: function () { return Promise.reject(new Error('unstubbed fetch')); }
};
vm.createContext(sandbox);
vm.runInContext(match[1], sandbox, { filename: 'calendar.html' });

const page = sandbox;

function evalPage(code) {
    return vm.runInContext(code, sandbox);
}

function response(body, status) {
    status = status === undefined ? 200 : status;
    return {
        ok: status >= 200 && status < 300,
        status: status,
        json: function () { return Promise.resolve(body); }
    };
}

function emptyFetch() {
    return function () {
        return Promise.resolve(response({ earnings: [], data: [] }));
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

(async function main() {
    // Markup is escaped by the shared helper.
    assert.strictEqual(
        evalPage('escapeHtml(\'<&>"\')'),
        '&lt;&amp;&gt;&quot;'
    );
    assert.strictEqual(evalPage('escapeHtml("it\'s")'), 'it&#39;s');
    assert.strictEqual(evalPage('escapeHtml(null)'), '');

    // Event rows carry the local date label, description, and the average
    // reaction class for the event name.
    const fedItem = evalPage(
        'renderEventItem({name: "FOMC Meeting", date: "2024-01-30",' +
        ' description: "Federal Reserve policy meeting"}, "fed")'
    );
    assert.ok(fedItem.indexOf('event-item fed') !== -1);
    assert.ok(fedItem.indexOf('Jan 30') !== -1);
    assert.ok(fedItem.indexOf('Federal Reserve policy meeting') !== -1);
    assert.ok(fedItem.indexOf('+0.3%') !== -1);
    assert.ok(fedItem.indexOf('event-react pos') !== -1);

    const cpiItem = evalPage(
        'renderEventItem({name: "CPI Report", date: "2024-01-11",' +
        ' description: "Consumer Price Index"}, "cpi")'
    );
    assert.ok(cpiItem.indexOf('Jan 11') !== -1);
    assert.ok(cpiItem.indexOf('-0.2%') !== -1);
    assert.ok(cpiItem.indexOf('event-react neg') !== -1);

    const unknownItem = evalPage(
        'renderEventItem({name: "GDP Report", date: "2024-01-25",' +
        ' description: "Gross domestic product"}, "cpi")'
    );
    assert.ok(unknownItem.indexOf('—') !== -1);
    assert.ok(unknownItem.indexOf('event-react neu') !== -1);

    // On 2 January the Fed list keeps the 30 January meeting and drops the
    // 19 March meeting, which is outside the 60-day window.
    sandbox.fetch = emptyFetch();
    page.renderEvents('SPY');
    let fed = node('fed-events').innerHTML;
    let macro = node('macro-events').innerHTML;
    assert.ok(fed.indexOf('FOMC Meeting') !== -1);
    assert.ok(fed.indexOf('Jan 30') !== -1);
    assert.ok(fed.indexOf('Mar 19') === -1);
    assert.ok(macro.indexOf('NFP Report') !== -1);
    assert.ok(macro.indexOf('CPI Report') !== -1);
    assert.ok(macro.indexOf('Jan 5') !== -1);
    assert.ok(macro.indexOf('Feb 13') !== -1);
    assert.ok(macro.indexOf('event-item jobs') !== -1);
    assert.ok(macro.indexOf('event-item cpi') !== -1);

    const summary = node('reaction-summary').innerHTML;
    assert.ok(summary.indexOf('FOMC Meeting') !== -1);
    assert.ok(summary.indexOf('Avg next-day: +0.3%') !== -1);
    assert.ok(summary.indexOf('CPI Report') !== -1);
    assert.ok(summary.indexOf('Avg next-day: -0.2%') !== -1);
    assert.ok(summary.indexOf('NFP Report') !== -1);
    assert.ok(summary.indexOf('Avg next-day: +0.1%') !== -1);

    // A clock after the checked-in events shows both empty states.
    nowIso = '2027-01-01T12:00:00';
    page.renderEvents('SPY');
    assert.strictEqual(
        node('fed-events').innerHTML,
        '<div class="empty-state" style="padding:20px">' +
        '<h2>No FOMC meetings in next 60 days</h2></div>'
    );
    assert.strictEqual(
        node('macro-events').innerHTML,
        '<div class="empty-state" style="padding:20px">' +
        '<h2>No macro events in next 60 days</h2></div>'
    );
    nowIso = '2024-01-02T12:00:00';
    page.renderEvents('SPY');

    // Earnings accept an object payload, keep only the next 60 days, sort by
    // date, cap at ten rows, and fall back for ticker and time.
    let requested = [];
    sandbox.fetch = function (url) {
        requested.push(url);
        assert.ok(url.endsWith('/api/calendar/AAPL'), url);
        return Promise.resolve(response({
            earnings: [
                { date: '2024-01-25', ticker: '<b>AAPL</b>', time: '<i>After Close</i>' },
                { date: '2024-01-15', ticker: 'AAPL', time: 'Before Open' },
                { earningsDate: '2024-01-20' },
                { date: '2023-12-01', ticker: 'OLD' },
                { date: '2024-05-01', ticker: 'FAR' }
            ]
        }));
    };
    await page.fetchEarnings('AAPL');
    assert.deepStrictEqual(requested, ['http://example.test/api/calendar/AAPL']);
    const earnings = node('earnings-events').innerHTML;
    assert.strictEqual((earnings.match(/event-item earnings/g) || []).length, 3);
    assert.ok(earnings.indexOf('Jan 15') !== -1);
    assert.ok(earnings.indexOf('Jan 25') !== -1);
    assert.ok(earnings.indexOf('Jan 20') !== -1);
    assert.ok(earnings.indexOf('Jan 15') < earnings.indexOf('Jan 20'));
    assert.ok(earnings.indexOf('Jan 20') < earnings.indexOf('Jan 25'));
    assert.ok(earnings.indexOf('Before Open') !== -1);
    assert.ok(earnings.indexOf('Time TBD') !== -1);
    assert.ok(earnings.indexOf('&lt;b&gt;AAPL&lt;/b&gt; Earnings') !== -1);
    assert.ok(earnings.indexOf('&lt;i&gt;After Close&lt;/i&gt;') !== -1);
    assert.ok(earnings.indexOf('OLD') === -1);
    assert.ok(earnings.indexOf('FAR') === -1);

    // A bare array is the other accepted payload shape.
    sandbox.fetch = function () {
        return Promise.resolve(response([
            { date: '2024-02-01', ticker: 'MSFT', time: 'TBD' }
        ]));
    };
    await page.fetchEarnings('AAPL');
    assert.ok(node('earnings-events').innerHTML.indexOf('MSFT Earnings') !== -1);

    // Ten rows is the display cap.
    const many = [];
    for (let i = 0; i < 12; i++) {
        many.push({
            date: '2024-01-' + String(10 + i).padStart(2, '0'),
            ticker: 'T' + i
        });
    }
    sandbox.fetch = function () {
        return Promise.resolve(response({ earnings: many }));
    };
    await page.fetchEarnings('AAPL');
    assert.strictEqual(
        (node('earnings-events').innerHTML.match(/event-item earnings/g) || []).length,
        10
    );

    // Empty earnings are distinct from a failed request.
    sandbox.fetch = function () {
        return Promise.resolve(response({ earnings: [] }));
    };
    await page.fetchEarnings('MSFT');
    assert.strictEqual(
        node('earnings-events').innerHTML,
        '<div class="empty-state" style="padding:20px">' +
        '<h2>No earnings in next 60 days</h2></div>'
    );

    // Non-2xx and rejected requests share the failure state.
    sandbox.fetch = function () {
        return Promise.resolve(response(null, 502));
    };
    await page.fetchEarnings('AAPL');
    assert.strictEqual(
        node('earnings-events').innerHTML,
        '<div class="empty-state" style="padding:20px">' +
        '<h2>Could not load earnings</h2></div>'
    );
    sandbox.fetch = function () {
        return Promise.reject(new Error('down'));
    };
    await page.fetchEarnings('AAPL');
    assert.strictEqual(
        node('earnings-events').innerHTML,
        '<div class="empty-state" style="padding:20px">' +
        '<h2>Could not load earnings</h2></div>'
    );

    // The price loader accepts a {data: []} payload and a bare array.
    canvasCalls.length = 0;
    sandbox.fetch = function (url) {
        assert.ok(url.endsWith('/api/price-history/SPY?days=365'), url);
        return Promise.resolve(response({
            data: [
                { Date: '2024-01-04', Close: 100 },
                { Date: '2024-01-11', Close: 102 },
                { Date: '2024-01-30', Close: 101 }
            ]
        }));
    };
    await page.loadSpyChart('SPY');
    assert.strictEqual(evalPage('spyData.length'), 3);
    assert.strictEqual(node('cal-canvas').width, 1200);
    assert.strictEqual(node('cal-canvas').height, 480);
    const arcs = canvasCalls.filter(function (call) { return call[0] === 'arc'; });
    assert.strictEqual(arcs.length, 2, 'CPI and FOMC markers should be drawn');
    assert.ok(canvasCalls.some(function (call) { return call[0] === 'fillText'; }));

    sandbox.fetch = function () {
        return Promise.resolve(response([
            { Date: '2024-02-01', Close: 101 },
            { Date: '2024-02-02', Close: 103 }
        ]));
    };
    await page.loadSpyChart('SPY');
    assert.strictEqual(evalPage('spyData.length'), 2);

    // A failed or rejected price request leaves the chart alone.
    canvasCalls.length = 0;
    sandbox.fetch = function () {
        return Promise.resolve(response(null, 503));
    };
    await page.loadSpyChart('SPY');
    assert.deepStrictEqual(canvasCalls, []);

    sandbox.fetch = function () {
        return Promise.reject(new Error('down'));
    };
    await page.loadSpyChart('SPY');
    assert.deepStrictEqual(canvasCalls, []);

    // An empty series clears the canvas and stops before the axes.
    canvasCalls.length = 0;
    evalPage('spyData = []');
    evalPage('drawCalChart()');
    assert.deepStrictEqual(
        canvasCalls.map(function (call) { return call[0]; }),
        ['clearRect']
    );

    // Loading a ticker normalises the input, reveals the content, and requests
    // both the earnings calendar and the price history.
    requested = [];
    sandbox.fetch = function (url) {
        requested.push(url);
        if (url.indexOf('/api/calendar/') !== -1) {
            return Promise.resolve(response({ earnings: [] }));
        }
        return Promise.resolve(response({ data: [] }));
    };
    node('cal-placeholder').style.display = '';
    node('cal-content').style.display = 'none';
    node('cal-ticker').value = ' qqq ';
    await page.loadCalendar();
    assert.deepStrictEqual(requested, [
        'http://example.test/api/calendar/QQQ',
        'http://example.test/api/price-history/QQQ?days=365'
    ]);
    assert.strictEqual(node('cal-placeholder').style.display, 'none');
    assert.strictEqual(node('cal-content').style.display, '');

    // A blank ticker falls back to SPY.
    requested = [];
    node('cal-ticker').value = '   ';
    await page.loadCalendar();
    assert.ok(requested[0].endsWith('/api/calendar/SPY'), requested[0]);
    assert.ok(requested[1].endsWith('/api/price-history/SPY?days=365'), requested[1]);

    // A later earnings ticker wins. The earlier payload and its error must
    // not replace the list, and an abort must not show the failure state.
    const loadingEarnings = '<div class="empty-state" style="padding:20px">' +
        '<h2>Loading earnings calendar...</h2></div>';
    let slots = [];
    sandbox.fetch = function (url, init) {
        const slot = defer();
        slot.url = url;
        slot.signal = init && init.signal;
        slots.push(slot);
        return slot.promise;
    };
    node('earnings-events').innerHTML = loadingEarnings;
    let oldEarn = page.fetchEarnings('AAPL');
    let newEarn = page.fetchEarnings('MSFT');
    assert.strictEqual(slots.length, 2);
    assert.ok(slots[0].url.endsWith('/api/calendar/AAPL'), slots[0].url);
    assert.ok(slots[1].url.endsWith('/api/calendar/MSFT'), slots[1].url);
    assert.strictEqual(slots[0].signal.aborted, true);
    assert.strictEqual(slots[1].signal.aborted, false);
    slots[1].resolve(response({
        earnings: [{ date: '2024-01-20', ticker: 'MSFT', time: 'AM' }]
    }));
    await newEarn;
    const msftEarnings = node('earnings-events').innerHTML;
    assert.ok(msftEarnings.indexOf('MSFT Earnings') !== -1, msftEarnings);
    assert.strictEqual(msftEarnings.indexOf('AAPL'), -1, msftEarnings);
    slots[0].resolve(response({
        earnings: [{ date: '2024-01-18', ticker: 'AAPL', time: 'PM' }]
    }));
    await oldEarn;
    await settle();
    assert.strictEqual(node('earnings-events').innerHTML, msftEarnings);

    slots = [];
    node('earnings-events').innerHTML = loadingEarnings;
    const staleEarnError = page.fetchEarnings('AAPL');
    const freshEarn = page.fetchEarnings('MSFT');
    slots[1].resolve(response({
        earnings: [{ date: '2024-01-20', ticker: 'MSFT', time: 'AM' }]
    }));
    await freshEarn;
    const keptEarnings = node('earnings-events').innerHTML;
    slots[0].reject(new Error('down'));
    await staleEarnError;
    await settle();
    assert.strictEqual(node('earnings-events').innerHTML, keptEarnings);
    assert.strictEqual(keptEarnings.indexOf('Could not load earnings'), -1);

    slots = [];
    sandbox.fetch = function (_url, init) {
        const slot = defer();
        slot.signal = init && init.signal;
        slots.push(slot);
        if (init && init.signal) {
            init.signal.addEventListener('abort', function () {
                slot.reject(abortError());
            });
        }
        return slot.promise;
    };
    node('earnings-events').innerHTML = loadingEarnings;
    const abortedEarn = page.fetchEarnings('AAPL');
    const liveEarn = page.fetchEarnings('MSFT');
    await settle();
    assert.strictEqual(node('earnings-events').innerHTML, loadingEarnings);
    slots[1].resolve(response({
        earnings: [{ date: '2024-01-20', ticker: 'MSFT', time: 'AM' }]
    }));
    await Promise.all([abortedEarn, liveEarn]);
    assert.ok(node('earnings-events').innerHTML.indexOf('MSFT Earnings') !== -1);
    assert.strictEqual(node('earnings-events').innerHTML.indexOf('Could not load earnings'), -1);
    assert.strictEqual(slots[0].signal.aborted, true);

    node('earnings-events').innerHTML = loadingEarnings;
    sandbox.fetch = function () {
        return Promise.reject(abortError());
    };
    await page.fetchEarnings('AAPL');
    assert.strictEqual(node('earnings-events').innerHTML, loadingEarnings);

    // A later chart ticker wins. The earlier series must not replace spyData,
    // and an abort must leave the newer series in place.
    slots = [];
    sandbox.fetch = function (url, init) {
        const slot = defer();
        slot.url = url;
        slot.signal = init && init.signal;
        slots.push(slot);
        return slot.promise;
    };
    evalPage('spyData = [{ Date: "2024-01-01", Close: 7 }]');
    let oldChart = page.loadSpyChart('SPY');
    let newChart = page.loadSpyChart('QQQ');
    assert.strictEqual(slots.length, 2);
    assert.ok(slots[0].url.indexOf('/api/price-history/SPY?days=365') !== -1, slots[0].url);
    assert.ok(slots[1].url.indexOf('/api/price-history/QQQ?days=365') !== -1, slots[1].url);
    assert.strictEqual(slots[0].signal.aborted, true);
    slots[1].resolve(response({
        data: [
            { Date: '2024-02-01', Close: 50 },
            { Date: '2024-02-02', Close: 55 }
        ]
    }));
    await newChart;
    assert.strictEqual(evalPage('spyData.length'), 2);
    assert.strictEqual(evalPage('spyData[0].Close'), 50);
    slots[0].resolve(response({
        data: [
            { Date: '2024-01-04', Close: 9 },
            { Date: '2024-01-05', Close: 8 },
            { Date: '2024-01-06', Close: 7 }
        ]
    }));
    await oldChart;
    await settle();
    assert.strictEqual(evalPage('spyData.length'), 2);
    assert.strictEqual(evalPage('spyData[0].Close'), 50);

    slots = [];
    sandbox.fetch = function (_url, init) {
        const slot = defer();
        slot.signal = init && init.signal;
        slots.push(slot);
        if (init && init.signal) {
            init.signal.addEventListener('abort', function () {
                slot.reject(abortError());
            });
        }
        return slot.promise;
    };
    evalPage('spyData = [{ Date: "2024-01-01", Close: 7 }]');
    const abortedChart = page.loadSpyChart('SPY');
    const liveChart = page.loadSpyChart('QQQ');
    await settle();
    assert.strictEqual(evalPage('spyData[0].Close'), 7);
    slots[1].resolve(response({
        data: [
            { Date: '2024-02-01', Close: 40 },
            { Date: '2024-02-02', Close: 42 }
        ]
    }));
    await Promise.all([abortedChart, liveChart]);
    assert.strictEqual(evalPage('spyData.length'), 2);
    assert.strictEqual(evalPage('spyData[0].Close'), 40);
    assert.strictEqual(slots[0].signal.aborted, true);

    sandbox.fetch = function () {
        return Promise.reject(abortError());
    };
    await page.loadSpyChart('SPY');
    assert.strictEqual(evalPage('spyData[0].Close'), 40);

    // Loading a new ticker aborts both in-flight calls. The older calendar
    // and price payload must not overwrite the newer ones.
    slots = [];
    sandbox.fetch = function (url, init) {
        const slot = defer();
        slot.url = url;
        slot.signal = init && init.signal;
        slots.push(slot);
        return slot.promise;
    };
    node('cal-ticker').value = 'AAPL';
    const firstCal = page.loadCalendar();
    node('cal-ticker').value = 'MSFT';
    const secondCal = page.loadCalendar();
    assert.strictEqual(slots.length, 4);
    const aaplEarn = slots.filter(function (slot) {
        return slot.url.indexOf('/api/calendar/AAPL') !== -1;
    })[0];
    const aaplPrice = slots.filter(function (slot) {
        return slot.url.indexOf('/api/price-history/AAPL') !== -1;
    })[0];
    const msftEarn = slots.filter(function (slot) {
        return slot.url.indexOf('/api/calendar/MSFT') !== -1;
    })[0];
    const msftPrice = slots.filter(function (slot) {
        return slot.url.indexOf('/api/price-history/MSFT') !== -1;
    })[0];
    assert.ok(aaplEarn && aaplPrice && msftEarn && msftPrice);
    assert.strictEqual(aaplEarn.signal.aborted, true);
    assert.strictEqual(aaplPrice.signal.aborted, true);
    assert.strictEqual(msftEarn.signal.aborted, false);
    assert.strictEqual(msftPrice.signal.aborted, false);
    msftEarn.resolve(response({
        earnings: [{ date: '2024-01-20', ticker: 'MSFT', time: 'AM' }]
    }));
    msftPrice.resolve(response({
        data: [
            { Date: '2024-02-01', Close: 40 },
            { Date: '2024-02-02', Close: 42 }
        ]
    }));
    await secondCal;
    await settle();
    aaplEarn.resolve(response({
        earnings: [{ date: '2024-01-18', ticker: 'AAPL', time: 'PM' }]
    }));
    aaplPrice.resolve(response({
        data: [
            { Date: '2024-01-04', Close: 9 },
            { Date: '2024-01-05', Close: 8 },
            { Date: '2024-01-06', Close: 1 }
        ]
    }));
    await firstCal;
    await settle();
    assert.ok(node('earnings-events').innerHTML.indexOf('MSFT Earnings') !== -1);
    assert.strictEqual(node('earnings-events').innerHTML.indexOf('AAPL'), -1);
    assert.strictEqual(node('earnings-events').innerHTML.indexOf('Could not load earnings'), -1);
    assert.strictEqual(evalPage('spyData.length'), 2);
    assert.strictEqual(evalPage('spyData[0].Close'), 40);

    // The modal fills the known reaction, marks unknown names, and toggles the
    // hidden class. Escape closes it and other keys do not.
    page.openModal('CPI Report');
    assert.strictEqual(node('modal-event-name').textContent, 'CPI Report');
    assert.strictEqual(
        node('modal-event-desc').textContent,
        'Slight volatility, hotter than expected = bearish'
    );
    assert.ok(node('modal-reaction').innerHTML.indexOf('-0.2%') !== -1);
    assert.ok(node('modal-reaction').innerHTML.indexOf('-0.1%') !== -1);
    assert.ok(node('modal-reaction').innerHTML.indexOf('Historical') !== -1);
    assert.strictEqual(node('event-modal').classList.contains('hidden'), false);

    page.openModal('GDP Report');
    assert.strictEqual(
        node('modal-event-desc').textContent,
        'Historical average market reaction'
    );
    assert.ok(node('modal-reaction').innerHTML.indexOf('N/A') !== -1);

    documentListeners.keydown[0]({ key: 'a' });
    assert.strictEqual(node('event-modal').classList.contains('hidden'), false);
    documentListeners.keydown[0]({ key: 'Escape' });
    assert.strictEqual(node('event-modal').classList.contains('hidden'), true);

    page.openModal('FOMC Meeting');
    page.closeModal();
    assert.strictEqual(node('event-modal').classList.contains('hidden'), true);

    // The theme starts from the light preference and persists each toggle.
    assert.strictEqual(documentAttributes['data-theme'], 'light');
    assert.strictEqual(node('theme-toggle').textContent, '🌙');
    node('theme-toggle').listeners.click[0]();
    assert.strictEqual(documentAttributes['data-theme'], 'dark');
    assert.strictEqual(localStorageValues.get('oobir_theme'), 'dark');
    assert.strictEqual(node('theme-toggle').textContent, '☀️');
    node('theme-toggle').listeners.click[0]();
    assert.strictEqual(documentAttributes['data-theme'], 'light');
    assert.strictEqual(localStorageValues.get('oobir_theme'), 'light');
    assert.strictEqual(node('theme-toggle').textContent, '🌙');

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
            fetch: function () { return new Promise(function () {}); }
        });
        vm.createContext(blocked);
        vm.runInContext(match[1], blocked, { filename: 'calendar.html' });
    }

    delete documentAttributes['data-theme'];
    bootBlockedTheme({ matchMedia: false });
    assert.strictEqual(documentAttributes['data-theme'], 'light');
    assert.strictEqual(node('theme-toggle').textContent, '🌙');
    const blockedCalendarHandlers = node('theme-toggle').listeners.click;
    blockedCalendarHandlers[blockedCalendarHandlers.length - 1]();
    assert.strictEqual(documentAttributes['data-theme'], 'dark');
    assert.strictEqual(node('theme-toggle').textContent, '☀️');

    bootBlockedTheme({ prefersDark: true });
    assert.strictEqual(documentAttributes['data-theme'], 'dark');
    assert.strictEqual(node('theme-toggle').textContent, '☀️');

    process.stdout.write('calendar node tests passed\n');
})().catch(function (error) {
    console.error(error);
    process.exit(1);
});
"""


@unittest.skipUnless(shutil.which("node"), "node is required for calendar page tests")
class TestCalendarBehaviour(unittest.TestCase):
    """Run the page script so its filters, loaders, and renderers execute."""

    def test_calendar_keeps_its_inline_script(self):
        page_source = PAGE.read_text(encoding="utf-8")
        self.assertRegex(
            page_source,
            r"<script>\s*[\s\S]*?renderEvents[\s\S]*?</script>",
            "the page should keep its inline calendar script",
        )

    def test_inline_script_in_node(self):
        with tempfile.TemporaryDirectory() as tmp_dir:
            script = Path(tmp_dir) / "calendar_node_test.js"
            script.write_text(NODE_TEST, encoding="utf-8")
            env = dict(os.environ, TZ="UTC")
            result = subprocess.run(
                [shutil.which("node"), str(script), str(PAGE)],
                cwd=REPO_ROOT,
                capture_output=True,
                text=True,
                env=env,
                check=False,
            )

        self.assertEqual(
            result.returncode,
            0,
            "node calendar tests failed:\n"
            + (result.stdout or "")
            + (result.stderr or ""),
        )


if __name__ == "__main__":
    unittest.main()
