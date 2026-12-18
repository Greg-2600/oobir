"""Static UI contract tests for frontend HTML/JS assets."""

import re
import unittest
from html.parser import HTMLParser
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
WEB_DIR = REPO_ROOT / "web"


class HTMLIDParser(HTMLParser):
    """HTML parser extracting element IDs while ignoring script and style bodies."""

    def __init__(self):
        super().__init__()
        self.ids: list[str] = []
        self._in_script = False
        self._in_style = False

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        tag_lower = tag.lower()
        if tag_lower == "script":
            self._in_script = True
        elif tag_lower == "style":
            self._in_style = True

        if not self._in_script and not self._in_style:
            for attr, val in attrs:
                if attr.lower() == "id" and val:
                    self.ids.append(val)

    def handle_endtag(self, tag: str) -> None:
        tag_lower = tag.lower()
        if tag_lower == "script":
            self._in_script = False
        elif tag_lower == "style":
            self._in_style = False


class TestIndexPageContracts(unittest.TestCase):
    """Ensure index page keeps expected UX structure."""

    def test_results_section_nav_exists_with_expected_targets(self):
        """Results page should include sticky section chips for fast navigation."""
        html = (WEB_DIR / "index.html").read_text(encoding="utf-8")

        self.assertIn('class="results-section-nav"', html)
        self.assertIn('id="back-button"', html)
        self.assertIn('id="exploration-rail"', html)
        self.assertIn('id="compare-panel"', html)
        self.assertIn('id="since-last-view"', html)
        self.assertIn('id="revisit-marker-toggle"', html)
        self.assertIn('id="revisit-marker-toggle-status"', html)

        expected_targets = [
            "section-overview",
            "decision-summary",
            "section-price-history",
            "section-fundamentals",
            "section-analyst-targets",
            "section-news",
            "section-options",
            "ml-prediction-card",
        ]

        for target in expected_targets:
            self.assertIn(f'data-target="{target}"', html)

    def test_index_ids_are_unique(self):
        """Duplicate id values can break section-nav and document lookups."""
        html = (WEB_DIR / "index.html").read_text(encoding="utf-8")
        parser = HTMLIDParser()
        parser.feed(html)
        ids = parser.ids

        duplicates = sorted({value for value in ids if ids.count(value) > 1})
        self.assertEqual(duplicates, [], f"Duplicate id values found: {duplicates}")

    def test_landing_page_market_radar_exists(self):
        """Landing page should expose the market radar panel."""
        html = (WEB_DIR / "index.html").read_text(encoding="utf-8")

        self.assertIn('class="market-radar-section"', html)
        self.assertIn('id="market-radar-grid"', html)

    def test_landing_page_has_market_briefing_promo(self):
        """Landing page should feature the Market Briefing dashboard."""
        html = (WEB_DIR / "index.html").read_text(encoding="utf-8")

        self.assertIn('class="briefing-promo"', html)
        self.assertIn('href="dashboard.html"', html)
        self.assertIn("Market Briefing", html)


class TestStaticPageIdUniqueness(unittest.TestCase):
    """Ensure every static HTML page has unique element id attributes."""

    def test_every_static_html_page_has_unique_ids(self):
        """All web/*.html pages (ignoring script/style bodies) must have unique ids."""
        html_files = sorted(WEB_DIR.glob("*.html"))
        self.assertTrue(len(html_files) > 0, "No HTML files found in web/")

        failures = {}
        for path in html_files:
            html = path.read_text(encoding="utf-8")
            parser = HTMLIDParser()
            parser.feed(html)
            ids = parser.ids
            duplicates = sorted({val for val in ids if ids.count(val) > 1})
            if duplicates:
                failures[path.name] = duplicates

        self.assertEqual(
            failures,
            {},
            f"Duplicate id attributes found across static pages: {failures}",
        )

    def test_duplicate_id_check_fails_on_duplicates(self):
        """Verify HTMLIDParser and uniqueness check correctly identify duplicate IDs."""
        markup_with_dup = '<div id="test-id"></div><span id="test-id"></span>'
        parser = HTMLIDParser()
        parser.feed(markup_with_dup)
        duplicates = sorted({val for val in parser.ids if parser.ids.count(val) > 1})
        self.assertEqual(duplicates, ["test-id"])

    def test_duplicate_id_check_ignores_script_and_style_ids(self):
        """Verify IDs inside <script> and <style> tags are ignored."""
        markup_with_scripts = (
            '<div id="good-id"></div>'
            "<script>const x = '<div id=\"script-id\"></div>';</script>"
            "<style>#style-id { color: red; }</style>"
        )
        parser = HTMLIDParser()
        parser.feed(markup_with_scripts)
        self.assertEqual(parser.ids, ["good-id"])

    def test_unique_ids_pass(self):
        """Verify unique element IDs pass without failure."""
        unique_markup = '<div id="a"></div><div id="b"></div>'
        parser = HTMLIDParser()
        parser.feed(unique_markup)
        duplicates = sorted({val for val in parser.ids if parser.ids.count(val) > 1})
        self.assertEqual(duplicates, [])


