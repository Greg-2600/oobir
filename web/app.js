/*jslint browser, devel, for, single, long */

// Configuration
// config.js resolves the shared API base, including query/meta overrides.
const API_BASE_URL = window.OOBIR_API_BASE || window.location.origin;

const RECENT_TICKERS_KEY = 'oobir_recent_tickers';
const LAST_VIEW_SNAPSHOTS_KEY = 'oobir_last_view_snapshots';
const SHOW_REVISIT_MARKERS_KEY = 'oobir_show_revisit_markers';

// State
let currentTicker = '';
let fundamentalsData = {};
const VISITED_TICKERS_KEY = 'oobir_visited_tickers';
const COMPARE_TICKERS_KEY = 'oobir_compare_tickers';
const COMPARE_SETS_KEY = 'oobir_compare_sets';
const compareDataCache = {};
const priceHistoryCache = {};
const decisionEngineCache = {};
let compareRenderNonce = 0;
let currentViewToken = '';
let persistedSnapshotToken = '';
let latestRelatedData = null;
let latestRadarStocks = [];
const PRICE_HISTORY_CHART_LIMIT = 121;
let activeLoadController = null;
const deferredSectionLoaders = new Map();
let deferredSectionObserver = null;

const THEME_KEY = 'oobir_theme';

function getPreferredTheme() {
    let saved = null;
    try {
        saved = localStorage.getItem(THEME_KEY);
    } catch (_error) {
        saved = null;
    }
    if (saved) return saved;
    return window.matchMedia && window.matchMedia('(prefers-color-scheme: dark)').matches ? 'dark' : 'light';
}

function applyTheme(theme) {
    document.documentElement.setAttribute('data-theme', theme);
    try {
        localStorage.setItem(THEME_KEY, theme);
    } catch (_error) {}
    const btn = document.getElementById('theme-toggle');
    if (btn) btn.textContent = theme === 'dark' ? '☀️' : '🌙';
}

function toggleTheme() {
    const current = document.documentElement.getAttribute('data-theme') || getPreferredTheme();
    applyTheme(current === 'dark' ? 'light' : 'dark');
}

function initTheme() {
    applyTheme(getPreferredTheme());
    const btn = document.getElementById('theme-toggle');
    if (btn) btn.addEventListener('click', toggleTheme);
    highlightActiveNavLink();
}

function highlightActiveNavLink() {
    const page = window.location.pathname.split('/').pop() || 'index.html';
    document.querySelectorAll('.results-top-nav a, .app-nav a').forEach(link => {
        const href = link.getAttribute('href');
        if (href === page || (page === 'index.html' && href === 'index.html')) {
            link.classList.add('active');
        }
    });
}

if (document.readyState === 'loading') {
    document.addEventListener('DOMContentLoaded', initTheme);
} else {
    initTheme();
}

function beginNewLoadSession() {
    if (activeLoadController) {
        try {
            activeLoadController.abort();
        } catch {
            // Ignore abort errors from completed sessions.
        }
    }
    activeLoadController = new AbortController();
    return activeLoadController.signal;
}

function resetDeferredSectionLoaders() {
    deferredSectionLoaders.clear();
    if (deferredSectionObserver) {
        deferredSectionObserver.disconnect();
        deferredSectionObserver = null;
    }
}

function registerDeferredSectionLoader(sectionId, loader) {
    if (!sectionId || typeof loader !== 'function') return;
    deferredSectionLoaders.set(sectionId, loader);
}

function triggerDeferredSectionLoader(sectionId) {
    const loader = deferredSectionLoaders.get(sectionId);
    if (!loader) return;

    deferredSectionLoaders.delete(sectionId);
    Promise.resolve()
        .then(() => loader())
        .catch((error) => {
            console.error(`Deferred section load failed for ${sectionId}:`, error);
        });

    if (deferredSectionObserver) {
        const target = document.getElementById(sectionId);
        if (target) {
            deferredSectionObserver.unobserve(target);
        }
    }
}

function initializeDeferredSectionLoading() {
    if (deferredSectionObserver) {
        deferredSectionObserver.disconnect();
        deferredSectionObserver = null;
    }

    if (!deferredSectionLoaders.size) return;

    if (typeof IntersectionObserver === 'undefined') {
        deferredSectionLoaders.forEach((_loader, sectionId) => {
            triggerDeferredSectionLoader(sectionId);
        });
        return;
    }

    deferredSectionObserver = new IntersectionObserver((entries) => {
        entries.forEach((entry) => {
            if (!entry.isIntersecting) return;
            const sectionId = entry.target && entry.target.id;
            if (!sectionId) return;
            triggerDeferredSectionLoader(sectionId);
        });
    }, {
        rootMargin: '220px 0px 220px 0px',
        threshold: 0.01
    });

    deferredSectionLoaders.forEach((_loader, sectionId) => {
        const target = document.getElementById(sectionId);
        if (target) {
            deferredSectionObserver.observe(target);
        }
    });
}

function readStoredArray(key) {
    const sources = [window.localStorage, window.sessionStorage];
    for (const storage of sources) {
        try {
            const raw = storage.getItem(key);
            if (!raw) continue;
            const parsed = JSON.parse(raw);
            if (Array.isArray(parsed)) return parsed;
        } catch {
            continue;
        }
    }
    return [];
}

function readStoredObject(key) {
    const sources = [window.localStorage, window.sessionStorage];
    for (const storage of sources) {
        try {
            const raw = storage.getItem(key);
            if (!raw) continue;
            const parsed = JSON.parse(raw);
            if (parsed && typeof parsed === 'object' && !Array.isArray(parsed)) {
                return parsed;
            }
        } catch {
            continue;
        }
    }
    return {};
}

function writeStoredArray(key, values) {
    const payload = JSON.stringify(values);
    try {
        window.localStorage.setItem(key, payload);
    } catch {
        // Keep going: session storage is an acceptable fallback for this UI state.
    }
    try {
        window.sessionStorage.setItem(key, payload);
    } catch {
        // Ignore storage failures in private or restricted browsing modes.
    }
}

function writeStoredObject(key, value) {
    const payload = JSON.stringify(value || {});
    try {
        window.localStorage.setItem(key, payload);
    } catch {
        // Keep going: session storage is an acceptable fallback for this UI state.
    }
    try {
        window.sessionStorage.setItem(key, payload);
    } catch {
        // Ignore storage failures in private or restricted browsing modes.
    }
}

function readStoredFlag(key, fallback = true) {
    const sources = [window.localStorage, window.sessionStorage];
    for (const storage of sources) {
        try {
            const raw = storage.getItem(key);
            if (raw === '1') return true;
            if (raw === '0') return false;
        } catch {
            continue;
        }
    }
    return fallback;
}

function writeStoredFlag(key, enabled) {
    const value = enabled ? '1' : '0';
    try {
        window.localStorage.setItem(key, value);
    } catch {
        // Keep going: session storage is an acceptable fallback for this UI state.
    }
    try {
        window.sessionStorage.setItem(key, value);
    } catch {
        // Ignore storage failures in private or restricted browsing modes.
    }
}

function isRevisitMarkersEnabled() {
    return readStoredFlag(SHOW_REVISIT_MARKERS_KEY, true);
}

function setRevisitMarkersEnabled(enabled) {
    writeStoredFlag(SHOW_REVISIT_MARKERS_KEY, Boolean(enabled));
}

function updateRevisitMarkerToggleLabel(enabled) {
    const status = document.getElementById('revisit-marker-toggle-status');
    if (!status) return;
    status.textContent = enabled ? 'On' : 'Off';
}

function initializeRevisitMarkerToggle() {
    const toggle = document.getElementById('revisit-marker-toggle');
    if (!toggle) return;

    const enabled = isRevisitMarkersEnabled();
    toggle.checked = enabled;
    updateRevisitMarkerToggleLabel(enabled);

    toggle.addEventListener('change', (event) => {
        const nextEnabled = Boolean(event.target && event.target.checked);
        setRevisitMarkersEnabled(nextEnabled);
        updateRevisitMarkerToggleLabel(nextEnabled);

        if (latestRadarStocks.length) {
            renderMarketRadar(latestRadarStocks);
        }
        const relatedContainer = document.getElementById('related-stocks-data');
        if (relatedContainer && latestRelatedData) {
            renderRelatedStocks(latestRelatedData, relatedContainer);
        }
    });
}

function getLastViewSnapshots() {
    return readStoredObject(LAST_VIEW_SNAPSHOTS_KEY);
}

function getLastViewSnapshot(ticker) {
    if (!ticker) return null;
    const snapshots = getLastViewSnapshots();
    const key = normalizeCompareTicker(ticker);
    const value = snapshots[key];
    if (!value || typeof value !== 'object') return null;
    const price = Number(value.price || 0);
    const updatedAt = Number(value.updatedAt || 0);
    if (!price || !updatedAt) return null;
    return { price, updatedAt };
}

function formatElapsedSince(timestampMs) {
    const parsed = Number(timestampMs);
    if (!timestampMs || !Number.isFinite(parsed)) return 'recently';
    const diffMs = Math.max(0, Date.now() - parsed);
    const minute = 60 * 1000;
    const hour = 60 * minute;
    const day = 24 * hour;
    if (diffMs < hour) {
        const mins = Math.max(1, Math.round(diffMs / minute));
        return `${mins}m ago`;
    }
    if (diffMs < day) {
        const hours = Math.max(1, Math.round(diffMs / hour));
        return `${hours}h ago`;
    }
    const days = Math.max(1, Math.round(diffMs / day));
    return `${days}d ago`;
}

function formatSnapshotTimestamp(timestampMs) {
    if (!timestampMs) return 'unknown time';
    const parsed = Number(timestampMs);
    if (!Number.isFinite(parsed)) return 'unknown time';
    const date = new Date(parsed);
    if (Number.isNaN(date.getTime())) return 'unknown time';
    try {
        return date.toLocaleString();
    } catch {
        return 'unknown time';
    }
}

function persistLastViewSnapshot(ticker, currentPrice) {
    const normalized = normalizeCompareTicker(ticker);
    const snapshots = getLastViewSnapshots();
    snapshots[normalized] = {
        price: Number(currentPrice),
        updatedAt: Date.now()
    };
    writeStoredObject(LAST_VIEW_SNAPSHOTS_KEY, snapshots);
}

function renderSinceLastViewBadge(ticker, currentPrice, viewToken) {
    const badge = document.getElementById('since-last-view');
    if (!badge) return;
    if (!ticker || !currentPrice || isNaN(currentPrice)) {
        badge.innerHTML = '';
        return;
    }

    if (viewToken && persistedSnapshotToken === viewToken) {
        return;
    }

    const previous = getLastViewSnapshot(ticker);
    const firstViewTooltip = 'Saved in your browser for this ticker after this view.';
    if (!previous) {
        badge.innerHTML = `<span class="since-last-view-badge since-last-view-new" title="${escapeHtml(firstViewTooltip)}">First tracked view</span>`;
    } else {
        const deltaPct = ((Number(currentPrice) - previous.price) / previous.price) * 100;
        const direction = deltaPct >= 0 ? '▲' : '▼';
        const cls = deltaPct >= 0 ? 'since-last-view-up' : 'since-last-view-down';
        const tooltip = `Compared against your previous viewed price of ${formatCurrency(previous.price)} from ${formatSnapshotTimestamp(previous.updatedAt)}.`;
        badge.innerHTML = `
            <span class="since-last-view-badge ${cls}" title="${escapeHtml(tooltip)}">
                ${direction} ${Math.abs(deltaPct).toFixed(2)}% since last view · ${formatElapsedSince(previous.updatedAt)}
            </span>
        `;
    }

    persistLastViewSnapshot(ticker, currentPrice);
    if (viewToken) persistedSnapshotToken = viewToken;
}

function renderSeenMarker(ticker) {
    if (!isRevisitMarkersEnabled()) return '';
    const snapshot = getLastViewSnapshot(ticker);
    if (!snapshot) return '';
    return `<span class="seen-marker">↺ Seen ${escapeHtml(formatElapsedSince(snapshot.updatedAt))}</span>`;
}

function pushRecentTicker(ticker) {
    if (!ticker) return;
    const normalized = ticker.toUpperCase();
    const recent = readStoredArray(RECENT_TICKERS_KEY).filter((item) => item !== normalized);
    recent.unshift(normalized);
    writeStoredArray(RECENT_TICKERS_KEY, recent.slice(0, 10));
}

// DOM Elements
const unifiedPage = document.getElementById('unified-page');
const resultsPage = document.getElementById('results-page');
const searchForm = document.getElementById('search-form');
const searchFormCompact = document.getElementById('search-form-compact');
const tickerInput = document.getElementById('ticker-input');
const tickerInputCompact = document.getElementById('ticker-input-compact');
const backButton = document.getElementById('back-button');
const errorMessage = document.getElementById('error-message');
const stocksGrid = document.getElementById('stocks-grid');
const loadingSpinner = document.getElementById('loading-spinner');
const loadingTicker = document.getElementById('loading-ticker');
const resultsContainer = document.getElementById('results-container');

// Event Listeners
searchForm.addEventListener('submit', handleSearch);
searchFormCompact.addEventListener('submit', handleSearch);
if (backButton) {
    backButton.addEventListener('click', () => {
        window.history.pushState({ page: 'landing' }, 'OOBIR', 'index.html');
        showLandingPage();
    });
}

// Export PDF button (may be absent on landing page)
const exportPdfButton = document.getElementById('export-pdf-button');
if (exportPdfButton) {
    exportPdfButton.addEventListener('click', (e) => {
        e.stopPropagation();
        exportResultsToPdf();
    });
}

// Technical Indicator Calculations
function calculateSMA(prices, period) {
    const result = new Array(prices.length).fill(null);
    for (let i = period - 1; i < prices.length; i++) {
        let sum = 0;
        for (let j = 0; j < period; j++) {
            sum += prices[i - j].Close;
        }
        result[i] = sum / period;
    }
    return result;
}

function calculateBollingerBands(prices, period, stdDevMultiplier) {
    const sma = calculateSMA(prices, period);
    const upper = new Array(prices.length).fill(null);
    const lower = new Array(prices.length).fill(null);
    const middle = sma;

    for (let i = period - 1; i < prices.length; i++) {
        if (sma[i] === null) continue;

        let sum = 0;
        for (let j = 0; j < period; j++) {
            sum += Math.pow(prices[i - j].Close - sma[i], 2);
        }
        const stdDev = Math.sqrt(sum / period);
        upper[i] = sma[i] + (stdDev * stdDevMultiplier);
        lower[i] = sma[i] - (stdDev * stdDevMultiplier);
    }

    return { upper, lower, middle };
}

// Technical indicators
function calculateRSI(prices, period = 14) {
    const rsi = new Array(prices.length).fill(null);
    for (let i = period; i < prices.length; i++) {
        let gains = 0;
        let losses = 0;
        for (let j = i - period + 1; j <= i; j++) {
            const change = prices[j].Close - prices[j - 1].Close;
            if (change > 0) gains += change;
            else losses += Math.abs(change);
        }
        const avgGain = gains / period;
        const avgLoss = losses / period;
        if (avgLoss === 0) {
            rsi[i] = 100;
        } else {
            const rs = avgGain / avgLoss;
            rsi[i] = 100 - (100 / (1 + rs));
        }
    }
    return rsi;
}

function calculateEMA(values, period) {
    const ema = new Array(values.length).fill(null);
    const multiplier = 2 / (period + 1);
    for (let i = 0; i < values.length; i++) {
        if (values[i] === null || values[i] === undefined) {
            ema[i] = null;
            continue;
        }
        if (i === 0 || ema[i - 1] === null) {
            ema[i] = values[i];
        } else {
            ema[i] = (values[i] - ema[i - 1]) * multiplier + ema[i - 1];
        }
    }
    return ema;
}

function calculateMACD(prices, fast = 12, slow = 26, signal = 9) {
    const closes = prices.map(p => p.Close);
    const emaFast = calculateEMA(closes, fast);
    const emaSlow = calculateEMA(closes, slow);
    const macdLine = emaFast.map((val, idx) => {
        if (val === null || emaSlow[idx] === null) return null;
        return val - emaSlow[idx];
    });
    const signalLine = calculateEMA(macdLine, signal);
    const histogram = macdLine.map((val, idx) => {
        if (val === null || signalLine[idx] === null) return null;
        return val - signalLine[idx];
    });
    return { macdLine, signalLine, histogram };
}

function calculateStochastic(prices, period = 14) {
    const stoch = new Array(prices.length).fill(null);
    for (let i = period - 1; i < prices.length; i++) {
        const window = prices.slice(i - period + 1, i + 1);
        const high = Math.max(...window.map(p => p.High));
        const low = Math.min(...window.map(p => p.Low));
        const close = prices[i].Close;
        stoch[i] = ((close - low) / Math.max(high - low, 1e-9)) * 100;
    }
    return stoch;
}

function calculateADX(prices, period = 14) {
    const tr = [];
    const plusDM = [];
    const minusDM = [];
    for (let i = 1; i < prices.length; i++) {
        const highDiff = prices[i].High - prices[i - 1].High;
        const lowDiff = prices[i - 1].Low - prices[i].Low;
        plusDM.push(highDiff > lowDiff && highDiff > 0 ? highDiff : 0);
        minusDM.push(lowDiff > highDiff && lowDiff > 0 ? lowDiff : 0);
        tr.push(Math.max(
            prices[i].High - prices[i].Low,
            Math.abs(prices[i].High - prices[i - 1].Close),
            Math.abs(prices[i].Low - prices[i - 1].Close)
        ));
    }
    const atr = calculateEMA(tr, period).map(v => v === null ? null : v);
    const plusDI = atr.map((v, idx) => v ? (calculateEMA(plusDM, period)[idx] / v) * 100 : null);
    const minusDI = atr.map((v, idx) => v ? (calculateEMA(minusDM, period)[idx] / v) * 100 : null);
    const dx = plusDI.map((p, idx) => {
        if (p === null || minusDI[idx] === null) return null;
        return Math.abs(p - minusDI[idx]) / Math.max(p + minusDI[idx], 1e-9) * 100;
    });
    return calculateEMA(dx, period);
}

// Handle search submission
function handleSearch(e) {
    e.preventDefault();
    const ticker = (e.target === searchForm ? tickerInput : tickerInputCompact).value.trim().toUpperCase();

    if (!ticker) {
        showError('Please enter a stock ticker');
        return;
    }

    if (!( /^[A-Z0-9\-\^=]{1,10}$/.test(ticker) )) {
        showError('Please enter a valid stock ticker (1-10 characters, letters, numbers, -, ^, =)');
        return;
    }

    hideError();
    currentTicker = ticker;
    loadStockData(ticker);
}

// Show landing page
function showLandingPage() {
    unifiedPage.classList.remove('hidden');
    resultsPage.classList.add('hidden');
    tickerInput.value = '';
    tickerInput.focus();
    loadAllStocks();
}

// Show results page
function showResultsPage() {
    unifiedPage.classList.add('hidden');
    resultsPage.classList.remove('hidden');
    loadingSpinner.classList.remove('hidden');
    resultsContainer.classList.add('hidden');
}

function getVisitedTickers() {
    return readStoredArray(VISITED_TICKERS_KEY);
}

function markTickerVisited(ticker) {
    if (!ticker) return;
    const normalized = ticker.toUpperCase();
    const visited = getVisitedTickers().filter((item) => item !== normalized);
    visited.unshift(normalized);
    writeStoredArray(VISITED_TICKERS_KEY, visited.slice(0, 40));
    pushRecentTicker(normalized);
}

function getCompareTickers() {
    return readStoredArray(COMPARE_TICKERS_KEY);
}

function buildPortfolioContext(ticker) {
    const active = normalizeCompareTicker(ticker);
    return getCompareTickers()
        .map((item) => normalizeCompareTicker(item))
        .filter(Boolean)
        .filter((item) => item !== active)
        .filter((item, index, array) => array.indexOf(item) === index)
        .slice(0, 8);
}

function saveCompareTickers(tickers) {
    writeStoredArray(COMPARE_TICKERS_KEY, tickers.slice(0, 3));
}

function normalizeCompareSetName(value) {
    return String(value || '').trim().replace(/\s+/g, ' ').slice(0, 36);
}

function getCompareSets() {
    return readStoredArray(COMPARE_SETS_KEY)
        .filter((item) => item && typeof item === 'object' && item.name && Array.isArray(item.tickers))
        .map((item) => ({
            name: normalizeCompareSetName(item.name),
            tickers: item.tickers
                .map((ticker) => normalizeCompareTicker(ticker))
                .filter(Boolean)
                .filter((ticker, index, array) => array.indexOf(ticker) === index)
                .slice(0, 4),
            updatedAt: Number(item.updatedAt || 0)
        }))
        .filter((item) => item.name && item.tickers.length >= 2)
        .sort((a, b) => (b.updatedAt || 0) - (a.updatedAt || 0));
}

function saveCompareSets(sets) {
    writeStoredArray(COMPARE_SETS_KEY, sets.slice(0, 12));
}

