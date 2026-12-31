"""Run the shared holdings backup script instead of only reading it.

Portfolio, watchlist, and dividend pages keep their lists in localStorage.
``web/holdings-transfer.js`` builds the versioned export file and validates,
merges, and replaces an import. These tests execute that script in Node.
"""

import re
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
WEB_DIR = REPO_ROOT / "web"
TRANSFER_JS = WEB_DIR / "holdings-transfer.js"
PAGES = {
    "portfolio": "oobir_portfolio",
    "watchlist": "oobir_watchlist",
    "dividends": "oobir_dividends",
}

NODE_TEST = r"""
'use strict';

const fs = require('fs');
const vm = require('vm');
const assert = require('assert');

const source = fs.readFileSync(process.argv[2], 'utf8');
const ADDED = '2026-03-01T15:04:05.000Z';
const ADDED_LATER = '2026-04-02T15:04:05.000Z';
const EXPORTED = '2026-12-11T15:00:00.000Z';
const ALERT_ID = '123e4567-e89b-41d3-a456-426614174000';
const ALERT_ID_2 = '123e4567-e89b-41d3-a456-426614174001';

function createDocument() {
    const listeners = new Map();

    function walk(root) {
        const found = [];
        (root.childNodes || []).forEach(function (child) {
            found.push(child);
            walk(child).forEach(function (item) { found.push(item); });
        });
        return found;
    }

    function matches(node, selector) {
        if (!node || typeof node.getAttribute !== 'function') return false;
        if (selector.charAt(0) === '[' && selector.charAt(selector.length - 1) === ']') {
            return node.getAttribute(selector.slice(1, -1)) !== null;
        }
        if (selector.charAt(0) === '.') {
            return node.classList.contains(selector.slice(1));
        }
        return node.tagName === selector.toUpperCase();
    }

    function makeNode(tag) {
        const attrs = new Map();
        const classes = new Set();
        const node = {
            nodeType: 1,
            tagName: String(tag || '').toUpperCase(),
            id: '',
            className: '',
            textContent: '',
            value: '',
            files: null,
            href: '',
            download: '',
            rel: '',
            parentNode: null,
            childNodes: [],
            classList: null,
            appendChild: function (child) {
                if (child.parentNode && child.parentNode.removeChild) {
                    child.parentNode.removeChild(child);
                }
                child.parentNode = node;
                node.childNodes.push(child);
                return child;
            },
            removeChild: function (child) {
                const index = node.childNodes.indexOf(child);
                if (index < 0) throw new Error('node is not a child');
                node.childNodes.splice(index, 1);
                child.parentNode = null;
                return child;
            },
            setAttribute: function (name, value) {
                attrs.set(name, String(value));
                if (name === 'id') node.id = String(value);
            },
            getAttribute: function (name) {
                return attrs.has(name) ? attrs.get(name) : null;
            },
            querySelector: function (selector) {
                return walk(node).find(function (item) { return matches(item, selector); }) || null;
            },
            querySelectorAll: function (selector) {
                return walk(node).filter(function (item) { return matches(item, selector); });
            },
            addEventListener: function (type, fn) {
                const list = listeners.get(node) || {};
                list[type] = list[type] || [];
                list[type].push(fn);
                listeners.set(node, list);
            },
            dispatch: function (type, event) {
                const list = (listeners.get(node) || {})[type] || [];
                list.forEach(function (fn) { fn(event || { type: type }); });
            },
            click: function () { node.dispatch('click', { type: 'click' }); },
            focus: function () {}
        };
        node.classList = {
            add: function (name) { classes.add(name); node.className = Array.from(classes).join(' '); },
            remove: function (name) { classes.delete(name); node.className = Array.from(classes).join(' '); },
            contains: function (name) { return classes.has(name); }
        };
        Object.defineProperty(node, 'innerHTML', {
            configurable: true,
            get: function () { return ''; },
            set: function () { throw new Error('innerHTML must not be used'); }
        });
        return node;
    }

    const docListeners = {};
    const doc = {
        readyState: 'complete',
        nodeType: 9,
        childNodes: [],
        createElement: function (tag) { return makeNode(tag); },
        addEventListener: function (type, fn) {
            docListeners[type] = docListeners[type] || [];
            docListeners[type].push(fn);
        },
        dispatchEvent: function (event) {
            (docListeners[event.type] || []).forEach(function (fn) { fn(event); });
            return true;
        },
        dispatch: function (type, event) {
            (docListeners[type] || []).forEach(function (fn) { fn(event || { type: type }); });
        },
        querySelector: function (selector) {
            return walk(doc).find(function (item) { return matches(item, selector); }) || null;
        },
        querySelectorAll: function (selector) {
            return walk(doc).filter(function (item) { return matches(item, selector); });
        }
    };
    doc.body = makeNode('body');
    doc.body.parentNode = doc;
    doc.childNodes.push(doc.body);
    return doc;
}

const store = {};
let writes = 0;
const blobs = [];
const downloads = [];
const doc = createDocument();

function FileReader() {}
FileReader.prototype.readAsText = function (file) {
    const reader = this;
    Promise.resolve().then(function () {
        reader.result = Object.prototype.hasOwnProperty.call(file, '_text') ? file._text : '';
        if (typeof reader.onload === 'function') reader.onload();
    });
};

const sandbox = {
    console: console,
    document: doc,
    localStorage: {
        getItem: function (key) {
            return Object.prototype.hasOwnProperty.call(store, key) ? store[key] : null;
        },
        setItem: function (key, value) {
            writes += 1;
            store[key] = String(value);
        }
    },
    Blob: function (parts, options) {
        this.parts = parts;
        this.options = options;
    },
    URL: {
        createObjectURL: function (blob) {
            blobs.push(blob);
            return 'blob:holdings';
        },
        revokeObjectURL: function () {}
    },
    FileReader: FileReader,
    CustomEvent: CustomEvent
};
sandbox.window = sandbox;

vm.createContext(sandbox);
vm.runInContext(source, sandbox, { filename: 'holdings-transfer.js' });
const api = sandbox.OobirHoldings;
assert.ok(api, 'OobirHoldings was not exported');

function plain(value) {
    return JSON.parse(JSON.stringify(value));
}

function position(ticker, shares, addedAt, costBasis) {
    return {
        ticker: ticker,
        shares: shares,
        costBasis: costBasis === undefined ? 10 : costBasis,
        addedAt: addedAt || ADDED
    };
}

function alertItem(type, threshold, id) {
    return {
        id: id || ALERT_ID,
        type: type,
        threshold: threshold,
        enabled: true,
        createdAt: ADDED
    };
}

function watchItem(ticker, alerts, addedAt) {
    return {
        ticker: ticker,
        addedAt: addedAt || ADDED,
        alerts: alerts || []
    };
}

function envelope(kind, items, overrides) {
    const doc = Object.assign({
        oobir_holdings: 1,
        kind: kind,
        exported_at: EXPORTED,
        items: items
    }, overrides || {});
    return JSON.stringify(doc);
}

function mustImport(kind, items) {
    const result = api.validateImport(kind, envelope(kind, items));
    assert.strictEqual(result.ok, true, result.error || 'expected a valid import');
    return result.items;
}

function reject(kind, raw, needle) {
    const result = typeof raw === 'string'
        ? api.validateImport(kind, raw)
        : api.validatePayload(kind, raw);
    assert.strictEqual(result.ok, false, 'expected rejection');
    assert.ok(
        result.error.indexOf(needle) !== -1,
        'error ' + JSON.stringify(result.error) + ' did not mention ' + needle
    );
    return result;
}

function mount(kind) {
    const stale = doc.querySelectorAll('.holdings-transfer-modal');
    stale.forEach(function (node) {
        if (node.parentNode) node.parentNode.removeChild(node);
    });
    const root = doc.createElement('div');
    root.setAttribute('data-holdings-transfer', kind);
    const exportButton = doc.createElement('button');
    exportButton.setAttribute('data-holdings-export', '');
    const importButton = doc.createElement('button');
    importButton.setAttribute('data-holdings-import', '');
    const fileInput = doc.createElement('input');
    fileInput.setAttribute('data-holdings-file', '');
    const status = doc.createElement('p');
    status.setAttribute('data-holdings-status', '');
    root.appendChild(exportButton);
    root.appendChild(importButton);
    root.appendChild(fileInput);
    root.appendChild(status);
    doc.body.appendChild(root);
    api.bind(root);
    return { root: root, status: status, exportButton: exportButton, fileInput: fileInput };
}

function button(name) {
    const node = doc.querySelector('[data-holdings-' + name + ']');
    assert.ok(node, 'missing button ' + name);
    return node;
}

function modal() {
    const overlay = doc.querySelector('.holdings-transfer-modal');
    assert.ok(overlay, 'missing import dialog');
    return overlay;
}

function flush() {
    return new Promise(function (resolve) { setTimeout(resolve, 0); });
}

const portfolio = mustImport('portfolio', [
    position('AAPL', 4),
    position('BRK.B', 1, ADDED, 0),
    position('GC=F', 2),
    position('BTC-USD', 0.5),
    position('^VIX', 3)
]);
assert.strictEqual(portfolio.length, 5);
assert.strictEqual(portfolio[1].costBasis, 0);

const sourceItem = Object.assign({ note: '<b>drop</b>' }, position('AAPL', 4));
const exported = api.buildExport('portfolio', [sourceItem], EXPORTED);
assert.deepStrictEqual(Object.keys(exported), ['oobir_holdings', 'kind', 'exported_at', 'items']);
assert.strictEqual(exported.oobir_holdings, 1);
assert.strictEqual(exported.kind, 'portfolio');
assert.strictEqual(exported.exported_at, EXPORTED);
assert.deepStrictEqual(plain(exported.items), [position('AAPL', 4)]);
exported.items[0].shares = 1;
assert.strictEqual(sourceItem.shares, 4);

const stamped = api.buildExport('watchlist', [], '');
assert.strictEqual(stamped.exported_at, new Date(stamped.exported_at).toISOString());
assert.deepStrictEqual(plain(api.buildExport('portfolio', null, EXPORTED).items), []);

const watch = mustImport('watchlist', [
    watchItem('MSFT', [alertItem('pct_change_down', -5)])
]);
assert.strictEqual(watch[0].alerts[0].threshold, -5);
assert.strictEqual(watch[0].alerts[0].type, 'pct_change_down');

const dividends = mustImport('dividends', [
    position('KO', 8, ADDED),
    position('KO', 2, ADDED_LATER)
]);
assert.strictEqual(dividends.length, 2);

const mergedPortfolio = api.mergeItems('portfolio', [
    position('AAPL', 10, ADDED),
    position('MSFT', 5)
], mustImport('portfolio', [
    position('AAPL', 12, ADDED_LATER),
    position('NVDA', 1)
]));
assert.deepStrictEqual(plain(mergedPortfolio).map(function (item) { return item.ticker; }), ['AAPL', 'MSFT', 'NVDA']);
assert.strictEqual(mergedPortfolio[0].shares, 12);
assert.strictEqual(mergedPortfolio[0].addedAt, ADDED_LATER);
assert.deepStrictEqual(
    plain(api.replaceItems('portfolio', mustImport('portfolio', [position('NVDA', 1)]))).map(function (item) {
        return item.ticker;
    }),
    ['NVDA']
);

const mergedWatch = api.mergeItems('watchlist', [
    watchItem('AAPL', [alertItem('price_above', 200)]),
    watchItem('MSFT', [])
], mustImport('watchlist', [
    watchItem('AAPL', [alertItem('pct_change_down', -5, ALERT_ID_2)])
]));
assert.strictEqual(mergedWatch.length, 2);
assert.strictEqual(mergedWatch[0].alerts[0].type, 'pct_change_down');
assert.strictEqual(mergedWatch[1].ticker, 'MSFT');
assert.deepStrictEqual(
    plain(api.replaceItems('watchlist', mustImport('watchlist', [watchItem('AAPL', [])]))).map(function (item) {
        return item.ticker;
    }),
    ['AAPL']
);

const mergedDividends = api.mergeItems('dividends', [
    position('AAPL', 10, ADDED),
    position('KO', 4, ADDED)
], mustImport('dividends', [
    position('AAPL', 15, ADDED),
    position('AAPL', 4, ADDED_LATER)
]));
assert.deepStrictEqual(plain(mergedDividends).map(function (item) {
    return item.ticker + '@' + item.addedAt + ':' + item.shares;
}), [
    'AAPL@' + ADDED + ':15',
    'KO@' + ADDED + ':4',
    'AAPL@' + ADDED_LATER + ':4'
]);
assert.deepStrictEqual(
    plain(api.replaceItems('dividends', mustImport('dividends', [position('AAPL', 4, ADDED_LATER)]))).map(function (item) {
        return item.addedAt;
    }),
    [ADDED_LATER]
);

const duplicate = mustImport('portfolio', [position('AAPL', 1), position('MSFT', 2), position('AAPL', 9)]);
assert.deepStrictEqual(
    plain(duplicate).map(function (item) { return item.ticker + ':' + item.shares; }),
    ['AAPL:9', 'MSFT:2']
);

reject('portfolio', '{', 'not valid JSON');
reject('portfolio', envelope('watchlist', [watchItem('AAPL', [])]), 'watchlist');
reject('watchlist', envelope('portfolio', [position('AAPL', 1)]), 'portfolio');
reject('dividends', envelope('portfolio', [position('AAPL', 1)]), 'portfolio');
reject('portfolio', envelope('portfolio', [], { oobir_holdings: 2 }), 'unsupported version');
reject('portfolio', envelope('portfolio', [], { oobir_holdings: '1' }), 'unsupported version');
reject('portfolio', envelope('portfolio', [Object.assign(position('AAPL', 1), { shares: '10' })]), 'not a number');
reject('portfolio', envelope('portfolio', [position('AAPL', -1)]), 'negative');
reject('portfolio', envelope('portfolio', [position('AAPL', 1, ADDED, -0.01)]), 'negative');
reject('portfolio', envelope('portfolio', [position('AAPL', 0)]), 'greater than zero');
reject('portfolio', '{'
    + '"oobir_holdings":1,"kind":"portfolio","exported_at":"' + EXPORTED + '",'
    + '"items":[{"ticker":"AAPL","shares":1e309,"costBasis":1,"addedAt":"' + ADDED + '"}]}',
    'non-finite');
reject('portfolio', {
    oobir_holdings: 1,
    kind: 'portfolio',
    exported_at: EXPORTED,
    items: [Object.assign(position('AAPL', 1), { shares: NaN })]
}, 'non-finite');
reject('portfolio', envelope('portfolio', [position('aapl', 1)]), 'uppercase ticker');
reject('portfolio', envelope('portfolio', [position('AA PL', 1)]), 'uppercase ticker');
reject('portfolio', envelope('portfolio', [position('<img src=x>', 1)]), 'uppercase ticker');
reject('portfolio', envelope('portfolio', [position('A'.repeat(16), 1)]), 'uppercase ticker');
reject('portfolio', envelope('portfolio', [position('.AAPL', 1)]), 'uppercase ticker');
reject('watchlist', envelope('watchlist', [watchItem('AAPL', [alertItem('price_above', -1)])]), 'negative');
reject('portfolio', 'x'.repeat(api.MAX_BYTES + 1), 'too large');
const claimed = api.validateImport('portfolio', envelope('portfolio', []), api.MAX_BYTES + 1);
assert.strictEqual(claimed.ok, false);
assert.ok(claimed.error.indexOf('too large') !== -1);
const tooMany = [];
for (let index = 0; index < api.MAX_ITEMS + 1; index += 1) {
    tooMany.push(position('T' + index, 1));
}
reject('portfolio', envelope('portfolio', tooMany), 'too many');
reject('portfolio', envelope('portfolio', [Object.assign({ note: 'x' }, position('AAPL', 1))]), 'unexpected fields');

// Empty import payloads: an empty item list is valid, empty text is not JSON.
{
    const emptyPortfolio = api.validateImport('portfolio', envelope('portfolio', []));
    assert.strictEqual(emptyPortfolio.ok, true, emptyPortfolio.error);
    assert.deepStrictEqual(plain(emptyPortfolio.items), []);
    ['watchlist', 'dividends'].forEach(function (kind) {
        const empty = api.validateImport(kind, envelope(kind, []));
        assert.strictEqual(empty.ok, true, empty.error);
        assert.deepStrictEqual(plain(empty.items), []);
    });
    reject('portfolio', '', 'not valid JSON');
    reject('portfolio', '   ', 'not valid JSON');
    reject('portfolio', '\n\t ', 'not valid JSON');
    [null, undefined, 42, {}, []].forEach(function (value) {
        const result = api.validateImport('portfolio', value);
        assert.strictEqual(result.ok, false);
        assert.ok(
            result.error.indexOf('could not be read') !== -1,
            'error ' + JSON.stringify(result.error) + ' did not mention could not be read'
        );
    });
    ['[]', 'null', '"text"', '42', 'true'].forEach(function (text) {
        const result = api.validateImport('portfolio', text);
        assert.strictEqual(result.ok, false);
        assert.ok(
            result.error.indexOf('not a holdings backup') !== -1,
            'error ' + JSON.stringify(result.error) + ' did not mention not a holdings backup'
        );
    });
    [null, 42, [], 'text'].forEach(function (value) {
        assert.strictEqual(api.validatePayload('portfolio', value).ok, false);
    });
    assert.strictEqual(
        api.validateImport('bogus', envelope('bogus', [])).error.indexOf('not a holdings backup') !== -1,
        true
    );
    assert.throws(function () { api.storageKey('bogus'); });
    assert.throws(function () { api.buildExport('bogus', [], EXPORTED); });
    const bom = api.validateImport('portfolio', '\uFEFF' + envelope('portfolio', [position('AAPL', 1)]));
    assert.strictEqual(bom.ok, true, bom.error);
}

// Version-mismatched payloads: a missing or different version is rejected.
{
    reject('portfolio',
        JSON.stringify({ kind: 'portfolio', exported_at: EXPORTED, items: [] }),
        'unsupported version');
    [0, 1.5, null, true, '1.0'].forEach(function (version) {
        reject('portfolio', envelope('portfolio', [], { oobir_holdings: version }), 'unsupported version');
    });
}

// Malformed payloads: bad envelope fields, non-list items, and bad dates.
{
    reject('portfolio', envelope('portfolio', [], { exported_at: 'not-a-date' }), 'invalid export time');
    reject('portfolio', envelope('portfolio', [], { exported_at: EXPORTED.slice(0, -1) }), 'invalid export time');
    reject('portfolio',
        JSON.stringify({ oobir_holdings: 1, kind: 'portfolio', items: [] }),
        'invalid export time');
    reject('portfolio', envelope('portfolio', {}), 'list of holdings');
    reject('portfolio', envelope('portfolio', [], { extra: 1 }), 'unexpected fields');
    reject('portfolio', envelope('portfolio', [42]), 'not a valid record');
    reject('portfolio', envelope('portfolio', [null]), 'not a valid record');
    reject('portfolio', envelope('portfolio', [{ ticker: 'AAPL', shares: 1 }]), 'missing costBasis');
    reject('portfolio',
        envelope('portfolio', [Object.assign(position('AAPL', 1), { addedAt: 'not-a-date' })]),
        'invalid date');
    reject('watchlist', envelope('watchlist', [watchItem('AAPL', 'x')]), 'not a list');
    reject('watchlist',
        envelope('watchlist', [Object.assign(watchItem('AAPL', []), { extra: 1 })]),
        'unexpected fields');
    reject('watchlist',
        envelope('watchlist', [watchItem('AAPL', [Object.assign(alertItem('price_above', 1), { id: 'nope' })])]),
        'invalid id');
    reject('watchlist',
        envelope('watchlist', [watchItem('AAPL', [Object.assign(alertItem('price_above', 1), { type: 'price_sideays' })])]),
        'unknown alert type');
    reject('watchlist',
        envelope('watchlist', [watchItem('AAPL', [Object.assign(alertItem('price_above', 1), { enabled: 'yes' })])]),
        'not true or false');
    reject('watchlist',
        envelope('watchlist', [watchItem('AAPL', [Object.assign(alertItem('price_above', 1), { createdAt: 'not-a-date' })])]),
        'invalid date');
}

// Oversized payloads: alerts at the cap import, one more than the cap does not.
{
    const alerts = [];
    for (let index = 0; index < api.MAX_ALERTS; index += 1) {
        alerts.push(Object.assign(alertItem('price_above', index), {
            id: '00000000-0000-4000-8000-' + String(index).padStart(12, '0')
        }));
    }
    const atCap = api.validateImport('watchlist', envelope('watchlist', [watchItem('MSFT', alerts)]));
    assert.strictEqual(atCap.ok, true, atCap.error);
    assert.strictEqual(atCap.items[0].alerts.length, api.MAX_ALERTS);
    reject('watchlist',
        envelope('watchlist', [watchItem('MSFT', alerts.concat([{ id: 'x' }]))]),
        'too many alerts');
}

// Round trips: export then import preserves items for every kind.
{
    const roundTrips = [
        ['portfolio', [position('AAPL', 4), position('BRK.B', 1, ADDED, 0), position('GC=F', 2)]],
        ['watchlist', [watchItem('MSFT', [alertItem('pct_change_down', -5)]), watchItem('KO', [])]],
        ['dividends', [position('KO', 8, ADDED), position('KO', 2, ADDED_LATER)]]
    ];
    roundTrips.forEach(function (entry) {
        const kind = entry[0];
        const items = entry[1];
        const text = JSON.stringify(api.buildExport(kind, items, EXPORTED));
        const result = api.validateImport(kind, text, text.length);
        assert.strictEqual(result.ok, true, result.error);
        assert.deepStrictEqual(plain(result.items), plain(items));
    });
    ['portfolio', 'watchlist', 'dividends'].forEach(function (kind) {
        const text = JSON.stringify(api.buildExport(kind, [], EXPORTED));
        const result = api.validateImport(kind, text);
        assert.strictEqual(result.ok, true, result.error);
        assert.deepStrictEqual(plain(result.items), []);
    });
    // Export drops unknown fields and non-record entries before import.
    const messy = api.buildExport('portfolio', [
        Object.assign({ note: 'x' }, position('AAPL', 4)),
        42,
        null
    ], EXPORTED);
    const messyResult = api.validateImport('portfolio', JSON.stringify(messy));
    assert.strictEqual(messyResult.ok, true, messyResult.error);
    assert.deepStrictEqual(plain(messyResult.items), [position('AAPL', 4)]);
}

assert.strictEqual(writes, 0, 'validation must not write localStorage');

async function main() {
    const ui = mount('portfolio');
    store.oobir_portfolio = JSON.stringify([position('AAPL', 4), position('MSFT', 2)]);
    const before = store.oobir_portfolio;
    ui.exportButton.click();
    assert.strictEqual(writes, 0, 'export must not change stored holdings');
    assert.strictEqual(blobs.length, 1);
    assert.strictEqual(blobs[0].options.type, 'application/json');
    const downloaded = JSON.parse(blobs[0].parts[0]);
    assert.strictEqual(downloaded.oobir_holdings, 1);
    assert.strictEqual(downloaded.kind, 'portfolio');
    assert.strictEqual(downloaded.items.length, 2);
    assert.strictEqual(downloaded.items[0].ticker, 'AAPL');
    assert.deepStrictEqual(Object.keys(downloaded.items[0]).sort(), ['addedAt', 'costBasis', 'shares', 'ticker']);
    assert.strictEqual(ui.status.textContent, 'Downloaded portfolio backup.');
    assert.strictEqual(ui.status.classList.contains('is-success'), true);

    const nasty = api.beginImport(ui.root, envelope('portfolio', [position('<img src=x onerror=alert(1)>', 1)]));
    assert.strictEqual(nasty.ok, false);
    assert.strictEqual(store.oobir_portfolio, before);
    assert.strictEqual(ui.status.classList.contains('is-error'), true);
    assert.ok(ui.status.textContent.indexOf('<img') === -1);
    assert.ok(ui.status.textContent.indexOf('uppercase ticker') !== -1);
    assert.strictEqual(modal().classList.contains('hidden'), true);

    ui.fileInput.files = [{ size: api.MAX_BYTES + 1, _text: envelope('portfolio', [position('NVDA', 1)]) }];
    ui.fileInput.dispatch('change');
    await flush();
    assert.strictEqual(store.oobir_portfolio, before);
    assert.ok(ui.status.textContent.indexOf('too large') !== -1);

    ui.fileInput.files = [{ size: 2, _text: '{' }];
    ui.fileInput.dispatch('change');
    await flush();
    assert.strictEqual(store.oobir_portfolio, before);
    assert.ok(ui.status.textContent.indexOf('not valid JSON') !== -1);

    // An empty file is rejected as invalid JSON without touching storage.
    ui.fileInput.files = [{ size: 0, _text: '' }];
    ui.fileInput.dispatch('change');
    await flush();
    assert.strictEqual(store.oobir_portfolio, before);
    assert.ok(ui.status.textContent.indexOf('not valid JSON') !== -1);
    assert.strictEqual(modal().classList.contains('hidden'), true);

    const opened = api.beginImport(ui.root, envelope('portfolio', [position('NVDA', 3)]));
    assert.strictEqual(opened.ok, true);
    assert.strictEqual(store.oobir_portfolio, before, 'choosing a file must not write storage');
    assert.strictEqual(modal().classList.contains('hidden'), false);
    assert.ok(modal().querySelector('p').textContent.indexOf('same symbol') !== -1);
    button('replace').click();
    assert.strictEqual(store.oobir_portfolio, before, 'Replace must wait for confirmation');
    assert.strictEqual(button('confirm').classList.contains('hidden'), false);
    assert.strictEqual(button('merge').classList.contains('hidden'), true);
    assert.ok(modal().querySelector('p').textContent.indexOf('removed') !== -1);
    doc.dispatch('keydown', { key: 'Escape' });
    assert.strictEqual(store.oobir_portfolio, before);
    assert.strictEqual(modal().classList.contains('hidden'), true);

    api.beginImport(ui.root, envelope('portfolio', [position('NVDA', 3)]));
    button('merge').click();
    const merged = JSON.parse(store.oobir_portfolio);
    assert.deepStrictEqual(merged.map(function (item) { return item.ticker; }), ['AAPL', 'MSFT', 'NVDA']);
    assert.strictEqual(merged[2].shares, 3);
    assert.strictEqual(ui.status.classList.contains('is-success'), true);

    const replacedBefore = store.oobir_portfolio;
    api.beginImport(ui.root, envelope('portfolio', [position('KO', 8)]));
    button('replace').click();
    assert.strictEqual(store.oobir_portfolio, replacedBefore);
    button('confirm').click();
    const replaced = JSON.parse(store.oobir_portfolio);
    assert.deepStrictEqual(replaced.map(function (item) { return item.ticker; }), ['KO']);
    assert.strictEqual(Object.prototype.hasOwnProperty.call(replaced, 'oobir_holdings'), false);

    const kinds = [
        ['watchlist', [watchItem('AAPL', [])], [watchItem('MSFT', [])]],
        ['dividends', [position('AAPL', 2, ADDED)], [position('AAPL', 6, ADDED_LATER)]]
    ];
    kinds.forEach(function (entry) {
        const kind = entry[0];
        const kept = entry[1];
        const incoming = entry[2];
        const key = api.storageKey(kind);
        const view = mount(kind);
        store[key] = JSON.stringify(kept);
        const snapshot = store[key];
        const result = api.beginImport(view.root, envelope(kind, incoming));
        assert.strictEqual(result.ok, true, result.error);
        assert.strictEqual(store[key], snapshot);
        const body = modal().querySelector('p').textContent;
        if (kind === 'dividends') {
            assert.ok(body.indexOf('symbol and date') !== -1);
        }
        button('replace').click();
        assert.strictEqual(store[key], snapshot, kind + ' replace must wait for confirmation');
        button('confirm').click();
        const saved = JSON.parse(store[key]);
        assert.strictEqual(saved.length, 1);
        assert.strictEqual(saved[0].ticker, incoming[0].ticker);
        if (kind === 'dividends') {
            assert.strictEqual(saved[0].addedAt, ADDED_LATER);
        }
    });

    // A backup downloaded from the page imports back without changes.
    const trip = mount('dividends');
    const tripKey = api.storageKey('dividends');
    const tripItems = [position('KO', 8, ADDED), position('AAPL', 3, ADDED_LATER)];
    store[tripKey] = JSON.stringify(tripItems);
    const tripBefore = store[tripKey];
    const tripBlobs = blobs.length;
    trip.exportButton.click();
    assert.strictEqual(blobs.length, tripBlobs + 1);
    const tripText = blobs[blobs.length - 1].parts[0];
    trip.fileInput.files = [{ size: tripText.length, _text: tripText }];
    trip.fileInput.dispatch('change');
    await flush();
    assert.strictEqual(store[tripKey], tripBefore, 'choosing a file must not write storage');
    assert.strictEqual(modal().classList.contains('hidden'), false);
    button('replace').click();
    assert.strictEqual(store[tripKey], tripBefore, 'Replace must wait for confirmation');
    button('confirm').click();
    assert.deepStrictEqual(JSON.parse(store[tripKey]), tripItems);
    assert.strictEqual(trip.status.classList.contains('is-success'), true);
}

main().then(function () {
    console.log('holdings transfer tests passed');
}).catch(function (err) {
    console.error(err && err.stack ? err.stack : err);
    process.exit(1);
});
"""