class TestAppJsContracts(unittest.TestCase):
    """Ensure app.js includes UX behavior we rely on."""

    def test_results_section_nav_logic_present(self):
        """Section chips should be wired with smooth-scroll and active-state updates."""
        js = (WEB_DIR / "app.js").read_text(encoding="utf-8")

        self.assertIn("function initializeResultsSectionNav()", js)
        self.assertIn("IntersectionObserver", js)
        self.assertIn(".section-chip[data-target]", js)

    def test_exploration_rail_logic_present(self):
        """Results flow should surface back/recent exploration shortcuts."""
        js = (WEB_DIR / "app.js").read_text(encoding="utf-8")

        self.assertIn("const RECENT_TICKERS_KEY = 'oobir_recent_tickers'", js)
        self.assertIn("function readStoredArray(key)", js)
        self.assertIn("function writeStoredArray(key, values)", js)
        self.assertIn("const LAST_VIEW_SNAPSHOTS_KEY = 'oobir_last_view_snapshots'", js)
        self.assertIn(
            "const SHOW_REVISIT_MARKERS_KEY = 'oobir_show_revisit_markers'", js
        )
        self.assertIn("function readStoredObject(key)", js)
        self.assertIn("function writeStoredObject(key, value)", js)
        self.assertIn(
            "function renderSinceLastViewBadge(ticker, currentPrice, viewToken)", js
        )
        self.assertIn("Compared against your previous viewed price", js)
        self.assertIn("function renderSeenMarker(ticker)", js)
        self.assertIn("function initializeRevisitMarkerToggle()", js)
        self.assertIn("function setRevisitMarkersEnabled(enabled)", js)
        self.assertIn("function pushRecentTicker(ticker)", js)
        self.assertIn("function getRecentTickers(limit = 5)", js)
        self.assertIn("function renderComparePanel(activeTicker)", js)
        self.assertIn("function addTickerToCompare(ticker)", js)
        self.assertIn("function getCompareSets()", js)
        self.assertIn("function saveCurrentCompareSet(name, tickers)", js)
        self.assertIn("function applyCompareSet(name, activeTicker)", js)
        self.assertIn("function renderCompareSetsMarkup()", js)
        self.assertIn("function renderMarketRadar(stocks)", js)
        self.assertIn("function radarReason(groupKey, item, rank)", js)
        self.assertIn("function buildSparklineSvg(series)", js)
        self.assertIn("function populateSparklineNodes(root)", js)
        self.assertIn("market-radar-item-why", js)
        self.assertIn("compare-sets-list", js)
        self.assertIn("function renderExplorationRail(ticker)", js)
        self.assertIn("exploration-rail", js)
        self.assertIn("recentTickers", js)

    def test_stocks_page_uses_registered_screener_route(self):
        """The stock page must call routes the GET-only web proxy can serve."""
        html = (WEB_DIR / "stocks.html").read_text(encoding="utf-8")
        self.assertNotIn("/api/featured-tickers", html)
        self.assertNotIn("/api/screen-undervalued-growth", html)
        self.assertIn("/api/screen-undervalued`", html)

    def test_app_js_uses_registered_screener_route(self):
        """The shared app script must not call routes that are not registered."""
        js = (WEB_DIR / "app.js").read_text(encoding="utf-8")
        self.assertNotIn("/api/screen-undervalued-growth", js)
        self.assertIn("/api/screen-undervalued`", js)

    def test_keyboard_shortcuts_present(self):
        """Keyboard shortcuts should support fast search focus."""
        js = (WEB_DIR / "app.js").read_text(encoding="utf-8")

        self.assertIn("event.key === '/'", js)
        self.assertIn("event.key.toLowerCase() === 'k'", js)
        self.assertIn("event.ctrlKey || event.metaKey", js)


