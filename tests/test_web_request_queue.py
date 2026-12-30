"""Contract tests for the shared web request queue and retry helper."""

import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
WEB_DIR = REPO_ROOT / "web"

PAGES = ("commodities.html", "crypto.html", "metals.html", "markets.html")

NODE_TEST = r"""
'use strict';

const fs = require('fs');
const vm = require('vm');
const assert = require('assert');

const source = fs.readFileSync(process.argv[2], 'utf8');

function makeClock(start) {
    let current = start || 0;
    const sleeps = [];
    return {
        now: function () { return current; },
        sleep: function (ms) {
            sleeps.push(ms);
            current += ms;
            return Promise.resolve();
        },
        random: function () { return 0; },
        sleeps: sleeps,
        get current() { return current; }
    };
}

function response(status, body, headers) {
    const lower = {};
    Object.keys(headers || {}).forEach(function (key) {
        lower[key.toLowerCase()] = headers[key];
    });
    return {
        ok: status >= 200 && status < 300,
        status: status,
        headers: {
            get: function (name) {
                return lower[String(name).toLowerCase()] || null;
            }
        },
        json: function () { return Promise.resolve(body); }
    };
}

function load(queueSource, fetchImpl, clock) {
    const sandbox = {
        console: { log: function () {}, warn: function () {}, error: function () {} },
        fetch: fetchImpl,
        setTimeout: setTimeout
    };
    sandbox.window = sandbox;
    vm.createContext(sandbox);
    vm.runInContext(queueSource, sandbox, { filename: 'request-queue.js' });
    const api = sandbox.window.OOBIR_REQUESTS;
    assert(api, 'OOBIR_REQUESTS should be exposed');
    api._setClock(clock);
    return api;
}

async function main() {
    // Empty queue / zero symbols returns empty object immediately.
    {
        const clock = makeClock(0);
        let calls = 0;
        const api = load(source, function () {
            calls += 1;
            return Promise.resolve(response(200, {}));
        }, clock);
        const rows = await api.fetchPriceHistoryBatch('http://example.test', []);
        assert.deepStrictEqual(JSON.parse(JSON.stringify(rows)), {});
        assert.strictEqual(calls, 0);
    }

    // Queue ordering: sequential/chained requests execute in order and respect rate limits.
    {
        const clock = makeClock(0);
        const callTimes = [];
        const api = load(source, function () {
            callTimes.push(clock.current);
            return Promise.resolve(response(200, [{ Close: 100 }]));
        }, clock);

        await api.fetchWithRetry('http://example.test/1');
        await api.fetchWithRetry('http://example.test/2');
        await api.fetchWithRetry('http://example.test/3');
        await api.fetchWithRetry('http://example.test/4');

        assert.deepStrictEqual(callTimes, [0, 0, 0, 1000]);
    }

    // Concurrency limits and rate limiting refill behavior.
    {
        const clock = makeClock(0);
        const callTimes = [];
        const api = load(source, function () {
            callTimes.push(clock.current);
            return Promise.resolve(response(200, {}));
        }, clock);

        // First 3 consume burst tokens instantly at t=0
        await api.fetchWithRetry('http://example.test/a');
        await api.fetchWithRetry('http://example.test/b');
        await api.fetchWithRetry('http://example.test/c');
        // 4th request must wait for 1 second token refill
        await api.fetchWithRetry('http://example.test/d');
        assert.deepStrictEqual(callTimes, [0, 0, 0, 1000]);
    }

    // Retries on retryable errors (502, 504, etc.) and eventual success.
    {
        const clock = makeClock(0);
        const statuses = [502, 504, 200];
        let idx = 0;
        const callTimes = [];
        const api = load(source, function () {
            callTimes.push(clock.current);
            const status = statuses[idx++];
            return Promise.resolve(response(status, {}));
        }, clock);

        const res = await api.fetchWithRetry('http://example.test/retry-codes');
        assert.strictEqual(res.status, 200);
        assert.strictEqual(idx, 3);
        assert.deepStrictEqual(clock.sleeps.length, 2);
    }

    // Error propagation: non-retryable errors or exhausted retries return response/error correctly.
    {
        const clock = makeClock(0);
        let calls = 0;
        const api = load(source, function () {
            calls += 1;
            return Promise.resolve(response(400, { error: 'Bad Request' }));
        }, clock);

        const res = await api.fetchWithRetry('http://example.test/bad-request');
        assert.strictEqual(res.status, 400);
        assert.strictEqual(calls, 1);
        assert.deepStrictEqual(clock.sleeps, []);
    }
    // The heavy-zone bucket allows three immediate calls, then one per second.
    {
        const clock = makeClock(0);
        const callTimes = [];
        const api = load(source, function () {
            callTimes.push(clock.current);
            return Promise.resolve(response(200, {}));
        }, clock);
        for (let i = 0; i < 5; i += 1) {
            const res = await api.fetchWithRetry('http://example.test/heavy');
            assert.strictEqual(res.status, 200);
        }
        assert.deepStrictEqual(callTimes, [0, 0, 0, 1000, 2000]);
        assert.deepStrictEqual(clock.sleeps, [1000, 1000]);
    }

    // A 429 with Retry-After is retried after exactly that delay, then succeeds.
    {
        const clock = makeClock(0);
        const callTimes = [];
        let calls = 0;
        const api = load(source, function () {
            callTimes.push(clock.current);
            calls += 1;
            if (calls === 1) {
                return Promise.resolve(
                    response(429, { detail: 'slow down' }, { 'Retry-After': '2' })
                );
            }
            return Promise.resolve(response(200, { ok: true }));
        }, clock);
        const res = await api.fetchWithRetry('http://example.test/retry');
        assert.strictEqual(res.status, 200);
        assert.deepStrictEqual(callTimes, [0, 2000]);
        assert.deepStrictEqual(clock.sleeps, [2000]);
    }

    // The batch helper accepts arrays, pandas split objects and prices keys.
    {
        const clock = makeClock(0);
        const urls = [];
        const api = load(source, function (url) {
            urls.push(url);
            return Promise.resolve(response(200, {
                '^GSPC': [{ Close: 1 }],
                'AAPL': { schema: { fields: [] }, data: [{ Close: 2 }] },
                'BTC-USD': { prices: [{ Close: 3 }] }
            }));
        }, clock);
        const rows = await api.fetchPriceHistoryBatch(
            'http://example.test', ['^GSPC', 'AAPL', 'BTC-USD']
        );
        assert.deepStrictEqual(rows['^GSPC'], [{ Close: 1 }]);
        assert.deepStrictEqual(rows['AAPL'], [{ Close: 2 }]);
        assert.deepStrictEqual(rows['BTC-USD'], [{ Close: 3 }]);
        assert.strictEqual(urls.length, 1);
        assert.strictEqual(
            urls[0],
            'http://example.test/api/batch/price-history?symbols=%5EGSPC,AAPL,BTC-USD'
        );
    }

    // A failed batch falls back to one queued per-symbol request each.
    {
        const clock = makeClock(0);
        const urls = [];
        const api = load(source, function (url) {
            urls.push(url);
            if (url.indexOf('/api/batch/price-history') !== -1) {
                return Promise.resolve(response(500, { detail: 'nope' }));
            }
            const match = url.match(/\/api\/price-history\/([^?]+)/);
            const symbol = decodeURIComponent(match[1]);
            return Promise.resolve(response(200, [{ Close: symbol === 'AAPL' ? 10 : 20 }]));
        }, clock);
        const rows = await api.fetchPriceHistoryBatch(
            'http://example.test', ['AAPL', 'MSFT']
        );
        assert.deepStrictEqual(rows['AAPL'], [{ Close: 10 }]);
        assert.deepStrictEqual(rows['MSFT'], [{ Close: 20 }]);
        assert.strictEqual(urls.length, 3);
        assert.strictEqual(
            urls[0], 'http://example.test/api/batch/price-history?symbols=AAPL,MSFT'
        );
        assert.strictEqual(
            urls[1], 'http://example.test/api/price-history/AAPL?days=30'
        );
        assert.strictEqual(
            urls[2], 'http://example.test/api/price-history/MSFT?days=30'
        );
    }

    // Polygon's MATIC-USD card requests POL28321-USD but keeps its label key.
    {
        const clock = makeClock(0);
        const urls = [];
        const api = load(source, function (url) {
            urls.push(url);
            return Promise.resolve(response(200, { 'POL28321-USD': [{ Close: 0.5 }] }));
        }, clock);
        const rows = await api.fetchPriceHistoryBatch(
            'http://example.test', ['MATIC-USD']
        );
        assert.deepStrictEqual(rows['MATIC-USD'], [{ Close: 0.5 }]);
        assert.strictEqual(rows['POL28321-USD'], undefined);
        assert.strictEqual(
            urls[0],
            'http://example.test/api/batch/price-history?symbols=POL28321-USD'
        );
    }

    // The alias also applies to the per-symbol fallback path.
    {
        const clock = makeClock(0);
        const urls = [];
        const api = load(source, function (url) {
            urls.push(url);
            if (url.indexOf('/api/batch/price-history') !== -1) {
                return Promise.resolve(response(500, { detail: 'nope' }));
            }
            return Promise.resolve(response(200, [{ Close: 0.5 }]));
        }, clock);
        const rows = await api.fetchPriceHistoryBatch(
            'http://example.test', ['MATIC-USD']
        );
        assert.deepStrictEqual(rows['MATIC-USD'], [{ Close: 0.5 }]);
        assert.strictEqual(
            urls[1],
            'http://example.test/api/price-history/POL28321-USD?days=30'
        );
    }

    // A retryable status without Retry-After uses exponential backoff with
    // jitter; attempt 0 waits one second and attempt 1 waits two.
    {
        const clock = makeClock(0);
        clock.random = function () { return 0.5; };
        const callTimes = [];
        let calls = 0;
        const api = load(source, function () {
            callTimes.push(clock.current);
            calls += 1;
            return Promise.resolve(response(calls < 3 ? 503 : 200, {}));
        }, clock);
        const res = await api.fetchWithRetry('http://example.test/backoff');
        assert.strictEqual(res.status, 200);
        assert.deepStrictEqual(callTimes, [0, 1125, 3375]);
        assert.deepStrictEqual(clock.sleeps, [1125, 2250]);
    }

    // Retry-After may be an HTTP date instead of a number of seconds.
    {
        const base = Date.parse('Wed, 21 Oct 2015 07:28:00 GMT');
        const clock = makeClock(base);
        let calls = 0;
        const api = load(source, function () {
            calls += 1;
            if (calls === 1) {
                return Promise.resolve(response(429, {}, {
                    'Retry-After': new Date(base + 2000).toUTCString()
                }));
            }
            return Promise.resolve(response(200, {}));
        }, clock);
        const res = await api.fetchWithRetry('http://example.test/http-date');
        assert.strictEqual(res.status, 200);
        assert.deepStrictEqual(clock.sleeps, [2000]);
    }

    // An HTTP date in the past clamps to zero instead of sleeping negatively.
    {
        const base = Date.parse('Wed, 21 Oct 2015 07:28:00 GMT');
        const clock = makeClock(base);
        let calls = 0;
        const api = load(source, function () {
            calls += 1;
            if (calls === 1) {
                return Promise.resolve(response(503, {}, {
                    'Retry-After': new Date(base - 2000).toUTCString()
                }));
            }
            return Promise.resolve(response(200, {}));
        }, clock);
        await api.fetchWithRetry('http://example.test/past-date');
        assert.deepStrictEqual(clock.sleeps, [0]);
    }

    // An unparseable Retry-After falls back to the computed backoff delay.
    {
        const clock = makeClock(0);
        let calls = 0;
        const api = load(source, function () {
            calls += 1;
            if (calls === 1) {
                return Promise.resolve(response(429, {}, {
                    'Retry-After': 'not-a-date'
                }));
            }
            return Promise.resolve(response(200, {}));
        }, clock);
        await api.fetchWithRetry('http://example.test/bad-header');
        assert.deepStrictEqual(clock.sleeps, [1000]);
    }

    // A retryable response with no headers object also falls back to backoff.
    {
        const clock = makeClock(0);
        let calls = 0;
        const api = load(source, function () {
            calls += 1;
            if (calls === 1) {
                return Promise.resolve({
                    ok: false,
                    status: 503,
                    json: function () { return Promise.resolve({}); }
                });
            }
            return Promise.resolve(response(200, {}));
        }, clock);
        await api.fetchWithRetry('http://example.test/no-headers');
        assert.deepStrictEqual(clock.sleeps, [1000]);
    }

    // A network rejection is retried with backoff and then succeeds.
    {
        const clock = makeClock(0);
        let calls = 0;
        const api = load(source, function () {
            calls += 1;
            if (calls === 1) return Promise.reject(new Error('offline'));
            return Promise.resolve(response(200, {}));
        }, clock);
        const res = await api.fetchWithRetry('http://example.test/network');
        assert.strictEqual(res.status, 200);
        assert.deepStrictEqual(clock.sleeps, [1000]);
    }

    // A network rejection that never clears is rethrown after six attempts.
    {
        const clock = makeClock(0);
        let calls = 0;
        const failure = new Error('still offline');
        const api = load(source, function () {
            calls += 1;
            return Promise.reject(failure);
        }, clock);
        await assert.rejects(
            api.fetchWithRetry('http://example.test/offline'),
            function (err) { return err === failure; }
        );
        assert.strictEqual(calls, 6);
        assert.deepStrictEqual(clock.sleeps, [1000, 2000, 4000, 8000, 8000]);
    }

    // Retryable statuses stop after the retry cap and return the last response.
    {
        const clock = makeClock(0);
        let calls = 0;
        const api = load(source, function () {
            calls += 1;
            return Promise.resolve(response(503, { detail: 'down' }));
        }, clock);
        const res = await api.fetchWithRetry('http://example.test/cap');
        assert.strictEqual(res.status, 503);
        assert.strictEqual(calls, 6);
        assert.deepStrictEqual(clock.sleeps, [1000, 2000, 4000, 8000, 8000]);
    }

    // A non-retryable status is returned immediately without sleeping.
    {
        const clock = makeClock(0);
        let calls = 0;
        const api = load(source, function () {
            calls += 1;
            return Promise.resolve(response(404, { detail: 'missing' }));
        }, clock);
        const res = await api.fetchWithRetry('http://example.test/not-found');
        assert.strictEqual(res.status, 404);
        assert.strictEqual(calls, 1);
        assert.deepStrictEqual(clock.sleeps, []);
    }

    // Batch payloads accept the rows key and map missing or null entries to [].
    {
        const clock = makeClock(0);
        const api = load(source, function () {
            return Promise.resolve(response(200, {
                AAPL: { rows: [{ Close: 1 }] },
                MSFT: null,
                TSLA: 'not rows',
                GOOG: { unexpected: [] }
            }));
        }, clock);
        const rows = await api.fetchPriceHistoryBatch(
            'http://example.test', ['AAPL', 'MSFT', 'TSLA', 'GOOG', 'MISSING']
        );
        assert.deepStrictEqual(rows.AAPL, [{ Close: 1 }]);
        assert.strictEqual(rows.MSFT.length, 0);
        assert.strictEqual(rows.TSLA.length, 0);
        assert.strictEqual(rows.GOOG.length, 0);
        assert.strictEqual(rows.MISSING.length, 0);
    }

    // Empty and non-string tickers are dropped before any request is made.
    {
        const clock = makeClock(0);
        let calls = 0;
        const api = load(source, function () {
            calls += 1;
            return Promise.resolve(response(200, {}));
        }, clock);
        const rows = await api.fetchPriceHistoryBatch(
            'http://example.test', ['', null, 42]
        );
        assert.deepStrictEqual(JSON.parse(JSON.stringify(rows)), {});
        assert.strictEqual(calls, 0);
    }

    // A batch response that is not valid JSON falls back to per-symbol calls.
    {
        const clock = makeClock(0);
        const urls = [];
        const api = load(source, function (url) {
            urls.push(url);
            if (url.indexOf('/api/batch/price-history') !== -1) {
                const broken = response(200, {});
                broken.json = function () {
                    return Promise.reject(new Error('bad json'));
                };
                return Promise.resolve(broken);
            }
            return Promise.resolve(response(200, [{ Close: 7 }]));
        }, clock);
        const rows = await api.fetchPriceHistoryBatch(
            'http://example.test', ['AAPL']
        );
        assert.deepStrictEqual(rows.AAPL, [{ Close: 7 }]);
        assert.strictEqual(urls.length, 2);
    }

    // Per-symbol fallback failures become empty rows instead of rejecting.
    {
        const clock = makeClock(0);
        const api = load(source, function (url) {
            if (url.indexOf('/api/batch/price-history') !== -1) {
                return Promise.resolve(response(500, { detail: 'nope' }));
            }
            if (url.indexOf('/AAPL?') !== -1) {
                return Promise.resolve(response(500, { detail: 'no price' }));
            }
            if (url.indexOf('/MSFT?') !== -1) {
                const broken = response(200, {});
                broken.json = function () {
                    return Promise.reject(new Error('bad json'));
                };
                return Promise.resolve(broken);
            }
            return Promise.reject(new Error('offline'));
        }, clock);
        const rows = await api.fetchPriceHistoryBatch(
            'http://example.test', ['AAPL', 'MSFT', 'TSLA']
        );
        assert.strictEqual(rows.AAPL.length, 0);
        assert.strictEqual(rows.MSFT.length, 0);
        assert.strictEqual(rows.TSLA.length, 0);
    }

    // A signal that is already aborted never reaches fetch and does not sleep.
    {
        const clock = makeClock(0);
        let calls = 0;
        const controller = new AbortController();
        controller.abort();
        const api = load(source, function () {
            calls += 1;
            return Promise.resolve(response(200, {}));
        }, clock);
        await assert.rejects(
            api.fetchWithRetry('http://example.test/pre-abort', {
                signal: controller.signal
            }),
            function (err) { return err && err.name === 'AbortError'; }
        );
        assert.strictEqual(calls, 0);
        assert.deepStrictEqual(clock.sleeps, []);
    }

    // An AbortError from fetch is rethrown on the first attempt.
    {
        const clock = makeClock(0);
        let calls = 0;
        const failure = new Error('The operation was aborted.');
        failure.name = 'AbortError';
        const api = load(source, function () {
            calls += 1;
            return Promise.reject(failure);
        }, clock);
        await assert.rejects(
            api.fetchWithRetry('http://example.test/abort-error'),
            function (err) { return err === failure; }
        );
        assert.strictEqual(calls, 1);
        assert.deepStrictEqual(clock.sleeps, []);
    }

    // Aborting during a retry sleep stops the loop before the next attempt.
    {
        const clock = makeClock(0);
        const controller = new AbortController();
        let calls = 0;
        const baseSleep = clock.sleep;
        clock.sleep = function (ms) {
            const pending = baseSleep(ms);
            controller.abort();
            return pending;
        };
        const api = load(source, function () {
            calls += 1;
            return Promise.resolve(response(503, { detail: 'down' }));
        }, clock);
        await assert.rejects(
            api.fetchWithRetry('http://example.test/abort-sleep', {
                signal: controller.signal
            }),
            function (err) { return err && err.name === 'AbortError'; }
        );
        assert.strictEqual(calls, 1);
        assert.deepStrictEqual(clock.sleeps, [1000]);
    }

    // An aborted batch request does not fall back to per-symbol calls.
    {
        const clock = makeClock(0);
        const urls = [];
        const controller = new AbortController();
        const failure = new Error('The operation was aborted.');
        failure.name = 'AbortError';
        const api = load(source, function (url, options) {
            urls.push(url);
            assert.strictEqual(options && options.signal, controller.signal);
            return Promise.reject(failure);
        }, clock);
        await assert.rejects(
            api.fetchPriceHistoryBatch('http://example.test', ['AAPL', 'MSFT'], {
                signal: controller.signal
            }),
            function (err) { return err === failure; }
        );
        assert.deepStrictEqual(urls, [
            'http://example.test/api/batch/price-history?symbols=AAPL,MSFT'
        ]);
    }

    // A pre-aborted batch signal does not fetch the batch or any symbol.
    {
        const clock = makeClock(0);
        let calls = 0;
        const controller = new AbortController();
        controller.abort();
        const api = load(source, function () {
            calls += 1;
            return Promise.resolve(response(500, { detail: 'nope' }));
        }, clock);
        await assert.rejects(
            api.fetchPriceHistoryBatch('http://example.test', ['AAPL', 'MSFT'], {
                signal: controller.signal
            }),
            function (err) { return err && err.name === 'AbortError'; }
        );
        assert.strictEqual(calls, 0);
        assert.deepStrictEqual(clock.sleeps, []);
    }

    // A live signal is forwarded on the batch call and on per-symbol fallback.
    {
        const clock = makeClock(0);
        const seen = [];
        const controller = new AbortController();
        const api = load(source, function (url, options) {
            seen.push({ url: url, signal: options && options.signal });
            if (url.indexOf('/api/batch/price-history') !== -1) {
                return Promise.resolve(response(500, { detail: 'nope' }));
            }
            return Promise.resolve(response(200, [{ Close: 4 }]));
        }, clock);
        const rows = await api.fetchPriceHistoryBatch(
            'http://example.test', ['AAPL', 'MSFT'], { signal: controller.signal }
        );
        assert.deepStrictEqual(rows.AAPL, [{ Close: 4 }]);
        assert.deepStrictEqual(rows.MSFT, [{ Close: 4 }]);
        assert.strictEqual(seen.length, 3);
        seen.forEach(function (entry) {
            assert.strictEqual(entry.signal, controller.signal);
        });
        assert.strictEqual(
            seen[1].url,
            'http://example.test/api/price-history/AAPL?days=30'
        );
        assert.strictEqual(
            seen[2].url,
            'http://example.test/api/price-history/MSFT?days=30'
        );
    }

    // Aborting during per-symbol fallback does not request the remaining symbols.
    {
        const clock = makeClock(0);
        const urls = [];
        const controller = new AbortController();
        const api = load(source, function (url, options) {
            urls.push(url);
            assert.strictEqual(options && options.signal, controller.signal);
            if (url.indexOf('/api/batch/price-history') !== -1) {
                return Promise.resolve(response(500, { detail: 'nope' }));
            }
            const failure = new Error('The operation was aborted.');
            failure.name = 'AbortError';
            controller.abort();
            return Promise.reject(failure);
        }, clock);
        await assert.rejects(
            api.fetchPriceHistoryBatch(
                'http://example.test', ['AAPL', 'MSFT'], { signal: controller.signal }
            ),
            function (err) { return err && err.name === 'AbortError'; }
        );
        assert.deepStrictEqual(urls, [
            'http://example.test/api/batch/price-history?symbols=AAPL,MSFT',
            'http://example.test/api/price-history/AAPL?days=30'
        ]);
    }

    // Retry-After above the backoff ceiling sleeps only MAX_BACKOFF_MS.
    {
        const clock = makeClock(0);
        let calls = 0;
        const api = load(source, function () {
            calls += 1;
            if (calls === 1) {
                return Promise.resolve(response(429, {}, { 'Retry-After': '86400' }));
            }
            return Promise.resolve(response(200, {}));
        }, clock);
        const res = await api.fetchWithRetry('http://example.test/huge-retry-after');
        assert.strictEqual(res.status, 200);
        assert.strictEqual(calls, 2);
        assert.deepStrictEqual(clock.sleeps, [8000]);
    }

    // An HTTP-date Retry-After far in the future uses the same 8 second cap.
    {
        const base = Date.parse('Wed, 21 Oct 2015 07:28:00 GMT');
        const clock = makeClock(base);
        let calls = 0;
        const api = load(source, function () {
            calls += 1;
            if (calls === 1) {
                return Promise.resolve(response(429, {}, {
                    'Retry-After': new Date(base + 86400000).toUTCString()
                }));
            }
            return Promise.resolve(response(200, {}));
        }, clock);
        const res = await api.fetchWithRetry('http://example.test/huge-http-date');
        assert.strictEqual(res.status, 200);
        assert.deepStrictEqual(clock.sleeps, [8000]);
    }
}

main().then(function () {
    console.log('request-queue tests passed');
}).catch(function (err) {
    console.error(err && err.stack ? err.stack : err);
    process.exit(1);
});
"""


