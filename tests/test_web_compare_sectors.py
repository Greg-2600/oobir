"""Execute the Compare Sectors page's inline script in Node.

``web/compare-sectors.html`` owns the sector picker, the four-sector cap, the
theme preference, the price normalisation and change math, the canvas chart,
and the comparison table. The rest of the offline suite only checks that the
page and its nav link exist, so none of that logic ran. These tests extract the
inline script, load it in a small deterministic DOM with stubbed fetch, and
assert the rendered output. They use no network, no browser, and no live market
data.
"""

import os
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
PAGE = REPO_ROOT / "web" / "compare-sectors.html"

NODE_TEST = r"""
'use strict';

const fs = require('fs');
const vm = require('vm');
const assert = require('assert');

const html = fs.readFileSync(process.argv[2], 'utf8');
const match = html.match(/<script>\s*([\s\S]*?)\s*<\/script>/);
assert(match, 'compare-sectors.html should contain an inline script');

function makeContext() {
    const calls = {
        clearRect: 0,
        beginPath: 0,
        moveTo: 0,
        lineTo: 0,
        stroke: 0,
        setLineDash: [],
        fill: 0,
        fillText: []
    };
    return {
        calls: calls,
        clearRect: function () { calls.clearRect += 1; },
        beginPath: function () { calls.beginPath += 1; },
        moveTo: function () { calls.moveTo += 1; },
        lineTo: function () { calls.lineTo += 1; },
        stroke: function () { calls.stroke += 1; },
        setLineDash: function (value) { calls.setLineDash.push(value.slice()); },
        fill: function () { calls.fill += 1; },
        fillText: function (value) { calls.fillText.push(String(value)); },
        set fillStyle(value) {},
        set strokeStyle(value) {},
        set lineWidth(value) {},
        set font(value) {},
        set textAlign(value) {}
    };
}

function makeNode(id) {
    const listeners = {};
    return {
        id: id || '',
        innerHTML: '',
        textContent: '',
        value: '',
        style: {},
        width: 0,
        height: 0,
        offsetWidth: 600,
        offsetHeight: 300,
        listeners: listeners,
        classList: {
            _classes: new Set(),
            add: function (name) { this._classes.add(name); },
            remove: function (name) { this._classes.delete(name); },
            contains: function (name) { return this._classes.has(name); },
            toggle: function (name, force) {
                const on = force === undefined ? !this._classes.has(name) : Boolean(force);
                if (on) this._classes.add(name);
                else this._classes.delete(name);
                return on;
            }
        },
        addEventListener: function (name, handler) {
            if (!listeners[name]) listeners[name] = [];
            listeners[name].push(handler);
        },
        getContext: function () {
            if (!this._context) this._context = makeContext();
            return this._context;
        }
    };
}

function boot(options) {
    options = options || {};
    const nodes = new Map();
    function node(id) {
        if (!nodes.has(id)) nodes.set(id, makeNode(id));
        return nodes.get(id);
    }
    const storage = new Map();
    Object.keys(options.storage || {}).forEach(function (key) {
        storage.set(key, options.storage[key]);
    });
    const attributes = {};
    const windowListeners = {};
    const document = {
        documentElement: {
            setAttribute: function (name, value) { attributes[name] = String(value); },
            getAttribute: function (name) {
                return Object.prototype.hasOwnProperty.call(attributes, name)
                    ? attributes[name]
                    : null;
            }
        },
        getElementById: node
    };
    const window = {
        OOBIR_API_BASE: options.apiBase === undefined ? '' : options.apiBase,
        location: { origin: 'http://example.test' },
        matchMedia: options.matchMedia === false ? undefined : function () {
            return { matches: Boolean(options.prefersDark) };
        },
        addEventListener: function (name, handler) {
            if (!windowListeners[name]) windowListeners[name] = [];
            windowListeners[name].push(handler);
        }
    };
    const sandbox = {
        AbortController: AbortController,
        console: console,
        document: document,
        window: window,
        localStorage: {
            getItem: function (key) {
                if (options.throwingStorage) throw new Error('storage blocked');
                return storage.has(key) ? storage.get(key) : null;
            },
            setItem: function (key, value) {
                if (options.throwingStorage) throw new Error('storage blocked');
                storage.set(key, String(value));
            }
        },
        fetch: options.fetch || function () { return new Promise(function () {}); }
    };
    vm.createContext(sandbox);
    vm.runInContext(match[1], sandbox, { filename: 'compare-sectors.html' });
    return {
        sandbox: sandbox,
        node: node,
        storage: storage,
        attributes: attributes,
        windowListeners: windowListeners,
        run: function (code) { return vm.runInContext(code, sandbox); }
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
    let promise = Promise.resolve();
    for (let i = 0; i < (rounds || 30); i += 1) {
        promise = promise.then(function () {
            return new Promise(function (resolve) { setImmediate(resolve); });
        });
    }
    return promise;
}

function response(body, status) {
    status = status === undefined ? 200 : status;
    return {
        ok: status >= 200 && status < 300,
        status: status,
        json: function () { return Promise.resolve(body); }
    };
}

function row(close, volume) {
    return {
        Close: close,
        High: close + 1,
        Low: close - 1,
        Open: close,
        Volume: volume === undefined ? 1000 : volume
    };
}

function series(count, start, step, options) {
    options = options || {};
    const rows = [];
    for (let i = 0; i < count; i += 1) {
        const volume = options.lastVolume && i === count - 1
            ? options.lastVolume
            : 1000;
        rows.push(row(start + i * step, volume));
    }
    return rows;
}

function handlerFor(entries) {
    return function (url) {
        const keys = Object.keys(entries);
        for (let i = 0; i < keys.length; i += 1) {
            if (url.indexOf(keys[i]) !== -1) {
                const value = entries[keys[i]];
                if (value instanceof Error) return Promise.reject(value);
                if (typeof value === 'function') return value(url);
                return Promise.resolve(value);
            }
        }
        return Promise.resolve(response({}, 404));
    };
}

function closeTo(actual, expected, label) {
    assert.ok(
        Math.abs(actual - expected) < 1e-9,
        label + ': ' + actual + ' != ' + expected
    );
}

const RISING = series(300, 100, 1, { lastVolume: 2000 });
const FALLING = series(300, 300, -1);

(async function main() {
    // The picker renders one chip per sector, and the default theme follows
    // the light system preference and is persisted.
    const page = boot();
    const picker = page.node('sector-picker').innerHTML;
    assert.strictEqual((picker.match(/class="chip"/g) || []).length, 11);
    assert.ok(picker.indexOf('XLF — Financials') !== -1, picker);
    assert.ok(picker.indexOf('XLU — Utilities') !== -1, picker);
    assert.ok(picker.indexOf("toggleSector('XLK')") !== -1, picker);
    assert.strictEqual(page.attributes['data-theme'], 'light');
    assert.strictEqual(page.storage.get('oobir_theme'), 'light');
    assert.strictEqual(page.node('theme-toggle').textContent, '🌙');

    // A stored dark preference wins over the system preference.
    const darkPage = boot({ storage: { oobir_theme: 'dark' } });
    assert.strictEqual(darkPage.attributes['data-theme'], 'dark');
    assert.strictEqual(darkPage.storage.get('oobir_theme'), 'dark');
    assert.strictEqual(darkPage.node('theme-toggle').textContent, '☀️');

    // The system preference only drives the first visit, before any store.
    const systemDark = boot({ prefersDark: true });
    assert.strictEqual(systemDark.attributes['data-theme'], 'dark');
    assert.strictEqual(systemDark.node('theme-toggle').textContent, '☀️');

    // Toggling flips the theme and persists each value.
    darkPage.node('theme-toggle').listeners.click[0]();
    assert.strictEqual(darkPage.attributes['data-theme'], 'light');
    assert.strictEqual(darkPage.storage.get('oobir_theme'), 'light');
    assert.strictEqual(darkPage.node('theme-toggle').textContent, '🌙');
    darkPage.node('theme-toggle').listeners.click[0]();
    assert.strictEqual(darkPage.attributes['data-theme'], 'dark');

    // Blocked storage and a missing matchMedia fall back safely.
    const blocked = boot({ throwingStorage: true, matchMedia: false });
    assert.strictEqual(blocked.attributes['data-theme'], 'light');
    assert.strictEqual(blocked.node('theme-toggle').textContent, '🌙');
    blocked.node('theme-toggle').listeners.click[0]();
    assert.strictEqual(blocked.attributes['data-theme'], 'dark');
    assert.strictEqual(blocked.node('theme-toggle').textContent, '☀️');

    const blockedDark = boot({ throwingStorage: true, prefersDark: true });
    assert.strictEqual(blockedDark.attributes['data-theme'], 'dark');
    assert.strictEqual(blockedDark.node('theme-toggle').textContent, '☀️');

    // One selection shows the placeholder and hides the results.
    const compare = boot();
    compare.run('toggleSector("XLK")');
    assert.ok(compare.run('selectedSectors.has("XLK")'));
    assert.ok(compare.node('chip-XLK').classList.contains('selected'));
    assert.strictEqual(compare.node('compare-results').style.display, 'none');
    assert.strictEqual(compare.node('compare-placeholder').style.display, '');

    // Two selections fetch both sectors for one year, draw the chart, and
    // render the comparison table.
    const requested = [];
    compare.sandbox.fetch = function (url) {
        requested.push(url);
        if (url.indexOf('/api/price-history/XLK') !== -1) {
            return Promise.resolve(response({ data: RISING }));
        }
        return Promise.resolve(response(FALLING));
    };
    compare.run('toggleSector("XLE")');
    await settle(50);
    assert.deepStrictEqual(requested.slice().sort(), [
        'http://example.test/api/price-history/XLE?days=365',
        'http://example.test/api/price-history/XLK?days=365'
    ]);
    assert.strictEqual(compare.node('compare-placeholder').style.display, 'none');
    assert.strictEqual(compare.node('compare-results').style.display, '');
    assert.strictEqual(compare.run('Object.keys(sectorPrices).length'), 2);

    const rising = compare.run('JSON.stringify(sectorPrices.XLK)');
    const risingData = JSON.parse(rising);
    assert.strictEqual(risingData.latest, 399);
    closeTo(risingData.change1m, (399 - 378) / 378 * 100, 'XLK 1m');
    closeTo(risingData.change3m, (399 - 335) / 335 * 100, 'XLK 3m');
    closeTo(risingData.change6m, (399 - 270) / 270 * 100, 'XLK 6m');
    closeTo(risingData.change1y, (399 - 352) / 352 * 100, 'XLK 1y');
    assert.strictEqual(risingData.high52w, 400);
    assert.strictEqual(risingData.low52w, 99);
    closeTo(risingData.pct52w, 300 / 301 * 100, 'XLK 52w');
    closeTo(risingData.avgVol, 1050, 'XLK average volume');
    assert.strictEqual(risingData.todayVol, 2000);
    closeTo(risingData.volRatio, 2000 / 1050, 'XLK volume ratio');
    closeTo(risingData.normalized[0], 0, 'XLK normalised first');
    closeTo(risingData.normalized[299], (399 - 100) / 100 * 100, 'XLK normalised last');

    const fallingData = JSON.parse(compare.run('JSON.stringify(sectorPrices.XLE)'));
    assert.strictEqual(fallingData.latest, 1);
    closeTo(fallingData.change1m, (1 - 22) / 22 * 100, 'XLE 1m');
    assert.strictEqual(fallingData.pct52w, 1 / 301 * 100);
    closeTo(fallingData.volRatio, 1, 'XLE volume ratio');

    // The chart scales the canvas, draws a grid for both series, and labels
    // each axis and the legend.
    const canvas = compare.node('compare-canvas');
    const context = canvas._context;
    assert.strictEqual(canvas.width, 1200);
    assert.strictEqual(canvas.height, 600);
    assert.strictEqual(context.calls.clearRect, 1);
    assert.ok(context.calls.stroke >= 2, context.calls.stroke);
    assert.ok(context.calls.moveTo >= 2);
    assert.ok(context.calls.lineTo >= 2);
    assert.ok(context.calls.fillText.indexOf('0.0%') !== -1, context.calls.fillText);
    assert.ok(context.calls.fillText.some(function (text) {
        return /\d+\.\d%/.test(text);
    }));
    assert.ok(context.calls.fillText.indexOf('XLK (Technology)') !== -1);
    assert.ok(context.calls.fillText.indexOf('XLE (Energy)') !== -1);

    // The table carries one row per selected sector, signed changes, the 52w
    // position, and the volume ratio class.
    let table = compare.node('compare-table').innerHTML;
    assert.ok(table.indexOf('<th>Sector</th>') !== -1);
    assert.ok(table.indexOf('<th>Vol Ratio</th>') !== -1);
    assert.strictEqual((table.match(/<tr>/g) || []).length, 3);
    assert.ok(table.indexOf('XLK — Technology') !== -1);
    assert.ok(table.indexOf('XLE — Energy') !== -1);
    assert.ok(table.indexOf('$399.00') !== -1);
    assert.ok(table.indexOf('$1.00') !== -1);
    assert.ok(table.indexOf('+5.6%') !== -1);
    assert.ok(table.indexOf('-95.5%') !== -1);
    assert.ok(table.indexOf('class="up">+') !== -1);
    assert.ok(table.indexOf('class="down">-') !== -1);
    assert.ok(table.indexOf('100%') !== -1);
    assert.ok(table.indexOf('1.90x') !== -1);
    assert.ok(table.indexOf('1.00x') !== -1);
    assert.ok(table.indexOf('class="up">1.90x') !== -1);
    assert.ok(table.indexOf('class="neutral">1.00x') !== -1);

    // A V-shaped series puts the chart on both sides of zero, so the dashed
    // zero line is drawn and then its dash is reset.
    const vShape = [];
    for (let i = 0; i < 300; i += 1) {
        let close;
        if (i < 150) close = 100 - i * 0.2;
        else close = 70 + (i - 150) * 0.4;
        vShape.push(row(close, 1000));
    }
    const zeroPage = boot({
        fetch: handlerFor({
            '/api/price-history/XLK': response({ data: vShape }),
            '/api/price-history/XLE': response({ data: RISING })
        })
    });
    zeroPage.run('selectedSectors = new Set(["XLK", "XLE"])');
    await zeroPage.run('loadAndCompare()');
    const zeroCalls = zeroPage.node('compare-canvas')._context.calls;
    assert.ok(zeroCalls.setLineDash.length >= 2, zeroCalls.setLineDash.length);
    assert.strictEqual(JSON.stringify(zeroCalls.setLineDash[0]), '[4,4]');
    assert.strictEqual(
        JSON.stringify(zeroCalls.setLineDash[zeroCalls.setLineDash.length - 1]),
        '[]'
    );

    // The four-sector cap ignores a fifth chip and leaves it unselected.
    const capPage = boot();
    ['XLF', 'XLK', 'XLE', 'XLV'].forEach(function (ticker) {
        capPage.run('toggleSector("' + ticker + '")');
    });
    assert.strictEqual(capPage.run('selectedSectors.size'), 4);
    capPage.run('toggleSector("XLY")');
    assert.strictEqual(capPage.run('selectedSectors.size'), 4);
    assert.ok(!capPage.run('selectedSectors.has("XLY")'));
    assert.ok(!capPage.node('chip-XLY').classList.contains('selected'));

    // Deselecting back to one sector hides the results again, and deselecting
    // a selected chip clears its selected class.
    capPage.run('toggleSector("XLF")');
    assert.strictEqual(capPage.run('selectedSectors.size'), 3);
    assert.ok(!capPage.node('chip-XLF').classList.contains('selected'));
    capPage.run('toggleSector("XLK")');
    capPage.run('toggleSector("XLE")');
    assert.strictEqual(capPage.run('selectedSectors.size'), 1);
    assert.strictEqual(capPage.node('compare-results').style.display, 'none');
    assert.strictEqual(capPage.node('compare-placeholder').style.display, '');

    // A resize redraws the chart only when two or more sectors are selected.
    const resizeCanvas = compare.node('compare-canvas');
    const before = resizeCanvas._context.calls.clearRect;
    compare.windowListeners.resize[0]();
    assert.strictEqual(resizeCanvas._context.calls.clearRect, before + 1);
    const lonePage = boot();
    lonePage.run('toggleSector("XLK")');
    const loneCanvas = lonePage.node('compare-canvas');
    loneCanvas.getContext('2d');
    const loneClear = loneCanvas._context.calls.clearRect;
    lonePage.windowListeners.resize[0]();
    assert.strictEqual(loneCanvas._context.calls.clearRect, loneClear);

    // A fetch failure, an empty payload, a non-OK response, and a rejection
    // all leave the sector out of the price map without throwing.
    const shapes = boot();
    shapes.sandbox.fetch = handlerFor({
        '/api/price-history/GOOD': response({ data: series(30, 10, 1) }),
        '/api/price-history/BARE': response(series(30, 20, 1)),
        '/api/price-history/EMPTY': response({ data: [] }),
        '/api/price-history/NULL': response({ data: null }),
        '/api/price-history/BAD': response({ detail: 'nope' }, 503),
        '/api/price-history/REJECT': new Error('offline')
    });
    await shapes.run('fetchSector("GOOD")');
    assert.strictEqual(shapes.run('sectorPrices.GOOD.latest'), 39);
    assert.strictEqual(shapes.run('sectorPrices.GOOD.change1m !== null'), true);
    assert.strictEqual(shapes.run('sectorPrices.GOOD.change3m'), null);
    await shapes.run('fetchSector("BARE")');
    assert.strictEqual(shapes.run('sectorPrices.BARE.latest'), 49);
    await shapes.run('fetchSector("EMPTY")');
    await shapes.run('fetchSector("NULL")');
    await shapes.run('fetchSector("BAD")');
    await shapes.run('fetchSector("REJECT")');
    assert.deepStrictEqual(
        JSON.parse(shapes.run('JSON.stringify(Object.keys(sectorPrices).sort())')),
        ['BARE', 'GOOD']
    );

    // A short history nulls the change windows that need more rows.
    await shapes.run('fetchSector("SHORT")');
    shapes.run('sectorPrices.SHORT = {}');
    shapes.sandbox.fetch = handlerFor({
        '/api/price-history/SHORT': response({ data: series(10, 100, 1) })
    });
    await shapes.run('fetchSector("SHORT")');
    assert.strictEqual(shapes.run('sectorPrices.SHORT.latest'), 109);
    assert.strictEqual(shapes.run('sectorPrices.SHORT.change1m'), null);
    assert.strictEqual(shapes.run('sectorPrices.SHORT.change3m'), null);
    assert.strictEqual(shapes.run('sectorPrices.SHORT.change6m'), null);
    assert.strictEqual(shapes.run('sectorPrices.SHORT.change1y'), null);
    assert.strictEqual(shapes.run('sectorPrices.SHORT.avgVol'), 1000);

    // The table uses an em dash for a missing metric and still renders.
    compare.run('sectorPrices.XLE = ' + JSON.stringify({
        data: [],
        normalized: [],
        closes: [],
        latest: null,
        change1m: null,
        change3m: null,
        change6m: null,
        change1y: null,
        high52w: null,
        low52w: null,
        pct52w: null,
        avgVol: null,
        todayVol: null,
        volRatio: null
    }));
    compare.run('renderCompareTable()');
    table = compare.node('compare-table').innerHTML;
    assert.ok(table.indexOf('XLE — Energy') !== -1);
    assert.ok(table.indexOf('$—') !== -1, table);
    assert.ok(table.indexOf('>—</td>') !== -1, table);
    assert.ok(table.indexOf('class="down">—') !== -1, table);
    assert.strictEqual((table.match(/—/g) || []).length >= 6, true);

    // A later selection wins. An earlier sector payload must not overwrite a
    // ticker that is still selected, add a ticker that was removed, or redraw.
    const race = boot();
    const slots = [];
    race.sandbox.fetch = function (url, init) {
        const slot = defer();
        slot.url = url;
        slot.signal = init && init.signal;
        slots.push(slot);
        return slot.promise;
    };
    race.run('selectedSectors = new Set(["XLK", "XLE"])');
    const older = race.run('loadAndCompare()');
    race.run('selectedSectors = new Set(["XLK", "XLV"])');
    const newer = race.run('loadAndCompare()');
    assert.strictEqual(slots.length, 4);
    assert.ok(slots[0].url.indexOf('/api/price-history/XLK') !== -1, slots[0].url);
    assert.ok(slots[1].url.indexOf('/api/price-history/XLE') !== -1, slots[1].url);
    assert.ok(slots[2].url.indexOf('/api/price-history/XLK') !== -1, slots[2].url);
    assert.ok(slots[3].url.indexOf('/api/price-history/XLV') !== -1, slots[3].url);
    assert.strictEqual(slots[0].signal.aborted, true);
    assert.strictEqual(slots[1].signal.aborted, true);
    assert.strictEqual(slots[2].signal.aborted, false);
    const fresh = series(30, 10, 1);
    slots[2].resolve(response({ data: fresh }));
    slots[3].resolve(response({ data: fresh }));
    await newer;
    assert.strictEqual(race.run('sectorPrices.XLK.latest'), 39);
    assert.strictEqual(race.run('sectorPrices.XLV.latest'), 39);
    assert.strictEqual(
        race.run('Object.prototype.hasOwnProperty.call(sectorPrices, "XLE")'),
        false
    );
    const raceTable = race.node('compare-table').innerHTML;
    const clears = race.node('compare-canvas')._context.calls.clearRect;
    assert.ok(raceTable.indexOf('XLV — Healthcare') !== -1, raceTable);
    assert.strictEqual(raceTable.indexOf('XLE'), -1, raceTable);
    slots[0].resolve(response({ data: series(30, 100, 1) }));
    slots[1].resolve(response({ data: series(30, 100, 1) }));
    await older;
    await settle();
    assert.strictEqual(race.run('sectorPrices.XLK.latest'), 39);
    assert.strictEqual(race.run('sectorPrices.XLV.latest'), 39);
    assert.strictEqual(
        race.run('Object.prototype.hasOwnProperty.call(sectorPrices, "XLE")'),
        false
    );
    assert.strictEqual(race.node('compare-table').innerHTML, raceTable);
    assert.strictEqual(race.node('compare-canvas')._context.calls.clearRect, clears);

    // Dropping below two sectors cancels the in-flight load. Late prices must
    // not appear, and the placeholder stays up.
    const drop = boot();
    const dropSlots = [];
    drop.sandbox.fetch = function (url, init) {
        const slot = defer();
        slot.url = url;
        slot.signal = init && init.signal;
        dropSlots.push(slot);
        return slot.promise;
    };
    drop.run('toggleSector("XLK")');
    drop.run('toggleSector("XLE")');
    assert.strictEqual(dropSlots.length, 2);
    drop.run('toggleSector("XLE")');
    assert.strictEqual(drop.run('selectedSectors.size'), 1);
    assert.strictEqual(drop.node('compare-results').style.display, 'none');
    assert.strictEqual(drop.node('compare-placeholder').style.display, '');
    assert.strictEqual(dropSlots[0].signal.aborted, true);
    assert.strictEqual(dropSlots[1].signal.aborted, true);
    dropSlots[0].resolve(response({ data: series(30, 10, 1) }));
    dropSlots[1].resolve(response({ data: series(30, 50, 1) }));
    await settle();
    assert.strictEqual(
        drop.run('Object.prototype.hasOwnProperty.call(sectorPrices, "XLK")'),
        false
    );
    assert.strictEqual(
        drop.run('Object.prototype.hasOwnProperty.call(sectorPrices, "XLE")'),
        false
    );
    assert.strictEqual(drop.node('compare-results').style.display, 'none');
    assert.strictEqual(drop.node('compare-placeholder').style.display, '');
    assert.ok(!drop.node('compare-canvas')._context);

    // An aborted sector fetch rejects quietly and does not seed the price map.
    const aborted = boot();
    const abortedSlots = [];
    aborted.sandbox.fetch = function (url, init) {
        const slot = defer();
        slot.url = url;
        abortedSlots.push(slot);
        if (init && init.signal) {
            init.signal.addEventListener('abort', function () {
                slot.reject(abortError());
            });
        }
        return slot.promise;
    };
    aborted.run('selectedSectors = new Set(["XLK", "XLE"])');
    const oldAbort = aborted.run('loadAndCompare()');
    aborted.run('selectedSectors = new Set(["XLV", "XLY"])');
    const newAbort = aborted.run('loadAndCompare()');
    await settle();
    assert.strictEqual(aborted.run('Object.keys(sectorPrices).length'), 0);
    abortedSlots[2].resolve(response({ data: series(30, 10, 1) }));
    abortedSlots[3].resolve(response({ data: series(30, 10, 1) }));
    await Promise.all([oldAbort, newAbort]);
    assert.strictEqual(aborted.run('sectorPrices.XLV.latest'), 39);
    assert.strictEqual(aborted.run('sectorPrices.XLY.latest'), 39);
    assert.strictEqual(
        aborted.run('Object.prototype.hasOwnProperty.call(sectorPrices, "XLK")'),
        false
    );
    assert.strictEqual(
        aborted.run('Object.prototype.hasOwnProperty.call(sectorPrices, "XLE")'),
        false
    );
    assert.ok(aborted.node('compare-table').innerHTML.indexOf('XLV — Healthcare') !== -1);
    assert.strictEqual(aborted.node('compare-table').innerHTML.indexOf('XLK'), -1);
    assert.strictEqual(aborted.node('compare-table').innerHTML.indexOf('XLE'), -1);

    process.stdout.write('compare sectors node tests passed\n');
})().catch(function (error) {
    console.error(error);
    process.exit(1);
});
"""


@unittest.skipUnless(shutil.which("node"), "node is required for compare-sectors tests")
class TestCompareSectorsBehaviour(unittest.TestCase):
    """Run the page script so its picker, math, and renderers execute."""

    def test_compare_sectors_page_keeps_its_inline_script(self):
        page_source = PAGE.read_text(encoding="utf-8")
        self.assertRegex(
            page_source,
            r"<script>\s*[\s\S]*?toggleSector[\s\S]*?</script>",
            "the page should keep its inline comparison script",
        )

    def test_inline_script_in_node(self):
        with tempfile.TemporaryDirectory() as tmp_dir:
            script = Path(tmp_dir) / "compare_sectors_node_test.js"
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
            "node compare-sectors tests failed:\n"
            + (result.stdout or "")
            + (result.stderr or ""),
        )


if __name__ == "__main__":
    unittest.main()