class TestBrowserApiContracts(unittest.TestCase):
    """Browser calls must use GET routes the web proxy can forward."""

    def test_holdings_pages_use_get_batch_fundamentals(self):
        for page in ("portfolio.html", "watchlist.html", "dividends.html"):
            with self.subTest(page=page):
                html = (WEB_DIR / page).read_text(encoding="utf-8")
                self.assertIn("/api/batch/fundamentals?symbols=", html)
                self.assertNotIn("method: 'POST'", html)
                self.assertNotIn('method: "POST"', html)

    def test_holdings_pages_parse_symbol_keyed_batch_fundamentals(self):
        """GET batch fundamentals returns a symbol-keyed object, not a results array."""
        for page in ("portfolio.html", "watchlist.html"):
            with self.subTest(page=page):
                html = (WEB_DIR / page).read_text(encoding="utf-8")
                self.assertIn("/api/batch/fundamentals?symbols=", html)
                self.assertNotIn("method: 'POST'", html)
                self.assertNotIn('method: "POST"', html)
                self.assertIn("Object.entries(data)", html)
                self.assertIn("!s.error", html)
                self.assertNotIn("data.results", html)


class TestSearchPageContracts(unittest.TestCase):
    """Ensure search page keeps recent ticker and quick-nav behavior."""

    def test_search_page_recent_ticker_support_present(self):
        """Search page should persist and render recent ticker chips."""
        html = (WEB_DIR / "search.html").read_text(encoding="utf-8")

        self.assertIn("oobir_recent_tickers", html)
        self.assertIn('id="recent-wrap"', html)
        self.assertIn("function renderRecentTickers()", html)

    def test_search_page_top_nav_links_present(self):
        """Search page should mount the shared top-level navigation."""
        html = (WEB_DIR / "search.html").read_text(encoding="utf-8")
        nav_js = (WEB_DIR / "nav.js").read_text(encoding="utf-8")

        self.assertIn('class="app-header"', html)
        self.assertIn('class="app-nav"', html)
        self.assertIn("data-nav", html)
        self.assertIn('<script src="nav.js"></script>', html)
        for href in [
            "search.html",
            "index.html",
            "screener.html",
            "markets.html",
            "crypto.html",
            "metals.html",
            "commodities.html",
        ]:
            self.assertIn(f"href: '{href}'", nav_js)


# ---------------------------------------------------------------------------
# Shared nav contract helpers
# ---------------------------------------------------------------------------

CANONICAL_NAV_HREFS = [
    "search.html",
    "index.html",
    "screener.html",
    "markets.html",
    "sectors.html",
    "stocks.html",
    "predictions.html",
    "money-flow.html",
    "dividends.html",
    "crypto.html",
    "metals.html",
    "commodities.html",
    "portfolio.html",
    "watchlist.html",
    "options.html",
    "backtest.html",
    "correlations.html",
    "compare-sectors.html",
    "news-timeline.html",
    "calendar.html",
    "optimizer.html",
    "correlation-matrix.html",
    "volatility.html",
    "dashboard.html",
]

ALL_NAV_PAGES = sorted(path.name for path in WEB_DIR.glob("*.html"))


def _canonical_nav_hrefs() -> list:
    """Read the one shared nav source instead of trusting duplicated markup."""
    nav_js = (WEB_DIR / "nav.js").read_text(encoding="utf-8")
    return re.findall(r"href:\s*'([^']+)'", nav_js)


def _has_class(html: str, class_name: str) -> bool:
    """Return True when an element carries ``class_name`` among its classes.

    Matching the class *token* rather than the whole attribute string lets
    pages add their own modifier classes (e.g. ``class="app-header
    db-topbar"``) while still honouring the shared header contract.
    """
    for match in re.finditer(r'class="([^"]*)"', html):
        if class_name in match.group(1).split():
            return True
    return False


def _assert_shared_header(test_case: unittest.TestCase, html: str) -> None:
    """Assert the page mounts the shared nav include and keeps its chrome."""
    test_case.assertIn('name="viewport"', html, "viewport meta tag missing")
    test_case.assertTrue(_has_class(html, "app-nav"), "canonical app-nav missing")
    test_case.assertIn("data-nav", html, "shared nav mount hook missing")
    test_case.assertIn(
        '<script src="nav.js"></script>', html, "shared nav script missing"
    )
    # The include owns the links; pages must not duplicate the list inline.
    empty_nav = re.search(
        r"<nav[^>]*\bdata-nav\b[^>]*>\s*</nav>", html, flags=re.IGNORECASE
    )
    test_case.assertIsNotNone(
        empty_nav, "nav should be an empty shared mount point, not an inline list"
    )