function saveCurrentCompareSet(name, tickers) {
    const normalizedName = normalizeCompareSetName(name);
    const normalizedTickers = (tickers || [])
        .map((ticker) => normalizeCompareTicker(ticker))
        .filter(Boolean)
        .filter((ticker, index, array) => array.indexOf(ticker) === index)
        .slice(0, 4);

    if (!normalizedName || normalizedTickers.length < 2) return false;

    const sets = getCompareSets().filter((item) => item.name.toLowerCase() !== normalizedName.toLowerCase());
    sets.unshift({
        name: normalizedName,
        tickers: normalizedTickers,
        updatedAt: Date.now()
    });
    saveCompareSets(sets);
    return true;
}

function deleteCompareSet(name) {
    const normalizedName = normalizeCompareSetName(name);
    if (!normalizedName) return;
    const sets = getCompareSets().filter((item) => item.name.toLowerCase() !== normalizedName.toLowerCase());
    saveCompareSets(sets);
}

function applyCompareSet(name, activeTicker) {
    const normalizedName = normalizeCompareSetName(name);
    const set = getCompareSets().find((item) => item.name === normalizedName || item.name.toLowerCase() === normalizedName.toLowerCase());
    if (!set) return;

    const active = normalizeCompareTicker(activeTicker);
    const picks = set.tickers
        .filter((ticker) => ticker !== active)
        .slice(0, 3);

    saveCompareTickers(picks);
    renderComparePanel(activeTicker);
}

function renderCompareSetsMarkup() {
    const sets = getCompareSets();
    if (!sets.length) {
        return '<div class="compare-sets-empty">No saved compare sets yet.</div>';
    }

    return sets.map((set) => `
        <div class="compare-set-row">
            <button type="button" class="compare-set-load" data-compare-set-load="${escapeHtml(set.name)}" title="Load ${escapeHtml(set.name)}">
                ${escapeHtml(set.name)}
                <span class="compare-set-tickers">${escapeHtml(set.tickers.join(' · '))}</span>
            </button>
            <button type="button" class="compare-set-delete" data-compare-set-delete="${escapeHtml(set.name)}" title="Delete ${escapeHtml(set.name)}">✕</button>
        </div>
    `).join('');
}

function wireCompareSetActions(panel, activeTicker) {
    panel.querySelectorAll('[data-compare-set-load]').forEach((node) => {
        node.addEventListener('click', (event) => {
            const name = event.currentTarget.getAttribute('data-compare-set-load');
            if (!name) return;
            applyCompareSet(name, activeTicker);
        });
    });

    panel.querySelectorAll('[data-compare-set-delete]').forEach((node) => {
        node.addEventListener('click', (event) => {
            event.preventDefault();
            event.stopPropagation();
            const name = event.currentTarget.getAttribute('data-compare-set-delete');
            if (!name) return;
            deleteCompareSet(name);
            renderComparePanel(activeTicker);
        });
    });
}

function normalizeCompareTicker(ticker) {
    return (ticker || '').trim().toUpperCase();
}

function addTickerToCompare(ticker) {
    const normalized = normalizeCompareTicker(ticker);
    if (!normalized || normalized === normalizeCompareTicker(currentTicker)) return;

    const nextTickers = getCompareTickers().filter((item) => item !== normalized);
    nextTickers.unshift(normalized);
    saveCompareTickers(nextTickers);
    renderComparePanel(currentTicker);
}

function removeTickerFromCompare(ticker) {
    const normalized = normalizeCompareTicker(ticker);
    const nextTickers = getCompareTickers().filter((item) => item !== normalized);
    saveCompareTickers(nextTickers);
    renderComparePanel(currentTicker);
}

function clearCompareTickers() {
    saveCompareTickers([]);
    renderComparePanel(currentTicker);
}

async function fetchCompareRecord(ticker) {
    const normalized = normalizeCompareTicker(ticker);
    if (!normalized) return null;

    if (normalized === normalizeCompareTicker(currentTicker) && fundamentalsData && Object.keys(fundamentalsData).length > 0) {
        return fundamentalsData;
    }

    if (compareDataCache[normalized]) {
        return compareDataCache[normalized];
    }

    try {
        const response = await fetch(`${API_BASE_URL}/api/fundamentals/${encodeURIComponent(normalized)}`);
        if (!response.ok) return null;
        const data = await response.json();
        compareDataCache[normalized] = data;
        return data;
    } catch {
        return null;
    }
}

function extractPriceSeries(data) {
    const raw = Array.isArray(data) ? data : data?.data || data?.prices || data?.history || [];
    return raw
        .map((entry) => {
            if (typeof entry === 'number') return entry;
            if (!entry || typeof entry !== 'object') return null;
            return Number(entry.Close || entry.close || entry.price || entry.value || 0);
        })
        .filter((value) => value && !isNaN(value))
        .slice(-30);
}

async function fetchPriceHistorySeries(ticker) {
    const normalized = normalizeCompareTicker(ticker);
    if (!normalized) return [];

    if (normalized === normalizeCompareTicker(currentTicker) && window.lastPriceData) {
        return extractPriceSeries(window.lastPriceData);
    }

    if (priceHistoryCache[normalized]) {
        return priceHistoryCache[normalized];
    }

    try {
        const response = await fetch(`${API_BASE_URL}/api/price-history/${encodeURIComponent(normalized)}`);
        if (!response.ok) return [];
        const data = await response.json();
        const series = extractPriceSeries(data);
        priceHistoryCache[normalized] = series;
        return series;
    } catch {
        return [];
    }
}

function buildSparklineSvg(series) {
    if (!Array.isArray(series) || series.length < 2) {
        return '<div class="mini-sparkline-empty">No trend</div>';
    }

    const width = 120;
    const height = 32;
    const min = Math.min(...series);
    const max = Math.max(...series);
    const range = max - min || 1;
    const points = series.map((value, index) => {
        const x = (index / Math.max(series.length - 1, 1)) * (width - 4) + 2;
        const y = height - 2 - (((value - min) / range) * (height - 6));
        return `${x.toFixed(1)},${y.toFixed(1)}`;
    }).join(' ');
    const positive = series[series.length - 1] >= series[0];
    const stroke = positive ? '#16a34a' : '#dc2626';
    const fill = positive ? 'rgba(22, 163, 74, 0.12)' : 'rgba(220, 38, 38, 0.12)';
    const areaPoints = `2,30 ${points} 118,30`;

    return `
        <svg class="mini-sparkline-svg" viewBox="0 0 120 32" preserveAspectRatio="none" aria-hidden="true">
            <polyline class="mini-sparkline-area" points="${areaPoints}" fill="${fill}" stroke="none"></polyline>
            <polyline class="mini-sparkline-line" points="${points}" fill="none" stroke="${stroke}" stroke-width="2.4" stroke-linecap="round" stroke-linejoin="round"></polyline>
        </svg>
    `;
}

async function populateSparklineNode(node) {
    if (!node) return;
    const ticker = node.getAttribute('data-sparkline-ticker');
    if (!ticker) return;
    node.innerHTML = '<div class="mini-sparkline-empty">Loading trend...</div>';
    const series = await fetchPriceHistorySeries(ticker);
    if (!node.isConnected) return;
    node.innerHTML = buildSparklineSvg(series);
}

function populateSparklineNodes(root) {
    if (!root) return;
    root.querySelectorAll('[data-sparkline-ticker]').forEach((node) => {
        populateSparklineNode(node);
    });
}

function buildRadarSnapshot(stock) {
    const currentPrice = Number(stock.currentPrice || stock.current_price || stock.regularMarketPrice || 0);
    const previousClose = Number(stock.regularMarketPreviousClose || stock.previousClose || stock.previous_close || 0);
    const changePct = previousClose > 0 ? ((currentPrice - previousClose) / previousClose) * 100 : 0;
    const volume = Number(stock.volume || stock.averageVolume || stock.average_volume || 0);
    const dividendYield = Number(stock.dividendYield || stock.dividend_yield || 0);

    return {
        ticker: (stock.ticker || '').toUpperCase(),
        name: stock.shortName || stock.companyName || stock.longName || stock.ticker || '',
        price: currentPrice,
        changePct,
        volume,
        dividendYield
    };
}

function radarReason(groupKey, item, rank) {
    if (groupKey === 'moves') {
        return `${Math.abs(item.changePct).toFixed(2)}% move today, rank #${rank} by absolute move in this screen.`;
    }
    if (groupKey === 'volume') {
        return `${formatLargeNumber(item.volume)} traded, rank #${rank} by activity in this screen.`;
    }
    if (groupKey === 'dividend') {
        return `${formatPercent(item.dividendYield)} yield, rank #${rank} among dividend-paying names here.`;
    }
    return 'Flagged by current radar rules.';
}

function renderMarketRadar(stocks) {
    const radarGrid = document.getElementById('market-radar-grid');
    if (!radarGrid) return;

    latestRadarStocks = Array.isArray(stocks) ? stocks : [];

    const snapshots = (stocks || []).map(buildRadarSnapshot).filter((item) => item.ticker && item.price > 0);
    if (!snapshots.length) {
        radarGrid.innerHTML = '<div class="market-radar-empty">Market radar is warming up. Try again in a moment.</div>';
        return;
    }

    const groups = [
        {
            key: 'moves',
            title: 'Biggest Moves',
            copy: 'Names with the sharpest day moves in the current screen.',
            items: [...snapshots].sort((a, b) => Math.abs(b.changePct) - Math.abs(a.changePct)).slice(0, 3),
            metric: (item) => `${item.changePct >= 0 ? '▲' : '▼'} ${Math.abs(item.changePct).toFixed(2)}%`
        },
        {
            key: 'volume',
            title: 'Volume Radar',
            copy: 'Heaviest trading activity from the names already on the page.',
            items: [...snapshots].sort((a, b) => b.volume - a.volume).slice(0, 3),
            metric: (item) => formatLargeNumber(item.volume)
        },
        {
            key: 'dividend',
            title: 'Dividend Radar',
            copy: 'Highest-yield names worth checking for income ideas.',
            items: [...snapshots].filter((item) => item.dividendYield > 0).sort((a, b) => b.dividendYield - a.dividendYield).slice(0, 3),
            metric: (item) => formatPercent(item.dividendYield)
        }
    ];

    radarGrid.innerHTML = groups.map((group) => `
        <section class="market-radar-card">
            <div class="market-radar-card-head">
                <div>
                    <h3>${group.title}</h3>
                    <p>${group.copy}</p>
                </div>
            </div>
            <div class="market-radar-list">
                ${group.items.length ? group.items.map((item, index) => `
                    <button type="button" class="market-radar-item${item.changePct > 0 ? ' gainer' : item.changePct < 0 ? ' loser' : ' highlight'}" data-ticker="${escapeHtml(item.ticker)}">
                        <div class="market-radar-item-main">
                            <div>
                                <div class="market-radar-item-ticker">${escapeHtml(item.ticker)}</div>
                                <div class="market-radar-item-name">${escapeHtml(item.name)}</div>
                                ${renderSeenMarker(item.ticker)}
                            </div>
                            <div class="market-radar-item-metric">${escapeHtml(group.metric(item))}</div>
                        </div>
                        <div class="market-radar-item-why">Why: ${escapeHtml(radarReason(group.key, item, index + 1))}</div>
                        <div class="market-radar-item-sub">
                            <span>${formatCurrency(item.price)}</span>
                            <div class="mini-sparkline" data-sparkline-ticker="${escapeHtml(item.ticker)}"></div>
                        </div>
                    </button>
                `).join('') : '<div class="market-radar-empty">No names match this radar yet.</div>'}
            </div>
        </section>
    `).join('');

    radarGrid.querySelectorAll('.market-radar-item[data-ticker]').forEach((node) => {
        node.addEventListener('click', () => {
            const ticker = node.getAttribute('data-ticker');
            if (!ticker) return;
            hideError();
            currentTicker = ticker;
            tickerInput.value = ticker;
            loadStockData(ticker);
        });
    });

    populateSparklineNodes(radarGrid);
}

function buildCompareRows(data) {
    const currentPrice = Number(data.currentPrice || data.current_price || data.regularMarketPrice || data.price || 0);
    const previousClose = Number(data.previousClose || data.previous_close || data.regularMarketPreviousClose || data.previous_close_price || 0);
    const changePct = data.changePercent || data.change_pct || data.percentChange || data.percent_change || (
        previousClose > 0 && currentPrice > 0 ? ((currentPrice - previousClose) / previousClose) * 100 : null
    );

    return {
        price: currentPrice,
        changePct,
        marketCap: data.marketCap || data.market_cap,
        peRatio: data.trailingPE || data.trailing_pe || data.forwardPE || data.forward_pe,
        dividendYield: data.dividendYield || data.dividend_yield,
        sector: data.sector || data.Sector,
        industry: data.industry || data.Industry,
        range: {
            low: data.fiftyTwoWeekLow || data.fifty_two_week_low,
            high: data.fiftyTwoWeekHigh || data.fifty_two_week_high
        }
    };
}

async function renderComparePanel(activeTicker) {
    const panel = document.getElementById('compare-panel');
    if (!panel) return;

    const nonce = ++compareRenderNonce;
    const selectedTickers = getCompareTickers()
        .filter((item) => item !== normalizeCompareTicker(activeTicker));
    const compareTickers = [normalizeCompareTicker(activeTicker), ...selectedTickers]
        .filter(Boolean)
        .filter((item, index, array) => array.indexOf(item) === index)
        .slice(0, 4);

    const recentSuggestions = getRecentTickers(6)
        .filter((item) => item !== normalizeCompareTicker(activeTicker))
        .filter((item) => !compareTickers.includes(item))
        .slice(0, 4);

    if (compareTickers.length < 2) {
        panel.innerHTML = `
            <div class="compare-panel-head">
                <div>
                    <div class="compare-panel-label">Compare mode</div>
                    <div class="compare-panel-copy">Current stock is pinned automatically. Add one more ticker to compare side by side.</div>
                </div>
                <button type="button" class="compare-panel-clear" id="compare-clear-button" ${selectedTickers.length ? '' : 'disabled'}>Clear</button>
            </div>
            <div class="compare-panel-body">
                <div class="compare-panel-empty">Pick a related or recent ticker to start a comparison.</div>
                <div class="compare-panel-suggestions">
                    ${recentSuggestions.length ? recentSuggestions.map((item) => `
                        <button type="button" class="compare-chip" data-compare-add="${escapeHtml(item)}">+ ${escapeHtml(item)}</button>
                    `).join('') : '<span class="compare-panel-empty-hint">Browse a few stocks to unlock comparison suggestions.</span>'}
                </div>
                <div class="compare-sets-block">
                    <div class="compare-sets-title">Saved sets</div>
                    <div class="compare-sets-list">
                        ${renderCompareSetsMarkup()}
                    </div>
                </div>
            </div>
        `;

        const clearButton = document.getElementById('compare-clear-button');
        if (clearButton) {
            clearButton.addEventListener('click', clearCompareTickers);
        }
        panel.querySelectorAll('[data-compare-add]').forEach((node) => {
            node.addEventListener('click', (event) => {
                const ticker = event.currentTarget.getAttribute('data-compare-add');
                addTickerToCompare(ticker);
            });
        });
        wireCompareSetActions(panel, activeTicker);
        return;
    }

    panel.innerHTML = `
        <div class="compare-panel-head">
            <div>
                <div class="compare-panel-label">Compare mode</div>
                <div class="compare-panel-copy">Current stock is pinned. Compare up to three extras side by side.</div>
            </div>
            <button type="button" class="compare-panel-clear" id="compare-clear-button">Clear</button>
        </div>
        <div class="compare-panel-body">
            <div class="compare-panel-tray" id="compare-tray"></div>
            <div class="compare-set-save-row">
                <input type="text" id="compare-set-name" class="compare-set-name-input" placeholder="Save as set name (e.g., AI Leaders)" maxlength="36">
                <button type="button" class="compare-panel-clear" id="compare-save-button">Save set</button>
            </div>
            <div class="compare-sets-block">
                <div class="compare-sets-title">Saved sets</div>
                <div class="compare-sets-list">
                    ${renderCompareSetsMarkup()}
                </div>
            </div>
            <div class="compare-table-wrap" id="compare-table-wrap">
                <div class="loading-placeholder">Loading comparison...</div>
            </div>
        </div>
    `;

    const tray = document.getElementById('compare-tray');
    if (tray) {
        tray.innerHTML = compareTickers.map((ticker) => {
            const activeClass = ticker === normalizeCompareTicker(activeTicker) ? 'compare-chip compare-chip-active' : 'compare-chip';
            const label = ticker === normalizeCompareTicker(activeTicker) ? `${escapeHtml(ticker)} (current)` : escapeHtml(ticker);
            return `<button type="button" class="${activeClass}" data-compare-remove="${escapeHtml(ticker)}">${label} ×</button>`;
        }).join('');
    }

    panel.querySelectorAll('[data-compare-remove]').forEach((node) => {
        node.addEventListener('click', (event) => {
            const ticker = event.currentTarget.getAttribute('data-compare-remove');
            if (!ticker) return;
            if (normalizeCompareTicker(ticker) === normalizeCompareTicker(activeTicker)) return;
            removeTickerFromCompare(ticker);
        });
    });

    const clearButton = document.getElementById('compare-clear-button');
    if (clearButton) {
        clearButton.addEventListener('click', clearCompareTickers);
    }

    const saveButton = document.getElementById('compare-save-button');
    const saveInput = document.getElementById('compare-set-name');
    if (saveButton && saveInput) {
        const attemptSave = () => {
            const ok = saveCurrentCompareSet(saveInput.value, compareTickers);
            if (!ok) {
                saveInput.value = '';
                saveInput.placeholder = 'Name required (2+ tickers)';
                return;
            }
            renderComparePanel(activeTicker);
        };
        saveButton.addEventListener('click', attemptSave);
        saveInput.addEventListener('keydown', (event) => {
            if (event.key === 'Enter') {
                event.preventDefault();
                attemptSave();
            }
        });
    }

    wireCompareSetActions(panel, activeTicker);

    const records = await Promise.all(compareTickers.map(fetchCompareRecord));
    const histories = await Promise.all(compareTickers.map(fetchPriceHistorySeries));
    if (nonce !== compareRenderNonce) return;

    const validRecords = compareTickers
        .map((ticker, index) => ({ ticker, data: records[index], history: histories[index] }))
        .filter((item) => item.data);

    const wrap = document.getElementById('compare-table-wrap');
    if (!wrap) return;
    if (validRecords.length < 2) {
        wrap.innerHTML = '<div class="compare-panel-empty">Waiting for comparison data.</div>';
        return;
    }

    const rows = [
        { label: 'Trend', html: true, value: (item) => `<div class="mini-sparkline compare-sparkline">${buildSparklineSvg(item.history)}</div>` },
        { label: 'Price', value: (item) => formatCurrency(item.metrics.price) },
        { label: 'Day change', value: (item) => item.metrics.changePct === null || item.metrics.changePct === undefined || isNaN(item.metrics.changePct) ? 'N/A' : `${Number(item.metrics.changePct).toFixed(2)}%` },
        { label: 'Market cap', value: (item) => formatLargeNumber(item.metrics.marketCap) },
        { label: 'P/E', value: (item) => formatNumber(item.metrics.peRatio) },
        { label: 'Dividend', value: (item) => formatPercent(item.metrics.dividendYield) },
        { label: '52 week range', value: (item) => {
            const low = item.metrics.range.low;
            const high = item.metrics.range.high;
            if (low === null || low === undefined || high === null || high === undefined) return 'N/A';
            return `${formatCurrency(low)} - ${formatCurrency(high)}`;
        } },
        { label: 'Sector', value: (item) => item.metrics.sector || 'N/A' },
        { label: 'Industry', value: (item) => item.metrics.industry || 'N/A' }
    ];

    const prepared = validRecords.map((item) => ({
        ticker: item.ticker,
        history: item.history,
        metrics: buildCompareRows(item.data)
    }));

    let html = '<table class="compare-table"><thead><tr><th>Metric</th>';
    html += prepared.map((item) => `<th>${escapeHtml(item.ticker)}</th>`).join('');
    html += '</tr></thead><tbody>';
    rows.forEach((row) => {
        html += `<tr><td class="compare-row-label">${row.label}</td>`;
        prepared.forEach((item) => {
            const value = row.value(item);
            html += row.html ? `<td>${value}</td>` : `<td>${escapeHtml(String(value))}</td>`;
        });
        html += '</tr>';
    });
    html += '</tbody></table>';
    wrap.innerHTML = html;
}

function getRecentTickers(limit = 5) {
    return getVisitedTickers().slice(0, limit);
}

