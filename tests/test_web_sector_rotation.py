"""Execute the sector-rotation page's inline script in Node.

``web/sector-rotation.html`` owns the composite score, the performance
formatters, the signal cards, the heatmap and its tooltip, the sortable
performance table, the canvas bar chart, the refresh loader, and the theme
toggle. ``tests/test_web_sectors.py`` runs ``web/sectors.js`` for
``web/sectors.html``; it never loads this separate inline script. These tests
run the real page script in a small deterministic DOM, with simulated market
data and no network or browser.
"""

import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
PAGE = REPO_ROOT / "web" / "sector-rotation.html"

NODE_TEST = r"""
'use strict';

const fs = require('fs');
const vm = require('vm');
const assert = require('assert');

const html = fs.readFileSync(process.argv[2], 'utf8');
const match = html.match(/<script>\s*([\s\S]*?)\s*<\/script>/);
assert(match, 'sector-rotation.html should contain an inline script');
const source = match[1];
assert.match(source, /function renderSignals/);
assert.match(source, /function renderChart/);

function makeContext() {
    const calls = {
        clearRect: [],
        fillRect: [],
        fillText: [],
        moveTo: [],
        lineTo: [],
        setLineDash: [],
        stroke: 0
    };
    return {
        calls: calls,
        clearRect: function (x, y, w, h) {
            calls.clearRect.push([x, y, w, h]);
        },
        fillRect: function (x, y, w, h) {
            calls.fillRect.push({
                style: this.fillStyle,
                x: x,
                y: y,
                w: w,
                h: h
            });
        },
        fillText: function (text, x, y) {
            calls.fillText.push({
                style: this.fillStyle,
                text: text,
                x: x,
                y: y,
                align: this.textAlign
            });
        },
        beginPath: function () {},
        moveTo: function (x, y) {
            calls.moveTo.push([x, y]);
        },
        lineTo: function (x, y) {
            calls.lineTo.push([x, y]);
        },
        stroke: function () {
            calls.stroke += 1;
        },
        setLineDash: function (pattern) {
            calls.setLineDash.push(pattern.slice());
        }
    };
}

function makeElement(id) {
    const attrs = {};
    const element = {
        id: id || '',
        tagName: 'DIV',
        innerHTML: '',
        textContent: '',
        style: {},
        dataset: {},
        listeners: {},
        classList: {
            _classes: new Set(),
            add: function (name) { this._classes.add(name); },
            remove: function (name) { this._classes.delete(name); },
            contains: function (name) { return this._classes.has(name); },
            toggle: function (name, force) {
                const enable = force === undefined
                    ? !this._classes.has(name)
                    : Boolean(force);
                if (enable) this._classes.add(name);
                else this._classes.delete(name);
                return enable;
            }
        },
        addEventListener: function (name, handler) {
            if (!this.listeners[name]) this.listeners[name] = [];
            this.listeners[name].push(handler);
        },
        setAttribute: function (name, value) {
            attrs[name] = String(value);
            if (name === 'id') this.id = String(value);
        },
        getAttribute: function (name) {
            return Object.prototype.hasOwnProperty.call(attrs, name)
                ? attrs[name]
                : null;
        },
        getBoundingClientRect: function () {
            return { left: 10, top: 4, right: 40, bottom: 20, width: 30, height: 16 };
        },
        querySelectorAll: function (selector) {
            if (selector !== '.heatmap-cell') return [];
            if (!this._heatmapCache || this._heatmapCache.html !== this.innerHTML) {
                this._heatmapCache = {
                    html: this.innerHTML,
                    cells: parseHeatmapCells(this)
                };
            }
            return this._heatmapCache.cells;
        }
    };
    if (id === 'sr-chart') {
        element.offsetWidth = 600;
        element.offsetHeight = 280;
        element.context = makeContext();
        element.getContext = function (kind) {
            assert.strictEqual(kind, '2d');
            return element.context;
        };
    }
    return element;
}

function parseHeatmapCells(grid) {
    const cells = [];
    const cellPattern = /<div class="heatmap-cell"([^>]*)>([^<]*)<\/div>/g;
    let cell;
    while ((cell = cellPattern.exec(grid.innerHTML)) !== null) {
        const element = makeElement('');
        element.className = 'heatmap-cell';
        const attributePattern = /data-([a-z]+)="([^"]*)"/g;
        let attribute;
        while ((attribute = attributePattern.exec(cell[1])) !== null) {
            element.dataset[attribute[1]] = attribute[2];
        }
        element.textContent = cell[2];
        cells.push(element);
    }
    return cells;
}

function makeHeaders() {
    return ['ticker', 'name', '1mo', '3mo', '6mo', 'ytd', '1y', 'pe', 'beta', 'rank']
        .map(function (key) {
            const header = makeElement('');
            header.tagName = 'TH';
            header.dataset.sort = key;
            return header;
        });
}

function boot(options) {
    options = options || {};
    const nodes = new Map();
    function node(id) {
        if (!nodes.has(id)) nodes.set(id, makeElement(id));
        return nodes.get(id);
    }
    const headers = makeHeaders();
    const timers = [];
    const windowListeners = {};
    const storage = new Map(Object.entries(options.storage || {}));
    const document = {
        documentElement: makeElement('html'),
        getElementById: node,
        querySelectorAll: function (selector) {
            return selector === '.perf-table th' ? headers : [];
        }
    };
    const window = {
        OOBIR_API_BASE: options.apiBase === undefined
            ? 'https://api.example'
            : options.apiBase,
        location: {
            origin: 'https://page.example',
            pathname: '/sector-rotation.html'
        },
        matchMedia: options.matchMedia === false ? undefined : function () {
            return {
                matches: Boolean(options.prefersDark),
                addEventListener: function () {},
                addListener: function () {}
            };
        },
        addEventListener: function (name, handler) {
            if (!windowListeners[name]) windowListeners[name] = [];
            windowListeners[name].push(handler);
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
        },
        setTimeout: function (fn, delay) {
            timers.push({ fn: fn, delay: delay });
            return timers.length;
        },
        clearTimeout: function () {},
        console: {
            log: function () {},
            warn: function () {},
            error: function () {}
        }
    };
    vm.createContext(sandbox);
    vm.runInContext(source, sandbox, { filename: 'sector-rotation.html' });
    return {
        sandbox: sandbox,
        node: node,
        headers: headers,
        timers: timers,
        windowListeners: windowListeners,
        storage: storage,
        canvas: node('sr-chart'),
        run: function (code) { return vm.runInContext(code, sandbox); }
    };
}

function occurrences(haystack, needle) {
    return haystack.split(needle).length - 1;
}

function tableTickers(page) {
    const found = [];
    const pattern = /<td class="ticker-cell"[^>]*>([A-Z]+)<\/td>/g;
    let row;
    while ((row = pattern.exec(page.node('perf-tbody').innerHTML)) !== null) {
        found.push(row[1]);
    }
    return found;
}

function signalTickers(page) {
    const found = [];
    const pattern = /<div class="ticker">([A-Z]+)<\/div>/g;
    let row;
    while ((row = pattern.exec(page.node('rotation-signals').innerHTML)) !== null) {
        found.push(row[1]);
    }
    return found;
}

(function main() {
    const page = boot();

    // ── Signal cards rank the top four by year-to-date return ──
    const signalHtml = page.node('rotation-signals').innerHTML;
    assert.deepStrictEqual(signalTickers(page), ['XLC', 'XLK', 'XLY', 'XLF']);
    assert.strictEqual(occurrences(signalHtml, 'class="signal-card'), 4);
    assert.strictEqual(occurrences(signalHtml, 'signal-card top'), 1);
    const leading = signalHtml.indexOf('>LEADING<');
    const strong = signalHtml.indexOf('>STRONG<');
    const mid = signalHtml.indexOf('>MID<');
    const weak = signalHtml.indexOf('>WEAK<');
    assert.ok(leading !== -1 && leading < strong && strong < mid && mid < weak);
    assert.ok(signalHtml.indexOf('color:var(--green)') !== -1, signalHtml);
    assert.ok(signalHtml.indexOf('color:#a3e635') !== -1, signalHtml);
    assert.ok(signalHtml.indexOf('color:var(--yellow)') !== -1, signalHtml);
    assert.ok(signalHtml.indexOf('color:var(--red)') !== -1, signalHtml);
    assert.ok(signalHtml.indexOf('+32.4%') !== -1, signalHtml);
    assert.ok(signalHtml.indexOf('Comm. Services') !== -1, signalHtml);
    assert.ok(signalHtml.indexOf('Technology') !== -1, signalHtml);

    // ── Composite score and formatters ──
    assert.strictEqual(page.run('calcScore(PERFORMANCE_DATA.XLK)').toFixed(3), '20.785');
    assert.strictEqual(page.run('calcScore({})'), 0);
    assert.strictEqual(page.run('calcScore({"1mo": 10})'), 1.5);
    assert.strictEqual(
        page.run('fmt(12.34)'),
        '<span class="change-cell up">+12.3%</span>'
    );
    assert.strictEqual(
        page.run('fmt(-2.5)'),
        '<span class="change-cell down">-2.5%</span>'
    );
    assert.strictEqual(
        page.run('fmt(0)'),
        '<span class="change-cell ">0.0%</span>'
    );
    assert.strictEqual(page.run('fmt(null)'), '<span class="change-cell">—</span>');
    assert.strictEqual(page.run('fmt(NaN)'), '<span class="change-cell">—</span>');
    assert.strictEqual(page.run('fmt(Infinity)'), '<span class="change-cell">—</span>');
    assert.strictEqual(page.run('fmt("4.2")'), '<span class="change-cell">—</span>');

    // ── Heatmap colours, cells, and period order ──
    assert.strictEqual(page.run('getHeatmapColor(9)'), '#166534');
    assert.strictEqual(page.run('getHeatmapColor(8)'), '#15803d');
    assert.strictEqual(page.run('getHeatmapColor(3)'), '#bbf7d0');
    assert.strictEqual(page.run('getHeatmapColor(0)'), '#fecaca');
    assert.strictEqual(page.run('getHeatmapColor(-3)'), '#b91c1c');
    assert.strictEqual(page.run('getHeatmapColor(-8)'), '#991b1b');
    const gridHtml = page.node('heatmap-grid').innerHTML;
    assert.strictEqual(occurrences(gridHtml, 'class="heatmap-row"'), 12);
    assert.strictEqual(occurrences(gridHtml, 'class="heatmap-cell"'), 55);
    let lastPeriod = -1;
    ['1M', '3M', '6M', 'YTD', '1Y'].forEach(function (label) {
        const index = gridHtml.indexOf('>' + label + '<');
        assert.ok(index > lastPeriod, label + ' should follow the previous period');
        lastPeriod = index;
    });
    assert.ok(
        gridHtml.indexOf(
            'data-ticker="XLK" data-period="ytd" data-val="28.3">+28.3%'
        ) !== -1,
        gridHtml
    );
    assert.ok(
        gridHtml.indexOf('background:#166534;color:#ffffff') !== -1,
        gridHtml
    );
    assert.ok(
        gridHtml.indexOf('data-ticker="XLRE" data-period="1mo" data-val="-1.2"')
            !== -1,
        gridHtml
    );
    assert.ok(
        gridHtml.indexOf('background:#fecaca;color:#0d1117') !== -1,
        gridHtml
    );

    // ── Heatmap tooltip shows the ticker, period, sign, and position ──
    const cells = page.node('heatmap-grid').querySelectorAll('.heatmap-cell');
    assert.strictEqual(cells.length, 55);
    const ytdCell = cells.find(function (cell) {
        return cell.dataset.ticker === 'XLK' && cell.dataset.period === 'ytd';
    });
    assert.ok(ytdCell);
    ytdCell.listeners.mouseenter[0]({});
    const tooltip = page.node('sr-tooltip');
    assert.ok(tooltip.innerHTML.indexOf('>XLK<') !== -1, tooltip.innerHTML);
    assert.ok(tooltip.innerHTML.indexOf('>YTD<') !== -1, tooltip.innerHTML);
    assert.ok(tooltip.innerHTML.indexOf('+28.3%') !== -1, tooltip.innerHTML);
    assert.ok(tooltip.innerHTML.indexOf('var(--green)') !== -1, tooltip.innerHTML);
    assert.strictEqual(tooltip.style.display, 'block');
    assert.strictEqual(tooltip.style.left, '10px');
    assert.strictEqual(tooltip.style.top, '24px');
    ytdCell.listeners.mouseleave[0]();
    assert.strictEqual(tooltip.style.display, 'none');
    const negativeCell = cells.find(function (cell) {
        return cell.dataset.ticker === 'XLRE' && cell.dataset.period === '1mo';
    });
    negativeCell.listeners.mouseenter[0]({});
    assert.ok(tooltip.innerHTML.indexOf('var(--red)') !== -1, tooltip.innerHTML);
    assert.ok(tooltip.innerHTML.indexOf('-1.2%') !== -1, tooltip.innerHTML);

    // ── Table defaults to YTD descending with rank and metric formatting ──
    const tbody = page.node('perf-tbody').innerHTML;
    assert.strictEqual(occurrences(tbody, '<tr>'), 11);
    assert.deepStrictEqual(tableTickers(page), [
        'XLC', 'XLK', 'XLY', 'XLF', 'XLI',
        'XLV', 'XLB', 'XLU', 'XLE', 'XLP', 'XLRE'
    ]);
    assert.ok(tbody.indexOf('<span class="rank-cell rank-1">#1</span>') !== -1);
    assert.ok(tbody.indexOf('<span class="rank-cell rank-2">#2</span>') !== -1);
    assert.ok(tbody.indexOf('<span class="rank-cell rank-3">#3</span>') !== -1);
    assert.ok(tbody.indexOf('<span class="rank-cell ">#4</span>') !== -1);
    assert.ok(tbody.indexOf('28.5x') !== -1, tbody);
    assert.ok(tbody.indexOf('1.22') !== -1, tbody);
    assert.ok(tbody.indexOf('+28.3%') !== -1, tbody);
    const ytdHeader = page.headers.find(function (th) {
        return th.dataset.sort === 'ytd';
    });
    const tickerHeader = page.headers.find(function (th) {
        return th.dataset.sort === 'ticker';
    });
    assert.ok(ytdHeader.classList.contains('sorted'));
    assert.ok(!tickerHeader.classList.contains('sorted'));

    // ── Header clicks toggle the sort column and direction ──
    const table = page.node('perf-table');
    table.listeners.click[0]({ target: { dataset: { sort: 'ticker' } } });
    assert.strictEqual(page.run('currentSort.col'), 'ticker');
    assert.strictEqual(page.run('currentSort.asc'), false);
    assert.strictEqual(tableTickers(page)[0], 'XLY');
    assert.ok(tickerHeader.classList.contains('sorted'));
    assert.ok(!ytdHeader.classList.contains('sorted'));
    table.listeners.click[0]({ target: { dataset: { sort: 'ticker' } } });
    assert.strictEqual(page.run('currentSort.asc'), true);
    assert.strictEqual(tableTickers(page)[0], 'XLB');
    table.listeners.click[0]({ target: { dataset: { sort: '1mo' } } });
    assert.strictEqual(page.run('currentSort.col'), '1mo');
    assert.strictEqual(page.run('currentSort.asc'), false);
    assert.strictEqual(tableTickers(page)[0], 'XLC');
    table.listeners.click[0]({ target: { dataset: { sort: '1mo' } } });
    assert.strictEqual(page.run('currentSort.asc'), true);
    assert.strictEqual(tableTickers(page)[0], 'XLE');
    table.listeners.click[0]({ target: { dataset: {} } });
    assert.strictEqual(page.run('currentSort.col'), '1mo');
    assert.strictEqual(page.run('currentSort.asc'), true);

    // ── Canvas chart draws one bar and two labels per sector ──
    const calls = page.canvas.context.calls;
    assert.strictEqual(page.canvas.width, 1200);
    assert.strictEqual(page.canvas.height, 560);
    assert.deepStrictEqual(calls.clearRect[0], [0, 0, 1200, 560]);
    assert.strictEqual(calls.fillRect.length, 11);
    assert.strictEqual(calls.fillText.length, 22);
    const leadingBar = calls.fillRect.find(function (bar) {
        return bar.style === '#f43f5e';
    });
    assert.ok(leadingBar);
    assert.strictEqual(leadingBar.w, 600);
    assert.strictEqual(leadingBar.x, 600);
    assert.strictEqual(leadingBar.y, 84);
    const leadingTicker = calls.fillText.find(function (text) {
        return text.text === 'XLC';
    });
    assert.strictEqual(leadingTicker.align, 'right');
    assert.strictEqual(leadingTicker.x, 588);
    const leadingValue = calls.fillText.find(function (text) {
        return text.text === '+32.4%';
    });
    assert.strictEqual(leadingValue.align, 'left');
    assert.strictEqual(leadingValue.x, 1210);
    assert.deepStrictEqual(calls.moveTo[0], [600, 84]);
    assert.strictEqual(calls.lineTo[0][0], 600);
    assert.ok(Math.abs(calls.lineTo[0][1] - 476) < 1e-9);
    assert.strictEqual(calls.setLineDash.length, 2);
    assert.deepStrictEqual(
        JSON.parse(JSON.stringify(calls.setLineDash[0])),
        [4, 4]
    );
    assert.deepStrictEqual(JSON.parse(JSON.stringify(calls.setLineDash[1])), []);
    assert.strictEqual(calls.stroke, 1);

    // ── Refresh shows the loading row, then redraws after 300 ms ──
    assert.strictEqual(page.timers.length, 0);
    page.run('loadSectorData()');
    assert.ok(
        page.node('perf-tbody').innerHTML.indexOf('Loading...') !== -1,
        page.node('perf-tbody').innerHTML
    );
    assert.strictEqual(page.timers.length, 1);
    assert.strictEqual(page.timers[0].delay, 300);
    const barsBefore = calls.fillRect.length;
    page.timers[0].fn();
    assert.strictEqual(tableTickers(page).length, 11);
    assert.strictEqual(calls.fillRect.length, barsBefore + 11);

    // ── A resize redraws the chart at the same size ──
    const barsAfterRefresh = calls.fillRect.length;
    page.windowListeners.resize[0]();
    assert.strictEqual(calls.fillRect.length, barsAfterRefresh + 11);

    // ── Negative returns draw their bar on the left of the baseline ──
    const negativePage = boot();
    negativePage.run('PERFORMANCE_DATA.XLK.ytd = -10');
    negativePage.run('renderChart()');
    const negativeCalls = negativePage.canvas.context.calls;
    const negativeBars = negativeCalls.fillRect.filter(function (bar) {
        return bar.style === '#3b82f6';
    });
    const negativeBar = negativeBars[negativeBars.length - 1];
    const expectedWidth = (10 / 32.4) * 600;
    assert.ok(Math.abs(negativeBar.w - expectedWidth) < 1e-9);
    assert.ok(Math.abs(negativeBar.x + negativeBar.w - 600) < 1e-9);
    assert.ok(negativeBar.x < 600);
    const negativeLabel = negativeCalls.fillText.filter(function (text) {
        return text.text === '-10.0%';
    }).pop();
    assert.ok(negativeLabel.x < negativeBar.x);

    // ── The API base falls back to the page origin ──
    assert.strictEqual(page.run('API'), 'https://api.example');
    assert.strictEqual(boot({ apiBase: null }).run('API'), 'https://page.example');

    // ── Theme toggle follows storage, then the system preference ──
    const theme = boot();
    assert.strictEqual(theme.node('theme-toggle').textContent, '🌙');
    assert.strictEqual(
        theme.sandbox.document.documentElement.getAttribute('data-theme'),
        'light'
    );
    assert.strictEqual(theme.storage.get('oobir_theme'), 'light');
    theme.node('theme-toggle').listeners.click[0]();
    assert.strictEqual(theme.node('theme-toggle').textContent, '☀️');
    assert.strictEqual(
        theme.sandbox.document.documentElement.getAttribute('data-theme'),
        'dark'
    );
    assert.strictEqual(theme.storage.get('oobir_theme'), 'dark');
    theme.node('theme-toggle').listeners.click[0]();
    assert.strictEqual(theme.node('theme-toggle').textContent, '🌙');
    assert.strictEqual(theme.storage.get('oobir_theme'), 'light');

    const dark = boot({ prefersDark: true });
    assert.strictEqual(
        dark.sandbox.document.documentElement.getAttribute('data-theme'),
        'dark'
    );
    assert.strictEqual(dark.node('theme-toggle').textContent, '☀️');
    assert.strictEqual(dark.storage.get('oobir_theme'), 'dark');

    const stored = boot({ storage: { oobir_theme: 'dark' } });
    assert.strictEqual(
        stored.sandbox.document.documentElement.getAttribute('data-theme'),
        'dark'
    );
    assert.strictEqual(stored.node('theme-toggle').textContent, '☀️');
    assert.strictEqual(stored.storage.get('oobir_theme'), 'dark');

    // Blocked storage and a missing matchMedia fall back safely.
    const blocked = boot({ throwingStorage: true, matchMedia: false });
    assert.strictEqual(
        blocked.sandbox.document.documentElement.getAttribute('data-theme'),
        'light'
    );
    assert.strictEqual(blocked.node('theme-toggle').textContent, '🌙');
    blocked.node('theme-toggle').listeners.click[0]();
    assert.strictEqual(
        blocked.sandbox.document.documentElement.getAttribute('data-theme'),
        'dark'
    );
    assert.strictEqual(blocked.node('theme-toggle').textContent, '☀️');

    const blockedDark = boot({ throwingStorage: true, prefersDark: true });
    assert.strictEqual(
        blockedDark.sandbox.document.documentElement.getAttribute('data-theme'),
        'dark'
    );
    assert.strictEqual(blockedDark.node('theme-toggle').textContent, '☀️');

    process.stdout.write('sector-rotation node tests passed\n');
})();
"""


@unittest.skipUnless(shutil.which("node"), "node is required for sector-rotation tests")
class TestSectorRotationBehaviour(unittest.TestCase):
    """Run the page script so its cards, heatmap, table, and chart execute."""

    def test_inline_script_in_node(self):
        with tempfile.TemporaryDirectory() as tmp_dir:
            script = Path(tmp_dir) / "sector_rotation_node_test.js"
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
            "node sector-rotation tests failed:\n"
            + (result.stdout or "")
            + (result.stderr or ""),
        )


if __name__ == "__main__":
    unittest.main()
