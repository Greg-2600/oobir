"""Execute the sector-rotation page script instead of only reading it.

``web/sectors.js`` is the largest browser module without an execution test.
It contains the price-change math, defensive/growth rotation math, breadth
calculation, and the HTML renderers for the rankings and heatmap. These tests
run the real script in Node with a small DOM and stubbed ``fetch`` so the
calculations and fallbacks are covered offline and deterministically.
"""

import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
SECTORS_JS = REPO_ROOT / "web" / "sectors.js"

NODE_TEST = r"""
'use strict';

const fs = require('fs');
const vm = require('vm');
const assert = require('assert');

const source = fs.readFileSync(process.argv[2], 'utf8');

const SECTOR_TICKERS = [
    'XLF', 'XLK', 'XLE', 'XLV', 'XLY', 'XLP',
    'XLI', 'XLB', 'XLRE', 'XLC', 'XLU'
];

function bar(close) {
    return { Open: close, High: close + 1, Low: close - 1, Close: close };
}

function series(count, start, step) {
    const rows = [];
    for (let i = 0; i < count; i += 1) {
        rows.push(bar(start + i * step));
    }
    return rows;
}

function response(body, status) {
    status = status || 200;
    return {
        ok: status >= 200 && status < 300,
        status: status,
        json: function () { return Promise.resolve(body); }
    };
}

function makeNode(id) {
    const attrs = {};
    return {
        id: id || '',
        textContent: '',
        innerHTML: '',
        className: '',
        style: {},
        listeners: {},
        setAttribute: function (name, value) {
            attrs[name] = String(value);
            if (name === 'id') {
                this.id = String(value);
            }
        },
        getAttribute: function (name) {
            return Object.prototype.hasOwnProperty.call(attrs, name)
                ? attrs[name]
                : null;
        },
        addEventListener: function (name, handler) {
            this.listeners[name] = handler;
        }
    };
}

function boot(options) {
    options = options || {};
    const nodes = new Map();
    function node(id) {
        if (!nodes.has(id)) {
            nodes.set(id, makeNode(id));
        }
        return nodes.get(id);
    }
    const storage = new Map();
    Object.keys(options.storage || {}).forEach(function (key) {
        storage.set(key, options.storage[key]);
    });
    const documentElement = makeNode('html');
    const document = {
        documentElement: documentElement,
        getElementById: function (id) { return node(id); }
    };
    const window = {
        OOBIR_API_BASE: options.apiBase === undefined
            ? 'https://api.example'
            : options.apiBase,
        location: { origin: 'https://page.example', pathname: '/sectors.html' },
        matchMedia: options.matchMedia === false ? undefined : function () {
            return {
                matches: Boolean(options.prefersDark),
                addEventListener: function () {},
                addListener: function () {}
            };
        }
    };
    const errors = [];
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
        },
        console: {
            log: function () {},
            warn: function () {},
            error: function (error) { errors.push(error); }
        },
        fetch: options.fetch || function () {
            return Promise.resolve(response({}, 404));
        },
        setTimeout: setTimeout,
        clearTimeout: clearTimeout
    };
    vm.createContext(sandbox);
    vm.runInContext(source, sandbox, { filename: 'sectors.js' });
    return {
        sandbox: sandbox,
        node: node,
        storage: storage,
        errors: errors,
        run: function (code) { return vm.runInContext(code, sandbox); }
    };
}

function normal(value) {
    return JSON.parse(JSON.stringify(value));
}

function settle(rounds) {
    let promise = Promise.resolve();
    for (let i = 0; i < (rounds || 25); i += 1) {
        promise = promise.then(function () {
            return new Promise(function (resolve) { setImmediate(resolve); });
        });
    }
    return promise;
}

function handlerFor(entries) {
    return function (url) {
        const keys = Object.keys(entries);
        for (let i = 0; i < keys.length; i += 1) {
            if (url.indexOf(keys[i]) !== -1) {
                const value = entries[keys[i]];
                if (value instanceof Error) {
                    return Promise.reject(value);
                }
                return Promise.resolve(value);
            }
        }
        return Promise.resolve(response({}, 404));
    };
}

function defaultFetch(url) {
    const match = url.match(/\/api\/price-history\/([^?]+)\?days=(\d+)/);
    if (!match) {
        return Promise.resolve(response({}, 404));
    }
    const symbol = decodeURIComponent(match[1]);
    if (symbol === 'SPY') {
        return Promise.resolve(response({ data: series(30, 400, 0.5) }));
    }
    const index = SECTOR_TICKERS.indexOf(symbol);
    if (index === -1) {
        return Promise.resolve(response({}, 404));
    }
    return Promise.resolve(response({
        data: series(200, 100 + index * 10, 0.25)
    }));
}

function macroData(changes, stepFor) {
    const data = {};
    Object.keys(changes).forEach(function (ticker) {
        const step = stepFor(ticker);
        data[ticker] = {
            change1m: changes[ticker],
            prices: series(22, step >= 0 ? 100 : 121, step)
        };
    });
    return data;
}

async function main() {
    // Loading the page script should fetch every sector and render all panels.
    const page = boot({ fetch: defaultFetch });
    await settle(40);
    const loaded = normal(page.run('sectorData'));
    assert.strictEqual(Object.keys(loaded).length, SECTOR_TICKERS.length);
    assert.strictEqual(loaded.XLK.latestPrice, 110 + 199 * 0.25);
    assert.ok(typeof loaded.XLK.change1w === 'number');
    assert.ok(typeof loaded.XLK.change1m === 'number');
    assert.ok(typeof loaded.XLK.change3m === 'number');
    assert.strictEqual(page.node('macro-breadth').textContent, '11/11');
    assert.ok(page.node('macro-avg-mom').textContent.endsWith('%'));
    assert.ok(page.node('rotation-rankings').innerHTML.indexOf('rotation-item') !== -1);
    assert.strictEqual(
        (page.node('heatmap-grid').innerHTML.match(/heatmap-cell/g) || []).length,
        SECTOR_TICKERS.length
    );

    // Price-change math handles missing, short, and negative histories.
    const changeCases = [
        ['null', null],
        ['empty', []],
        ['one row', [bar(10)]]
    ];
    changeCases.forEach(function (entry) {
        assert.strictEqual(page.run('calcChange(' + JSON.stringify(entry[1]) + ')'), null);
    });
    assert.strictEqual(
        page.run('calcChange([{"Close":100},{"Close":50}])'),
        -50
    );
    assert.strictEqual(
        page.run('calcChange([{"Close":50},{"Close":100}])'),
        100
    );
    assert.strictEqual(page.run('calcChange([{Close:0},{Close:10}])'), null);
    assert.strictEqual(page.run('calcChange([{Close:Infinity},{Close:10}])'), null);
    assert.strictEqual(page.run('calcChange([{Close:NaN},{Close:10}])'), null);
    assert.strictEqual(page.run('calcChange([{Close:10},{Close:Infinity}])'), null);

    const multi = normal(page.run(
        'calcChangesMulti([{"Close":10},{"Close":20},{"Close":30},'
        + '{"Close":40},{"Close":50}], [1, 4, 5])'
    ));
    assert.deepStrictEqual(multi, { 1: 25, 4: 400 });
    assert.deepStrictEqual(
        normal(page.run('calcChangesMulti([])')),
        {}
    );
    assert.deepStrictEqual(
        normal(page.run(
            'calcChangesMulti([{Close:0},{Close:10},{Close:20}], [1, 2])'
        )),
        { 1: 100, 2: null }
    );
    assert.deepStrictEqual(
        normal(page.run(
            'calcChangesMulti([{Close:10},{Close:Infinity},{Close:20}], [1, 2])'
        )),
        { 1: null, 2: 100 }
    );

    // fetchSectorData accepts wrapped and bare arrays, and degrades safely.
    const shapes = boot({
        fetch: handlerFor({
            '/api/price-history/SHAPE': response({ data: [bar(10), bar(12)] }),
            '/api/fundamentals/SHAPE': response({ pe: 3 }),
            '/api/price-history/BARE': response([bar(20)]),
            '/api/price-history/BAD': response({ detail: 'nope' }, 500),
            '/api/price-history/REJECT': new Error('offline'),
            '/api/fundamentals/REJECT': new Error('offline'),
            '/api/price-history/FUNDFAIL': response([bar(1)]),
            '/api/fundamentals/FUNDFAIL': new Error('offline')
        })
    });
    await settle(40);
    const wrapped = normal(await shapes.run('fetchSectorData("SHAPE")'));
    assert.deepStrictEqual(wrapped.priceData.map(function (row) {
        return row.Close;
    }), [10, 12]);
    assert.deepStrictEqual(wrapped.fundData, { pe: 3 });
    const bare = normal(await shapes.run('fetchSectorData("BARE")'));
    assert.deepStrictEqual(bare.priceData.map(function (row) {
        return row.Close;
    }), [20]);
    assert.strictEqual(bare.fundData, null);
    assert.deepStrictEqual(
        normal(await shapes.run('fetchSectorData("BAD")')),
        { priceData: null, fundData: null }
    );
    assert.deepStrictEqual(
        normal(await shapes.run('fetchSectorData("REJECT")')),
        { priceData: null, fundData: null }
    );
    const fundFailure = normal(await shapes.run('fetchSectorData("FUNDFAIL")'));
    assert.deepStrictEqual(fundFailure.priceData.map(function (row) {
        return row.Close;
    }), [1]);
    assert.strictEqual(fundFailure.fundData, null);

    // loadSector skips sparse histories and derives 1W/1M from available rows.
    const sectors = boot({
        fetch: handlerFor({
            '/api/price-history/SHORT': response({ data: series(4, 10, 1) }),
            '/api/price-history/LONG': response({ data: series(10, 10, 1) })
        })
    });
    await settle(40);
    sectors.run('sectorData = {}');
    await sectors.run('loadSector({ ticker: "SHORT" })');
    assert.strictEqual(sectors.run('Object.keys(sectorData).length'), 0);
    await sectors.run('loadSector({ ticker: "LONG" })');
    const long = normal(sectors.run('sectorData.LONG'));
    assert.strictEqual(long.latestPrice, 19);
    assert.strictEqual(long.change1w.toFixed(4), '35.7143');
    assert.strictEqual(long.change1m, 90);
    assert.strictEqual(long.change3m, null);
    assert.strictEqual(long.fundData, null);

    // loadMacroStats renders wrapped and bare payloads, and ignores failures.
    const macroCases = [
        [{ data: series(30, 100, 1) }, '+29.00%', 'up'],
        [series(30, 100, -1), '-29.00%', 'down']
    ];
    for (let i = 0; i < macroCases.length; i += 1) {
        const testCase = macroCases[i];
        const macro = boot({
            fetch: handlerFor({
                '/api/price-history/SPY': response(testCase[0])
            })
        });
        await settle(35);
        assert.strictEqual(macro.node('macro-spy').textContent, testCase[1]);
        assert.strictEqual(
            macro.node('macro-spy').className,
            'macro-stat-value ' + testCase[2]
        );
        assert.strictEqual(
            macro.node('macro-spy-change').textContent,
            'SPY 1-month change'
        );
    }
    for (const body of [response({}, 500), response(series(1, 100, 1))]) {
        const macro = boot({
            fetch: handlerFor({ '/api/price-history/SPY': body })
        });
        await settle(35);
        assert.strictEqual(macro.node('macro-spy').textContent, '');
        assert.strictEqual(macro.node('macro-spy').className, '');
    }
    const failedMacro = boot({
        fetch: handlerFor({
            '/api/price-history/SPY': new Error('offline')
        })
    });
    await settle(35);
    await failedMacro.run('loadMacroStats()');
    assert.strictEqual(failedMacro.node('macro-spy').textContent, '');
    assert.ok(failedMacro.errors.length >= 1);

    // Macro aggregate panels follow the growth/defensive rotation spread.
    const rotationCases = [
        [
            { XLK: 5, XLY: 4, XLC: 6, XLP: -3, XLU: -2 },
            function (ticker) { return ticker.indexOf('XLP') === 0 || ticker === 'XLU' ? -1 : 1; },
            {
                avg: '+2.00%',
                avgClass: 'macro-stat-value up',
                spread: '9.0pp',
                spreadSub: '6.0% top vs -3.0% bottom',
                risk: '+7.5pp',
                riskSub: 'Risk-on atmosphere',
                breadth: '3/5',
                breadthClass: 'macro-stat-value up'
            }
        ],
        [
            { XLK: -4, XLY: -3, XLC: -5, XLP: 3, XLU: 2 },
            function (ticker) { return ticker.indexOf('XLP') === 0 || ticker === 'XLU' ? 1 : -1; },
            {
                avg: '-1.40%',
                avgClass: 'macro-stat-value down',
                spread: '8.0pp',
                spreadSub: '3.0% top vs -5.0% bottom',
                risk: '-6.5pp',
                riskSub: 'Risk-off rotation',
                breadth: '2/5',
                breadthClass: 'macro-stat-value down'
            }
        ],
        [
            { XLK: 1, XLY: 1, XLC: 1, XLP: 0, XLU: 1 },
            function (ticker) { return ticker === 'XLK' || ticker === 'XLY' || ticker === 'XLC' ? 1 : 0; },
            {
                avg: '+0.80%',
                avgClass: 'macro-stat-value up',
                spread: '1.0pp',
                spreadSub: '1.0% top vs 0.0% bottom',
                risk: '+0.5pp',
                riskSub: 'Neutral',
                breadth: '3/5',
                breadthClass: 'macro-stat-value up'
            }
        ]
    ];
    const macroPage = boot({ fetch: defaultFetch });
    await settle(40);
    rotationCases.forEach(function (testCase) {
        const data = macroData(testCase[0], testCase[1]);
        macroPage.run('sectorData = ' + JSON.stringify(data));
        macroPage.run('updateMacroStats()');
        const expected = testCase[2];
        assert.strictEqual(macroPage.node('macro-avg-mom').textContent, expected.avg);
        assert.strictEqual(macroPage.node('macro-avg-mom').className, expected.avgClass);
        assert.strictEqual(macroPage.node('macro-lead').textContent, expected.spread);
        assert.strictEqual(
            macroPage.node('macro-lead-sub').textContent,
            expected.spreadSub
        );
        assert.strictEqual(macroPage.node('macro-risk').textContent, expected.risk);
        assert.strictEqual(macroPage.node('macro-risk-sub').textContent, expected.riskSub);
        assert.strictEqual(macroPage.node('macro-breadth').textContent, expected.breadth);
        assert.strictEqual(
            macroPage.node('macro-breadth').className,
            expected.breadthClass
        );
    });
    macroPage.run('sectorData = {}');
    macroPage.node('macro-avg-mom').textContent = 'keep';
    macroPage.run('updateMacroStats()');
    assert.strictEqual(macroPage.node('macro-avg-mom').textContent, 'keep');

    // A sector list with no finite changes renders placeholders, not NaN.
    macroPage.run(
        'sectorData = {'
        + 'XLK: { change1m: NaN, prices: [] },'
        + 'XLY: { change1m: null, prices: [] },'
        + 'XLE: { change1m: Infinity, prices: [] }'
        + '}'
    );
    macroPage.run('updateMacroStats()');
    for (const id of [
        'macro-avg-mom', 'macro-lead', 'macro-lead-sub',
        'macro-risk', 'macro-risk-sub', 'macro-breadth'
    ]) {
        const text = macroPage.node(id).textContent;
        assert.strictEqual(text.indexOf('NaN'), -1, id + ' rendered ' + text);
        assert.strictEqual(text.indexOf('Infinity'), -1, id + ' rendered ' + text);
    }
    assert.strictEqual(macroPage.node('macro-avg-mom').textContent, '—');
    assert.strictEqual(macroPage.node('macro-lead').textContent, '—');
    assert.strictEqual(macroPage.node('macro-lead-sub').textContent, '—');

    // Rotation rankings sort by 1M change and label the first and last rows.
    const rankings = {
        XLK: {
            change1m: 5, change1w: 1, change3m: 2, latestPrice: 100,
            prices: series(10, 50, 1)
        },
        XLE: {
            change1m: -2, change1w: null, change3m: null, latestPrice: 50,
            prices: []
        },
        ZZZ: {
            change1m: 0, change1w: 0, change3m: 0, latestPrice: null,
            prices: null
        }
    };
    macroPage.run('sectorData = ' + JSON.stringify(rankings));
    macroPage.run('renderRotationRankings()');
    const rankingHtml = macroPage.node('rotation-rankings').innerHTML;
    assert.ok(rankingHtml.indexOf('Technology') < rankingHtml.indexOf('ZZZ'));
    assert.ok(rankingHtml.indexOf('ZZZ') < rankingHtml.indexOf('Energy'));
    assert.ok(rankingHtml.indexOf('rotation-item rank-1') !== -1);
    assert.ok(rankingHtml.indexOf('rotation-item rank-last') !== -1);
    assert.ok(rankingHtml.indexOf('#1') !== -1);
    assert.ok(rankingHtml.indexOf('#3') !== -1);
    assert.ok(rankingHtml.indexOf('$100.00') !== -1);
    assert.ok(rankingHtml.indexOf('height:') !== -1);
    assert.ok(rankingHtml.indexOf('—') !== -1);
    macroPage.run('sectorData = {}');
    macroPage.node('rotation-rankings').innerHTML = 'sentinel';
    macroPage.run('renderRotationRankings()');
    assert.strictEqual(macroPage.node('rotation-rankings').innerHTML, 'sentinel');

    // The heatmap colours positive, negative, and flat cells and shows its
    // empty state when no sector has a one-month change.
    macroPage.run('sectorData = ' + JSON.stringify({
        XLK: { change1m: 5 },
        XLE: { change1m: -2 },
        ZZZ: { change1m: 0 }
    }));
    macroPage.run('renderHeatmap()');
    const heatmapHtml = macroPage.node('heatmap-grid').innerHTML;
    assert.ok(heatmapHtml.indexOf('XLK') !== -1);
    assert.ok(heatmapHtml.indexOf('+5.0%') !== -1);
    assert.ok(heatmapHtml.indexOf('Technology') !== -1);
    assert.ok(heatmapHtml.indexOf('XLE') !== -1);
    assert.ok(heatmapHtml.indexOf('-2.0%') !== -1);
    assert.ok(heatmapHtml.indexOf('Energy') !== -1);
    assert.ok(heatmapHtml.indexOf('ZZZ') !== -1);
    assert.ok(heatmapHtml.indexOf('0.0%') !== -1);

    // An all-flat heatmap uses the neutral intensity and colour, never NaN.
    macroPage.run('sectorData = ' + JSON.stringify({
        XLK: { change1m: 0 },
        XLE: { change1m: 0 },
        XLU: { change1m: 0 }
    }));
    macroPage.run('renderHeatmap()');
    const flatHeatmapHtml = macroPage.node('heatmap-grid').innerHTML;
    assert.strictEqual(
        (flatHeatmapHtml.match(/heatmap-cell/g) || []).length,
        3
    );
    assert.strictEqual(flatHeatmapHtml.indexOf('NaN'), -1);
    assert.strictEqual(
        (flatHeatmapHtml.match(/rgba\(107, 114, 128, 0\.15\)/g) || []).length,
        3
    );
    assert.strictEqual(flatHeatmapHtml.indexOf('rgba(16, 185, 129'), -1);
    assert.strictEqual(flatHeatmapHtml.indexOf('rgba(239, 68, 68'), -1);

    macroPage.run('sectorData = {}');
    macroPage.run('renderHeatmap()');
    assert.strictEqual(
        macroPage.node('heatmap-grid').innerHTML,
        '<div class="loading-state">No data available</div>'
    );

    // Opening the detail panel formats each change and the latest price.
    macroPage.run('sectorData = ' + JSON.stringify({
        XLK: {
            latestPrice: 100, change1w: 1, change1m: 5, change3m: -2,
            prices: series(60, 50, 1)
        }
    }));
    macroPage.run('openSectorDetail("XLK")');
    assert.strictEqual(
        macroPage.node('detail-sector-name').textContent,
        'Technology Select Sector SPDR Fund'
    );
    assert.strictEqual(
        macroPage.node('detail-sector-desc').textContent,
        'Software, hardware, semiconductors'
    );
    assert.strictEqual(macroPage.node('detail-sector-price').textContent, '$100.00');
    assert.strictEqual(macroPage.node('detail-1w').textContent, '+1.00%');
    assert.strictEqual(macroPage.node('detail-1m').textContent, '+5.00%');
    assert.strictEqual(macroPage.node('detail-3m').textContent, '-2.00%');
    assert.strictEqual(macroPage.node('detail-ytd').textContent, '-2.00%');
    assert.ok(macroPage.node('detail-chart').innerHTML.indexOf('height:') !== -1);
    assert.ok(
        macroPage.node('detail-holdings').innerHTML.indexOf('not available') !== -1
    );
    assert.strictEqual(macroPage.node('sector-detail').style.display, 'block');
    macroPage.node('detail-sector-name').textContent = 'unchanged';
    macroPage.run('openSectorDetail("NOPE")');
    assert.strictEqual(macroPage.node('detail-sector-name').textContent, 'unchanged');
    macroPage.run('closeSectorDetail()');
    assert.strictEqual(macroPage.node('sector-detail').style.display, 'none');

    // Theme initialisation and the toggle persist a light/dark choice.
    const dark = boot({ fetch: defaultFetch, storage: { oobir_theme: 'dark' } });
    await settle(10);
    dark.run('initTheme()');
    assert.strictEqual(dark.run('document.documentElement.getAttribute("data-theme")'), 'dark');
    assert.strictEqual(dark.node('theme-toggle').textContent, '☀️');
    const light = boot({ fetch: defaultFetch, prefersDark: true });
    await settle(10);
    light.run('initTheme()');
    assert.strictEqual(light.run('document.documentElement.getAttribute("data-theme")'), 'dark');
    light.storage.delete('oobir_theme');
    light.run('localStorage.setItem("oobir_theme", "")');
    light.run('initTheme()');
    assert.strictEqual(light.run('document.documentElement.getAttribute("data-theme")'), 'dark');
    const toggled = boot({ fetch: defaultFetch });
    await settle(10);
    toggled.run('initTheme()');
    assert.strictEqual(
        toggled.run('document.documentElement.getAttribute("data-theme")'),
        'light'
    );
    toggled.node('theme-toggle').listeners.click();
    assert.strictEqual(
        toggled.run('document.documentElement.getAttribute("data-theme")'),
        'dark'
    );
    assert.strictEqual(toggled.storage.get('oobir_theme'), 'dark');
    assert.strictEqual(toggled.node('theme-toggle').textContent, '☀️');
    toggled.node('theme-toggle').listeners.click();
    assert.strictEqual(
        toggled.run('document.documentElement.getAttribute("data-theme")'),
        'light'
    );
    assert.strictEqual(toggled.storage.get('oobir_theme'), 'light');
    assert.strictEqual(toggled.node('theme-toggle').textContent, '🌙');

    // Blocked storage and a missing matchMedia fall back without throwing.
    const blocked = boot({
        fetch: defaultFetch,
        throwingStorage: true,
        matchMedia: false
    });
    await settle(10);
    blocked.run('initTheme()');
    assert.strictEqual(
        blocked.run('document.documentElement.getAttribute("data-theme")'),
        'light'
    );
    assert.strictEqual(blocked.node('theme-toggle').textContent, '🌙');
    blocked.node('theme-toggle').listeners.click();
    assert.strictEqual(
        blocked.run('document.documentElement.getAttribute("data-theme")'),
        'dark'
    );
    assert.strictEqual(blocked.node('theme-toggle').textContent, '☀️');

    const blockedDark = boot({
        fetch: defaultFetch,
        throwingStorage: true,
        prefersDark: true
    });
    await settle(10);
    blockedDark.run('initTheme()');
    assert.strictEqual(
        blockedDark.run('document.documentElement.getAttribute("data-theme")'),
        'dark'
    );
    assert.strictEqual(blockedDark.node('theme-toggle').textContent, '☀️');
}

main().then(function () {
    process.stdout.write('sectors node tests passed\n');
}).catch(function (error) {
    console.error(error && error.stack ? error.stack : error);
    process.exitCode = 1;
});
"""