function renderExplorationRail(ticker) {
    const rail = document.getElementById('exploration-rail');
    if (!rail) return;

    const recentTickers = getRecentTickers(6).filter((item) => item !== ticker);
    const previousTicker = recentTickers[0] || '';
    const quickPicks = recentTickers.slice(1, 5);

    rail.innerHTML = `
        <div class="exploration-rail-head">
            <div>
                <div class="exploration-rail-label">Continue exploring</div>
                <div class="exploration-rail-copy">Step back, jump to a recent ticker, or move into related stocks.</div>
            </div>
            <a class="exploration-rail-link" href="#section-related-stocks">See related stocks</a>
        </div>
        <div class="exploration-rail-actions">
            ${previousTicker ? `
                <button type="button" class="exploration-chip exploration-chip-primary" data-ticker="${escapeHtml(previousTicker)}">
                    ← Back to ${escapeHtml(previousTicker)}
                </button>
            ` : '<span class="exploration-chip exploration-chip-muted">Explore a related stock to build your path</span>'}
            ${quickPicks.map((item) => `
                <button type="button" class="exploration-chip" data-ticker="${escapeHtml(item)}">
                    ${escapeHtml(item)}
                </button>
            `).join('')}
        </div>
    `;

    rail.querySelectorAll('[data-ticker]').forEach((node) => {
        node.addEventListener('click', (event) => {
            const nextTicker = event.currentTarget.getAttribute('data-ticker');
            if (!nextTicker || nextTicker === ticker) return;
            hideError();
            currentTicker = nextTicker;
            tickerInput.value = nextTicker;
            tickerInputCompact.value = nextTicker;
            loadStockData(nextTicker, true);
        });
    });
}

function initializeResultsSectionNav() {
    const chips = Array.from(document.querySelectorAll('.section-chip[data-target]'));
    if (!chips.length) return;

    const setActiveChip = (targetId) => {
        chips.forEach((chip) => {
            const isActive = chip.getAttribute('data-target') === targetId;
            chip.classList.toggle('active', isActive);
        });
    };

    chips.forEach((chip) => {
        chip.addEventListener('click', () => {
            const targetId = chip.getAttribute('data-target');
            if (!targetId) return;
            triggerDeferredSectionLoader(targetId);
            const target = document.getElementById(targetId);
            if (!target) return;
            const scroller = document.scrollingElement || document.documentElement || document.body;
            const top = target.getBoundingClientRect().top + window.scrollY - 120;
            scroller.scrollTo({ top, behavior: 'auto' });
            setActiveChip(targetId);
        });
    });

    const observer = new IntersectionObserver((entries) => {
        const visible = entries
            .filter((entry) => entry.isIntersecting)
            .sort((a, b) => b.intersectionRatio - a.intersectionRatio);
        if (!visible.length) return;
        const id = visible[0].target.id;
        if (id) setActiveChip(id);
    }, {
        rootMargin: '-35% 0px -50% 0px',
        threshold: [0.2, 0.4, 0.6]
    });

    chips.forEach((chip) => {
        const targetId = chip.getAttribute('data-target');
        if (!targetId) return;
        const target = document.getElementById(targetId);
        if (target) observer.observe(target);
    });
}

// Handle browser back button
window.addEventListener('popstate', (event) => {
    if (event.state && event.state.page === 'results') {
        showResultsPage();
        loadStockData(event.state.ticker);
    } else {
        showLandingPage();
    }
});

// Show/hide error messages
function showError(message) {
    errorMessage.textContent = message;
    errorMessage.classList.add('show');
}

function hideError() {
    errorMessage.classList.remove('show');
}

// Export visible results page to a PDF, omitting empty AI boxes
async function exportResultsToPdf() {
    if (typeof html2canvas === 'undefined' || typeof window.jspdf === 'undefined') {
        alert('Export requires html2canvas and jsPDF. Please ensure they are loaded.');
        return;
    }

    const { jsPDF } = window.jspdf || {};
    if (!jsPDF) {
        alert('jsPDF not available.');
        return;
    }

    const container = document.getElementById('results-container');
    if (!container) {
        alert('Nothing to export. Open a ticker results page first.');
        return;
    }

    // Clone the results container so we can modify it without affecting the live page
    const clone = container.cloneNode(true);

    // Remove any explicit loading placeholders
    clone.querySelectorAll('.loading-placeholder').forEach(n => n.remove());

    // Remove AI boxes (cards) that have no useful content
    const aiIds = ['news-sentiment-data'];
    aiIds.forEach(id => {
        const el = clone.querySelector('#' + id);
        if (!el) return;
        const text = (el.textContent || '').trim();
        const hasLoading = el.querySelector('.loading-placeholder') || ( /loading|analyzing|nothing/i.test(text) );
        if (!text || hasLoading) {
            const card = el.closest('.card');
            if (card && card.parentNode) card.parentNode.removeChild(card);
            else el.parentNode && el.parentNode.removeChild(el);
        }
    });

    // Create a wrapper for rendering (offscreen)
    const wrapper = document.createElement('div');
    wrapper.style.background = '#ffffff';
    wrapper.style.padding = '20px';
    wrapper.style.width = container.offsetWidth + 'px';
    wrapper.style.boxSizing = 'border-box';
    wrapper.style.position = 'absolute';
    wrapper.style.left = '-10000px';
    wrapper.appendChild(clone);
    document.body.appendChild(wrapper);

    try {
        // Use a modest scale and JPEG encoding to reduce output file size
        const canvas = await html2canvas(wrapper, { scale: 1, useCORS: true, backgroundColor: '#ffffff' });
        const JPEG_QUALITY = 0.75;
        const imgData = canvas.toDataURL('image/jpeg', JPEG_QUALITY);
        const pdf = new jsPDF('p', 'mm', 'a4');
        const pageWidth = pdf.internal.pageSize.getWidth();
        const pageHeight = pdf.internal.pageSize.getHeight();

        // Calculate pixel-per-mm to split into pages if needed
        const pxPerMm = canvas.width / pageWidth;
        const pageHeightPx = Math.floor(pageHeight * pxPerMm);

        if (canvas.height <= pageHeightPx) {
            // Single page
            pdf.addImage(imgData, 'JPEG', 0, 0, pageWidth, (canvas.height / pxPerMm));
        } else {
            // Multiple pages: slice canvas by vertical segments
            let remainingHeight = canvas.height;
            let offsetY = 0;
            let pageIndex = 0;
            while (remainingHeight > 0) {
                const sliceHeight = Math.min(pageHeightPx, remainingHeight);
                const pageCanvas = document.createElement('canvas');
                pageCanvas.width = canvas.width;
                pageCanvas.height = sliceHeight;
                const ctx = pageCanvas.getContext('2d');
                ctx.drawImage(canvas, 0, offsetY, canvas.width, sliceHeight, 0, 0, canvas.width, sliceHeight);
                const pageData = pageCanvas.toDataURL('image/jpeg', JPEG_QUALITY);
                const pageImgHeightMm = sliceHeight / pxPerMm;
                if (pageIndex > 0) pdf.addPage();
                pdf.addImage(pageData, 'JPEG', 0, 0, pageWidth, pageImgHeightMm);
                remainingHeight -= sliceHeight;
                offsetY += sliceHeight;
                pageIndex += 1;
            }
        }

        const filename = (currentTicker ? currentTicker.replace(/[^A-Z0-9\-_=]/ig, '_') : 'oobir') + '-report.pdf';
        pdf.save(filename);
    } catch (err) {
        console.error('Export to PDF failed:', err);
        alert('Failed to export PDF. See console for details.');
    } finally {
        // Cleanup
        if (wrapper && wrapper.parentNode) wrapper.parentNode.removeChild(wrapper);
    }
}

// The landing page renders two sections from the same screener response, and
// both need fundamentals for overlapping tickers. Cache the promises so a
// page load hits /api/screen-undervalued once and fetches each ticker once.
// Entries expire so a long-lived tab and later visits see fresh data, and
// failed requests are dropped instead of being cached as a null result.
const LANDING_CACHE_TTL_MS = 5 * 60 * 1000;

let undervaluedStocksPromise = null;
let undervaluedStocksCachedAt = 0;
const landingFundamentalsCache = new Map();

function fetchUndervaluedStocks() {
    const now = Date.now();
    if (!undervaluedStocksPromise || now - undervaluedStocksCachedAt > LANDING_CACHE_TTL_MS) {
        undervaluedStocksCachedAt = now;
        const promise = fetch(`${API_BASE_URL}/api/screen-undervalued`)
            .then((response) => (response.ok ? response.json() : null))
            .catch(() => null)
            .then((data) => {
                if (data === null && undervaluedStocksPromise === promise) {
                    undervaluedStocksPromise = null;
                    undervaluedStocksCachedAt = 0;
                }
                return data;
            });
        undervaluedStocksPromise = promise;
    }
    return undervaluedStocksPromise;
}

function fetchLandingFundamentals(ticker) {
    const key = String(ticker).toUpperCase();
    const now = Date.now();
    const cached = landingFundamentalsCache.get(key);
    if (cached && now - cached.cachedAt <= LANDING_CACHE_TTL_MS) {
        return cached.promise;
    }
    const promise = fetch(`${API_BASE_URL}/api/fundamentals/${encodeURIComponent(key)}`)
        .then((response) => (response.ok ? response.json() : null))
        .catch(() => null)
        .then((data) => {
            if (data === null) {
                const current = landingFundamentalsCache.get(key);
                if (current && current.promise === promise) {
                    landingFundamentalsCache.delete(key);
                }
            }
            return data;
        });
    landingFundamentalsCache.set(key, { promise, cachedAt: now });
    return promise;
}

// Load all stocks for the unified page grid
async function loadAllStocks() {
    if (!stocksGrid) return;

    try {
        let aiStocks = [];
        try {
            const data = await fetchUndervaluedStocks();

            const allRecommendations = [];
            if (data) {
                const tickers = Array.isArray(data) ? data :
                               Array.isArray(data.stocks) ? data.stocks :
                               Array.isArray(data.data) ? data.data : [];
                allRecommendations.push(...tickers);
            }

            const uniqueRecommendations = Array.from(new Set(
                allRecommendations.map(item => {
                    if (typeof item === 'string') return item.trim().toUpperCase();
                    if (!item || typeof item !== 'object') return null;
                    const rawTicker = item.ticker || item.symbol;
                    return rawTicker ? String(rawTicker).trim().toUpperCase() : null;
                }).filter(Boolean)
            )).slice(0, 12);

            for (const ticker of uniqueRecommendations) {
                const data = await fetchLandingFundamentals(ticker);
                if (data && data.currentPrice) {
                    aiStocks.push({
                        ticker: ticker,
                        ...data
                    });
                }
            }
        } catch (err) {
            console.error('Error loading AI recommendations:', err);
        }

        renderMarketRadar(aiStocks);
        renderStocksGrid(aiStocks);
        hideError();

    } catch (err) {
        console.error('Error loading stocks:', err);
        showError('Failed to load stocks. Please try again.');
    }
}

// Render stocks grid with stock cards
async function renderStocksGrid(stocks) {
    if (!stocksGrid) return;

    if (!stocks || stocks.length === 0) {
        stocksGrid.innerHTML = '<div style="grid-column: 1/-1; text-align: center; padding: 40px; color: #4b5563;">No stocks to display</div>';
        return;
    }

    stocksGrid.innerHTML = stocks.map(stock => {
        const ticker = stock.ticker || '';
        const symbol = escapeHtml(ticker);
        const currentPrice = stock.currentPrice || stock.regularMarketPrice || 0;
        const previousClose = stock.regularMarketPreviousClose || stock.previousClose || 0;
        const priceChange = currentPrice - previousClose;
        const priceChangePercent = previousClose ? (priceChange / previousClose * 100) : 0;
        const isPositive = priceChange >= 0;
        const pe = stock.trailingPE || stock.forwardPE || null;
        const marketCap = stock.marketCap;
        const chartContainerId = `chart-${ticker.replace(/[^A-Z0-9]/gi, '_')}`;
        const indicatorContainerId = `indicator-${ticker.replace(/[^A-Z0-9]/gi, '_')}`;
        const companyName = stock.shortName || stock.companyName;
        const companyHtml = companyName
            ? '<p class="stock-company">' + escapeHtml(companyName) + '</p>'
            : '';
        const marketCapHtml = marketCap
            ? '<div class="stock-metric"><span>Market Cap:</span> <strong>'
                + formatLargeNumber(marketCap)
                + '</strong></div>'
            : '';
        const peHtml = pe
            ? '<div class="stock-metric"><span>P/E:</span> <strong>'
                + pe.toFixed(2)
                + '</strong></div>'
            : '';
        const dividendHtml = stock.dividendYield
            ? '<div class="stock-metric"><span>💰 Dividend:</span> <strong>'
                + (stock.dividendYield * 100).toFixed(2)
                + '%</strong></div>'
            : '';

        return `
            <div class="stock-card" data-ticker="${escapeHtml(ticker)}" data-direction="${isPositive ? 'up' : 'down'}" style="cursor: pointer; display: flex; flex-direction: column;">
                <div class="stock-card-header">
                    <h3 class="stock-ticker">${symbol}</h3>
                    <span class="stock-price-badge">$${currentPrice.toFixed(2)}</span>
                </div>

                <div class="stock-card-chart">
                    <canvas id="${chartContainerId}" width="800" height="240" role="img" aria-label="Price chart for ${symbol}" style="display: block; width: 100%; height: 120px;"></canvas>
                </div>

                <div class="stock-card-indicator">
                    <div id="${indicatorContainerId}" style="font-size: 0.85em; text-align: center; padding: 8px; background: #f9fafb; border-radius: 6px; color: #666;">
                        Loading indicator...
                    </div>
                </div>

                <div class="stock-card-body" style="flex-grow: 1; display: flex; flex-direction: column;">
                    <div class="stock-change ${isPositive ? 'positive' : 'negative'}">
                        ${isPositive ? '↑' : '↓'} ${Math.abs(priceChangePercent).toFixed(2)}%
                    </div>
                    ${companyHtml}
                    ${marketCapHtml}
                    ${peHtml}
                    ${dividendHtml}
                </div>
            </div>
        `;
    }).join('');

    document.querySelectorAll('.stock-card[data-ticker]').forEach((card) => {
        card.classList.add('reveal');
        const delayMs = Math.min(360, Math.max(0, Array.from(card.parentElement.children).indexOf(card) * 28));
        card.style.animationDelay = delayMs + 'ms';
        card.addEventListener('click', () => {
            const ticker = card.getAttribute('data-ticker');
            if (!ticker) return;
            currentTicker = ticker;
            loadStockData(ticker, false);
        });
    });

    // Load chart data for each stock
    for (const stock of stocks) {
        const ticker = stock.ticker || '';
        const chartContainerId = `chart-${ticker.replace(/[^A-Z0-9]/gi, '_')}`;
        const indicatorContainerId = `indicator-${ticker.replace(/[^A-Z0-9]/gi, '_')}`;

        try {
            const response = await fetch(`${API_BASE_URL}/api/price-history/${encodeURIComponent(ticker)}`);
            if (response.ok) {
                const data = await response.json();
                const prices = Array.isArray(data) ? data : data.data || data.prices || data.history || [];

                if (prices.length > 0) {
                    // Draw candlestick chart
                    const canvas = document.getElementById(chartContainerId);
                    if (canvas) {
                        drawMiniStockChart(canvas, prices);
                    }

                    // Calculate and display key indicator
                    const indicatorElement = document.getElementById(indicatorContainerId);
                    if (indicatorElement) {
                        const indicator = getKeyIndicator(prices);
                        indicatorElement.innerHTML = indicator;
                    }
                }
            }
        } catch (err) {
            console.error(`Error loading chart for ${ticker}:`, err);
        }
    }
}

// Draw mini candlestick chart with Bollinger Bands
function drawMiniStockChart(canvas, prices) {
    if (!canvas || !prices || prices.length === 0) return;

    const ctx = canvas.getContext('2d');
    const width = canvas.width || 800;
    const height = canvas.height || 240;

    // Use last 90 days for mini chart
    const chartData = prices.slice(-90);
    const closes = chartData.map(p => typeof p === 'object' ? (p.Close || p.close || p.price || 0) : p);

    if (closes.length === 0) return;

    // Calculate Bollinger Bands
    const { upper: bbUpper, lower: bbLower } = calculateBollingerBands(chartData, 20, 2);

    // Find min/max prices
    const minPrice = Math.min(...closes.filter(p => p > 0));
    const maxPrice = Math.max(...closes.filter(p => p > 0));
    const priceRange = maxPrice - minPrice || 1;
    const padding = priceRange * 0.1;

    // Drawing setup
    const chartPadding = { top: 10, bottom: 10, left: 10, right: 10 };
    const chartWidth = width - chartPadding.left - chartPadding.right;
    const chartHeight = height - chartPadding.top - chartPadding.bottom;
    const candleWidth = Math.max(2, chartWidth / (chartData.length * 1.2));
    const candleGap = candleWidth * 0.2;

    // Clear canvas
    ctx.fillStyle = 'white';
    ctx.fillRect(0, 0, width, height);

    // Draw Bollinger Bands
    ctx.strokeStyle = 'rgba(200, 200, 200, 0.3)';
    ctx.lineWidth = 1;
    ctx.beginPath();

    for (let i = 0; i < bbUpper.length; i++) {
        if (bbUpper[i] !== null) {
            const y = chartPadding.top + chartHeight - ((bbUpper[i] - (minPrice - padding)) / (priceRange + padding * 2)) * chartHeight;
            if (i === 0) ctx.moveTo(chartPadding.left + i * (candleWidth + candleGap), y);
            else ctx.lineTo(chartPadding.left + i * (candleWidth + candleGap), y);
        }
    }
    ctx.stroke();

    ctx.beginPath();
    for (let i = 0; i < bbLower.length; i++) {
        if (bbLower[i] !== null) {
            const y = chartPadding.top + chartHeight - ((bbLower[i] - (minPrice - padding)) / (priceRange + padding * 2)) * chartHeight;
            if (i === 0) ctx.moveTo(chartPadding.left + i * (candleWidth + candleGap), y);
            else ctx.lineTo(chartPadding.left + i * (candleWidth + candleGap), y);
        }
    }
    ctx.stroke();

    // Draw candlesticks
    for (let i = 0; i < chartData.length; i++) {
        const candle = chartData[i];
        const open = typeof candle === 'object' ? (candle.Open || candle.open || closes[i]) : candle;
        const close = typeof candle === 'object' ? (candle.Close || candle.close || closes[i]) : candle;
        const high = typeof candle === 'object' ? (candle.High || candle.high || Math.max(open, close)) : candle;
        const low = typeof candle === 'object' ? (candle.Low || candle.low || Math.min(open, close)) : candle;

        const x = chartPadding.left + i * (candleWidth + candleGap);
        const yHigh = chartPadding.top + chartHeight - ((high - (minPrice - padding)) / (priceRange + padding * 2)) * chartHeight;
        const yLow = chartPadding.top + chartHeight - ((low - (minPrice - padding)) / (priceRange + padding * 2)) * chartHeight;
        const yOpen = chartPadding.top + chartHeight - ((open - (minPrice - padding)) / (priceRange + padding * 2)) * chartHeight;
        const yClose = chartPadding.top + chartHeight - ((close - (minPrice - padding)) / (priceRange + padding * 2)) * chartHeight;

        // Wick
        ctx.strokeStyle = close >= open ? '#047857' : '#b91c1c';
        ctx.lineWidth = 1;
        ctx.beginPath();
        ctx.moveTo(x + candleWidth / 2, yHigh);
        ctx.lineTo(x + candleWidth / 2, yLow);
        ctx.stroke();

        // Body
        ctx.fillStyle = close >= open ? '#047857' : '#b91c1c';
        const bodyTop = Math.min(yOpen, yClose);
        const bodyHeight = Math.abs(yClose - yOpen) || 2;
        ctx.fillRect(x, bodyTop, candleWidth, bodyHeight);
        ctx.strokeStyle = close >= open ? '#059669' : '#dc2626';
        ctx.lineWidth = 0.5;
        ctx.strokeRect(x, bodyTop, candleWidth, bodyHeight);
    }
}

// Get the most important technical indicator
function getKeyIndicator(prices) {
    if (!prices || prices.length < 14) {
        return '<span style="color: #4b5563;">Insufficient data</span>';
    }

    try {
        // calculateRSI expects objects with .Close property
        const rsi = calculateRSI(prices, 14);
        const lastRSI = rsi[rsi.length - 1];

        if (lastRSI === null || lastRSI === undefined || isNaN(lastRSI)) {
            return '<span style="color: #4b5563;">RSI: N/A</span>';
        }

        let signal = '';
        let color = '#6b7280';

        if (lastRSI > 70) {
            signal = '⚠️ Overbought';
            color = '#b91c1c';
        } else if (lastRSI < 30) {
            signal = '📈 Oversold';
            color = '#047857';
        } else if (lastRSI > 60) {
            signal = '🔴 Strong';
            color = '#f59e0b';
        } else if (lastRSI < 40) {
            signal = '🟢 Weak';
            color = '#3b82f6';
        } else {
            signal = '→ Neutral';
            color = '#6b7280';
        }

        return `<span style="color: ${color}; font-weight: 600;">RSI: ${lastRSI.toFixed(0)} - ${signal}</span>`;
    } catch (err) {
        console.error('Error calculating indicator:', err);
        return '<span style="color: #4b5563;">Error</span>';
    }
}

