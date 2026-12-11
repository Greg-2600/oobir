/* Keep portfolio, watchlist, and dividend lists on the server.
 *
 * Each page still writes localStorage. This script copies that list to
 * PUT /api/holdings/{kind} and, on a later visit, loads the server copy
 * when it is newer. A failed save leaves the browser copy in place.
 * Imported text is not written here; holdings-transfer.js owns backups.
 */
(function () {
    'use strict';

    var KINDS = {
        portfolio: 'oobir_portfolio',
        watchlist: 'oobir_watchlist',
        dividends: 'oobir_dividends'
    };
    var STAMP_PREFIX = 'oobir_holdings_stamp_';
    var generation = 0;
    var applying = false;
    var hooked = false;

    function storageKey(kind) {
        return Object.prototype.hasOwnProperty.call(KINDS, kind) ? KINDS[kind] : '';
    }

    function stampKey(kind) {
        return STAMP_PREFIX + kind;
    }

    function kindForKey(key) {
        var name;
        for (name in KINDS) {
            if (Object.prototype.hasOwnProperty.call(KINDS, name) && KINDS[name] === key) {
                return name;
            }
        }
        return '';
    }

    function readItems(key) {
        try {
            var parsed = JSON.parse(localStorage.getItem(key) || 'null');
            return Array.isArray(parsed) ? parsed : [];
        } catch (_err) {
            return [];
        }
    }

    function itemKey(kind, item) {
        var ticker = item && typeof item.ticker === 'string' ? item.ticker : '';
        if (kind === 'dividends') {
            var added = item && typeof item.addedAt === 'string' ? item.addedAt : '';
            return ticker + '\n' + added;
        }
        return ticker;
    }

    function mergeItems(kind, base, overlay) {
        var map = new Map();
        function add(list) {
            if (!Array.isArray(list)) {
                return;
            }
            list.forEach(function (item) {
                if (item && typeof item === 'object') {
                    map.set(itemKey(kind, item), item);
                }
            });
        }
        add(base);
        add(overlay);
        return Array.from(map.values());
    }

    function sameItems(left, right) {
        return JSON.stringify(left) === JSON.stringify(right);
    }

    function decide(kind, localItems, localStamp, remote) {
        var local = Array.isArray(localItems) ? localItems : [];
        var remoteItems = remote && Array.isArray(remote.items) ? remote.items : [];
        var remoteStamp = remote && typeof remote.updated_at === 'string'
            ? remote.updated_at
            : '';
        var stamp = typeof localStamp === 'string' ? localStamp : '';
        if (!stamp) {
            if (!local.length) {
                return {
                    action: remoteItems.length ? 'adopt' : 'noop',
                    items: remoteItems,
                    stamp: remoteStamp
                };
            }
            if (!remoteItems.length) {
                return { action: 'push', items: local, stamp: '' };
            }
            return {
                action: 'push',
                items: mergeItems(kind, remoteItems, local),
                stamp: ''
            };
        }
        if (remoteStamp > stamp) {
            if (sameItems(local, remoteItems)) {
                return { action: 'stamp', items: local, stamp: remoteStamp };
            }
            return { action: 'adopt', items: remoteItems, stamp: remoteStamp };
        }
        if (!sameItems(local, remoteItems)) {
            return { action: 'push', items: local, stamp: stamp };
        }
        return { action: 'noop', items: local, stamp: stamp };
    }

    function apiBase() {
        if (typeof window !== 'undefined' && typeof window.OOBIR_API_BASE === 'string') {
            return window.OOBIR_API_BASE.replace(/\/+$/, '');
        }
        if (typeof window !== 'undefined' && window.location && window.location.origin) {
            return String(window.location.origin).replace(/\/+$/, '');
        }
        return '';
    }

    function request(kind, method, items) {
        var url = apiBase() + '/api/holdings/' + kind;
        var options = {
            method: method,
            headers: { Accept: 'application/json' }
        };
        if (method === 'PUT') {
            options.headers['Content-Type'] = 'application/json';
            options.body = JSON.stringify({ items: items });
        }
        return fetch(url, options).then(function (response) {
            return response.json().catch(function () {
                return null;
            }).then(function (body) {
                return { ok: response.ok, status: response.status, body: body };
            });
        }).catch(function () {
            return { ok: false, status: 0, body: null };
        });
    }

    function setStatus(message, tone) {
        if (typeof document === 'undefined' || !document.querySelector) {
            return;
        }
        var el = document.querySelector('[data-holdings-status]');
        if (!el) {
            return;
        }
        el.textContent = message || '';
        if (!el.classList) {
            return;
        }
        el.classList.remove('is-error');
        el.classList.remove('is-success');
        if (tone === 'success') {
            el.classList.add('is-success');
        }
    }

    function rememberStamp(kind, stamp) {
        if (typeof stamp !== 'string' || !stamp) {
            return;
        }
        applying = true;
        try {
            localStorage.setItem(stampKey(kind), stamp);
        } finally {
            applying = false;
        }
    }

    function writeLocal(kind, items) {
        applying = true;
        try {
            localStorage.setItem(storageKey(kind), JSON.stringify(items));
        } finally {
            applying = false;
        }
        try {
            document.dispatchEvent(new CustomEvent('oobir-holdings-changed', {
                detail: { kind: kind }
            }));
        } catch (_err) {
            return;
        }
    }

    function noteWriteResult(kind, result, announce) {
        if (result.ok && result.body && typeof result.body.updated_at === 'string') {
            rememberStamp(kind, result.body.updated_at);
            if (announce) {
                setStatus('Saved on this server.', 'success');
            }
            return;
        }
        if (!announce || result.status !== 422) {
            return;
        }
        var detail = result.body && typeof result.body.detail === 'string'
            ? result.body.detail
            : 'This list could not be saved.';
        setStatus(detail, 'error');
    }

    function pushItems(kind, items, announce) {
        var current = generation;
        return request(kind, 'PUT', items).then(function (result) {
            if (current !== generation) {
                return;
            }
            noteWriteResult(kind, result, announce);
        });
    }

    function applyDecision(kind, decision) {
        if (decision.action === 'adopt') {
            writeLocal(kind, decision.items);
            rememberStamp(kind, decision.stamp);
            setStatus(
                decision.items.length
                    ? 'Loaded from this server.'
                    : 'Cleared on this server.',
                'success'
            );
            return Promise.resolve();
        }
        if (decision.action === 'stamp') {
            rememberStamp(kind, decision.stamp);
            return Promise.resolve();
        }
        if (decision.action === 'push') {
            var current = readItems(storageKey(kind));
            if (!sameItems(current, decision.items)) {
                writeLocal(kind, decision.items);
            }
            return pushItems(kind, decision.items, true);
        }
        return Promise.resolve();
    }

    function reconcile(kind) {
        if (!storageKey(kind)) {
            return Promise.resolve();
        }
        var seen = generation;
        return request(kind, 'GET').then(function (result) {
            if (seen !== generation || !result.ok || !result.body) {
                return;
            }
            var decision = decide(
                kind,
                readItems(storageKey(kind)),
                localStorage.getItem(stampKey(kind)) || '',
                result.body
            );
            return applyDecision(kind, decision);
        });
    }

    function onLocalWrite(key, value) {
        if (applying) {
            return;
        }
        var kind = kindForKey(key);
        if (!kind) {
            return;
        }
        var items;
        try {
            items = JSON.parse(value);
        } catch (_err) {
            return;
        }
        if (!Array.isArray(items)) {
            return;
        }
        generation += 1;
        pushItems(kind, items, true);
    }

    function install() {
        if (hooked || typeof localStorage === 'undefined' || !localStorage.setItem) {
            return;
        }
        var original = localStorage.setItem.bind(localStorage);
        function wrapped(key, value) {
            original(key, value);
            onLocalWrite(key, value);
        }
        localStorage.setItem = wrapped;
        hooked = true;
    }

    function boot() {
        if (typeof document === 'undefined' || !document.querySelector) {
            return;
        }
        var root = document.querySelector('[data-holdings-transfer]');
        if (!root || !root.getAttribute) {
            return;
        }
        var kind = root.getAttribute('data-holdings-transfer');
        if (!storageKey(kind)) {
            return;
        }
        install();
        reconcile(kind);
    }

    window.OobirHoldingsSync = {
        decide: decide,
        reconcile: reconcile,
        install: install,
        storageKey: storageKey,
        stampKey: stampKey
    };

    if (typeof document !== 'undefined' && document.readyState === 'loading') {
        document.addEventListener('DOMContentLoaded', boot);
    } else {
        boot();
    }
}());
