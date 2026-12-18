/*jslint browser, single, long */

// Shared API base resolver for the web UI.
// Resolution order:
//   1. window.OOBIR_API_BASE if it was set before this file loads
//   2. ?api_base=http://host:port on the page URL
//   3. <meta name="oobir-api-base" content="http://host:port">
//   4. the page's own origin (nginx proxies /api/); file: URLs use ''
// Every override must be an absolute http:// or https:// URL. Trailing
// slashes are stripped.
(function () {
    'use strict';

    function normalize(value) {
        return typeof value === 'string' ? value.trim().replace(/\/+$/, '') : '';
    }

    function isAbsoluteHttpUrl(value) {
        return /^https?:\/\//i.test(value);
    }

    function fromOverride(value) {
        var normalized = normalize(value);
        return isAbsoluteHttpUrl(normalized) ? normalized : '';
    }

    function fromQuery() {
        if (typeof URLSearchParams === 'undefined') return '';
        var value = new URLSearchParams(window.location.search).get('api_base');
        value = value ? value.trim() : '';
        return isAbsoluteHttpUrl(value) ? value : '';
    }

    function fromMeta() {
        var meta = document.querySelector('meta[name="oobir-api-base"]');
        var value = meta ? meta.getAttribute('content') : '';
        value = value ? value.trim() : '';
        return isAbsoluteHttpUrl(value) ? value : '';
    }

    function fromLocation() {
        if (window.location.protocol === 'file:') return '';
        return window.location.origin || '';
    }

    var apiBase = fromOverride(window.OOBIR_API_BASE)
        || normalize(fromQuery())
        || normalize(fromMeta())
        || normalize(fromLocation());

    window.OOBIR_API_BASE = apiBase;
    window.CONFIG = window.CONFIG || {};
    window.CONFIG.API_BASE_URL = apiBase;
}());