// Load all stock data
async function loadStockData(ticker, replaceHistory = false) {
    const requestSignal = beginNewLoadSession();
    resetDeferredSectionLoaders();

    // Add to browser history
    if (replaceHistory) {
        window.history.replaceState({ page: 'results', ticker: ticker }, `${ticker} - OOBIR`, `?ticker=${ticker}`);
    } else {
        window.history.pushState({ page: 'results', ticker: ticker }, `${ticker} - OOBIR`, `?ticker=${ticker}`);
    }

    showResultsPage();
    currentViewToken = `${normalizeCompareTicker(ticker)}:${Date.now()}`;
    persistedSnapshotToken = '';
    latestRelatedData = null;
    markTickerVisited(ticker);
    loadingTicker.textContent = ticker;
    tickerInputCompact.value = ticker;
    renderExplorationRail(ticker);
    renderComparePanel(ticker);

    const sinceLastViewEl = document.getElementById('since-last-view');
    if (sinceLastViewEl) {
        sinceLastViewEl.innerHTML = '';
    }

    // Update stock header
    const stockSymbolEl = document.getElementById('stock-symbol');
    if (stockSymbolEl) stockSymbolEl.textContent = ticker;

    // Initialize News & Sentiment
    initializeNewsSentiment(ticker);

    // Reset section content to avoid showing stale data from previous ticker.
    [
        'price-history-data',
        'fundamentals-data',
        'news-data',
        'analyst-targets-data',
        'calendar-data',
        'option-chain-data',
        'related-stocks-data',
        'technical-signals-data'
    ].forEach((containerId) => {
        const container = document.getElementById(containerId);
        if (container) {
            container.innerHTML = '<div class="loading-placeholder"></div>';
        }
    });

    const excludeQuery = encodeURIComponent(getVisitedTickers().join(','));
    const portfolioQuery = encodeURIComponent(buildPortfolioContext(ticker).join(','));
    let usedSnapshot = false;

    try {
        const snapshot = await fetchStockSnapshot(ticker, excludeQuery, portfolioQuery, requestSignal);

        if (snapshot.price_history) {
            renderPriceHistory(snapshot.price_history, document.getElementById('price-history-data'));
        }
        if (snapshot.fundamentals) {
            renderFundamentals(snapshot.fundamentals, document.getElementById('fundamentals-data'));
        }
        if (snapshot.decision_engine) {
            decisionEngineCache[normalizeCompareTicker(ticker)] = snapshot.decision_engine;
            renderDecisionSummary(snapshot.decision_engine);
        }

        registerDeferredSectionLoader('section-news', () => {
            if (snapshot.news) {
                renderNews(snapshot.news, document.getElementById('news-data'));
                return;
            }
            return fetchData(`/api/news/${encodeURIComponent(ticker)}`, 'news-data', renderNews, requestSignal);
        });
        registerDeferredSectionLoader('section-analyst-targets', () => {
            if (snapshot.analyst_targets) {
                renderAnalystTargets(snapshot.analyst_targets, document.getElementById('analyst-targets-data'));
                return;
            }
            return fetchData(`/api/analyst-targets/${encodeURIComponent(ticker)}`, 'analyst-targets-data', renderAnalystTargets, requestSignal);
        });
        registerDeferredSectionLoader('section-options', () => {
            if (snapshot.option_chain) {
                renderOptionChain(snapshot.option_chain, document.getElementById('option-chain-data'));
                return;
            }
            return fetchData(`/api/option-chain/${encodeURIComponent(ticker)}`, 'option-chain-data', renderOptionChain, requestSignal);
        });
        if (snapshot.related_stocks) {
            renderRelatedStocks(
                snapshot.related_stocks,
                document.getElementById('related-stocks-data')
            );
        } else {
            registerDeferredSectionLoader('section-related-stocks', () => {
            return fetchData(
                `/api/related-stocks/${encodeURIComponent(ticker)}?limit=3&exclude=${excludeQuery}`,
                'related-stocks-data',
                renderRelatedStocks,
                requestSignal
            );
            });
        }
        registerDeferredSectionLoader('section-fundamentals', () => {
            // Calendar renders in the fundamentals grid and should appear with it.
            if (snapshot.calendar) {
                renderCalendar(snapshot.calendar, document.getElementById('calendar-data'));
                return;
            }
            return fetchData(`/api/calendar/${encodeURIComponent(ticker)}`, 'calendar-data', renderCalendar, requestSignal);
        });

        usedSnapshot = Boolean(snapshot.price_history && snapshot.fundamentals);
    } catch (error) {
        if (!(error && error.name === 'AbortError')) {
            console.error('Snapshot load failed, using per-section fallback:', error);
        }
    }

    // Fallback: preserve existing per-section loading behavior if snapshot fails.
    if (!usedSnapshot) {
        const corePromises = [
            fetchData(`/api/price-history/${encodeURIComponent(ticker)}`, 'price-history-data', renderPriceHistory, requestSignal),
            fetchData(`/api/fundamentals/${encodeURIComponent(ticker)}`, 'fundamentals-data', renderFundamentals, requestSignal)
        ];

        registerDeferredSectionLoader('section-news', () =>
            fetchData(`/api/news/${encodeURIComponent(ticker)}`, 'news-data', renderNews, requestSignal)
        );
        registerDeferredSectionLoader('section-analyst-targets', () =>
            fetchData(`/api/analyst-targets/${encodeURIComponent(ticker)}`, 'analyst-targets-data', renderAnalystTargets, requestSignal)
        );
        registerDeferredSectionLoader('section-fundamentals', () =>
            fetchData(`/api/calendar/${encodeURIComponent(ticker)}`, 'calendar-data', renderCalendar, requestSignal)
        );
        registerDeferredSectionLoader('section-options', () =>
            fetchData(`/api/option-chain/${encodeURIComponent(ticker)}`, 'option-chain-data', renderOptionChain, requestSignal)
        );
        registerDeferredSectionLoader('section-related-stocks', () =>
            fetchData(
                `/api/related-stocks/${encodeURIComponent(ticker)}?limit=3&exclude=${excludeQuery}`,
                'related-stocks-data',
                renderRelatedStocks,
                requestSignal
            )
        );

        await Promise.allSettled(corePromises);
    }

    initializeDeferredSectionLoading();

    // Load sentiment analysis in background (non-blocking)
    loadNewsSentimentBackground(ticker, requestSignal);

    const techContainer = document.getElementById('technical-signals-data');
    if (techContainer) {
        renderTechnicalSignals(null, techContainer);
    }
    renderDecisionSummary();

    // Show results
    loadingSpinner.classList.add('hidden');
    resultsContainer.classList.remove('hidden');
}

// Initialize news sentiment with button
function initializeNewsSentiment(ticker) {
    const container = document.getElementById('news-sentiment-data');
    container.innerHTML = `
        <button class="ai-button" id="news-sentiment-button">
            🤖 Get News & Sentiment AI Analysis
        </button>
    `;

    const button = document.getElementById('news-sentiment-button');
    if (button) {
        button.addEventListener('click', () => {
            loadNewsSentiment(ticker);
        });
    }
}

// Load news sentiment on demand
async function loadNewsSentiment(ticker) {
    const container = document.getElementById('news-sentiment-data');
    const button = document.getElementById('news-sentiment-button');
    if (button) button.classList.add('loading');
    container.innerHTML = '<p class="text-muted">🔄 Loading news sentiment...</p>';

    try {
        const response = await fetch(`${API_BASE_URL}/api/ai/news-sentiment/${encodeURIComponent(ticker)}`);

        if (!response.ok) {
            throw new Error(`HTTP ${response.status}`);
        }

        const data = await response.json();
        if (button) button.classList.remove('loading');
        renderNewsSentiment(data, container);
    } catch (error) {
        console.error(`Error fetching news sentiment:`, error);
        if (button) button.classList.remove('loading');
        container.innerHTML = `
            <p class="ai-error">❌ Failed to load news sentiment</p>
            <button class="ai-button" id="news-sentiment-retry" style="margin-top: 10px;">
                🔄 Retry
            </button>
        `;
        const retryButton = document.getElementById('news-sentiment-retry');
        if (retryButton) {
            retryButton.addEventListener('click', () => {
                loadNewsSentiment(ticker);
            });
        }
    }
}

// Load news sentiment in background without blocking (updates chart markers on completion)
async function loadNewsSentimentBackground(ticker, signal) {
    try {
        const response = await fetch(`${API_BASE_URL}/api/ai/news-sentiment/${encodeURIComponent(ticker)}`, { signal });

        if (!response.ok) {
            return; // Silently fail - grey dots will remain
        }

        const data = await response.json();
        // Apply sentiment and trigger chart re-render
        applyNewsSentiment(data);
        // Redraw the price chart with updated sentiment colors
        const priceHistoryContainer = document.getElementById('price-history-data');
        if (priceHistoryContainer && window.lastPriceData) {
            renderPriceHistory(window.lastPriceData, priceHistoryContainer);
        }
    } catch (error) {
        if (error && error.name === 'AbortError') {
            return;
        }
        console.error('Background sentiment fetch failed:', error);
        // Continue without sentiment - grey dots will remain
    }
}

async function fetchStockSnapshot(ticker, excludeQuery, portfolioQuery, signal) {
    const response = await fetch(
        `${API_BASE_URL}/api/stock-snapshot/${encodeURIComponent(ticker)}?related_limit=3&exclude=${excludeQuery}&portfolio=${portfolioQuery}`,
        { signal }
    );

    if (!response.ok) {
        throw new Error(`HTTP ${response.status}`);
    }

    return response.json();
}

// Generic fetch function
async function fetchData(endpoint, containerId, renderFunction, signal) {
    const container = document.getElementById(containerId);

    try {
        const response = await fetch(`${API_BASE_URL}${endpoint}`, { signal });

        if (!response.ok) {
            throw new Error(`HTTP ${response.status}`);
        }

        const data = await response.json();
        renderFunction(data, container);
    } catch (error) {
        if (error && error.name === 'AbortError') {
            return;
        }
        console.error('Error fetching %s:', endpoint, error);
        container.innerHTML = `<p class="text-danger">❌ Failed to load data</p>`;
    }
}

// Utility to hide card if no data
function hideCardIfEmpty(container) {
    const card = container.closest('.card');
    if (card) {
        card.style.display = 'none';
    }
}

// Render functions
function renderFundamentals(data, container) {
    console.log('renderFundamentals called with:', data);
    if (!data || typeof data !== 'object') {
        hideCardIfEmpty(container);
        return;
    }

    // Store fundamentals globally for use in other renderers
    fundamentalsData = data;
    if (currentTicker) {
        compareDataCache[normalizeCompareTicker(currentTicker)] = data;
    }

    // Set company name and industry/sector in header if available
    const companyName = data.longName || data.shortName || data.long_name || data.short_name || '';
    const sector = data.sector || data.Sector || '';
    const industry = data.industry || data.Industry || '';

    const nameEl = document.getElementById('company-name');
    if (nameEl) {
        nameEl.textContent = companyName;
    }

    // Add sector/industry info in header with sector ETF link
    const sectorETFMap = {
        'Financials': 'XLF', 'Technology': 'XLK', 'Energy': 'XLE', 'Healthcare': 'XLV',
        'Consumer Discretionary': 'XLY', 'Consumer Staples': 'XLP', 'Industrials': 'XLI',
        'Materials': 'XLB', 'Real Estate': 'XLRE', 'Communication Services': 'XLC', 'Utilities': 'XLU',
    };
    const summaryEl = document.getElementById('company-summary');
    if (summaryEl) {
        let summaryParts = [];
        if (sector) {
            const etfTicker = sectorETFMap[sector];
            if (etfTicker) {
                summaryParts.push(`<span style="color:#1a73e8;cursor:pointer;" onclick="event.stopPropagation();window.location.href='sectors.html'">${escapeHtml(sector)} <span style="font-size:0.8em;color:#93c5fd;">(${etfTicker})</span></span>`);
            } else {
                summaryParts.push(escapeHtml(sector));
            }
        }
        if (industry) summaryParts.push(escapeHtml(industry));
        summaryEl.innerHTML = summaryParts.join(' • ') || '';
    }

    // Render key stats bar
    const statsEl = document.getElementById('stock-key-stats');
    if (statsEl) {
        const price = data.regularMarketPrice || data.currentPrice || 0;
        const high52 = data.fiftyTwoWeekHigh || 0;
        const low52 = data.fiftyTwoWeekLow || 0;
        const beta = data.beta;
        const volume = data.averageVolume || data.volume || 0;
        const marketCap = data.marketCap || 0;
        const avgVolume10 = data.averageDailyVolume10Day || data.averageVolume10days || 0;

        const formatLarge = (v) => {
            const num = Number(v);
            if (!Number.isFinite(num) || !num) return '—';
            if (num >= 1e12) return '$' + (num / 1e12).toFixed(1) + 'T';
            if (num >= 1e9) return '$' + (num / 1e9).toFixed(1) + 'B';
            if (num >= 1e6) return (num / 1e6).toFixed(1) + 'M';
            if (num >= 1e3) return (num / 1e3).toFixed(1) + 'K';
            return num.toString();
        };

        let statsHtml = '';

        if (high52 && low52 && price
            && Number.isFinite(Number(high52))
            && Number.isFinite(Number(low52))
            && Number.isFinite(Number(price))) {
            const pct = ((price - low52) / (high52 - low52) * 100).toFixed(0);
            if (Number.isFinite(Number(pct))) {
                statsHtml += `<div class="stat-item"><span class="stat-label">52w Range:</span><span class="stat-value">${formatLarge(low52)} – ${formatLarge(high52)}</span><span style="color:#4b5563;font-size:0.75em;">(${pct}%现在的位置)</span></div>`;
            }
        }

        const betaNum = Number(beta);
        if (beta !== undefined && beta !== null && Number.isFinite(betaNum)) {
            const betaColor = betaNum > 1.2 ? '#b91c1c' : betaNum < 0.8 ? '#047857' : '';
            statsHtml += `<div class="stat-divider"></div><div class="stat-item"><span class="stat-label">Beta:</span><span class="stat-value" style="${betaColor ? 'color:'+betaColor : ''}">${betaNum.toFixed(2)}</span></div>`;
        }

        if (volume) {
            statsHtml += `<div class="stat-divider"></div><div class="stat-item"><span class="stat-label">Vol:</span><span class="stat-value">${formatLarge(volume)}</span></div>`;
        }

        if (marketCap) {
            statsHtml += `<div class="stat-divider"></div><div class="stat-item"><span class="stat-label">Mkt Cap:</span><span class="stat-value">${formatLarge(marketCap)}</span></div>`;
        }

        if (avgVolume10) {
            statsHtml += `<div class="stat-divider"></div><div class="stat-item"><span class="stat-label">10d Avg:</span><span class="stat-value">${formatLarge(avgVolume10)}</span></div>`;
        }

        const rec = data.recommendationKey || '';
        if (rec) {
            const recColors = { strongBuy: '#047857', buy: '#047857', hold: '#f59e0b', sell: '#f97316', strongSell: '#b91c1c' };
            const recColor = recColors[rec] || '#4b5563';
            statsHtml += `<div class="stat-divider"></div><div class="stat-item"><span class="stat-label">Rec:</span><span class="stat-value" style="color:${recColor};text-transform:capitalize;">${escapeHtml(rec.replace(/([A-Z])/g, ' $1').trim())}</span></div>`;
        }

        statsEl.innerHTML = statsHtml;
    }

    // Populate company summary box
    const summaryBox = document.getElementById('summary-content');
    if (summaryBox) {
        const description = data.longBusinessSummary || data.businessSummary || '';
        const website = data.website || '';
        const employees = data.fullTimeEmployees || data.employees || '';
        const ceo = data.companyOfficers?.[0]?.name || '';
        const headquarters = data.city || '';
        const state = data.state || '';
        const country = data.country || '';

        const locationStr = [headquarters, state, country].filter(s => s).join(', ');

        let html = '';
        if (description) {
            html += `<p style="margin-bottom: 12px;">${escapeHtml(description)}</p>`;
        }

        const infoItems = [];
        const safeWebsite = safeExternalUrl(website);
        if (safeWebsite) {
            infoItems.push(`<strong>Website:</strong> <a href="${escapeHtml(safeWebsite)}" target="_blank" rel="noopener noreferrer" style="color: #3b82f6;">${escapeHtml(safeWebsite)}</a>`);
        } else if (website) {
            infoItems.push(`<strong>Website:</strong> ${escapeHtml(website)}`);
        }
        if (employees) {
            infoItems.push(`<strong>Employees:</strong> ${Number(employees).toLocaleString()}`);
        }
        if (ceo) {
            infoItems.push(`<strong>CEO:</strong> ${escapeHtml(ceo)}`);
        }
        if (locationStr) {
            infoItems.push(`<strong>Location:</strong> ${escapeHtml(locationStr)}`);
        }

        if (infoItems.length > 0) {
            html += '<div style="display: grid; grid-template-columns: repeat(auto-fit, minmax(250px, 1fr)); gap: 12px;">' +
                infoItems.map(item => `<div>${item}</div>`).join('') +
                '</div>';
        }

        summaryBox.innerHTML = html || '<p class="text-muted">No company information available</p>';
    }

    // Helper function to evaluate metric quality
    function evaluateMetric(metricName, value) {
        if (!value || value === 'N/A') return { status: 'neutral', icon: '◯', color: '#4b5563' };

        const numValue = parseFloat(value);

        switch (metricName) {
            case 'P/E Ratio':
                if (numValue < 15) return { status: 'good', icon: '✓', color: '#137333' };
                if (numValue < 25) return { status: 'neutral', icon: '◯', color: '#4b5563' };
                return { status: 'bad', icon: '✗', color: '#b91c1c' };
            case 'Forward P/E':
                if (numValue < 15) return { status: 'good', icon: '✓', color: '#137333' };
                if (numValue < 25) return { status: 'neutral', icon: '◯', color: '#4b5563' };
                return { status: 'bad', icon: '✗', color: '#b91c1c' };
            case 'PEG Ratio':
                if (numValue < 1) return { status: 'good', icon: '✓', color: '#137333' };
                if (numValue < 1.5) return { status: 'neutral', icon: '◯', color: '#4b5563' };
                return { status: 'bad', icon: '✗', color: '#b91c1c' };
            case 'Price/Book':
                if (numValue < 1) return { status: 'good', icon: '✓', color: '#137333' };
                if (numValue < 3) return { status: 'neutral', icon: '◯', color: '#4b5563' };
                return { status: 'bad', icon: '✗', color: '#b91c1c' };
            case 'Dividend Yield':
                if (numValue > 0.03) return { status: 'good', icon: '✓', color: '#137333' };
                if (numValue > 0) return { status: 'neutral', icon: '◯', color: '#4b5563' };
                return { status: 'bad', icon: '✗', color: '#b91c1c' };
            default:
                return { status: 'neutral', icon: '◯', color: '#4b5563' };
        }
    }

    const fields = {
        'Market Cap': formatLargeNumber(data.marketCap || data.market_cap),
        'P/E Ratio': formatNumber(data.trailingPE || data.trailing_pe),
        'Forward P/E': formatNumber(data.forwardPE || data.forward_pe),
        'PEG Ratio': formatNumber(data.pegRatio || data.peg_ratio),
        'Price/Book': formatNumber(data.priceToBook || data.price_to_book),
        'Dividend Yield': formatPercent(data.dividendYield || data.dividend_yield),
        '52 Week High': formatCurrency(data.fiftyTwoWeekHigh || data.fifty_two_week_high),
        '52 Week Low': formatCurrency(data.fiftyTwoWeekLow || data.fifty_two_week_low)
    };

    // Render table with visual indicators
    renderTableWithIndicators(fields, container, evaluateMetric);
    renderDecisionSummary();
    renderComparePanel(currentTicker);
}

function renderRelatedStocks(data, container) {
    if (!container) return;

    latestRelatedData = data;

    const related = data && Array.isArray(data.related) ? data.related : [];
    if (!related.length) {
        container.innerHTML = '<p class="text-muted">No related stocks available yet. Try a different ticker or come back after loading more data.</p>';
        return;
    }

    container.innerHTML = related.map((item) => {
        const ticker = escapeHtml(item.ticker || 'N/A');
        const name = escapeHtml(item.name || ticker);
        const reason = escapeHtml(item.reason || 'similar price/volume profile');
        const change = Number(item.change_pct || 0);
        const changeColor = change >= 0 ? '#16a34a' : '#dc2626';
        const dividendLabel = item.has_dividend ? 'Dividend' : 'No dividend';
        const dividendClass = item.has_dividend ? 'related-pill related-pill-dividend' : 'related-pill related-pill-neutral';

        return `
            <div class="related-stock-item" data-ticker="${ticker}">
                <div class="related-stock-top">
                    <div>
                        <div class="related-stock-ticker">${ticker}</div>
                        <div class="related-stock-name">${name}</div>
                        ${renderSeenMarker(item.ticker)}
                    </div>
                    <div class="related-stock-metrics">
                        <span class="related-pill">$${Number(item.price || 0).toFixed(2)}</span>
                        <span class="related-pill" style="color:${changeColor};">${change >= 0 ? '▲' : '▼'} ${Math.abs(change).toFixed(2)}%</span>
                        <span class="${dividendClass}">${dividendLabel}</span>
                    </div>
                </div>
                <div class="related-stock-actions">
                    <button type="button" class="related-stock-compare" data-compare-ticker="${ticker}">Add to compare</button>
                    <span class="related-stock-open">Open to analyze ${ticker} in the main flow.</span>
                </div>
                <div class="mini-sparkline related-stock-sparkline" data-sparkline-ticker="${ticker}"></div>
                <div class="related-stock-next-step">Open to compare the same flow with ${ticker}.</div>
                <div class="related-stock-reason">Why: ${reason}</div>
            </div>
        `;
    }).join('');

    container.querySelectorAll('.related-stock-item[data-ticker]').forEach((node) => {
        node.addEventListener('click', (event) => {
            const ticker = event.currentTarget.getAttribute('data-ticker');
            if (!ticker) return;
            event.preventDefault();
            hideError();
            currentTicker = ticker;
            tickerInput.value = ticker;
            loadStockData(ticker);
        });
    });

    container.querySelectorAll('[data-compare-ticker]').forEach((node) => {
        node.addEventListener('click', (event) => {
            event.preventDefault();
            event.stopPropagation();
            const ticker = event.currentTarget.getAttribute('data-compare-ticker');
            if (!ticker) return;
            addTickerToCompare(ticker);
        });
    });

    populateSparklineNodes(container);
}

