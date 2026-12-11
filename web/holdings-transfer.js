/* Shared export and import for portfolio, watchlist, and dividend holdings.
 *
 * The three pages keep their lists in localStorage. This script downloads a
 * versioned JSON backup and restores it locally. It does not call the network.
 * Imported text is written with textContent. Symbols must already be uppercase
 * and must match api_errors.SYMBOL_PATTERN, the ticker check these pages pass
 * before a holding is saved.
 */
(function () {
    'use strict';

    var FORMAT_VERSION = 1;
    var MAX_ITEMS = 500;
    var MAX_BYTES = 256 * 1024;
    var MAX_ALERTS = 20;
    var TICKER_PATTERN = /^[A-Z0-9^][A-Z0-9.\-=^]{0,14}$/;
    var ISO_TIME = /^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}\.\d{3}Z$/;
    var UUID_PATTERN = /^[0-9a-f]{8}-[0-9a-f]{4}-4[0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}$/;
    var ENVELOPE_FIELDS = ['oobir_holdings', 'kind', 'exported_at', 'items'];
    var POSITION_FIELDS = ['ticker', 'shares', 'costBasis', 'addedAt'];
    var WATCHLIST_FIELDS = ['ticker', 'addedAt', 'alerts'];
    var ALERT_FIELDS = ['id', 'type', 'threshold', 'enabled', 'createdAt'];
    var ALERT_TYPES = {
        price_above: 'nonnegative',
        price_below: 'nonnegative',
        pct_change_up: 'nonnegative',
        pct_change_down: 'any',
        rsi_above: 'nonnegative',
        rsi_below: 'nonnegative'
    };
    var KIND_SPEC = {
        portfolio: {
            storageKey: 'oobir_portfolio',
            title: 'portfolio',
            noun: 'holding',
            plural: 'holdings',
            dedupe: 'symbol'
        },
        watchlist: {
            storageKey: 'oobir_watchlist',
            title: 'watchlist',
            noun: 'ticker',
            plural: 'tickers',
            dedupe: 'symbol'
        },
        dividends: {
            storageKey: 'oobir_dividends',
            title: 'dividend holdings',
            noun: 'holding',
            plural: 'holdings',
            dedupe: 'symbol-date'
        }
    };
    var sessions = new Map();

    function hasOwn(value, key) {
        return Object.prototype.hasOwnProperty.call(value, key);
    }

    function isRecord(value) {
        return Boolean(value) && typeof value === 'object' && !Array.isArray(value);
    }

    function fail(message) {
        return { ok: false, error: message };
    }

    function storageKey(kind) {
        var spec = KIND_SPEC[kind];
        if (!spec) {
            throw new Error('Unknown holdings kind');
        }
        return spec.storageKey;
    }

    function countPhrase(count, singular, plural) {
        return String(count) + ' ' + (count === 1 ? singular : plural);
    }

    function itemLabel(spec, index) {
        var name = spec.noun.charAt(0).toUpperCase() + spec.noun.slice(1);
        return name + ' ' + String(index + 1);
    }

    function itemKey(kind, item) {
        var symbol = item && typeof item.ticker === 'string' ? item.ticker : '';
        if (kind === 'dividends') {
            var date = item && typeof item.addedAt === 'string' ? item.addedAt : '';
            return symbol + '\n' + date;
        }
        return symbol;
    }

    function isCanonicalIso(value) {
        if (typeof value !== 'string' || !ISO_TIME.test(value)) {
            return false;
        }
        var parsed = Date.parse(value);
        if (!Number.isFinite(parsed)) {
            return false;
        }
        return new Date(parsed).toISOString() === value;
    }

    function fieldError(value, expected) {
        var keys = Object.keys(value);
        var index;
        for (index = 0; index < keys.length; index += 1) {
            if (expected.indexOf(keys[index]) === -1) {
                return 'has unexpected fields.';
            }
        }
        for (index = 0; index < expected.length; index += 1) {
            if (keys.indexOf(expected[index]) === -1) {
                return 'is missing ' + expected[index] + '.';
            }
        }
        return '';
    }

    function checkSymbol(value, label) {
        if (typeof value !== 'string') {
            return label + ' has a symbol that is not text.';
        }
        if (value !== value.toUpperCase() || !TICKER_PATTERN.test(value)) {
            return label + ' has a symbol that is not an uppercase ticker.';
        }
        return '';
    }

    function checkNumber(value, label, field, rule) {
        if (typeof value !== 'number') {
            return label + ' has a ' + field + ' value that is not a number.';
        }
        if (!Number.isFinite(value)) {
            return label + ' has a non-finite ' + field + ' value.';
        }
        if (rule === 'any') {
            return '';
        }
        if (value < 0) {
            return label + ' has a negative ' + field + ' value.';
        }
        if (rule === 'positive' && value === 0) {
            return label + ' has a ' + field + ' value that must be greater than zero.';
        }
        return '';
    }

    function validatePosition(item, label) {
        var keys = fieldError(item, POSITION_FIELDS);
        if (keys) {
            return label + ' ' + keys;
        }
        var symbolError = checkSymbol(item.ticker, label);
        if (symbolError) {
            return symbolError;
        }
        var sharesError = checkNumber(item.shares, label, 'shares', 'positive');
        if (sharesError) {
            return sharesError;
        }
        var costError = checkNumber(item.costBasis, label, 'cost basis', 'nonnegative');
        if (costError) {
            return costError;
        }
        if (!isCanonicalIso(item.addedAt)) {
            return label + ' has an invalid date.';
        }
        return '';
    }

    function copyPosition(item) {
        return {
            ticker: item.ticker,
            shares: item.shares,
            costBasis: item.costBasis,
            addedAt: item.addedAt
        };
    }

    function validateAlert(alert, label) {
        if (!isRecord(alert)) {
            return label + ' is not a valid record.';
        }
        var keys = fieldError(alert, ALERT_FIELDS);
        if (keys) {
            return label + ' ' + keys;
        }
        if (typeof alert.id !== 'string' || !UUID_PATTERN.test(alert.id)) {
            return label + ' has an invalid id.';
        }
        if (typeof alert.type !== 'string' || !hasOwn(ALERT_TYPES, alert.type)) {
            return label + ' has an unknown alert type.';
        }
        var thresholdError = checkNumber(
            alert.threshold,
            label,
            'threshold',
            ALERT_TYPES[alert.type]
        );
        if (thresholdError) {
            return thresholdError;
        }
        if (typeof alert.enabled !== 'boolean') {
            return label + ' has an enabled value that is not true or false.';
        }
        if (!isCanonicalIso(alert.createdAt)) {
            return label + ' has an invalid date.';
        }
        return '';
    }

    function copyAlert(alert) {
        return {
            id: alert.id,
            type: alert.type,
            threshold: alert.threshold,
            enabled: alert.enabled,
            createdAt: alert.createdAt
        };
    }

    function validateWatchlistItem(item, label) {
        var keys = fieldError(item, WATCHLIST_FIELDS);
        if (keys) {
            return label + ' ' + keys;
        }
        var symbolError = checkSymbol(item.ticker, label);
        if (symbolError) {
            return symbolError;
        }
        if (!isCanonicalIso(item.addedAt)) {
            return label + ' has an invalid date.';
        }
        if (!Array.isArray(item.alerts)) {
            return label + ' has alerts that are not a list.';
        }
        if (item.alerts.length > MAX_ALERTS) {
            return label + ' has too many alerts.';
        }
        var index;
        for (index = 0; index < item.alerts.length; index += 1) {
            var alertError = validateAlert(
                item.alerts[index],
                label + ' alert ' + String(index + 1)
            );
            if (alertError) {
                return alertError;
            }
        }
        return '';
    }

    function copyWatchlistItem(item) {
        var alerts = [];
        if (Array.isArray(item.alerts)) {
            item.alerts.forEach(function (alert) {
                if (isRecord(alert)) {
                    alerts.push(copyAlert(alert));
                }
            });
        }
        return {
            ticker: item.ticker,
            addedAt: item.addedAt,
            alerts: alerts
        };
    }

    function dedupeItems(kind, items) {
        var map = new Map();
        items.forEach(function (item) {
            map.set(itemKey(kind, item), item);
        });
        return Array.from(map.values());
    }

    function validateItems(kind, items) {
        var spec = KIND_SPEC[kind];
        var normalized = [];
        var index;
        for (index = 0; index < items.length; index += 1) {
            var item = items[index];
            var label = itemLabel(spec, index);
            if (!isRecord(item)) {
                return fail(label + ' is not a valid record.');
            }
            var error = kind === 'watchlist'
                ? validateWatchlistItem(item, label)
                : validatePosition(item, label);
            if (error) {
                return fail(error);
            }
            normalized.push(kind === 'watchlist' ? copyWatchlistItem(item) : copyPosition(item));
        }
        return { ok: true, items: dedupeItems(kind, normalized) };
    }

    function kindMismatch(expected, actual) {
        if (typeof actual === 'string' && KIND_SPEC[actual]) {
            return 'This file is a ' + actual + ' backup. Open it on the ' + actual + ' page.';
        }
        return 'This file is not a ' + expected + ' backup.';
    }

    function validatePayload(kind, data) {
        var spec = KIND_SPEC[kind];
        if (!spec || !isRecord(data)) {
            return fail('This file is not a holdings backup.');
        }
        var hasVersion = hasOwn(data, 'oobir_holdings');
        var hasKind = hasOwn(data, 'kind');
        var hasItems = hasOwn(data, 'items');
        if (!hasVersion && !hasKind && !hasItems) {
            return fail('This file is not a holdings backup.');
        }
        if (!hasVersion || data.oobir_holdings !== FORMAT_VERSION) {
            return fail('This backup uses an unsupported version.');
        }
        if (data.kind !== kind) {
            return fail(kindMismatch(kind, data.kind));
        }
        if (!isCanonicalIso(data.exported_at)) {
            return fail('This backup has an invalid export time.');
        }
        if (!Array.isArray(data.items)) {
            return fail('This backup does not contain a list of holdings.');
        }
        if (data.items.length > MAX_ITEMS) {
            return fail('This file has too many holdings to import.');
        }
        var keys = Object.keys(data);
        var index;
        for (index = 0; index < keys.length; index += 1) {
            if (ENVELOPE_FIELDS.indexOf(keys[index]) === -1) {
                return fail('This backup has unexpected fields.');
            }
        }
        return validateItems(kind, data.items);
    }

    function validateImport(kind, text, byteLength) {
        if (!KIND_SPEC[kind]) {
            return fail('This file is not a holdings backup.');
        }
        if (typeof text !== 'string') {
            return fail('This file could not be read.');
        }
        var tooLarge = (typeof byteLength === 'number' && byteLength > MAX_BYTES)
            || text.length > MAX_BYTES;
        if (tooLarge) {
            return fail('This file is too large to import.');
        }
        var source = text.charCodeAt(0) === 0xFEFF ? text.slice(1) : text;
        var data;
        try {
            data = JSON.parse(source);
        } catch {
            return fail('This file is not valid JSON.');
        }
        return validatePayload(kind, data);
    }

    function exportItems(kind, items) {
        if (!Array.isArray(items)) {
            return [];
        }
        var copied = [];
        items.forEach(function (item) {
            if (!isRecord(item)) {
                return;
            }
            copied.push(kind === 'watchlist' ? copyWatchlistItem(item) : copyPosition(item));
        });
        return copied;
    }

    function buildExport(kind, items, exportedAt) {
        if (!KIND_SPEC[kind]) {
            throw new Error('Unknown holdings kind');
        }
        var stamp = typeof exportedAt === 'string' && exportedAt
            ? exportedAt
            : new Date().toISOString();
        return {
            oobir_holdings: FORMAT_VERSION,
            kind: kind,
            exported_at: stamp,
            items: exportItems(kind, items)
        };
    }

    function mergeItems(kind, existing, incoming) {
        var map = new Map();
        var current = Array.isArray(existing) ? existing : [];
        current.forEach(function (item) {
            if (isRecord(item)) {
                map.set(itemKey(kind, item), item);
            }
        });
        var next = Array.isArray(incoming) ? incoming : [];
        next.forEach(function (item) {
            if (isRecord(item)) {
                map.set(itemKey(kind, item), item);
            }
        });
        return Array.from(map.values());
    }

    function replaceItems(kind, incoming) {
        var next = Array.isArray(incoming) ? incoming.filter(isRecord) : [];
        return dedupeItems(kind, next);
    }

    function readItems(key) {
        try {
            var raw = localStorage.getItem(key);
            if (!raw) {
                return [];
            }
            var parsed = JSON.parse(raw);
            return Array.isArray(parsed) ? parsed : [];
        } catch {
            return [];
        }
    }

    function writeItems(key, items) {
        localStorage.setItem(key, JSON.stringify(items));
    }

    function downloadJson(filename, payload) {
        var json = JSON.stringify(payload, null, 2);
        var blob = new Blob([json], { type: 'application/json' });
        var url = URL.createObjectURL(blob);
        var link = document.createElement('a');
        link.href = url;
        link.download = filename;
        link.rel = 'noopener';
        document.body.appendChild(link);
        link.click();
        document.body.removeChild(link);
        URL.revokeObjectURL(url);
    }

    function setStatus(el, message, tone) {
        if (!el) {
            return;
        }
        el.textContent = message || '';
        el.classList.remove('is-error');
        el.classList.remove('is-success');
        if (tone === 'error') {
            el.classList.add('is-error');
        }
        if (tone === 'success') {
            el.classList.add('is-success');
        }
    }

    function choiceMessage(spec, count) {
        var match = spec.dedupe === 'symbol-date'
            ? 'the same symbol and date'
            : 'the same symbol';
        return 'This file contains ' + countPhrase(count, spec.noun, spec.plural)
            + '. Merge keeps saved ' + spec.plural + ' and updates ' + match
            + '. Replace removes saved ' + spec.plural + ' that are not in the file.';
    }

    function confirmMessage(spec, savedCount, fileCount) {
        return 'Replace ' + countPhrase(savedCount, spec.noun, spec.plural)
            + ' with ' + countPhrase(fileCount, spec.noun, spec.plural)
            + ' from this file? Saved ' + spec.plural
            + ' that are not in the file are removed.';
    }

    function makeButton(label, className, attr) {
        var button = document.createElement('button');
        button.setAttribute('type', 'button');
        button.classList.add(className);
        button.setAttribute(attr, '');
        button.textContent = label;
        return button;
    }

    function buildModal() {
        var overlay = document.createElement('div');
        overlay.classList.add('modal-overlay');
        overlay.classList.add('holdings-transfer-modal');
        overlay.classList.add('hidden');
        overlay.setAttribute('role', 'dialog');
        overlay.setAttribute('aria-modal', 'true');
        overlay.setAttribute('aria-labelledby', 'holdings-transfer-title');

        var card = document.createElement('div');
        card.classList.add('modal-card');

        var title = document.createElement('h3');
        title.id = 'holdings-transfer-title';

        var body = document.createElement('p');
        var actions = document.createElement('div');
        actions.classList.add('modal-actions');

        var cancelButton = makeButton('Cancel', 'btn-secondary', 'data-holdings-cancel');
        var replaceButton = makeButton('Replace', 'btn-danger', 'data-holdings-replace');
        var mergeButton = makeButton('Merge', 'btn-primary', 'data-holdings-merge');
        var confirmButton = makeButton(
            'Replace saved data',
            'btn-danger',
            'data-holdings-confirm'
        );
        confirmButton.classList.add('hidden');

        actions.appendChild(cancelButton);
        actions.appendChild(replaceButton);
        actions.appendChild(mergeButton);
        actions.appendChild(confirmButton);
        card.appendChild(title);
        card.appendChild(body);
        card.appendChild(actions);
        overlay.appendChild(card);

        return {
            overlay: overlay,
            title: title,
            body: body,
            cancelButton: cancelButton,
            replaceButton: replaceButton,
            mergeButton: mergeButton,
            confirmButton: confirmButton
        };
    }

    function readBackupFile(file) {
        return new Promise(function (resolve) {
            var size = typeof file.size === 'number' ? file.size : 0;
            if (size > MAX_BYTES) {
                resolve({ error: 'This file is too large to import.' });
                return;
            }
            var reader = new FileReader();
            reader.onload = function () {
                resolve({
                    text: typeof reader.result === 'string' ? reader.result : '',
                    byteLength: size
                });
            };
            reader.onerror = function () {
                resolve({ error: 'This file could not be read.' });
            };
            try {
                reader.readAsText(file);
            } catch {
                resolve({ error: 'This file could not be read.' });
            }
        });
    }

    function notify(kind) {
        try {
            document.dispatchEvent(new CustomEvent('oobir-holdings-changed', {
                detail: { kind: kind }
            }));
        } catch {
            return;
        }
    }

    function bind(root) {
        if (!root || root.getAttribute('data-holdings-ready') === 'true') {
            return;
        }
        var kind = root.getAttribute('data-holdings-transfer');
        var spec = KIND_SPEC[kind];
        if (!spec) {
            return;
        }
        var exportButton = root.querySelector('[data-holdings-export]');
        var importButton = root.querySelector('[data-holdings-import]');
        var fileInput = root.querySelector('[data-holdings-file]');
        var status = root.querySelector('[data-holdings-status]');
        if (!exportButton || !importButton || !fileInput || !status) {
            return;
        }

        root.setAttribute('data-holdings-ready', 'true');
        var modal = buildModal();
        document.body.appendChild(modal.overlay);
        var pending = null;

        function closeModal() {
            pending = null;
            modal.overlay.classList.add('hidden');
        }

        function showChoice(items) {
            pending = items;
            modal.title.textContent = 'Import ' + spec.title + ' backup';
            modal.body.textContent = choiceMessage(spec, items.length);
            modal.mergeButton.classList.remove('hidden');
            modal.replaceButton.classList.remove('hidden');
            modal.confirmButton.classList.add('hidden');
            modal.overlay.classList.remove('hidden');
            if (modal.mergeButton.focus) {
                modal.mergeButton.focus();
            }
        }

        function showConfirm() {
            var saved = readItems(spec.storageKey);
            modal.title.textContent = 'Replace saved ' + spec.title + '?';
            modal.body.textContent = confirmMessage(spec, saved.length, pending.length);
            modal.mergeButton.classList.add('hidden');
            modal.replaceButton.classList.add('hidden');
            modal.confirmButton.classList.remove('hidden');
            if (modal.confirmButton.focus) {
                modal.confirmButton.focus();
            }
        }

        function finish(next, message) {
            try {
                writeItems(spec.storageKey, next);
            } catch {
                setStatus(status, 'The browser could not save these holdings.', 'error');
                return;
            }
            closeModal();
            setStatus(status, message, 'success');
            notify(kind);
        }

        function acceptText(text, byteLength) {
            var result = validateImport(kind, text, byteLength);
            if (!result.ok) {
                closeModal();
                setStatus(status, result.error, 'error');
                return result;
            }
            setStatus(status, '', '');
            showChoice(result.items);
            return result;
        }

        exportButton.addEventListener('click', function () {
            try {
                var payload = buildExport(
                    kind,
                    readItems(spec.storageKey),
                    new Date().toISOString()
                );
                downloadJson('oobir-' + kind + '.json', payload);
                setStatus(status, 'Downloaded ' + spec.title + ' backup.', 'success');
            } catch {
                setStatus(status, 'The backup could not be downloaded.', 'error');
            }
        });

        importButton.addEventListener('click', function () {
            fileInput.value = '';
            fileInput.click();
        });

        fileInput.addEventListener('change', function () {
            var file = fileInput.files && fileInput.files[0];
            if (!file) {
                return;
            }
            readBackupFile(file).then(function (loaded) {
                if (loaded.error) {
                    closeModal();
                    setStatus(status, loaded.error, 'error');
                    return;
                }
                acceptText(loaded.text, loaded.byteLength);
            });
        });

        modal.cancelButton.addEventListener('click', closeModal);
        modal.mergeButton.addEventListener('click', function () {
            if (!pending) {
                return;
            }
            var next = mergeItems(kind, readItems(spec.storageKey), pending);
            finish(next, 'Merged the file into ' + countPhrase(next.length, spec.noun, spec.plural) + '.');
        });
        modal.replaceButton.addEventListener('click', function () {
            if (!pending) {
                return;
            }
            showConfirm();
        });
        modal.confirmButton.addEventListener('click', function () {
            if (!pending) {
                return;
            }
            var next = replaceItems(kind, pending);
            finish(
                next,
                'Replaced saved ' + spec.plural + ' with '
                    + countPhrase(next.length, spec.noun, spec.plural) + ' from the file.'
            );
        });
        document.addEventListener('keydown', function (event) {
            if (!event || event.key !== 'Escape') {
                return;
            }
            if (modal.overlay.classList.contains('hidden')) {
                return;
            }
            closeModal();
        });

        sessions.set(root, { acceptText: acceptText });
    }

    function beginImport(root, text, byteLength) {
        var session = sessions.get(root);
        if (!session) {
            return fail('Import is not available on this page.');
        }
        return session.acceptText(text, byteLength);
    }

    function boot() {
        if (typeof document === 'undefined' || !document.querySelectorAll) {
            return;
        }
        var roots = document.querySelectorAll('[data-holdings-transfer]');
        var index;
        for (index = 0; index < roots.length; index += 1) {
            bind(roots[index]);
        }
    }

    window.OobirHoldings = {
        FORMAT_VERSION: FORMAT_VERSION,
        MAX_ITEMS: MAX_ITEMS,
        MAX_BYTES: MAX_BYTES,
        MAX_ALERTS: MAX_ALERTS,
        TICKER_PATTERN: TICKER_PATTERN,
        storageKey: storageKey,
        buildExport: buildExport,
        validateImport: validateImport,
        validatePayload: validatePayload,
        mergeItems: mergeItems,
        replaceItems: replaceItems,
        itemKey: itemKey,
        bind: bind,
        beginImport: beginImport
    };

    if (typeof document !== 'undefined' && document.readyState === 'loading') {
        document.addEventListener('DOMContentLoaded', boot);
    } else {
        boot();
    }
}());
