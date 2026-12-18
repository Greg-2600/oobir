/*jslint browser, single, long */

// Shared request throttle and retry helpers for the static web UI.
//
// The per-symbol /api/price-history/ route lives in nginx's heavy rate-limit
// zone (1 request/second, burst 3). Page scripts should prefer the batch
// endpoint, but when they do need per-symbol calls they must go through this
// queue so a burst of cards cannot exhaust the heavy zone.
(function () {
    'use strict';

    var HEAVY_RATE = 1;        // requests per second
    var HEAVY_BURST = 3;       // tokens available at once
    var MAX_RETRIES = 5;
    // Shared ceiling for exponential backoff and server Retry-After delays.
    // A larger Retry-After cannot stall the page past 8 seconds.
    var MAX_BACKOFF_MS = 8000;
    var RETRYABLE_STATUS = { 429: true, 502: true, 503: true, 504: true };
    var TICKER_ALIASES = { 'MATIC-USD': 'POL28321-USD' };

    var clock = {
        now: function () { return Date.now(); },
        sleep: function (ms) {
            return new Promise(function (resolve) { setTimeout(resolve, ms); });
        },
        random: function () { return Math.random(); }
    };

    var tokens = HEAVY_BURST;
    var lastRefill = clock.now();

    function refill() {
        var current = clock.now();
        var elapsed = current - lastRefill;
        if (elapsed > 0) {
            tokens = Math.min(HEAVY_BURST, tokens + (elapsed / 1000) * HEAVY_RATE);
            lastRefill = current;
        }
    }

    function acquire() {
        refill();
        if (tokens >= 1) {
            tokens -= 1;
            return Promise.resolve();
        }
        var waitMs = Math.ceil(((1 - tokens) / HEAVY_RATE) * 1000);
        return clock.sleep(waitMs).then(acquire);
    }

    function capDelay(ms) {
        if (!(ms > 0)) return 0;
        return ms > MAX_BACKOFF_MS ? MAX_BACKOFF_MS : ms;
    }

    function parseRetryAfter(response) {
        if (!response || !response.headers || typeof response.headers.get !== 'function') {
            return null;
        }
        var header = response.headers.get('Retry-After');
        if (!header) return null;

        var seconds = Number(header);
        if (isFinite(seconds) && seconds >= 0) return capDelay(seconds * 1000);

        var when = Date.parse(header);
        if (!isNaN(when)) {
            var delay = when - clock.now();
            return delay > 0 ? capDelay(delay) : 0;
        }
        return null;
    }

    function backoffDelay(attempt) {
        var base = Math.min(MAX_BACKOFF_MS, 1000 * Math.pow(2, attempt));
        return Math.round(base + base * 0.25 * clock.random());
    }

    function isAbortError(err) {
        return !!(err && err.name === 'AbortError');
    }

    function abortedError() {
        var err = new Error('The operation was aborted.');
        err.name = 'AbortError';
        return err;
    }

    function throwIfAborted(signal) {
        if (signal && signal.aborted) {
            throw abortedError();
        }
    }

    function fetchWithRetry(url, options) {
        var attempt = 0;
        var signal = options && options.signal;

        function continueAfter(delay) {
            attempt += 1;
            return clock.sleep(delay).then(function () {
                throwIfAborted(signal);
                return run();
            });
        }

        function run() {
            throwIfAborted(signal);
            return acquire().then(function () {
                throwIfAborted(signal);
                return fetch(url, options);
            }).then(function (response) {
                throwIfAborted(signal);
                if (response && response.ok) return response;
                var status = response ? response.status : 0;
                if (attempt >= MAX_RETRIES || !RETRYABLE_STATUS[status]) {
                    return response;
                }
                var retryAfter = parseRetryAfter(response);
                var delay = retryAfter === null ? backoffDelay(attempt) : retryAfter;
                return continueAfter(delay);
            }, function (err) {
                if (isAbortError(err) || (signal && signal.aborted)) {
                    throw isAbortError(err) ? err : abortedError();
                }
                if (attempt >= MAX_RETRIES) throw err;
                return continueAfter(backoffDelay(attempt));
            });
        }

        return Promise.resolve().then(run);
    }

    function requestSymbol(ticker) {
        return TICKER_ALIASES[ticker] || ticker;
    }

    function extractRows(value) {
        if (!value) return [];
        if (Array.isArray(value)) return value;
        if (typeof value === 'object') {
            if (Array.isArray(value.data)) return value.data;
            if (Array.isArray(value.prices)) return value.prices;
            if (Array.isArray(value.rows)) return value.rows;
        }
        return [];
    }

    function fetchOne(apiBase, ticker, signal) {
        var symbol = requestSymbol(ticker);
        var url = apiBase + '/api/price-history/' + encodeURIComponent(symbol) + '?days=30';
        var fetchOptions = signal ? { signal: signal } : undefined;
        return fetchWithRetry(url, fetchOptions).then(function (response) {
            if (signal && signal.aborted) throw abortedError();
            if (!response || !response.ok) return [];
            return response.json().then(extractRows, function () { return []; });
        }).catch(function (err) {
            if (isAbortError(err) || (signal && signal.aborted)) {
                throw isAbortError(err) ? err : abortedError();
            }
            return [];
        });
    }

    function fetchPerSymbol(apiBase, tickers, signal) {
        var results = {};
        return tickers.reduce(function (chain, ticker) {
            return chain.then(function () {
                if (signal && signal.aborted) throw abortedError();
                return fetchOne(apiBase, ticker, signal).then(function (rows) {
                    results[ticker] = rows;
                });
            });
        }, Promise.resolve()).then(function () { return results; });
    }

    // options.signal, when supplied, is forwarded to the batch request and to
    // each per-symbol fallback request. An abort rejects immediately and does
    // not retry or fall back.
    function fetchPriceHistoryBatch(apiBase, tickers, options) {
        var wanted = (tickers || []).filter(function (ticker) {
            return typeof ticker === 'string' && ticker.length > 0;
        });
        if (wanted.length === 0) return Promise.resolve({});

        var signal = options && options.signal;
        var seen = {};
        var requestSymbols = [];
        wanted.forEach(function (ticker) {
            var symbol = requestSymbol(ticker);
            if (!seen[symbol]) {
                seen[symbol] = true;
                requestSymbols.push(symbol);
            }
        });

        var url = apiBase + '/api/batch/price-history?symbols='
            + requestSymbols.map(encodeURIComponent).join(',');
        var fetchOptions = signal ? { signal: signal } : undefined;

        return fetchWithRetry(url, fetchOptions).then(function (response) {
            if (signal && signal.aborted) throw abortedError();
            if (!response || !response.ok) {
                throw new Error('batch price history HTTP ' + (response ? response.status : 0));
            }
            return response.json();
        }).then(function (payload) {
            if (signal && signal.aborted) throw abortedError();
            var results = {};
            wanted.forEach(function (ticker) {
                var symbol = requestSymbol(ticker);
                results[ticker] = extractRows(payload ? payload[symbol] : null);
            });
            return results;
        }).catch(function (err) {
            if (isAbortError(err) || (signal && signal.aborted)) {
                throw isAbortError(err) ? err : abortedError();
            }
            console.warn('Batch price history failed, falling back per symbol', err);
            return fetchPerSymbol(apiBase, wanted, signal);
        });
    }

    window.OOBIR_REQUESTS = {
        fetchWithRetry: fetchWithRetry,
        fetchPriceHistoryBatch: fetchPriceHistoryBatch,
        aliases: TICKER_ALIASES,
        _setClock: function (overrides) {
            if (!overrides) return;
            if (typeof overrides.now === 'function') clock.now = overrides.now;
            if (typeof overrides.sleep === 'function') clock.sleep = overrides.sleep;
            if (typeof overrides.random === 'function') clock.random = overrides.random;
            tokens = HEAVY_BURST;
            lastRefill = clock.now();
        }
    };
}());