function renderTableWithIndicators(fields, container, evaluateFn) {
    let html = '<table style="width: 100%; border-collapse: collapse;">';

    for (const [key, value] of Object.entries(fields)) {
        const evaluation = evaluateFn(key, value);
        const bgColor = evaluation.status === 'good' ? '#f0f8f4' :
                       evaluation.status === 'bad' ? '#fef3f2' :
                       'transparent';

        html += `
            <tr style="border-bottom: 1px solid #e0e0e0; background-color: ${bgColor}; transition: background-color 0.2s;">
                <td style="padding: 12px 0; font-weight: 500; color: #202124;">${tooltip(key)}</td>
                <td style="padding: 12px 16px; text-align: right; font-weight: 600; display: flex; align-items: center; justify-content: flex-end; gap: 8px;">
                    <span style="color: ${evaluation.color}; font-size: 1.2em;">${evaluation.icon}</span>
                    <span style="color: ${evaluation.color};">${escapeHtml(value)}</span>
                </td>
            </tr>
        `;
    }

    html += '</table>';
    container.innerHTML = html;
}

function renderPriceHistory(data, container) {
    console.log('renderPriceHistory called with:', data);
    if (!data || !data.data || !Array.isArray(data.data) || data.data.length === 0) {
        console.log('Price history data validation failed');
        container.innerHTML = '<p class="text-muted">No price history available</p>';
        return;
    }

    const prices = data.data.slice(-PRICE_HISTORY_CHART_LIMIT);

    // Store globally for re-rendering when sentiment arrives
    window.lastPriceData = { ...data, data: prices };

    const latest = prices[prices.length - 1];
    const oldest = prices[0];
    window.currentPrice = latest.Close;

    // Calculate trend metrics
    const calcPctChange = (periodDays) => {
        if (prices.length < periodDays) return null;
        const periodStart = prices[prices.length - periodDays];
        return ((latest.Close - periodStart.Close) / periodStart.Close) * 100;
    };

    const change1D = prices.length >= 2 ? ((latest.Close - prices[prices.length - 2].Close) / prices[prices.length - 2].Close) * 100 : null;
    const change1W = calcPctChange(5);
    const change1M = calcPctChange(21);

    const change1DHtml = change1D !== null
        ? '<span style="color: ' + (change1D >= 0 ? '#15803d' : '#b91c1c') + ';">'
            + '1D: ' + (change1D >= 0 ? '▲' : '▼') + ' ' + Math.abs(change1D).toFixed(2)
            + '%</span><br>'
        : '';
    const change1WHtml = change1W !== null
        ? '<span style="color: ' + (change1W >= 0 ? '#15803d' : '#b91c1c') + ';">'
            + '1W: ' + (change1W >= 0 ? '▲' : '▼') + ' ' + Math.abs(change1W).toFixed(2)
            + '%</span><br>'
        : '';
    const change1MHtml = change1M !== null
        ? '<span style="color: ' + (change1M >= 0 ? '#15803d' : '#b91c1c') + ';">'
            + '1M: ' + (change1M >= 0 ? '▲' : '▼') + ' ' + Math.abs(change1M).toFixed(2)
            + '%</span>'
        : '';

    const avgVolume = prices.reduce((sum, p) => sum + (p.Volume || 0), 0) / prices.length;
    const currentVolume = latest.Volume || 0;
    const volumeChange = ((currentVolume - avgVolume) / avgVolume) * 100;

    const trendHtml = `
        <div style="display: flex; gap: 20px; line-height: 1.6;">
            <div>
                <strong>Price Change</strong><br>
                ${change1DHtml}
                ${change1WHtml}
                ${change1MHtml}
            </div>
            <div style="border-left: 1px solid #ddd; padding-left: 20px;">
                <strong>52W Range</strong><br>
                <span style="font-size: 0.85em;">High: ${fundamentalsData.fiftyTwoWeekHigh ? formatCurrency(fundamentalsData.fiftyTwoWeekHigh) : 'N/A'}</span><br>
                <span style="font-size: 0.85em;">Low: ${fundamentalsData.fiftyTwoWeekLow ? formatCurrency(fundamentalsData.fiftyTwoWeekLow) : 'N/A'}</span>
            </div>
            <div style="border-left: 1px solid #ddd; padding-left: 20px;">
                <strong>Volume</strong><br>
                <span style="font-size: 0.85em; color: ${volumeChange >= 0 ? '#15803d' : '#b91c1c'};">
                    ${volumeChange >= 0 ? '▲' : '▼'} ${Math.abs(volumeChange).toFixed(0)}% vs avg
                </span>
            </div>
        </div>
    `;

    const trendEl = document.getElementById('price-trend-summary');
    if (trendEl) {
        trendEl.innerHTML = trendHtml;
    }

    // Show latest price prominently
    document.getElementById('stock-price').innerHTML = `
        <strong>${formatCurrency(latest.Close)}</strong>
        <span class="${latest.Close >= oldest.Close ? 'text-success' : 'text-danger'}">
            ${latest.Close >= oldest.Close ? '▲' : '▼'}
            ${formatPercent((latest.Close - oldest.Close) / oldest.Close)} (${prices.length}d)
        </span>
    `;

    renderSinceLastViewBadge(currentTicker, latest.Close, currentViewToken);

    // Calculate price range for scaling
    const minPrice = Math.min(...prices.map(p => p.Low));
    const maxPrice = Math.max(...prices.map(p => p.High));
    const range = maxPrice - minPrice;

    // Calculate volume range for scaling
    const maxVolume = Math.max(...prices.map(p => p.Volume || 0));

    // Calculate technical indicators
    const sma20 = calculateSMA(prices, 20);
    const sma50 = calculateSMA(prices, 50);
    const { upper: bbUpper, lower: bbLower } = calculateBollingerBands(prices, 20, 2);
    const rsi = calculateRSI(prices, 14);
    const { macdLine, signalLine, histogram } = calculateMACD(prices, 12, 26, 9);
    const stoch = calculateStochastic(prices, 14);
    const adx = calculateADX(prices, 14);

    window.technicalIndicators = {
        rsi: rsi[rsi.length - 1],
        macd: macdLine[macdLine.length - 1],
        macdSignal: signalLine[signalLine.length - 1],
        macdHistogram: histogram[histogram.length - 1],
        stochastic: stoch[stoch.length - 1],
        adx: adx[adx.length - 1],
        sma20: sma20[sma20.length - 1],
        sma50: sma50[sma50.length - 1],
        bbUpper: bbUpper[bbUpper.length - 1],
        bbLower: bbLower[bbLower.length - 1]
    };

    // Render trend prediction at the top
    renderTrendPrediction();

    // Render quick decision summary strip
    renderDecisionSummary();

    // Render trading strategy
    renderTradingStrategy();

    const priceBarsHtml = prices.map((day, idx) => {
        const open = day.Open;
        const close = day.Close;
        const high = day.High;
        const low = day.Low;

        // Normalize to 0-100 scale
        const highPercent = ((high - minPrice) / range) * 100;
        const lowPercent = ((low - minPrice) / range) * 100;
        const openPercent = ((open - minPrice) / range) * 100;
        const closePercent = ((close - minPrice) / range) * 100;

        // Technical indicators positioning
        const sma20Percent = sma20[idx] ? ((sma20[idx] - minPrice) / range) * 100 : null;
        const sma50Percent = sma50[idx] ? ((sma50[idx] - minPrice) / range) * 100 : null;
        const bbUpperPercent = bbUpper[idx] ? ((bbUpper[idx] - minPrice) / range) * 100 : null;
        const bbLowerPercent = bbLower[idx] ? ((bbLower[idx] - minPrice) / range) * 100 : null;

        // Determine color (green for up, red for down)
        const isUp = close >= open;
        const color = isUp ? '#15803d' : '#b91c1c';

        // Body is between open and close
        const bodyTop = Math.min(openPercent, closePercent);
        const bodyHeight = Math.abs(closePercent - openPercent) || 1;
        const wickTop = lowPercent;
        const wickHeight = highPercent - lowPercent;

        // Check for news on this date
        const dateLabel = (typeof day.Date === 'string') ? day.Date.split('T')[0] : day.Date;
        const newsOnDate = (window.newsArticles || []).filter(n => n.dateStr === dateLabel);
        let newsMarker = '';
        if (newsOnDate.length > 0) {
            const newsTitle = newsOnDate.map(n => n.title).join('\\n');
            const safeNewsLink = safeExternalUrl(newsOnDate[0].link);
            const sentiment = newsOnDate[0].sentiment || 'neutral';

            // Choose emoji and color based on sentiment
            let sentimentEmoji = '⚪'; // Grey dot for neutral/loading
            let sentimentColor = '#4b5563'; // grey for neutral
            if (sentiment === 'positive') {
                sentimentEmoji = '🟢';
                sentimentColor = '#047857';
            } else if (sentiment === 'negative') {
                sentimentEmoji = '🔴';
                sentimentColor = '#b91c1c';
            }

            const markerStyle = 'position: absolute; top: -8px; left: 50%; transform: translateX(-50%); font-size: 18px; cursor: pointer; z-index: 10; text-decoration: none; filter: drop-shadow(0 1px 2px rgba(0,0,0,0.3)); color: ' + sentimentColor + ';';
            const markerTitle = ' title="' + escapeHtml(newsTitle) + '"';
            if (safeNewsLink) {
                newsMarker = '<a href="' + escapeHtml(safeNewsLink) + '" target="_blank" rel="noopener noreferrer" style="' + markerStyle + '"' + markerTitle + '>' + sentimentEmoji + '</a>';
            } else {
                newsMarker = '<span style="' + markerStyle + '"' + markerTitle + '>' + sentimentEmoji + '</span>';
            }
        }

        // Build indicator HTML
        let indicatorHtml = '';
        if (bbUpperPercent && bbLowerPercent) {
            indicatorHtml += '<div style="position: absolute; bottom: ' + bbLowerPercent + '%; width: 100%; height: ' + (bbUpperPercent - bbLowerPercent) + '%; background: rgba(167, 139, 250, 0.1); border-top: 0.5px solid rgba(167, 139, 250, 0.5); border-bottom: 0.5px solid rgba(167, 139, 250, 0.5);"></div>';
        }
        if (sma50Percent) {
            indicatorHtml += '<div style="position: absolute; bottom: ' + sma50Percent + '%; width: 100%; height: 1px; background: #f59e0b;"></div>';
        }
        if (sma20Percent) {
            indicatorHtml += '<div style="position: absolute; bottom: ' + sma20Percent + '%; width: 100%; height: 1px; background: #3b82f6;"></div>';
        }

        return '<div style="flex: 1; position: relative; height: 100%;" title="' + escapeHtml(dateLabel) + ': O:$' + open.toFixed(2) + ' H:$' + high.toFixed(2) + ' L:$' + low.toFixed(2) + ' C:$' + close.toFixed(2) + '">' +
            newsMarker +
            indicatorHtml +
            '<div style="position: absolute; bottom: ' + wickTop + '%; width: 2px; height: ' + wickHeight + '%; background: ' + color + '; left: 50%; transform: translateX(-50%);"></div>' +
            '<div style="position: absolute; bottom: ' + bodyTop + '%; width: 100%; height: ' + bodyHeight + '%; background: ' + color + '; opacity: 0.8; border: 1px solid ' + color + ';"></div>' +
            '</div>';
    }).join('');

    const dateLabelsHtml = (() => {
        const labels = [];
        const step = Math.max(1, Math.floor(prices.length / 8)); // Show ~8 dates
        for (let i = 0; i < prices.length; i += step) {
            const dateStr = prices[i].Date;
            const base = (typeof dateStr === 'string') ? dateStr.split('T')[0] : dateStr;
            const [, month, day] = base.split('-');
            labels.push('<div style="flex: 1; text-align: center;">' + escapeHtml(month) + '/' + escapeHtml(day) + '</div>');
        }
        // Always show last date
        if ((prices.length - 1) % step !== 0) {
            const dateStr = prices[prices.length - 1].Date;
            const base = (typeof dateStr === 'string') ? dateStr.split('T')[0] : dateStr;
            const [, month, day] = base.split('-');
            labels.push('<div style="flex: 1; text-align: center;">' + escapeHtml(month) + '/' + escapeHtml(day) + '</div>');
        }
        return labels.join('');
    })();

    const volumeBarsHtml = prices.map((day) => {
        const volume = day.Volume || 0;
        const volumePercent = maxVolume > 0 ? (volume / maxVolume) * 100 : 0;
        const isUp = day.Close >= day.Open;
        const color = isUp ? 'rgba(34, 197, 94, 0.6)' : 'rgba(239, 68, 68, 0.6)';

        const dateLabel = (typeof day.Date === 'string') ? day.Date.split('T')[0] : day.Date;
        return '<div style="flex: 1; position: relative; height: 100%;" title="' + escapeHtml(dateLabel) + ': Volume ' + volume.toLocaleString() + '">' +
            '<div style="position: absolute; bottom: 0; width: 100%; height: ' + volumePercent + '%; background: ' + color + ';"></div>' +
            '</div>';
    }).join('');

    const volumeDateLabelsHtml = (() => {
        const labels = [];
        const step = Math.max(1, Math.floor(prices.length / 8));
        for (let i = 0; i < prices.length; i += step) {
            const dateStr = prices[i].Date;
            const base = (typeof dateStr === 'string') ? dateStr.split('T')[0] : dateStr;
            const [, month, day] = base.split('-');
            labels.push('<div style="flex: 1; text-align: center;">' + escapeHtml(month) + '/' + escapeHtml(day) + '</div>');
        }
        if ((prices.length - 1) % step !== 0) {
            const dateStr = prices[prices.length - 1].Date;
            const base = (typeof dateStr === 'string') ? dateStr.split('T')[0] : dateStr;
            const [, month, day] = base.split('-');
            labels.push('<div style="flex: 1; text-align: center;">' + escapeHtml(month) + '/' + escapeHtml(day) + '</div>');
        }
        return labels.join('');
    })();

    const rsiBarsHtml = rsi.map(function (val, idx) {
        if (val === null) return '<div style="flex: 1;"></div>';
        const color = val > 70 ? '#b91c1c' : val < 30 ? '#15803d' : '#6b7280';
        const dateLabel = (typeof prices[idx].Date === 'string')
            ? prices[idx].Date.split('T')[0]
            : prices[idx].Date;
        return '<div style="flex: 1; height: ' + val + '%; background: ' + color + '; opacity: 0.7;" title="' + escapeHtml(dateLabel) + ': RSI ' + val.toFixed(1) + '"></div>';
    }).join('');

    const rsiDateLabelsHtml = (() => {
        const labels = [];
        const step = Math.max(1, Math.floor(rsi.length / 8));
        for (let i = 0; i < rsi.length; i += step) {
            const dateStr = prices[i].Date;
            const base = (typeof dateStr === 'string') ? dateStr.split('T')[0] : dateStr;
            const [, month, day] = base.split('-');
            labels.push('<div style="flex: 1; text-align: center;">' + escapeHtml(month) + '/' + escapeHtml(day) + '</div>');
        }
        if ((rsi.length - 1) % step !== 0) {
            const dateStr = prices[rsi.length - 1].Date;
            const base = (typeof dateStr === 'string') ? dateStr.split('T')[0] : dateStr;
            const [, month, day] = base.split('-');
            labels.push('<div style="flex: 1; text-align: center;">' + escapeHtml(month) + '/' + escapeHtml(day) + '</div>');
        }
        return labels.join('');
    })();

    const macdBarsHtml = (() => {
        const maxHist = Math.max(
            ...histogram.filter(v => v !== null && !isNaN(v)).map(v => Math.abs(v)),
            0.01,
        );
        return histogram.map(function (val, idx) {
            if (val === null || isNaN(val)) {
                return '<div style="flex: 1; background: rgba(200,200,200,0.2);"></div>';
            }
            const absVal = Math.abs(val);
            const barHeight = (absVal / maxHist) * 40;
            const color = val >= 0 ? '#047857' : '#b91c1c';
            const dateLabel = (typeof prices[idx]?.Date === 'string')
                ? prices[idx].Date.split('T')[0]
                : prices[idx]?.Date || 'N/A';

            if (val >= 0) {
                return '<div style="flex: 1; height: 100%; display: flex; align-items: center; justify-content: center;"><div style="width: 80%; height: ' + barHeight + '%; background: ' + color + '; margin-top: auto; margin-bottom: 50%; border-radius: 2px;" title="' + escapeHtml(dateLabel) + ': ' + val.toFixed(4) + '"></div></div>';
            }
            return '<div style="flex: 1; height: 100%; display: flex; align-items: center; justify-content: center;"><div style="width: 80%; height: ' + barHeight + '%; background: ' + color + '; margin-top: 50%; border-radius: 2px;" title="' + escapeHtml(dateLabel) + ': ' + val.toFixed(4) + '"></div></div>';
        }).join('');
    })();

    const macdDateLabelsHtml = (() => {
        const labels = [];
        const step = Math.max(1, Math.floor(histogram.length / 8));
        for (let i = 0; i < histogram.length; i += step) {
            const dateStr = prices[i].Date;
            const base = (typeof dateStr === 'string') ? dateStr.split('T')[0] : dateStr;
            const [, month, day] = base.split('-');
            labels.push('<div style="flex: 1; text-align: center;">' + escapeHtml(month) + '/' + escapeHtml(day) + '</div>');
        }
        if ((histogram.length - 1) % step !== 0) {
            const dateStr = prices[histogram.length - 1].Date;
            const base = (typeof dateStr === 'string') ? dateStr.split('T')[0] : dateStr;
            const [, month, day] = base.split('-');
            labels.push('<div style="flex: 1; text-align: center;">' + escapeHtml(month) + '/' + escapeHtml(day) + '</div>');
        }
        return labels.join('');
    })();

    const stochBarsHtml = stoch.map(function (val, idx) {
        if (val === null) return '<div style="flex: 1;"></div>';
        const color = val > 80 ? '#b91c1c' : val < 20 ? '#15803d' : '#6b7280';
        const dateLabel = (typeof prices[idx].Date === 'string')
            ? prices[idx].Date.split('T')[0]
            : prices[idx].Date;
        return '<div style="flex: 1; height: ' + val + '%; background: ' + color + '; opacity: 0.7;" title="' + escapeHtml(dateLabel) + ': ' + val.toFixed(1) + '"></div>';
    }).join('');

    const stochDateLabelsHtml = (() => {
        const labels = [];
        const step = Math.max(1, Math.floor(stoch.length / 8));
        for (let i = 0; i < stoch.length; i += step) {
            const dateStr = prices[i].Date;
            const base = (typeof dateStr === 'string') ? dateStr.split('T')[0] : dateStr;
            const [, month, day] = base.split('-');
            labels.push('<div style="flex: 1; text-align: center;">' + escapeHtml(month) + '/' + escapeHtml(day) + '</div>');
        }
        if ((stoch.length - 1) % step !== 0) {
            const dateStr = prices[stoch.length - 1].Date;
            const base = (typeof dateStr === 'string') ? dateStr.split('T')[0] : dateStr;
            const [, month, day] = base.split('-');
            labels.push('<div style="flex: 1; text-align: center;">' + escapeHtml(month) + '/' + escapeHtml(day) + '</div>');
        }
        return labels.join('');
    })();

    const compactVolumeBarsHtml = prices.map(function (day) {
        const volume = day.Volume || 0;
        const volumePercent = maxVolume > 0 ? (volume / maxVolume) * 100 : 0;
        const isUp = day.Close >= day.Open;
        const color = isUp ? 'rgba(34, 197, 94, 0.6)' : 'rgba(239, 68, 68, 0.6)';

        return '<div style="flex: 1; position: relative; height: 100%;" title="' + escapeHtml(day.Date) + ': Volume ' + volume.toLocaleString() + '">'
            + '<div style="position: absolute; bottom: 0; width: 100%; height: ' + volumePercent + '%; background: ' + color + ';"></div>'
            + '</div>';
    }).join('');

    const compactRsiBarsHtml = rsi.map(function (val, idx) {
        if (val === null) return '<div style="flex: 1;"></div>';
        const color = val > 70 ? '#b91c1c' : val < 30 ? '#15803d' : '#6b7280';
        return '<div style="flex: 1; height: ' + val + '%; background: ' + color + '; opacity: 0.7;" title="' + escapeHtml(prices[idx].Date) + ': RSI ' + val.toFixed(1) + '"></div>';
    }).join('');

    const compactMacdBarsHtml = (() => {
        const maxHist = Math.max(...histogram.filter(v => v !== null).map(v => Math.abs(v)), 0.0001);
        return histogram.map(function (val, idx) {
            if (val === null) return '<div style="flex: 1;"></div>';
            const h = (Math.abs(val) / maxHist) * 50;
            const color = val >= 0 ? '#15803d' : '#b91c1c';
            return '<div style="flex: 1; display: flex; align-items: flex-end; justify-content: center; height: 100%;"><div style="width: 100%; height: ' + h + '%; background: ' + color + '; opacity: 0.75;" title="' + escapeHtml(prices[idx].Date) + ': ' + val.toFixed(3) + '"></div></div>';
        }).join('');
    })();

    const compactStochBarsHtml = stoch.map(function (val, idx) {
        if (val === null) return '<div style="flex: 1;"></div>';
        const color = val > 80 ? '#b91c1c' : val < 20 ? '#15803d' : '#6b7280';
        return '<div style="flex: 1; height: ' + val + '%; background: ' + color + '; opacity: 0.7;" title="' + escapeHtml(prices[idx].Date) + ': ' + val.toFixed(1) + '"></div>';
    }).join('');

    // Create candlestick chart with technical indicators
    const chartHtml = `
        <div style="display: flex; flex-direction: column; gap: 16px;">
            <!-- Legend -->
            <div style="display: flex; gap: 20px; font-size: 0.85em; flex-wrap: wrap; padding: 12px; background: linear-gradient(135deg, #667eea 0%, #764ba2 100%); border-radius: 8px; color: white; box-shadow: 0 4px 6px rgba(0,0,0,0.1);">
                <div><span style="display: inline-block; width: 14px; height: 3px; background: #15803d; margin-right: 6px; border-radius: 2px;"></span>Up Day</div>
                <div><span style="display: inline-block; width: 14px; height: 3px; background: #b91c1c; margin-right: 6px; border-radius: 2px;"></span>Down Day</div>
                <div><span style="display: inline-block; width: 14px; height: 3px; background: #3b82f6; margin-right: 6px; border-radius: 2px;"></span>SMA 20</div>
                <div><span style="display: inline-block; width: 14px; height: 3px; background: #f59e0b; margin-right: 6px; border-radius: 2px;"></span>SMA 50</div>
                <div><span style="display: inline-block; width: 14px; height: 2px; background: #a78bfa; margin-right: 6px; border-radius: 1px;"></span>Bollinger Bands</div>
            </div>

            <!-- Chart -->
            <div style="display: flex; flex-direction: column; gap: 0;">
                <div style="display: flex; align-items: flex-end; justify-content: space-around; gap: 2px; height: 300px; padding: 16px; background: linear-gradient(to bottom, #1e293b 0%, #0f172a 100%); border-radius: 12px 12px 0 0; position: relative; box-shadow: 0 8px 16px rgba(0,0,0,0.2);">
                    ${priceBarsHtml}
                </div>
                <!-- Date Labels -->
                <div style="display: flex; justify-content: space-around; gap: 2px; padding: 4px 10px; background: #f9f9f9; border-radius: 0 0 4px 4px; font-size: 0.75em; color: #666;">
                    ${dateLabelsHtml}
                </div>
            </div>

            <!-- Volume Chart -->
            <div style="display: flex; flex-direction: column; gap: 0; margin-top: 4px;">
                <div style="display: flex; align-items: flex-end; justify-content: space-around; gap: 2px; height: 80px; padding: 10px; background: #f9f9f9; border-radius: 4px 4px 0 0;">
                    ${volumeBarsHtml}
                </div>
                <!-- Date Labels for Volume -->
                <div style="display: flex; justify-content: space-around; gap: 2px; padding: 4px 10px; background: #f9f9f9; border-radius: 0 0 4px 4px; font-size: 0.75em; color: #666;">
                    ${volumeDateLabelsHtml}
                </div>
            </div>

            <!-- RSI Oscillator -->
            <div style="padding: 14px; background: linear-gradient(135deg, #fef3c7 0%, #fde68a 100%); border-radius: 10px; box-shadow: 0 4px 6px rgba(0,0,0,0.1);">
                <div style="font-size: 0.95em; margin-bottom: 8px; font-weight: 700; color: #92400e;">📊 RSI (14)</div>
                <div style="position: relative; height: 80px; border-left: 2px solid #d97706; border-bottom: 2px solid #d97706; background: white; border-radius: 4px; padding: 4px;">
                    <div style="position: absolute; top: 20%; width: 100%; height: 1px; background: rgba(239, 68, 68, 0.3);"></div>
                    <div style="position: absolute; bottom: 20%; width: 100%; height: 1px; background: rgba(34, 197, 94, 0.3);"></div>
                    <div style="display: flex; align-items: flex-end; height: 100%; gap: 1px;">
                        ${rsiBarsHtml}
                    </div>
                </div>
                <!-- Date Labels for RSI -->
                <div style="display: flex; justify-content: space-around; gap: 1px; padding: 2px 0; font-size: 0.65em; color: #4b5563; margin-top: 2px;">
                    ${rsiDateLabelsHtml}
                </div>
            </div>

            <!-- MACD Histogram -->
            <div style="padding: 14px; background: linear-gradient(135deg, #dbeafe 0%, #bfdbfe 100%); border-radius: 10px; box-shadow: 0 4px 6px rgba(0,0,0,0.1);">
                <div style="font-size: 0.95em; margin-bottom: 8px; font-weight: 700; color: #1e40af;">📈 MACD Histogram (Count: ${histogram.length})</div>
                <div style="position: relative; height: 100px; background: white; border-radius: 4px; padding: 8px; border: 2px solid #3b82f6;">
                    <div style="position: absolute; top: 50%; left: 0; right: 0; height: 2px; background: #3b82f6; z-index: 1;"></div>
                    <div style="display: flex; align-items: flex-end; width: 100%; height: 100%; gap: 1px;">
                        ${macdBarsHtml}
                    </div>
                </div>
                <!-- Date Labels for MACD -->
                <div style="display: flex; justify-content: space-around; gap: 1px; padding: 2px 0; font-size: 0.65em; color: #4b5563; margin-top: 2px;">
                    ${macdDateLabelsHtml}
                </div>
            </div>

            <!-- Stochastic Oscillator -->
            <div style="padding: 14px; background: linear-gradient(135deg, #d1fae5 0%, #a7f3d0 100%); border-radius: 10px; box-shadow: 0 4px 6px rgba(0,0,0,0.1);">
                <div style="font-size: 0.95em; margin-bottom: 8px; font-weight: 700; color: #065f46;">📉 Stochastic (14)</div>
                <div style="position: relative; height: 80px; border-left: 2px solid #059669; border-bottom: 2px solid #059669; background: white; border-radius: 4px; padding: 4px;">
                    <div style="position: absolute; top: 20%; width: 100%; height: 1px; background: rgba(239, 68, 68, 0.3);"></div>
                    <div style="position: absolute; bottom: 20%; width: 100%; height: 1px; background: rgba(34, 197, 94, 0.3);"></div>
                    <div style="display: flex; align-items: flex-end; height: 100%; gap: 1px;">
                        ${stochBarsHtml}
                    </div>
                </div>
                <!-- Date Labels for Stochastic -->
                <div style="display: flex; justify-content: space-around; gap: 1px; padding: 2px 0; font-size: 0.65em; color: #4b5563; margin-top: 2px;">
                    ${stochDateLabelsHtml}
                </div>
            </div>

            <!-- Volume Chart -->
            <div style="display: flex; align-items: flex-end; justify-content: space-around; gap: 2px; height: 80px; padding: 10px; background: #f9f9f9; border-radius: 4px; margin-top: 4px;">
                ${compactVolumeBarsHtml}
            </div>

            <!-- RSI Oscillator -->
            <div style="padding: 10px; background: #f9f9f9; border-radius: 4px;">
                <div style="font-size: 0.9em; margin-bottom: 4px; font-weight: 600;">RSI (14)</div>
                <div style="position: relative; height: 70px; border-left: 1px solid #ccc; border-bottom: 1px solid #ccc;">
                    <div style="position: absolute; top: 20%; width: 100%; height: 1px; background: rgba(239, 68, 68, 0.3);"></div>
                    <div style="position: absolute; bottom: 20%; width: 100%; height: 1px; background: rgba(34, 197, 94, 0.3);"></div>
                    <div style="display: flex; align-items: flex-end; height: 100%; gap: 1px;">
                        ${compactRsiBarsHtml}
                    </div>
                </div>
            </div>

            <!-- MACD Histogram -->
            <div style="padding: 10px; background: #f9f9f9; border-radius: 4px;">
                <div style="font-size: 0.9em; margin-bottom: 4px; font-weight: 600;">MACD Histogram</div>
                <div style="position: relative; height: 70px; border-left: 1px solid #ccc; border-bottom: 1px solid #ccc; display: flex; align-items: center;">
                    <div style="position: absolute; top: 50%; width: 100%; height: 1px; background: #bbb;"></div>
                    <div style="display: flex; align-items: center; width: 100%; gap: 1px;">
                        ${compactMacdBarsHtml}
                    </div>
                </div>
            </div>

            <!-- Stochastic Oscillator -->
            <div style="padding: 10px; background: #f9f9f9; border-radius: 4px;">
                <div style="font-size: 0.9em; margin-bottom: 4px; font-weight: 600;">Stochastic (14)</div>
                <div style="position: relative; height: 70px; border-left: 1px solid #ccc; border-bottom: 1px solid #ccc;">
                    <div style="position: absolute; top: 20%; width: 100%; height: 1px; background: rgba(239, 68, 68, 0.3);"></div>
                    <div style="position: absolute; bottom: 20%; width: 100%; height: 1px; background: rgba(34, 197, 94, 0.3);"></div>
                    <div style="display: flex; align-items: flex-end; height: 100%; gap: 1px;">
                        ${compactStochBarsHtml}
                    </div>
                </div>
            </div>

            <!-- Stats -->
            <div style="text-align: center; margin-top: 16px; font-size: 0.9em; display: grid; grid-template-columns: repeat(auto-fit, minmax(150px, 1fr)); gap: 10px;">
                <div><strong>Latest Close:</strong> ${formatCurrency(latest.Close)}</div>
                <div><strong>High:</strong> ${formatCurrency(maxPrice)}</div>
                <div><strong>Low:</strong> ${formatCurrency(minPrice)}</div>
                <div><strong>SMA 20:</strong> ${formatCurrency(sma20[sma20.length - 1] || 0)}</div>
                <div><strong>SMA 50:</strong> ${formatCurrency(sma50[sma50.length - 1] || 0)}</div>
                <div><strong>RSI:</strong> ${rsi[rsi.length - 1] ? rsi[rsi.length - 1].toFixed(1) : 'N/A'}</div>
                <div><strong>MACD Hist:</strong> ${histogram[histogram.length - 1] ? histogram[histogram.length - 1].toFixed(3) : 'N/A'}</div>
                <div><strong>Stoch:</strong> ${stoch[stoch.length - 1] ? stoch[stoch.length - 1].toFixed(1) : 'N/A'}</div>
                <div><strong>ADX:</strong> ${adx[adx.length - 1] ? adx[adx.length - 1].toFixed(1) : 'N/A'}</div>
            </div>
        </div>
    `;

    container.innerHTML = chartHtml;
}