class TestNavConsistency(unittest.TestCase):
    """Every page must share the same canonical nav include."""

    def _check_page(self, filename: str) -> None:
        html = (WEB_DIR / filename).read_text(encoding="utf-8")
        _assert_shared_header(self, html)

    def test_search_nav(self):
        """search.html nav is consistent."""
        self._check_page("search.html")

    def test_index_nav(self):
        """index.html nav is consistent."""
        self._check_page("index.html")

    def test_screener_nav(self):
        """screener.html nav is consistent."""
        self._check_page("screener.html")

    def test_markets_nav(self):
        """markets.html nav is consistent."""
        self._check_page("markets.html")

    def test_crypto_nav(self):
        """crypto.html nav is consistent."""
        self._check_page("crypto.html")

    def test_every_page_mounts_shared_nav(self):
        """Every HTML page should include the hook, script and viewport meta."""
        problems = []
        for name in ALL_NAV_PAGES:
            html = (WEB_DIR / name).read_text(encoding="utf-8")
            if 'name="viewport"' not in html:
                problems.append(f"{name}: missing viewport")
            if "data-nav" not in html:
                problems.append(f"{name}: missing data-nav hook")
            if '<script src="nav.js"></script>' not in html:
                problems.append(f"{name}: missing nav.js include")
        self.assertEqual(problems, [], "\n".join(problems))

    def test_canonical_link_list_lives_in_one_shared_source(self):
        """The link order should exist once, in nav.js, with Briefing last."""
        hrefs = _canonical_nav_hrefs()
        self.assertEqual(hrefs, CANONICAL_NAV_HREFS)
        self.assertEqual(len(hrefs), 24)
        self.assertEqual(hrefs[-1], "dashboard.html")

    def test_pages_do_not_duplicate_canonical_nav_links(self):
        """Pages should mount the include rather than copy the link list."""
        offenders = []
        for name in ALL_NAV_PAGES:
            html = (WEB_DIR / name).read_text(encoding="utf-8")
            for href in CANONICAL_NAV_HREFS:
                if f'<a href="{href}"' in html and "data-nav" in html:
                    # Quick-link rows are allowed, inline nav duplicates are not.
                    nav = re.search(
                        r"<nav[^>]*\bdata-nav\b[^>]*>(.*?)</nav>",
                        html,
                        flags=re.DOTALL | re.IGNORECASE,
                    )
                    if nav and f'href="{href}"' in nav.group(1):
                        offenders.append(f"{name}: {href}")
        self.assertEqual(offenders, [], "\n".join(offenders))

    def test_nav_active_logic_reads_filename_and_aliases(self):
        """nav.js should mark the current page active, including aliases."""
        nav_js = (WEB_DIR / "nav.js").read_text(encoding="utf-8")
        self.assertIn("function currentFile()", nav_js)
        self.assertIn("function activeHref()", nav_js)
        self.assertIn("'economic-calendar.html': 'calendar.html'", nav_js)
        self.assertIn("'sector-rotation.html': 'compare-sectors.html'", nav_js)
        self.assertIn("item.href === active", nav_js)
        self.assertIn("classList.add('active')", nav_js)

    def test_index_landing_and_results_navs_both_use_shared_include(self):
        """index.html has two nav regions; both must be shared mount points."""
        html = (WEB_DIR / "index.html").read_text(encoding="utf-8")
        navs = re.findall(
            r'<nav[^>]*class="[^"]*app-nav[^"]*"[^>]*>', html, flags=re.IGNORECASE
        )
        self.assertEqual(len(navs), 2)
        for opening in navs:
            self.assertIn("data-nav", opening)
        self.assertIn('class="app-nav results-top-nav" data-nav', html)

    def test_dashboard_nav(self):
        """dashboard.html nav is consistent."""
        self._check_page("dashboard.html")