class TestHoldingsTransferPages(unittest.TestCase):
    """The three holdings pages share one backup script and keep their keys."""

    def test_pages_mount_the_shared_script(self):
        script = TRANSFER_JS.read_text(encoding="utf-8")
        self.assertNotRegex(script, r"\.innerHTML")
        self.assertNotIn("/api/", script)
        pattern = re.search(
            r'SYMBOL_PATTERN = re\.compile\(r"([^"]+)"\)',
            (REPO_ROOT / "api_errors.py").read_text(encoding="utf-8"),
        )
        self.assertIsNotNone(pattern)
        self.assertIn(pattern.group(1), script)

        for kind, storage_key in PAGES.items():
            html = (WEB_DIR / f"{kind}.html").read_text(encoding="utf-8")
            with self.subTest(kind=kind):
                self.assertIn(f'data-holdings-transfer="{kind}"', html)
                self.assertIn("data-holdings-export", html)
                self.assertIn("data-holdings-import", html)
                self.assertIn("data-holdings-file", html)
                self.assertIn("data-holdings-status", html)
                self.assertIn('src="holdings-transfer.js"', html)
                self.assertIn("oobir-holdings-changed", html)
                self.assertIn(storage_key, html)
                self.assertLess(
                    html.index("oobir-holdings-changed"),
                    html.index('src="holdings-transfer.js"'),
                )
                self.assertIn('aria-label="Choose a', html)


@unittest.skipUnless(shutil.which("node"), "node is required for holdings backup tests")
class TestHoldingsTransferBehaviour(unittest.TestCase):
    """Export shape, merge, replace, import edge cases, and round trips run in Node."""

    def test_transfer_script_in_node(self):
        with tempfile.TemporaryDirectory() as tmp_dir:
            script = Path(tmp_dir) / "holdings_transfer_node_test.js"
            script.write_text(NODE_TEST, encoding="utf-8")
            result = subprocess.run(
                [shutil.which("node"), str(script), str(TRANSFER_JS)],
                cwd=REPO_ROOT,
                capture_output=True,
                text=True,
                check=False,
            )

        self.assertEqual(
            result.returncode,
            0,
            "node holdings transfer tests failed:\n"
            + (result.stdout or "")
            + (result.stderr or ""),
        )


if __name__ == "__main__":
    unittest.main()