function renderAnalystTargets(data, container) {
    if (!data || typeof data !== 'object') {
        hideCardIfEmpty(container);
        return;
    }

    const currentPrice = parseFloat(data.current || data.currentPrice || data.current_price) || 0;

    // Helper function to evaluate analyst target metrics
    function evaluateAnalystMetric(metricName, value) {
        if (!value || value === 'N/A') return { status: 'neutral', icon: '◯', color: '#4b5563' };

        const numValue = parseFloat(String(value).replace(/[$,]/g, ''));
        if (Number.isNaN(numValue)) return { status: 'neutral', icon: '◯', color: '#4b5563' };

        switch (metricName) {
            case 'Current Price':
                return { status: 'neutral', icon: '◯', color: '#4b5563' };
            case 'Target High':
                if (currentPrice > 0) {
                    const upside = ((numValue - currentPrice) / currentPrice) * 100;
                    if (upside > 20) return { status: 'good', icon: '↑', color: '#137333' };
                    if (upside > 0) return { status: 'neutral', icon: '→', color: '#4b5563' };
                    return { status: 'bad', icon: '↓', color: '#b91c1c' };
                }
                return { status: 'neutral', icon: '◯', color: '#4b5563' };
            case 'Target Mean':
                if (currentPrice > 0) {
                    const upside = ((numValue - currentPrice) / currentPrice) * 100;
                    if (upside > 15) return { status: 'good', icon: '↑', color: '#137333' };
                    if (upside > 0) return { status: 'neutral', icon: '→', color: '#4b5563' };
                    return { status: 'bad', icon: '↓', color: '#b91c1c' };
                }
                return { status: 'neutral', icon: '◯', color: '#4b5563' };
            case 'Target Median':
                if (currentPrice > 0) {
                    const upside = ((numValue - currentPrice) / currentPrice) * 100;
                    if (upside > 15) return { status: 'good', icon: '↑', color: '#137333' };
                    if (upside > 0) return { status: 'neutral', icon: '→', color: '#4b5563' };
                    return { status: 'bad', icon: '↓', color: '#b91c1c' };
                }
                return { status: 'neutral', icon: '◯', color: '#4b5563' };
            case 'Target Low':
                if (currentPrice > 0) {
                    const downside = ((numValue - currentPrice) / currentPrice) * 100;
                    if (downside > 0) return { status: 'good', icon: '↑', color: '#137333' };
                    if (downside > -10) return { status: 'neutral', icon: '→', color: '#4b5563' };
                    return { status: 'bad', icon: '↓', color: '#b91c1c' };
                }
                return { status: 'neutral', icon: '◯', color: '#4b5563' };
            default:
                return { status: 'neutral', icon: '◯', color: '#4b5563' };
        }
    }

    const fields = {
        'Current Price': formatCurrency(data.current || data.currentPrice || data.current_price),
        'Target High': formatCurrency(data.high || data.targetHighPrice || data.target_high_price),
        'Target Mean': formatCurrency(data.mean || data.targetMeanPrice || data.target_mean_price),
        'Target Low': formatCurrency(data.low || data.targetLowPrice || data.target_low_price),
        'Target Median': formatCurrency(data.median || data.targetMedianPrice || data.target_median_price)
    };

    renderTableWithIndicators(fields, container, evaluateAnalystMetric);
}

function renderCalendar(data, container) {
    if (!data || typeof data !== 'object') {
        container.innerHTML = '<p class="text-muted">No upcoming events</p>';
        return;
    }

    // Build event list from calendar data
    const events = [];
    if (data['Dividend Date']) {
        events.push({ event: '💰 Dividend Date', date: data['Dividend Date'] });
    }
    if (data['Ex-Dividend Date']) {
        events.push({ event: '📅 Ex-Dividend Date', date: data['Ex-Dividend Date'] });
    }
    if (data['Earnings Date'] && Array.isArray(data['Earnings Date']) && data['Earnings Date'].length > 0) {
        events.push({ event: '📊 Earnings Date', date: data['Earnings Date'][0] });
    }

    if (events.length === 0) {
        hideCardIfEmpty(container);
        return;
    }

    const html = events.map(event => `
        <div class="news-item">
            <div class="news-title">${event.event}</div>
            <div class="news-meta">${escapeHtml(event.date)}</div>
        </div>
    `).join('');

    container.innerHTML = html;
}