class TestCryptoPageContracts(unittest.TestCase):
    """Ensure crypto.html keeps expected structure."""

    def test_crypto_page_has_grid(self):
        """Crypto page should expose the card grid."""
        html = (WEB_DIR / "crypto.html").read_text(encoding="utf-8")
        self.assertIn('id="crypto-grid"', html)

    def test_crypto_page_has_expected_tickers(self):
        """Crypto page should include major assets."""
        html = (WEB_DIR / "crypto.html").read_text(encoding="utf-8")
        for ticker in ["BTC-USD", "ETH-USD", "SOL-USD", "DOGE-USD"]:
            self.assertIn(f'data-ticker="{ticker}"', html)

    def test_crypto_page_loads_charts_via_api(self):
        """Chart loading should use the shared batch helper."""
        html = (WEB_DIR / "crypto.html").read_text(encoding="utf-8")
        self.assertIn('<script src="request-queue.js"></script>', html)
        self.assertIn("fetchPriceHistoryBatch", html)
        self.assertIn("loadCryptoCharts", html)


class TestMetalsPageContracts(unittest.TestCase):
    """Ensure metals.html keeps expected structure."""

    def test_metals_page_has_grid(self):
        """Metals page should expose the card grid."""
        html = (WEB_DIR / "metals.html").read_text(encoding="utf-8")
        self.assertIn('id="metals-grid"', html)

    def test_metals_page_has_expected_tickers(self):
        """Metals page should include core futures and ETFs."""
        html = (WEB_DIR / "metals.html").read_text(encoding="utf-8")
        for ticker in ["GC=F", "SI=F", "PL=F", "GLD", "GDX"]:
            self.assertIn(f'data-ticker="{ticker}"', html)

    def test_metals_page_loads_charts_via_api(self):
        """Chart loading should use the shared batch helper."""
        html = (WEB_DIR / "metals.html").read_text(encoding="utf-8")
        self.assertIn('<script src="request-queue.js"></script>', html)
        self.assertIn("fetchPriceHistoryBatch", html)
        self.assertIn("loadMetalsCharts", html)


class TestCommoditiesPageContracts(unittest.TestCase):
    """Ensure commodities.html keeps expected structure."""

    def test_commodities_page_has_grid(self):
        """Commodities page should expose the card grid."""
        html = (WEB_DIR / "commodities.html").read_text(encoding="utf-8")
        self.assertIn('id="commodities-grid"', html)

    def test_commodities_page_has_expected_tickers(self):
        """Commodities page should include energy, grains, softs and livestock."""
        html = (WEB_DIR / "commodities.html").read_text(encoding="utf-8")
        for ticker in ["CL=F", "NG=F", "ZC=F", "ZW=F", "KC=F", "LE=F"]:
            self.assertIn(f'data-ticker="{ticker}"', html)

    def test_commodities_page_section_labels_present(self):
        """Commodities page should have section dividers for each category."""
        html = (WEB_DIR / "commodities.html").read_text(encoding="utf-8")
        for label in ["Energy", "Grains", "Softs", "Livestock"]:
            self.assertIn(label, html)

    def test_commodities_page_loads_charts_via_api(self):
        """Chart loading should use the shared batch helper."""
        html = (WEB_DIR / "commodities.html").read_text(encoding="utf-8")
        self.assertIn('<script src="request-queue.js"></script>', html)
        self.assertIn("fetchPriceHistoryBatch", html)
        self.assertIn("loadCommoditiesCharts", html)


class TestModelLabContracts(unittest.TestCase):
    """Ensure the full Model Lab is present on index.html."""

    def test_ml_prediction_card_exists(self):
        """index.html should include the ML prediction card section."""
        html = (WEB_DIR / "index.html").read_text(encoding="utf-8")
        self.assertIn('id="ml-prediction-card"', html)

    def test_model_lab_panel_exists(self):
        """index.html should include the Model Lab knob panel."""
        html = (WEB_DIR / "index.html").read_text(encoding="utf-8")
        self.assertIn('id="ml-lab"', html)
        self.assertIn('id="lab-model"', html)
        self.assertIn('id="lab-horizon"', html)
        self.assertIn('id="lab-margin"', html)
        self.assertIn('id="lab-folds"', html)
        self.assertIn('id="lab-max-train"', html)

    def test_model_lab_run_button_exists(self):
        """index.html should include the Run experiment button."""
        html = (WEB_DIR / "index.html").read_text(encoding="utf-8")
        self.assertIn('id="ml-lab-run"', html)
        self.assertIn('id="ml-lab-reset"', html)

    def test_ml_results_grid_exists(self):
        """index.html should include the ML results grid."""
        html = (WEB_DIR / "index.html").read_text(encoding="utf-8")
        self.assertIn('id="ml-results"', html)
        self.assertIn('id="ml-direction"', html)
        self.assertIn('id="ml-bar-up"', html)
        self.assertIn('id="ml-conf"', html)
        self.assertIn('id="ml-chart"', html)
        self.assertIn('id="ml-features"', html)
        self.assertIn('id="ml-backtest"', html)

    def test_predictions_js_included_in_index(self):
        """index.html should include predictions.js script."""
        html = (WEB_DIR / "index.html").read_text(encoding="utf-8")
        self.assertIn("predictions.js", html)

    def test_no_duplicate_ids_in_ml_section(self):
        """ML section IDs should not conflict with other page IDs."""
        html = (WEB_DIR / "index.html").read_text(encoding="utf-8")
        parser = HTMLIDParser()
        parser.feed(html)
        duplicates = sorted(
            {value for value in parser.ids if parser.ids.count(value) > 1}
        )
        self.assertEqual(duplicates, [], f"Duplicate id values found: {duplicates}")