class TestPagesUseBatchPriceHistory(unittest.TestCase):
    """Dashboard pages must not burst the heavy per-symbol rate-limit zone."""

    def test_pages_load_request_queue_and_use_batch_helper(self):
        queue_js = (WEB_DIR / "request-queue.js").read_text(encoding="utf-8")
        self.assertIn("/api/batch/price-history?symbols=", queue_js)
        self.assertIn("_setClock", queue_js)

        for page in PAGES:
            with self.subTest(page=page):
                html = (WEB_DIR / page).read_text(encoding="utf-8")
                config = '<script src="config.js"></script>'
                queue = '<script src="request-queue.js"></script>'
                self.assertIn(config, html)
                self.assertIn(queue, html)
                self.assertIn("fetchPriceHistoryBatch", html)
                self.assertLess(html.index(config), html.index(queue))
                self.assertLess(html.index(queue), html.index("fetchPriceHistoryBatch"))

    def test_pages_drop_per_symbol_fetch_loop(self):
        for page in PAGES:
            with self.subTest(page=page):
                html = (WEB_DIR / page).read_text(encoding="utf-8")
                self.assertNotIn("/api/price-history/", html)
                self.assertNotIn(
                    "if (!res.ok) { chartEl.textContent = 'No data';", html
                )


@unittest.skipUnless(shutil.which("node"), "node is required for JS helper tests")
class TestRequestQueueBehaviour(unittest.TestCase):
    """Exercise the shared helper in Node with a deterministic clock."""

    def test_request_queue_js_in_node(self):
        with tempfile.TemporaryDirectory() as tmp_dir:
            script = Path(tmp_dir) / "request_queue_node_test.js"
            script.write_text(NODE_TEST, encoding="utf-8")
            result = subprocess.run(
                [
                    shutil.which("node"),
                    str(script),
                    str(WEB_DIR / "request-queue.js"),
                ],
                cwd=REPO_ROOT,
                capture_output=True,
                text=True,
                check=False,
            )

        self.assertEqual(
            result.returncode,
            0,
            "node request-queue tests failed:\n"
            + (result.stdout or "")
            + (result.stderr or ""),
        )


if __name__ == "__main__":
    unittest.main()