function renderNews(data, container) {
    const items = Array.isArray(data) ? data : (data?.result || data?.news || []);
    if (!items || items.length === 0) {
        hideCardIfEmpty(container);
        return;
    }

    // Yahoo sometimes nests stories under item.content. Skip anything without
    // a usable title instead of rendering a placeholder article.
    const prepared = items.map(item => {
        const content = item.content || item;
        const title = content.title || content.headline || item.title || item.headline;
        if (!title) return null;
        const source = content.provider?.displayName
            || (typeof content.provider === 'string' ? content.provider : null)
            || content.publisher
            || item.publisher
            || item.source
            || 'Unknown source';
        const link = safeExternalUrl(
            content.canonicalUrl?.url
            || content.clickThroughUrl?.url
            || content.link
            || item.link
            || item.url
        );
        const ts = content.pubDate
            || content.publish_time
            || item.pubDate
            || item.publishedAt
            || item.providerPublishTime;
        let date = null;
        if (ts) {
            const parsed = new Date(typeof ts === 'number' ? ts * 1000 : ts);
            if (!isNaN(parsed.getTime())) date = parsed;
        }
        return { title, source, link, date };
    }).filter(Boolean);

    if (!prepared.length) {
        hideCardIfEmpty(container);
        return;
    }

    // Store news globally with dates for price chart markers
    window.newsArticles = prepared.map(article => ({
        date: article.date,
        dateStr: article.date ? article.date.toISOString().split('T')[0] : null,
        title: article.title,
        link: article.link,
        sentiment: 'neutral' // Will be updated by sentiment analysis
    })).filter(article => article.date);

    const html = prepared.slice(0, 5).map((article, index) => {
        const dateStr = article.date ? article.date.toLocaleDateString() : '';
        const idDate = dateStr ? dateStr.replace(/\//g, '-') : 'undated';
        const safeLink = safeExternalUrl(article.link);
        const titleHtml = safeLink
            ? `<a href="${escapeHtml(safeLink)}" target="_blank" rel="noopener noreferrer" class="news-title">${escapeHtml(article.title)}</a>`
            : `<span class="news-title">${escapeHtml(article.title)}</span>`;
        return `<div class="news-item" id="news-${escapeHtml(idDate)}-${index}">
            ${titleHtml}
            <div class="news-meta">${escapeHtml(article.source)}${dateStr ? ' • ' + escapeHtml(dateStr) : ''}</div>
        </div>`;
    }).join('');

    container.innerHTML = html;

    // If price chart already rendered, refresh it so news markers appear.
    const priceHistoryContainer = document.getElementById('price-history-data');
    if (priceHistoryContainer && window.lastPriceData) {
        renderPriceHistory(window.lastPriceData, priceHistoryContainer);
    }
}

function renderOptionChain(data, container) {
    const toRowsFromColumns = (columns, side) => {
        if (!columns || typeof columns !== 'object') return [];
        const indices = new Set();
        Object.values(columns).forEach(col => {
            if (col && typeof col === 'object') {
                Object.keys(col).forEach(idx => indices.add(idx));
            }
        });
        return Array.from(indices)
            .sort((a, b) => Number(a) - Number(b))
            .map(idx => {
                const row = {};
                Object.entries(columns).forEach(([key, values]) => {
                    if (values && typeof values === 'object' && idx in values) {
                        row[key] = values[idx];
                    }
                });
                if (side) row.side = side;
                return row;
            });
    };
    const normalize = (raw) => {
        if (!raw) return [];
        const rows = [];
        const pushRows = (obj, side) => {
            if (!obj) return;
            if (Array.isArray(obj)) {
                obj.forEach(r => rows.push(side ? { ...r, side } : r));
            } else {
                rows.push(...toRowsFromColumns(obj, side));
            }
        };
        if (raw.calls || raw.puts) {
            pushRows(raw.calls, 'Call');
            pushRows(raw.puts, 'Put');
        } else {
            pushRows(raw, null);
        }
        return rows;
    };
    const pick = (row, keys) => {
        for (const key of keys) {
            if (row[key] !== undefined && row[key] !== null) return row[key];
        }
        return null;
    };
    const formatNum = (val, decimals = 2) => {
        const num = Number(val);
        if (val === null || val === undefined || !Number.isFinite(num)) return '—';
        return num.toFixed(decimals);
    };
    const formatInt = (val) => {
        const num = Number(val);
        if (val === null || val === undefined || !Number.isFinite(num)) return '—';
        return num.toLocaleString();
    };
    const formatIV = (val) => {
        const num = Number(val);
        if (val === null || val === undefined || !Number.isFinite(num)) return '—';
        return num > 5 ? `${num.toFixed(2)}` : `${(num * 100).toFixed(1)}%`;
    };
    const rows = normalize(data)
        .map(r => ({
            side: pick(r, ['side']),
            contract: pick(r, ['contractSymbol', 'symbol']),
            strike: pick(r, ['strike', 'Strike']),
            last: pick(r, ['lastPrice', 'LastPrice', 'last']),
            bid: pick(r, ['bid', 'Bid']),
            ask: pick(r, ['ask', 'Ask']),
            change: pick(r, ['change', 'Change']),
            percentChange: pick(r, ['percentChange', 'PercentChange']),
            volume: pick(r, ['volume', 'Volume']),
            openInterest: pick(r, ['openInterest', 'OpenInterest']),
            impliedVol: pick(r, ['impliedVolatility', 'ImpliedVolatility', 'impliedVol']),
            inTheMoney: pick(r, ['inTheMoney', 'inTheMoneyFlag', 'ITM']),
            lastTrade: pick(r, ['lastTradeDate', 'lastTrade', 'lastTradeDateTime'])
        }))
        .filter(r => r.contract || r.strike !== undefined)
        .sort((a, b) => (Number(a.strike) || 0) - (Number(b.strike) || 0));

    if (!rows.length) {
        hideCardIfEmpty(container);
        return;
    }

    // Separate calls and puts
    const calls = rows.filter(r => (r.side || 'Call') === 'Call').slice(0, 15);
    const puts = rows.filter(r => (r.side || 'Call') === 'Put').slice(0, 15);

    // Create summary statistics
    function getSummaryStats(optionRows) {
        if (!optionRows.length) return null;

        const itmCount = optionRows.filter(r => r.inTheMoney === true || r.inTheMoney === 1).length;
        const totalVolume = optionRows.reduce((sum, r) => sum + (Number(r.volume) || 0), 0);
        const totalOI = optionRows.reduce((sum, r) => sum + (Number(r.openInterest) || 0), 0);
        const avgIV = optionRows.reduce((sum, r) => sum + (Number(r.impliedVol) || 0), 0) / optionRows.length;
        const midPrice = optionRows.find(r => formatNum(r.bid) !== '—' && formatNum(r.ask) !== '—');

        return {
            itmCount,
            totalVolume,
            totalOI,
            avgIV,
            midPrice
        };
    }

    // Evaluate option health
    function evaluateOptionMetric(metricName, value, context) {
        if (!value || value === '—') return { status: 'neutral', icon: '◯', color: '#4b5563' };

        // Summary values are formatted for display (thousands separators and
        // percentages), so normalise them before comparing against thresholds.
        const rawValue = String(value).trim();
        let numValue = parseFloat(rawValue.replace(/,/g, ''));
        if (rawValue.endsWith('%')) numValue /= 100;

        switch (metricName) {
            case 'In-The-Money':
                const itmPct = context.count > 0 ? (numValue / context.count) * 100 : 0;
                if (itmPct > 60) return { status: 'good', icon: '✓', color: '#137333' };
                if (itmPct > 30) return { status: 'neutral', icon: '◯', color: '#4b5563' };
                return { status: 'bad', icon: '✗', color: '#b91c1c' };
            case 'Total Volume':
                if (numValue > 10000) return { status: 'good', icon: '↑', color: '#137333' };
                if (numValue > 1000) return { status: 'neutral', icon: '→', color: '#4b5563' };
                return { status: 'bad', icon: '↓', color: '#b91c1c' };
            case 'Open Interest':
                if (numValue > 5000) return { status: 'good', icon: '↑', color: '#137333' };
                if (numValue > 500) return { status: 'neutral', icon: '→', color: '#4b5563' };
                return { status: 'bad', icon: '↓', color: '#b91c1c' };
            case 'Avg Implied Vol':
                if (numValue > 0.5) return { status: 'good', icon: '⚡', color: '#137333' };
                if (numValue > 0.2) return { status: 'neutral', icon: '◯', color: '#4b5563' };
                return { status: 'bad', icon: '⊗', color: '#b91c1c' };
            default:
                return { status: 'neutral', icon: '◯', color: '#4b5563' };
        }
    }

    function renderOptionSummary(sideLabel, optionRows) {
        if (!optionRows.length) return '';

        const stats = getSummaryStats(optionRows);
        if (!stats) return '';

        const summaryFields = {
            'In-The-Money': `${stats.itmCount}/${optionRows.length}`,
            'Total Volume': formatInt(stats.totalVolume),
            'Open Interest': formatInt(stats.totalOI),
            'Avg Implied Vol': formatIV(stats.avgIV)
        };

        let html = `<div style="margin-bottom: 20px;"><h4 style="margin-bottom: 12px; color: #202124; font-size: 0.95em;">${sideLabel}</h4>`;
        html += '<table style="width: 100%; border-collapse: collapse;">';

        for (const [key, value] of Object.entries(summaryFields)) {
            const evaluation = evaluateOptionMetric(key, value, { count: optionRows.length });
            const bgColor = evaluation.status === 'good' ? '#f0f8f4' :
                           evaluation.status === 'bad' ? '#fef3f2' :
                           'transparent';

            html += `
                <tr style="border-bottom: 1px solid #e0e0e0; background-color: ${bgColor}; transition: background-color 0.2s;">
                    <td style="padding: 10px 0; font-size: 0.9em; color: #202124;">${tooltip(key)}</td>
                    <td style="padding: 10px 16px; text-align: right; font-weight: 600; display: flex; align-items: center; justify-content: flex-end; gap: 8px; font-size: 0.9em;">
                        <span style="color: ${evaluation.color}; font-size: 1.1em;">${evaluation.icon}</span>
                        <span style="color: ${evaluation.color};">${value}</span>
                    </td>
                </tr>
            `;
        }

        html += '</table></div>';
        return html;
    }

    container.innerHTML = `
        <div style="font-size: 0.85em; color: var(--text-secondary, #555); margin-bottom: 16px;">
            Option chain summary with top ${Math.min(calls.length, 15)} calls and puts by strike
        </div>
        ${renderOptionSummary('📞 Call Options', calls)}
        ${renderOptionSummary('📍 Put Options', puts)}
    `;
}

// Apply sentiment to news articles without rendering UI (used during initial load)
function applyNewsSentiment(data) {
    const text = typeof data === 'string' ? data : JSON.stringify(data);

    // Parse sentiment from AI response
    const sentimentText = text.toLowerCase();
    let overallSentiment = 'neutral'; // default

    if (sentimentText.includes('positive') || sentimentText.includes('bullish') || sentimentText.includes('good')) {
        overallSentiment = 'positive';
    } else if (sentimentText.includes('negative') || sentimentText.includes('bearish') || sentimentText.includes('bad')) {
        overallSentiment = 'negative';
    }

    // Update sentiment for all news articles
    if (window.newsArticles && Array.isArray(window.newsArticles)) {
        window.newsArticles.forEach(article => {
            article.sentiment = overallSentiment;
        });
    }
}

function renderNewsSentiment(data, container) {
    const text = typeof data === 'string' ? data : JSON.stringify(data);

    // Parse sentiment from AI response and apply to articles
    applyNewsSentiment(data);

    // Parse sentiment again for UI rendering
    const sentimentText = text.toLowerCase();
    let overallSentiment = 'neutral'; // default

    if (sentimentText.includes('positive') || sentimentText.includes('bullish') || sentimentText.includes('good')) {
        overallSentiment = 'positive';
    } else if (sentimentText.includes('negative') || sentimentText.includes('bearish') || sentimentText.includes('bad')) {
        overallSentiment = 'negative';
    }

    // Render sentiment UI
    const sentimentEmoji = overallSentiment === 'positive' ? '🟢' : overallSentiment === 'negative' ? '🔴' : '⚪';
    const sentimentLabel = overallSentiment.charAt(0).toUpperCase() + overallSentiment.slice(1);
    const sentimentColor = overallSentiment === 'positive' ? '#047857' : overallSentiment === 'negative' ? '#b91c1c' : '#4b5563';

    container.innerHTML = `
        <div style="display: flex; align-items: center; gap: 12px; padding: 12px; background-color: rgba(0,0,0,0.02); border-radius: 8px; border-left: 4px solid ${sentimentColor};">
            <div style="font-size: 24px;">${sentimentEmoji}</div>
            <div>
                <div style="font-weight: 600; color: ${sentimentColor};">${sentimentLabel} Sentiment</div>
                <div style="font-size: 14px; color: #666; white-space: pre-wrap; line-height: 1.6; margin-top: 6px;">${escapeHtml(text)}</div>
            </div>
        </div>
    `;
}

// Generate and display trend prediction based on technical indicators
function renderTrendPrediction() {
    const container = document.getElementById('trend-prediction');
    if (!container) return;

    const ind = window.technicalIndicators || {};
    const currentPrice = window.currentPrice || 0;

    if (!ind || (!ind.rsi && !ind.macd)) {
        container.style.display = 'none';
        return;
    }

    // Calculate bullish/bearish signals
    let bullishSignals = 0;
    let bearishSignals = 0;
    const signals = [];

    // RSI
    if (ind.rsi !== undefined && ind.rsi !== null) {
        if (ind.rsi < 30) {
            bullishSignals++;
            signals.push('RSI oversold (buy signal)');
        } else if (ind.rsi > 70) {
            bearishSignals++;
            signals.push('RSI overbought (sell signal)');
        }
    }

    // MACD
    if (ind.macdHistogram !== undefined && ind.macdHistogram !== null) {
        if (ind.macdHistogram > 0) {
            bullishSignals++;
            signals.push('MACD bullish crossover');
        } else {
            bearishSignals++;
            signals.push('MACD bearish crossover');
        }
    }

    // Moving Averages
    if (currentPrice && ind.sma20 && ind.sma50) {
        if (currentPrice > ind.sma20 && ind.sma20 > ind.sma50) {
            bullishSignals++;
            signals.push('Price above moving averages');
        } else if (currentPrice < ind.sma20 && ind.sma20 < ind.sma50) {
            bearishSignals++;
            signals.push('Price below moving averages');
        }
    }

    // Stochastic
    if (ind.stochastic !== undefined && ind.stochastic !== null) {
        if (ind.stochastic < 20) {
            bullishSignals++;
            signals.push('Stochastic oversold');
        } else if (ind.stochastic > 80) {
            bearishSignals++;
            signals.push('Stochastic overbought');
        }
    }

    // Determine trend
    const totalSignals = bullishSignals + bearishSignals;
    let trend = 'NEUTRAL';
    let trendIcon = '→';
    let trendColor = '#6b7280';
    let borderColor = '#3b82f6';
    let bgGradient = 'linear-gradient(135deg, #f0f9ff 0%, #e0f2fe 100%)';
    let prediction = 'The market signals are mixed. Wait for clearer direction.';

    if (totalSignals > 0) {
        const bullishPercent = (bullishSignals / totalSignals) * 100;

        if (bullishPercent >= 70) {
            trend = 'BULLISH';
            trendIcon = '📈';
            trendColor = '#047857';
            borderColor = '#047857';
            bgGradient = 'linear-gradient(135deg, #d1fae5 0%, #a7f3d0 100%)';
            prediction = 'Technical indicators suggest upward momentum. Consider buying or holding.';
        } else if (bullishPercent <= 30) {
            trend = 'BEARISH';
            trendIcon = '📉';
            trendColor = '#b91c1c';
            borderColor = '#b91c1c';
            bgGradient = 'linear-gradient(135deg, #fee2e2 0%, #fecaca 100%)';
            prediction = 'Technical indicators suggest downward pressure. Consider caution.';
        } else {
            trend = 'NEUTRAL';
            trendIcon = '↔️';
            prediction = 'Mixed signals detected. Market consolidating or transitioning.';
        }
    }

    const keySignalsHtml = signals.length > 0
        ? '<div style="font-size: 0.85em; color: #6b7280; border-top: 1px solid #e5e7eb; padding-top: 12px; margin-top: 12px;">'
            + '<strong>Key Signals:</strong> ' + signals.join(', ')
            + '</div>'
        : '';

    const html = `
        <div style="padding: 20px;">
            <div style="display: flex; align-items: center; gap: 16px; margin-bottom: 16px;">
                <div style="font-size: 3em;">${trendIcon}</div>
                <div style="flex: 1;">
                    <div style="font-size: 1.4em; font-weight: 700; color: ${trendColor}; margin-bottom: 4px;">
                        Trend Prediction: ${trend}
                    </div>
                    <div style="font-size: 1em; color: #374151; line-height: 1.5;">
                        ${prediction}
                    </div>
                </div>
                <div style="text-align: right; font-size: 0.9em; color: #6b7280;">
                    <div style="font-weight: 600; color: #047857; font-size: 1.2em;">${bullishSignals}</div>
                    <div>Bullish Signals</div>
                    <div style="font-weight: 600; color: #b91c1c; font-size: 1.2em; margin-top: 8px;">${bearishSignals}</div>
                    <div>Bearish Signals</div>
                </div>
            </div>
            ${keySignalsHtml}
        </div>
    `;

    container.innerHTML = html;
    container.style.borderLeftColor = borderColor;
    container.style.background = bgGradient;
    container.style.display = 'block';
}

function renderDecisionSummary() {
    const container = document.getElementById('decision-summary-content');
    if (!container) return;

    const ticker = normalizeCompareTicker(currentTicker || document.getElementById('stock-symbol').textContent || '');
    if (!ticker) {
        renderDecisionSummaryFallback(container);
        return;
    }

    const cached = decisionEngineCache[ticker];
    if (cached && typeof cached === 'object') {
        renderDecisionSummaryFromPayload(cached, container);
        return;
    }

    const portfolioQuery = encodeURIComponent(buildPortfolioContext(ticker).join(','));
    const requestSignal = activeLoadController ? activeLoadController.signal : undefined;
    const isStale = () => {
        if (requestSignal && requestSignal.aborted) return true;
        const latestTicker = normalizeCompareTicker(
            currentTicker || document.getElementById('stock-symbol').textContent || ''
        );
        return latestTicker !== ticker;
    };
    fetch(`${API_BASE_URL}/api/decision-engine/${encodeURIComponent(ticker)}?portfolio=${portfolioQuery}`, { signal: requestSignal })
        .then((response) => {
            if (!response.ok) {
                throw new Error(`HTTP ${response.status}`);
            }
            return response.json();
        })
        .then((payload) => {
            if (isStale()) {
                return;
            }
            decisionEngineCache[ticker] = payload;
            renderDecisionSummaryFromPayload(payload, container);
        })
        .catch((error) => {
            if (error && error.name === 'AbortError') {
                return;
            }
            if (isStale()) {
                return;
            }
            renderDecisionSummaryFallback(container);
        });
}

function renderDecisionSummaryFromPayload(payload, container) {
    if (!payload || typeof payload !== 'object') {
        renderDecisionSummaryFallback(container);
        return;
    }

    const toFiniteNumber = function (value) {
        const parsed = Number(value || 0);
        return Number.isFinite(parsed) ? parsed : 0;
    };
    const score = toFiniteNumber(payload.score);
    const confidence = toFiniteNumber(payload.confidence);
    const confidencePct = Math.max(0, Math.min(100, Math.round(confidence * 100)));
    const actionLabel = payload.action_label || payload.action || 'WAIT';
    const confidenceLabel = payload.confidence_label || 'LOW';
    const reasonCodes = Array.isArray(payload.reason_codes) ? payload.reason_codes : [];
    const componentScores = payload.component_scores || {};
    const momentum = toFiniteNumber(componentScores.momentum);
    const valuation = toFiniteNumber(componentScores.valuation);
    const riskNotes = Array.isArray(payload.risk_notes) ? payload.risk_notes : [];
    const riskGates = payload.risk_gates || {};

    let actionColor = '#6b7280';
    if ((payload.action || '').toUpperCase() === 'CONSIDER_LONG') actionColor = '#047857';
    if ((payload.action || '').toUpperCase() === 'REDUCE_RISK') actionColor = '#b91c1c';

    const gatePills = Object.entries(riskGates)
        .map(([gate, tripped]) => {
            if (!tripped) return '';
            const label = gate.replace(/_/g, ' ').replace(/\b\w/g, (m) => m.toUpperCase());
            return `<span class="decision-pill decision-pill-bearish">Gate: ${escapeHtml(label)}</span>`;
        })
        .filter(Boolean)
        .join('');

    const reasonHtml = reasonCodes.length
        ? '<ul class="decision-notes">' + reasonCodes.slice(0, 4).map((code) => `<li>${escapeHtml(String(code).replace(/_/g, ' '))}</li>`).join('') + '</ul>'
        : '<div class="decision-fallback">No strong reason codes yet.</div>';

    const riskNoteHtml = riskNotes.length
        ? '<div class="decision-fallback" style="margin-top: 10px;">' + escapeHtml(riskNotes.slice(0, 2).join(' ')) + '</div>'
        : '';

    container.innerHTML = `
        <div class="decision-summary-head">
            <div class="decision-metrics">
                <span class="decision-pill decision-pill-neutral">Score: ${score.toFixed(1)}</span>
                <span class="decision-pill decision-pill-neutral">Confidence: ${confidencePct}% (${escapeHtml(confidenceLabel)})</span>
                <span class="decision-pill decision-pill-bullish">Momentum: ${momentum.toFixed(0)}</span>
                <span class="decision-pill decision-pill-neutral">Valuation: ${valuation.toFixed(0)}</span>
                ${gatePills}
            </div>
            <div class="decision-action" style="color: ${actionColor};">Action: ${escapeHtml(actionLabel)}</div>
        </div>
        ${reasonHtml}
        ${riskNoteHtml}
    `;
}

function renderDecisionSummaryFallback(container) {
    if (!container) return;

    const rawIndicators = window.technicalIndicators;
    const ind = rawIndicators && typeof rawIndicators === 'object' ? rawIndicators : {};
    const toFiniteNumber = function (value) {
        return typeof value === 'number' && Number.isFinite(value) ? value : null;
    };
    const currentPrice = toFiniteNumber(window.currentPrice) || 0;
    const fundamentals = fundamentalsData && typeof fundamentalsData === 'object'
        ? fundamentalsData
        : {};
    const pe = parseFloat(fundamentals.trailingPE || fundamentals.trailing_pe || '0') || 0;
    const dividend = parseFloat(fundamentals.dividendYield || fundamentals.dividend_yield || '0') || 0;

    let bullish = 0;
    let bearish = 0;
    const notes = [];

    const rsi = toFiniteNumber(ind.rsi);
    if (rsi !== null) {
        if (rsi < 35) {
            bullish += 1;
            notes.push('RSI indicates oversold conditions');
        } else if (rsi > 70) {
            bearish += 1;
            notes.push('RSI indicates overbought conditions');
        }
    }

    const macdHistogram = toFiniteNumber(ind.macdHistogram);
    if (macdHistogram !== null) {
        if (macdHistogram > 0) {
            bullish += 1;
            notes.push('MACD momentum is positive');
        } else if (macdHistogram < 0) {
            bearish += 1;
            notes.push('MACD momentum is negative');
        }
    }

    const sma20 = toFiniteNumber(ind.sma20);
    const sma50 = toFiniteNumber(ind.sma50);
    if (sma20 && sma50 && currentPrice) {
        if (currentPrice > sma20 && sma20 > sma50) {
            bullish += 1;
            notes.push('Price is above key moving averages');
        } else if (currentPrice < sma20 && sma20 < sma50) {
            bearish += 1;
            notes.push('Price is below key moving averages');
        }
    }

    if (pe > 0) {
        if (pe < 20) {
            bullish += 1;
            notes.push('Valuation appears reasonable (P/E < 20)');
        } else if (pe > 35) {
            bearish += 1;
            notes.push('Valuation is elevated (P/E > 35)');
        }
    }

    let action = 'WAIT';
    let actionColor = '#6b7280';
    if (bullish >= bearish + 2) {
        action = 'CONSIDER LONG';
        actionColor = '#047857';
    } else if (bearish >= bullish + 2) {
        action = 'REDUCE RISK';
        actionColor = '#b91c1c';
    }

    const noteHtml = notes.length > 0
        ? '<ul class="decision-notes">'
            + notes.slice(0, 3).map(function (note) { return '<li>' + escapeHtml(note) + '</li>'; }).join('')
            + '</ul>'
        : '<div class="decision-fallback">Collecting additional signals...</div>';

    container.innerHTML = `
        <div class="decision-summary-head">
            <div class="decision-metrics">
                <span class="decision-pill decision-pill-bullish">Bullish: ${bullish}</span>
                <span class="decision-pill decision-pill-bearish">Bearish: ${bearish}</span>
                <span class="decision-pill decision-pill-neutral">P/E: ${pe ? pe.toFixed(1) : 'N/A'}</span>
                <span class="decision-pill decision-pill-neutral">Dividend: ${(dividend * 100).toFixed(2)}%</span>
            </div>
            <div class="decision-action" style="color: ${actionColor};">Action: ${action}</div>
        </div>
        ${noteHtml}
    `;
}

// Fetch and display trading strategy
async function renderTradingStrategy() {
    const container = document.getElementById('trading-strategy');
    if (!container) return;

    const ticker = normalizeCompareTicker(currentTicker || document.getElementById('stock-symbol').textContent || '');
    if (!ticker) {
        container.style.display = 'none';
        return;
    }

    const requestSignal = activeLoadController ? activeLoadController.signal : undefined;
    const isStale = () => {
        if (requestSignal && requestSignal.aborted) return true;
        const latestTicker = normalizeCompareTicker(
            currentTicker || document.getElementById('stock-symbol').textContent || ''
        );
        return latestTicker !== ticker;
    };

    try {
        const response = await fetch(`${API_BASE_URL}/api/trading-strategy/${encodeURIComponent(ticker)}`, { signal: requestSignal });
        if (!response.ok) {
            throw new Error(`HTTP error! status: ${response.status}`);
        }

        const strategy = await response.json();

        if (isStale()) {
            return;
        }

        if (!strategy || !strategy.strategy_type) {
            container.style.display = 'none';
            return;
        }

        // Determine colors and styling based on strategy type
        let strategyIcon = '⏸️';
        let strategyColor = '#6b7280';
        let borderColor = '#8b5cf6';
        let bgGradient = 'linear-gradient(135deg, #faf5ff 0%, #f3e8ff 100%)';

        if (strategy.strategy_type === 'LONG') {
            strategyIcon = '📈';
            strategyColor = '#047857';
            borderColor = '#047857';
            bgGradient = 'linear-gradient(135deg, #d1fae5 0%, #a7f3d0 100%)';
        } else if (strategy.strategy_type === 'SHORT') {
            strategyIcon = '📉';
            strategyColor = '#b91c1c';
            borderColor = '#b91c1c';
            bgGradient = 'linear-gradient(135deg, #fee2e2 0%, #fecaca 100%)';
        }

        // Confidence badge
        const confidenceColor = strategy.confidence === 'HIGH' ? '#047857' :
                                strategy.confidence === 'MEDIUM' ? '#f59e0b' : '#6b7280';

        // Build exit targets HTML
        let targetsHtml = '';
        if (strategy.exit_targets && strategy.exit_targets.length > 0) {
            const targetCardsHtml = strategy.exit_targets.map(function (target) {
                const gainColor = target.gain_pct >= 0 ? '#047857' : '#b91c1c';
                const gainPrefix = target.gain_pct >= 0 ? '+' : '';
                return '<div style="background: white; padding: 12px; border-radius: 8px; box-shadow: 0 1px 3px rgba(0,0,0,0.1);">'
                    + '<div style="font-size: 0.75em; color: #6b7280; text-transform: uppercase; margin-bottom: 4px;">' + escapeHtml(target.level) + '</div>'
                    + '<div style="font-size: 1.2em; font-weight: 700; color: #1f2937;">$' + target.price.toFixed(2) + '</div>'
                    + '<div style="font-size: 0.85em; color: ' + gainColor + ';">' + gainPrefix + target.gain_pct + '%</div>'
                    + '</div>';
            }).join('');
            targetsHtml = `
                <div style="margin-top: 20px;">
                    <div style="font-weight: 600; margin-bottom: 12px; color: #374151;">Exit Targets:</div>
                    <div style="display: grid; grid-template-columns: repeat(auto-fit, minmax(150px, 1fr)); gap: 12px;">
                        ${targetCardsHtml}
                    </div>
                </div>
            `;
        }

        // Build signals HTML
        let signalsHtml = '';
        if (strategy.signals && strategy.signals.length > 0) {
            const signalItemsHtml = strategy.signals
                .slice(0, 5)
                .map(function (signal) {
                    return '<li>' + escapeHtml(signal) + '</li>';
                })
                .join('');
            signalsHtml = `
                <div style="margin-top: 16px; padding-top: 16px; border-top: 1px solid rgba(0,0,0,0.1);">
                    <div style="font-size: 0.85em; color: #6b7280;">
                        <strong>Supporting Signals:</strong><br/>
                        <ul style="margin: 8px 0; padding-left: 20px;">
                            ${signalItemsHtml}
                        </ul>
                    </div>
                </div>
            `;
        }

        const timeframeHtml = strategy.timeframe
            ? '<div style="font-size: 0.9em; color: #6b7280;">Timeframe: '
                + escapeHtml(strategy.timeframe)
                + '</div>'
            : '';

        let currentPriceCardHtml = '';
        if (strategy.current_price) {
            currentPriceCardHtml += '<div style="background: rgba(255,255,255,0.5); padding: 12px; border-radius: 8px;">'
                + '<div style="font-size: 0.75em; color: #6b7280; margin-bottom: 4px;">Current Price</div>'
                + '<div style="font-size: 1.3em; font-weight: 700; color: #1f2937;">$' + strategy.current_price.toFixed(2) + '</div>'
                + '</div>';
        }

        let entryTargetCardHtml = '';
        if (strategy.entry_target) {
            entryTargetCardHtml = '<div style="background: rgba(255,255,255,0.5); padding: 12px; border-radius: 8px;">'
                + '<div style="font-size: 0.75em; color: #6b7280; margin-bottom: 4px;">Entry Target</div>'
                + '<div style="font-size: 1.3em; font-weight: 700; color: #3b82f6;">$' + strategy.entry_target.toFixed(2) + '</div>'
                + '</div>';
        }

        let stopLossCardHtml = '';
        if (strategy.stop_loss) {
            stopLossCardHtml = '<div style="background: rgba(255,255,255,0.5); padding: 12px; border-radius: 8px;">'
                + '<div style="font-size: 0.75em; color: #6b7280; margin-bottom: 4px;">Stop Loss</div>'
                + '<div style="font-size: 1.3em; font-weight: 700; color: #b91c1c;">$' + strategy.stop_loss.toFixed(2) + '</div>'
                + '</div>';
        }

        let riskRewardCardHtml = '';
        if (strategy.risk_reward_ratio) {
            const rrColor = strategy.risk_reward_ratio >= 2 ? '#047857' : '#f59e0b';
            riskRewardCardHtml = '<div style="background: rgba(255,255,255,0.5); padding: 12px; border-radius: 8px;">'
                + '<div style="font-size: 0.75em; color: #6b7280; margin-bottom: 4px;">Risk/Reward</div>'
                + '<div style="font-size: 1.3em; font-weight: 700; color: ' + rrColor + ';">' + strategy.risk_reward_ratio.toFixed(2) + ':1</div>'
                + '</div>';
        }

        const priceSectionHtml = strategy.current_price
            ? '<div style="display: grid; grid-template-columns: repeat(auto-fit, minmax(200px, 1fr)); gap: 16px; margin-bottom: 16px;">'
                + currentPriceCardHtml
                + entryTargetCardHtml
                + stopLossCardHtml
                + riskRewardCardHtml
                + '</div>'
            : '';

        const html = `
            <div style="padding: 20px;">
                <div style="display: flex; align-items: center; gap: 16px; margin-bottom: 20px;">
                    <div style="font-size: 3em;">${strategyIcon}</div>
                    <div style="flex: 1;">
                        <div style="display: flex; align-items: center; gap: 12px; margin-bottom: 4px;">
                            <div style="font-size: 1.4em; font-weight: 700; color: ${strategyColor};">
                                ${escapeHtml(strategy.strategy_type)} Strategy
                            </div>
                            <div style="display: inline-block; padding: 4px 12px; background: ${confidenceColor}; color: white; border-radius: 12px; font-size: 0.75em; font-weight: 600;">
                                ${escapeHtml(strategy.confidence)} CONFIDENCE
                            </div>
                        </div>
                        ${timeframeHtml}
                    </div>
                </div>

                ${priceSectionHtml}

                ${targetsHtml}
                ${signalsHtml}
            </div>
        `;

        container.innerHTML = html;
        container.style.borderLeftColor = borderColor;
        container.style.background = bgGradient;
        container.style.display = 'block';

    } catch (error) {
        if (error && error.name === 'AbortError') {
            return;
        }
        if (isStale()) {
            return;
        }
        console.error('Error fetching trading strategy:', error);
        container.style.display = 'none';
    }
}

function renderTechnicalSignals(_data, container) {
    const ind = window.technicalIndicators || {};
    if (!ind || (!ind.rsi && !ind.macd && !ind.stochastic)) {
        container.innerHTML = '<p class="text-muted">Load price history to see signals</p>';
        return;
    }
    const rsiSignal = ind.rsi > 70 ? 'Overbought' : ind.rsi < 30 ? 'Oversold' : 'Neutral';
    const macdSignal = ind.macdHistogram && ind.macdHistogram !== null ? (ind.macdHistogram > 0 ? 'Bullish' : 'Bearish') : 'Neutral';
    const stochSignal = ind.stochastic > 80 ? 'Overbought' : ind.stochastic < 20 ? 'Oversold' : 'Neutral';
    const adxSignal = ind.adx && ind.adx > 25 ? 'Trending' : 'Weak Trend';
    const smaSignal = (window.currentPrice || 0) > (ind.sma20 || 0) && (ind.sma20 || 0) > (ind.sma50 || 0) ? 'Bullish' : (window.currentPrice || 0) < (ind.sma20 || 0) && (ind.sma20 || 0) < (ind.sma50 || 0) ? 'Bearish' : 'Mixed';

    const indicator = (emoji, label, value, signal, thresholds = {}) => {
        const signalColor = signal === 'Overbought' || signal === 'Bearish' ? '#b91c1c' :
                           signal === 'Oversold' || signal === 'Bullish' ? '#047857' :
                           signal === 'Trending' ? '#3b82f6' : '#6b7280';

        // Determine fill percentage for visual bar
        let fillPercent = 0;
        if (thresholds.min !== undefined && thresholds.max !== undefined) {
            fillPercent = Math.max(0, Math.min(100, ((parseFloat(value) - thresholds.min) / (thresholds.max - thresholds.min)) * 100));
        }

        const barColor = signal === 'Overbought' ? '#b91c1c' : signal === 'Oversold' ? '#047857' : '#3b82f6';
        const barRgb = barColor === '#b91c1c'
            ? '239,68,68'
            : barColor === '#047857'
                ? '16,185,129'
                : '59,130,246';
        const techBarHtml = thresholds.min !== undefined
            ? '<div class="tech-bar" style="background: linear-gradient(90deg, '
                + barColor + ' 0%, '
                + barColor + ' ' + fillPercent + '%, '
                + 'rgba(' + barRgb + ',0.1) ' + fillPercent + '%, '
                + 'rgba(' + barRgb + ',0.1) 100%);"></div>'
            : '';

        return `
            <div class="tech-indicator-card">
                <div class="tech-header">
                    <span class="tech-emoji">${emoji}</span>
                    <span class="tech-label">${tooltip(label)}</span>
                </div>
                <div class="tech-value-row">
                    <div class="tech-value">${value}</div>
                    <div class="tech-signal" style="color: ${signalColor};">${signal}</div>
                </div>
                ${techBarHtml}
            </div>
        `;
    };

    const indicatorsHtml = [
        indicator('📊', 'RSI (14)', ind.rsi ? ind.rsi.toFixed(1) : 'N/A', rsiSignal, { min: 0, max: 100 }),
        indicator('📈', 'MACD', ind.macd ? ind.macd.toFixed(3) : 'N/A', macdSignal),
        indicator('🎯', 'Stochastic', ind.stochastic ? ind.stochastic.toFixed(1) : 'N/A', stochSignal, { min: 0, max: 100 }),
        indicator('📍', 'ADX', ind.adx ? ind.adx.toFixed(1) : 'N/A', adxSignal, { min: 0, max: 50 }),
        indicator('💰', 'SMA 20', ind.sma20 ? formatCurrency(ind.sma20) : 'N/A', smaSignal),
        indicator('💰', 'SMA 50', ind.sma50 ? formatCurrency(ind.sma50) : 'N/A', smaSignal),
        indicator('🎁', 'BB Upper', ind.bbUpper ? formatCurrency(ind.bbUpper) : 'N/A', '-'),
        indicator('🎁', 'BB Lower', ind.bbLower ? formatCurrency(ind.bbLower) : 'N/A', '-'),
    ].join('');

    const html = `
        <div class="tech-indicators-grid">
            ${indicatorsHtml}
        </div>
    `;
    container.innerHTML = html;
}

function formatCurrency(value) {
    if (value === null || value === undefined) return 'N/A';
    const num = Number(value);
    if (!Number.isFinite(num)) return 'N/A';
    return '$' + num.toFixed(2);
}

function formatNumber(value) {
    if (value === null || value === undefined) return 'N/A';
    const num = Number(value);
    if (!Number.isFinite(num)) return 'N/A';
    return num.toFixed(2);
}

function formatPercent(value) {
    if (value === null || value === undefined) return 'N/A';
    const num = Number(value);
    if (!Number.isFinite(num)) return 'N/A';
    return (num * 100).toFixed(2) + '%';
}

function formatLargeNumber(value) {
    if (value === null || value === undefined) return 'N/A';
    const num = Number(value);
    if (!Number.isFinite(num)) return 'N/A';
    if (num >= 1e12) return '$' + (num / 1e12).toFixed(2) + 'T';
    if (num >= 1e9) return '$' + (num / 1e9).toFixed(2) + 'B';
    if (num >= 1e6) return '$' + (num / 1e6).toFixed(2) + 'M';
    return '$' + num.toLocaleString();
}

function escapeHtml(text) {
    return String(text ?? '')
        .replace(/&/g, '&amp;')
        .replace(/</g, '&lt;')
        .replace(/>/g, '&gt;')
        .replace(/\x22/g, '&quot;')
        .replace(/\x27/g, '&#39;');
}

// Shared guard for provider-supplied links: only absolute http:// and
// https:// URLs may become hrefs. Missing or unsafe values return ''.
function safeExternalUrl(value) {
    if (typeof value !== 'string') return '';
    const trimmed = value.trim();
    if (!trimmed || /[\u0000-\u001F\u007F]/.test(trimmed)) return '';
    if (!/^https?:\/\/[^\s/?#]+(?:[/?#]\S*)?$/i.test(trimmed)) return '';
    return trimmed;
}

// Tooltip system for explaining metrics to non-traders
const METRIC_TOOLTIPS = {
    // Fundamentals
    'Market Cap': 'Total value of company shares. Larger = more established companies.',
    'P/E Ratio': 'Price relative to earnings. Lower = potentially undervalued, higher = growing expectations.',
    'Forward P/E': 'P/E using projected earnings. Shows expected valuation.',
    'PEG Ratio': 'P/E relative to growth rate. Below 1.0 suggests good value.',
    'Price/Book': 'Stock price vs company assets. Below 1.0 = trading below net assets.',
    'Dividend Yield': 'Annual dividend as % of stock price. Higher = more income to shareholders.',
    '52 Week High': 'Highest price in past year. Current position in yearly range.',
    '52 Week Low': 'Lowest price in past year. Shows support levels.',

    // Analyst Targets
    'Current Price': 'Today\'s closing price for the stock.',
    'Target High': 'Most bullish analyst price target.',
    'Target Mean': 'Average of all analyst price targets.',
    'Target Low': 'Most bearish analyst price target.',
    'Target Median': 'Middle analyst price target.',

    // Technical Signals
    'RSI (14)': 'Momentum indicator (0-100). >70 = overbought, <30 = oversold.',
    'MACD': 'Trend-following momentum indicator. Positive = bullish, negative = bearish.',
    'Stochastic': 'Momentum indicator (0-100). Compares closing price to price range.',
    'ADX': 'Trend strength (0-50). >25 = strong trend, <20 = weak trend.',
    'SMA 20': '20-day moving average. Price above = uptrend.',
    'SMA 50': '50-day moving average. Longer-term trend indicator.',
    'BB Upper': 'Bollinger Band upper limit. Support/resistance level.',
    'BB Lower': 'Bollinger Band lower limit. Support/resistance level.',

    // Option Chain
    'In-The-Money': 'Options with intrinsic value. Call: strike < price, Put: strike > price.',
    'Total Volume': 'Number of contracts traded today. Higher = more active trading.',
    'Open Interest': 'Unclosed contracts. Higher = more liquid options.',
    'Avg Implied Vol': 'Market expectation of price volatility. Higher = more uncertainty.'
};

function tooltip(text) {
    const tooltipText = METRIC_TOOLTIPS[text] || '';
    if (!tooltipText) return text;
    return `<span class="tooltip-wrapper" data-tooltip="${escapeHtml(tooltipText)}">${text}</span>`;
}


// Load AI Selected BUYs on landing page
async function loadAIBuys() {
    const container = document.getElementById('ai-buys-container');
    if (!container) return;

    try {
        // Reuse the screener promise from loadAllStocks instead of fetching twice.
        const data = await fetchUndervaluedStocks();

        let stocks = [];

        // Process undervalued stocks
        if (data) {
            if (Array.isArray(data)) {
                stocks.push(...data);
            } else if (data.stocks && Array.isArray(data.stocks)) {
                stocks.push(...data.stocks);
            } else if (data.data && Array.isArray(data.data)) {
                stocks.push(...data.data);
            } else if (typeof data === 'object') {
                stocks.push(...Object.keys(data).slice(0, 10));
            }
        }

        if (!stocks || stocks.length === 0) {
            container.innerHTML = '<div style="color: var(--text-secondary); font-size: 13px;">No recommendations available</div>';
            return;
        }

        // Extract tickers and remove duplicates
        const tickers = Array.from(new Set(
            stocks.slice(0, 20).map(item => {
                if (typeof item === 'string') return item.trim().toUpperCase();
                if (!item || typeof item !== 'object') return null;
                const rawTicker = item.ticker || item.symbol;
                return rawTicker ? String(rawTicker).trim().toUpperCase() : null;
            }).filter(Boolean)
        ));

          container.innerHTML = tickers.map(ticker => `
              <div class="ai-buy-ticker" id="ticker-box-${escapeHtml(ticker)}" data-ticker="${escapeHtml(ticker)}" title="Analyze ${escapeHtml(ticker)}">
                <span class="ticker-symbol">${escapeHtml(ticker)}</span>
                <span class="ticker-price" id="price-${escapeHtml(ticker)}">...</span>
                <span class="dividend-badge" id="dividend-${escapeHtml(ticker)}" style="display: none; margin-left: 4px; font-size: 12px; color: #047857;">💰</span>
            </div>
        `).join('');

          container.querySelectorAll('.ai-buy-ticker[data-ticker]').forEach((tickerBox) => {
              tickerBox.addEventListener('click', () => {
                  const ticker = tickerBox.getAttribute('data-ticker');
                  if (!ticker) return;
                  handleTickerClick(ticker);
              });
          });

        // Fetch prices and dividend info for each ticker, reusing anything
        // loadAllStocks already requested.
        await Promise.all(tickers.map(async (ticker) => {
            const priceData = await fetchLandingFundamentals(ticker);
            const price = priceData && (priceData.currentPrice || priceData.current_price || priceData.regularMarketPrice);
            const priceEl = document.getElementById(`price-${ticker}`);
            if (priceEl && price) {
                priceEl.textContent = formatCurrency(price);
            } else if (priceEl) {
                priceEl.textContent = '';
            }
            if (!priceData) return;

            // Check for dividend
            const dividendYield = priceData.dividendYield || priceData.dividend_yield;
            const trailingAnnualDividendRate = priceData.trailingAnnualDividendRate || priceData.trailing_annual_dividend_rate;
            const hasDividend = (dividendYield && dividendYield > 0) || (trailingAnnualDividendRate && trailingAnnualDividendRate > 0);

            const tickerBox = document.getElementById(`ticker-box-${ticker}`);
            const dividendBadge = document.getElementById(`dividend-${ticker}`);

            if (hasDividend && tickerBox) {
                // Apply green gradient background
                tickerBox.style.background = 'linear-gradient(135deg, #d1fae5 0%, #a7f3d0 100%)';
                tickerBox.style.borderLeft = '4px solid #047857';
                if (dividendBadge) dividendBadge.style.display = 'inline';
            }
        }));
    } catch (error) {
        console.error('Error loading AI buys:', error);
        container.innerHTML = '<div style="color: var(--text-secondary); font-size: 13px;">Unable to load recommendations</div>';
    }
}

// Handle clicking a ticker in AI Buys section
function handleTickerClick(ticker) {
    if (!ticker) return;
    hideError();
    currentTicker = ticker;
    tickerInput.value = ticker;
    loadStockData(ticker);
}

// Initialize
document.addEventListener('DOMContentLoaded', () => {
    initializeResultsSectionNav();
    initializeRevisitMarkerToggle();

    document.addEventListener('keydown', (event) => {
        const activeTag = document.activeElement && document.activeElement.tagName
            ? document.activeElement.tagName.toLowerCase()
            : '';
        const isTyping = activeTag === 'input' || activeTag === 'textarea';

        if (event.key === '/' && !event.ctrlKey && !event.metaKey && !event.altKey && !isTyping) {
            event.preventDefault();
            if (!unifiedPage.classList.contains('hidden')) {
                tickerInput.focus();
            } else {
                tickerInputCompact.focus();
            }
        }

        if ((event.ctrlKey || event.metaKey) && event.key.toLowerCase() === 'k') {
            event.preventDefault();
            if (!unifiedPage.classList.contains('hidden')) {
                tickerInput.focus();
                tickerInput.select();
            } else {
                tickerInputCompact.focus();
                tickerInputCompact.select();
            }
        }
    });

    // Check if ticker is in URL parameters
    const urlParams = new URLSearchParams(window.location.search);
    const tickerParam = urlParams.get('ticker');

    if (tickerParam) {
        // Auto-search for the ticker from URL (use replaceState to avoid duplicate history)
        const ticker = tickerParam.trim().toUpperCase();
        tickerInput.value = ticker;
        currentTicker = ticker;
        loadStockData(ticker, true); // true = replaceHistory
    } else {
        // Normal landing page - load all stocks
        tickerInput.focus();
        loadAllStocks();
        loadAIBuys();
    }
});