_BLANK_TARGET = re.compile(
    r"""\btarget\s*=\s*(['"])_blank\1""",
    re.IGNORECASE,
)
_TAG_WITH_BLANK = re.compile(
    r"""<[A-Za-z][^>]*\btarget\s*=\s*(['"])_blank\1[^>]*>""",
    re.IGNORECASE,
)
_OPENER_REL = re.compile(
    r"""\brel\s*=\s*(?:(['"])[^'"]*\bnoopener\b[^'"]*\1|noopener\b)""",
    re.IGNORECASE,
)


def _blank_targets_missing_noopener(html: str) -> list[str]:
    """Return ``target="_blank"`` markup that does not set ``rel`` ``noopener``.

    The scan is textual, so a template inside a ``<script>`` counts the same
    way a static anchor does. A blank target that is not inside one opening
    tag is reported too.
    """
    missing = [
        " ".join(match.group(0).split())
        for match in _TAG_WITH_BLANK.finditer(html)
        if _OPENER_REL.search(match.group(0)) is None
    ]
    tag_count = sum(1 for _ in _TAG_WITH_BLANK.finditer(html))
    literal_count = sum(1 for _ in _BLANK_TARGET.finditer(html))
    if literal_count != tag_count:
        missing.append(
            f"{literal_count} literal target=_blank vs {tag_count} opening tags"
        )
    return missing


class TestBlankTargetRel(unittest.TestCase):
    """Every literal ``target="_blank"`` in ``web/*.html`` keeps ``noopener``."""

    def test_every_static_page_guards_blank_targets(self):
        """Opening tags and script templates must pair a new tab with noopener."""
        pages = sorted(WEB_DIR.glob("*.html"))
        self.assertGreater(len(pages), 0, "No HTML files found in web/")

        problems: dict[str, list[str]] = {}
        guarded: list[str] = []
        for path in pages:
            html = path.read_text(encoding="utf-8")
            missing = _blank_targets_missing_noopener(html)
            if missing:
                problems[path.name] = missing
            if _BLANK_TARGET.search(html):
                guarded.append(path.name)

        self.assertEqual(problems, {}, f"Blank targets missing noopener: {problems}")
        self.assertIn("news-timeline.html", guarded)

    def test_noopener_is_accepted_on_either_side_of_the_target(self):
        """Quoted rel values pass whether they come before or after the target."""
        samples = [
            '<a href="https://example.test" target="_blank" rel="noopener noreferrer">x</a>',
            "<a rel='noreferrer noopener' target='_blank' href='https://example.test'>x</a>",
            '<area target="_blank" rel="noopener" href="https://example.test">',
            '`<a href="${href}" target="_blank" rel="noopener noreferrer">${title}</a>`',
        ]
        for sample in samples:
            self.assertEqual(_blank_targets_missing_noopener(sample), [], sample)

    def test_blank_target_without_noopener_is_reported(self):
        """A new-tab link with no rel, or only noreferrer, fails the check."""
        samples = [
            '<a href="https://example.test" target="_blank">site</a>',
            '<a target="_blank" rel="noreferrer" href="https://example.test">x</a>',
            '<a target="_blank" rel="nofollow" href="https://example.test">x</a>',
            "const example = 'target=\"_blank\"';",
        ]
        for sample in samples:
            self.assertTrue(_blank_targets_missing_noopener(sample), sample)


if __name__ == "__main__":
    unittest.main()