@unittest.skipUnless(shutil.which("node"), "node is required for sectors.js tests")
class TestSectorsBehaviour(unittest.TestCase):
    """Run sectors.js so its math, fallbacks, and renderers execute offline."""

    def test_sectors_js_in_node(self):
        with tempfile.TemporaryDirectory() as tmp_dir:
            script = Path(tmp_dir) / "sectors_node_test.js"
            script.write_text(NODE_TEST, encoding="utf-8")
            result = subprocess.run(
                [shutil.which("node"), str(script), str(SECTORS_JS)],
                cwd=REPO_ROOT,
                capture_output=True,
                text=True,
                check=False,
            )

        self.assertEqual(
            result.returncode,
            0,
            "node sectors.js tests failed:\n"
            + (result.stdout or "")
            + (result.stderr or ""),
        )


class TestSectorsPageContract(unittest.TestCase):
    """The page must load the shared API base before the sector script."""

    def test_page_loads_config_before_sectors(self):
        html = (REPO_ROOT / "web" / "sectors.html").read_text(encoding="utf-8")
        config = '<script src="config.js"></script>'
        sectors = '<script src="sectors.js'
        self.assertIn(config, html)
        self.assertIn(sectors, html)
        self.assertLess(html.index(config), html.index(sectors))


if __name__ == "__main__":
    unittest.main()
