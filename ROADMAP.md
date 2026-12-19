# OOBIR roadmap (December 2026)

This is the roadmap for `main` at `30542cc` (18 December 2026). It replaces the
10 December snapshot, which replaced the November plan in pull request
[#75](https://github.com/Greg-2600/oobir/pull/75). That pull request was closed
on 4 December 2026 without merging. There was no `ROADMAP.md` on `main` before
this file.

Sizes used below:

- **S**: one small pull request, a few files.
- **M**: one focused pull request across a module and its tests.
- **L**: more than one pull request, or a move of a large part of `flow_api.py`.

## Current state

OOBIR is a FastAPI service, a CLI in `flow.py`, a static UI in `web/`, an `ml/`
package, a SQLite cache, TimescaleDB helpers, weekday sync scripts, Docker
Compose, and unapplied Kubernetes manifests under `deploy/k8s/`. AI analysis
stays off unless `OOBIR_AI_ENABLED` is true. The image (`python:3.13-slim`),
every CI workflow (`python-version: "3.13"`), and the README (`Python 3.13+`)
agree on Python 3.13; #90 finished that alignment.

`flow_api.py` is 1,760 lines. Every route group is included from `routers/`:

| Router | File | Lines | What it serves |
| --- | --- | --- | --- |
| AI | `routers/ai.py` | 228 | The nine `/api/ai/` routes |
| Batch and export | `routers/batch_export.py` | 226 | The `/api/batch/` and `/api/export/` routes |
| Cache | `routers/cache.py` | 61 | `/api/cache/stats` and the two `DELETE` cache routes |
| Database | `routers/database.py` | 278 | `/api/fundamentals-db`, `/api/fundamentals-db/sectors`, `/api/fundamentals-db/{symbol}`, `/api/db/stats` |
| Market data | `routers/market_data.py` | 678 | `/api/fundamentals/{symbol}` through `/api/stock-snapshot/{symbol}`, 14 routes |
| Metrics | `routers/metrics.py` | 42 | `GET /metrics` |
| ML | `routers/ml.py` | 383 | The five `/api/ml/` and `/api/predict/` routes |
| Screener | `routers/screener.py` | 121 | `/api/screen-undervalued` and `/api/screener/money-flow` |
| Strategy | `routers/strategy.py` | 49 | `/api/trading-strategy/{symbol}` and `/api/decision-engine/{symbol}` |
| System | `routers/system.py` | 297 | `/api/health`, `/api/version`, `/api/cache-info`, `/api/cache-flush`, `/`, `/health`, `/health/ollama`, `/health/deps` |
| Holdings | `routers/holdings.py` | 61 | `GET` and `PUT /api/holdings/{kind}` for portfolio, watchlist, and dividends |

No route handler is defined on the app object any more. `flow_api.py` keeps the
middleware, the lifespan, the exception handlers, and the helpers the routers
import. `fastapi_app.py` (53 lines) builds the FastAPI app and turns native
telemetry off when OpenTelemetry's `get_logger` would raise `TypeError` on
FastAPI's positional call. In-process Prometheus text at `GET /metrics` is
unchanged.

`tests/snapshots/flow_api_routes.json` is the route table that
`tests/test_flow_api_route_table.py` locks to the running app. It lists 62
routes. Four are FastAPI documentation routes (`/openapi.json`, `/docs`,
`/docs/oauth2-redirect`, `/redoc`). The other 58 are application routes: 53
under `/api/`, plus `/`, `/health`, `/health/ollama`, `/health/deps`, and
`/metrics`. The README says 53 endpoints in every public section, matching the
53 `/api/` routes, and `tests/test_readme_public_counts.py` plus
`tests/test_api_docs_routes.py` pin that contract. `tests/test_api_docs_routes.py`
also checks that every README route bullet matches the route snapshot.
`GET /api/version` is one of
those routes, added in #255. It returns the product version and the optional
`OOBIR_GIT_SHA` commit (`unknown` when the variable is absent). Dockerfiles,
workflows, and the Kubernetes manifests do not set that variable.

The web UI is 26 HTML pages. All 26 load `web/nav.js`. That script builds one
list of 24 links, with Briefing last, and collapses it under `max-width:
768px`. It also appends a shared footer that requests `GET /api/version` on the
page origin, so the existing web proxy forwards the call. `web/app.js` is 4,051
lines.

Compose publishes the UI on host port 2009 and the API on host port 2010.
`web/nginx.conf` proxies `/api/`, `/docs`, `/openapi.json`, and `/redoc` to
`http://app:2009`, the Compose service name; `deploy/k8s/web.yaml` proxies to
`http://oobir-app:2009`. The nginx config accepts only `GET` and `HEAD` on
`/api/`, plus `PUT` on `/api/holdings/`, and returns 405 for every other method.
`deploy/k8s/web.yaml` is unchanged and still returns 405 for that `PUT`. It
injects `X-API-Key` from the first entry in `OOBIR_API_KEYS`. General `/api/`
traffic is limited to 5 requests per second per client with a burst of 10.
`/api/ml/`, `/api/predict/`, `/api/price-history/`, `/api/option-chain/`, and
`/api/export/price-history/` are limited to 1 request per second with a burst
of 3. `GET /api/health` is exempt from that limit. The three `POST` routes and
two `DELETE` cache routes in the snapshot are therefore unreachable through the
web proxy. They remain reachable on the API port. `PUT /api/holdings/{kind}` is
reachable through the Compose proxy. On the Kubernetes proxy it is still 405,
and the page keeps the browser copy.

Portfolio, watchlist, and dividend holdings are stored in `holdings.json` and
mirrored in `localStorage`. Export and import landed in #247 through
`web/holdings-transfer.js`. `web/holdings-sync.js` loads a newer server copy
and PUTs local edits. `OOBIR_HOLDINGS_PATH` selects the file. There is no
database migration. Compose does not mount a volume for the file, so a new
container starts empty until a browser that still has the list opens the page.

Deployment now has three paths. `DEPLOY.md` documents AWS (the default) and
Azure. `deploy/aws/` is the Lightsail path. `deploy/azure-compose/` is the
production Compose stack for the 1 GiB free tier Azure VM, merged in #282 and
tuned down in #307, and the Caddy `memory-whole` site block merged in #354. Its
README records the memory budget and first-time k3s cutover. `deploy/k8s/`
remains as rollback material and is not the current production path.
`docs/AZURE_K3S.md` still describes the unapplied manifests.
`.github/workflows/publish-image.yml`
builds `linux/amd64` and pushes `ghcr.io/greg-2600/oobir` on `v*` tags and on
`workflow_dispatch`. The workflow file has no `environment` key. The README says
publishing waits for operator approval. Tag `v1.0.0` exists. `CHANGELOG.md`
follows Keep a Changelog and records the changes since that tag.

Roadmap-relevant pull requests open at the time of writing:

| PR | What it contains | How it compares with `main` |
| --- | --- | --- |
| [#262](https://github.com/Greg-2600/oobir/pull/262) | Save portfolio, watchlist, and dividend holdings on the server | This pull request. It adds `holdings_store.py`, `routers/holdings.py`, `web/holdings-sync.js`, and the holdings tests. |
| [#73](https://github.com/Greg-2600/oobir/pull/73) | Keep Selenium UI smoke manual only and restrict workflow permissions | Touches `ui-selenium.yml` and two SQLite WAL files. It is unrelated to the roadmap items below. |

Routine Dependabot dependency updates are also open. They are not roadmap work
and no item below depends on them.

## Done since November

From 1 November through 18 December 2026, `main` gained the CI gate the
November plan was waiting on, then the security, data, router, test, and deploy
work below. Pull request numbers are the ones in the merge commits on `main`.

**CI and security.** #76 (25 November) added the lint, static-analysis, and test
workflows that are on `main` now, including the 81% coverage floor. The security
workflow runs CodeQL for Python and JavaScript/TypeScript, Bandit, and Gitleaks.
Dependabot is configured for pip, npm, Docker, and GitHub Actions. #125 fails
closed when production is missing `OOBIR_API_KEYS` or `PGPASSWORD`. #115 returns
a generic body on unexpected 500s. #117 caps batch ticker lists. #119 checks the
money-flow period and direction. #81 makes CORS origins configurable. #133
removed a hardcoded API key from `web/dashboard.html` and
`web/economic-calendar.html`. #134 makes nginx add the API key for `GET` and
`HEAD` only, and adds the rate limits above.

**Data and AI.** #85 maps yfinance throttling and transport failures to 503. #97
serves a stale cache entry when yfinance is unavailable. #110 adds a Stooq
fallback for price history. #111 adds provider interfaces for market data and
LLMs. #126 makes AI opt-in and selects Ollama or an OpenAI-compatible backend
with environment variables. #265 extends the Stooq fallback to the ML
price-history path. Compose no longer pins Yahoo addresses in `extra_hosts`.

**API shape.** #139 extracted the cache router, #143 the database router,
and #145 the system and health router. #146 skips FastAPI's native telemetry
when that call would crash. #88 added `GET /metrics`. #83 extended
`/health/deps` to the cache and the database. Docs on `main` cover operations
(#77), observability (#91), API versioning (#93), the stock snapshot (#121),
the decision engine (#124), and related stocks (#131).

**ML, sync, and deploy.** #106 added the model registry. #108 added weekday
retraining. #127 added sync and ML resource limits and the heavy-job lock. #99
added PostgreSQL integration tests that skip when no server binaries are
installed. #95 added performance tests for batch export and the screener. #128
added the unapplied Azure k3s manifests. #135 raised the Postgres memory limit
to 1Gi and pinned the app image digest. #129 added the amd64 GHCR publish
workflow. #136 replaced per-page nav blocks with `web/nav.js` and mobile layout
rules in `web/styles.css`. #231 batched daily-sync price downloads and inserts,
then #256 added the AWS and Azure deploy workflows, #273 added the AWS cutover
runbook, #282 added the Azure Compose production stack, and #307 fit that stack
on the 1 GiB free tier host.

**Tests and documentation.** Coverage-focused pull requests continued
through #144 on 4 December. After that snapshot, #208 through #232 pushed the
API, ML, sync, and cache footprint work further. #211, #212, #213, and #220
pinned browser routes, refreshed README counts, added the changelog, and synced
the documented endpoint list. #214 finished the router extraction with
`routers/metrics.py`. #216, #219, and #232 raised coverage, removed
project-originated pytest warnings, and reused trained ML models across tests.
Later, #221 through #230 fixed AI and health timeouts, cache expiry, money-flow
ranking, sync date and insert bounds, duplicate web requests, contrast, heading
order, and non-finite values. #236 closed yfinance's thread-local SQLite caches,
and #239 escaped DOM sinks, added SRI to CDN scripts, and bounded the
correlation id. #244 refreshed the README test snapshot. #249 and #252 added offline and
browser accessibility/nav coverage. #255 added `GET /api/version`. #257
canonicalised author names in `.mailmap`. #259 added the local mypy scope. #263
reported ML model readiness from `/health/deps`. #267 exported dependency
health gauges. #269 through #281 executed shared web scripts and page inline
scripts in Node. #284, #286, #288, #289, and #290 executed the dashboard,
economic-calendar, correlations, compare-sectors, and screener page scripts.
PR #291 linked the current AWS, Azure Compose, and k3s rollback deployment paths
from the README. #292 through #295 executed the calendar, news-timeline,
money-flow, and search page scripts, so every page named in the previous Next
list now runs in Node. #302 executed the commodities page script in Node;
then #305 executed the crypto, markets, and metals scripts through one
deterministic Node test module; and #306 executed the separate
`web/sector-rotation.html`
inline script in Node under `tests/test_web_sector_rotation.py`. #309 executed
the `web/app.js` compare panel, market radar, sparkline, and exploration rail
in Node under `tests/test_web_app_compare_radar.py`, which also pins the radar
gainer/loser classes to the snapshot `changePct`. #310 updated `README.md` and
`tests/ui/README.md` to describe `ui-selenium.yml` as a manual
`workflow_dispatch` smoke workflow rather than a push or pull-request CI gate,
and to document the offline Node mobile-nav test in `tests/test_nav_mobile.py`
separately from the manual Selenium test in `tests/ui/test_nav_mobile.py`.
`tests/test_selenium_docs.py` pins that wording to the workflow trigger. #311
and #313 widened the local mypy slice, #314 executed the predictions theme
toggle, #315 executed the landing grid and mini-chart helpers, and #316
executed the fundamentals, related-stock, and number-format helpers and
escaped the company-summary sector and industry labels. That pass executed the
price-history, analyst-target, and calendar renderers, fixed the empty
price-history fallback, and fixed the analyst-target quality indicators. The
next pass executed the news and sentiment renderers in Node under
`tests/test_web_app_news_sentiment.py`. A following pass executed the
option-chain renderer in Node under `tests/test_web_app_option_chain.py`
and fixed the option summary quality indicators to parse comma-formatted
counts and percentage implied volatility values. A follow-up pass covered the
`ml/backtest.py` training-window cap in `tests/test_ml_backtest_coverage.py`
and removed the unreachable empty test-window guard, taking that module to
100% coverage. A follow-up pass added `flow_api.py` to the local mypy slice
after renaming the reused price-history loop variable that clashed with the
fundamentals row mapping type. A further pass added `flow.py`, resolving its
unused ignore, optional division, None-inferred indicator locals, and object
subtraction. A following pass added `request_metrics.py` and the `ml` package,
which needed no source changes. A further pass added the `scripts/` directory
after typing the omitted-last-date sentinel and removing an untyped keyword
dict in `scripts/daily_sync.py`, so the configured scope now passes with 47
source files. The latest pass added an offline README/mypy scope consistency
check in `tests/test_mypy_routers.py`. A further pass executed the remaining
`web/app.js` result-panel renderers (`renderTechnicalSignals`,
`renderDecisionSummary`, `renderTradingStrategy`, and `loadAIBuys`) in Node
under `tests/test_web_app_result_panels.py`, fixing the decision-summary
stale-response ticker resolution, non-string reason codes, unescaped strategy
label and confidence text, and malformed AI-buys entries. Recent test-only
passes added offline checks for the mypy scope and configured paths (#325
and #327), static web asset references (#328), navigation links (#329), README API
route bullets (#330), and relative links in every tracked Markdown file (#331
and #333); #332 checked the README Market Briefing endpoint table; #334
extended the Market Briefing doc check to the endpoint paths in
`docs/MARKET_BRIEFING.md`. This pass checks the `Method`/`Path` rows in
`docs/ML_PREDICTIONS.md` against the GET route snapshot. This pass extends the
`web/nav.js` link check to every top-level page and the alias map. A further
pass executed the generic `web/app.js` request helpers in Node under
`tests/test_web_app_requests.py`. A further pass executes the shared
`web/app.js` theme initialization and toggle and active-navigation
highlighting in Node under `tests/test_web_app_shell.py`. A further pass added
an offline check that every `tests/...py` path named in `README.md` resolves
to an existing file. A follow-up pass fixed dark on dark text on the Economic
Calendar page (`web/calendar.html`) in the dark theme, and raised card text
contrast to WCAG AA in both themes (reported 16 December 2026). A further pass
made `web/app.js` escape quotes and nullish values in `escapeHtml`, and
escaped the remaining provider-derived recommendation, metric table, calendar,
and price-chart dates and news-marker titles. A further pass executes the
`web/app.js` deferred section loaders and new-load-session guard in Node under
`tests/test_web_app_deferred_loaders.py`.

A further pass executes `initializeResultsSectionNav` in Node under
`tests/test_web_app_section_nav.py`. A further pass executes the visited and
recent ticker helpers (`getVisitedTickers`, `markTickerVisited`,
`pushRecentTicker`, `getRecentTickers`) and `buildPortfolioContext` in Node
under `tests/test_web_app_visited_context.py`. A further pass executes the
error banner and PDF export guards (`showError`, `hideError`, and
`exportResultsToPdf`) in Node under `tests/test_web_app_error_pdf.py`. A
further pass executes the
news-sentiment loaders (`initializeNewsSentiment`, `loadNewsSentiment`, and
`loadNewsSentimentBackground`) in Node under
`tests/test_web_app_news_loaders.py`. A further pass executes the
trend prediction renderer (`renderTrendPrediction`) in Node under
`tests/test_web_app_trend_prediction.py`. A further pass executes the landing
and results page transitions and ticker clicks (`showLandingPage`,
`showResultsPage`, and `handleTickerClick`) in Node under
`tests/test_web_app_transitions.py`. A further pass executes the compare-set
controls and ticker mutation helpers (`saveCompareTickers`,
`addTickerToCompare`, `removeTickerFromCompare`, `clearCompareTickers`,
`renderCompareSetsMarkup`, `wireCompareSetActions`, `normalizeCompareTicker`,
and `normalizeCompareSetName`) in Node under
`tests/test_web_app_compare_controls.py`. A further pass executes the compare
data, price-series, and sparkline loaders (`fetchCompareRecord`,
`fetchPriceHistorySeries`, `populateSparklineNode`, and
`populateSparklineNodes`) in Node under `tests/test_web_app_compare_loaders.py`.
A further pass executes the revisit-marker and compare-state storage helpers
(`isRevisitMarkersEnabled`, `getLastViewSnapshots`, `getCompareTickers`, and
`saveCompareSets`) in Node under `tests/test_web_app_state_storage.py`. A
further pass executes the search and stock-load helpers (`handleSearch`,
`loadAllStocks`, and `loadStockData`) in Node under
`tests/test_web_app_search_stock_loaders.py`, also ignoring malformed
landing-screen entries and tolerating a missing stock header. The latest pass
executes the standalone decision-summary fallback
(`renderDecisionSummaryFallback`) in Node under
`tests/test_web_app_decision_summary_fallback.py`, also ignoring malformed
indicators, non-finite indicator values, malformed fundamentals, and malformed
current prices.

## Now

All five items in the previous Now queue are done:

1. **(M)** Make the browser calls match a route the web proxy can serve, done in
   #156 and #158, with the route contract added in #211. `GET
   /api/batch/fundamentals?symbols=` backs `web/portfolio.html`,
   `web/watchlist.html`, and `web/dividends.html`. `web/stocks.html` and
   `web/app.js` call `GET /api/screen-undervalued`;
   `/api/featured-tickers` and `/api/screen-undervalued-growth` are gone.
   `tests/test_web_client_routes.py` pins every `/api/` literal under `web/` to
   a registered GET route, and `tests/test_ui_static_files.py` keeps the
   page-level contracts.
2. **(S)** Give Compose nginx an upstream the compose file defines, done in
   #161. `web/nginx.conf` sends every proxied location to `http://app:2009`,
   and `docker-compose.yml` defines the `app` service. `deploy/k8s/web.yaml`
   uses `http://oobir-app:2009`.
3. **(S)** Finish extracting routers from `flow_api.py`, done across #139, #143,
   #145, #162, #163, #164, #170, #178, #182, and #214. All route groups now live
   under `routers/`: cache, database, system and health, market data, the
   screeners, the nine `/api/ai/` routes, trading strategy and the decision
   engine, the five ML routes, batch and export, and `GET /metrics`.
   `flow_api.py` keeps only middleware, the lifespan, the exception handlers,
   and shared helpers. `tests/test_flow_api_route_table.py` pins each group to
   its router.
4. **(S)** Use one Python version in the image, in CI, and in the README, done
   in #90. The image is `python:3.13-slim`, every workflow uses `3.13`, the
   README says 3.13+, and `tests/test_python_version_alignment.py` locks it.
5. **(M)** Preload S&P 500 members in the daily sync (issue
   [#193](https://github.com/Greg-2600/oobir/issues/193)), done in #194. When no
   tickers are given, add up to 50 members that are not stored yet and fetch
   about one year of prices for each new member. The constituent list comes from
   Wikipedia when it is valid and from the checked in `sp500_tickers.txt`
   otherwise. Preload can be turned off with an environment variable or a
   command line flag.

The three gaps found on 10 December are closed:

1. **(S)** Refresh the README test badge and testing paragraph, done in #244 and
   refreshed again in this pass. #250 added
   `tests/test_readme_public_counts.py`, which fails if the README overstates
   the collected suite but allows an understated snapshot. The badge and
   testing paragraph are a snapshot, not a live lock. #242 tried to pin them
   exactly and was closed, because every later pull request that adds a test
   would fail until the README was edited.
2. **(S)** Close the last pytest warning, done in #236. #219 removed the
   project-originated pandas and FastAPI warnings. #236 closes yfinance's
   thread-local SQLite caches. The run below reports no warnings.
3. **(S)** Check static page accessibility offline, done in #252.
   `tests/test_web_a11y_dom.py` parses every `web/*.html` page with
   `html.parser` and does not open a browser. Each page needs one `h1`, a skip
   link to main content, a label or `aria-label` on form controls, `alt` on
   images, `scope` on table headers, an accessible name on buttons, and `lang`
   on `<html>`. The README quality section lists the same rules.

The deployment-link item from the last Next list landed in #291, and the
calendar, news-timeline, money-flow, and search page scripts now execute in
Node. The commodities, crypto, markets, and metals page scripts execute in Node
too. `tests/test_web_sectors.py` executes `web/sectors.js` for
`web/sectors.html`, and `tests/test_web_sector_rotation.py` executes the
separate inline script on `web/sector-rotation.html`, covering the signal
cards, heatmap and tooltip, sortable table, canvas chart, refresh loader, and
theme toggle. `tests/test_web_app_compare_radar.py` executes the `web/app.js`
compare panel, market radar, sparkline, and exploration rail, covering the
snapshot and ranking maths, empty and malformed fallbacks, saved compare sets,
compare-table formatting, and click handlers. It also pins the radar
`gainer`/`loser` class check to the snapshot's `changePct`.
`tests/test_web_app_fundamentals_related.py` executes the `web/app.js`
fundamentals header, stat bar, metric table, related-stock cards, and number
formatters in Node. It covers missing and malformed payloads, escaped company
and related-stock text, metric quality indicators, sparkline fallbacks, and the
related-stock open and compare actions. The pass also escaped the sector and
industry labels before they go into the company summary.
`tests/test_web_app_price_history_targets_calendar.py` executes the
`web/app.js` price-history, analyst-target, and calendar renderers in Node. It
covers the empty and malformed payload fallbacks, the price trend summary and
candlestick/indicator chart markup, news markers, the analyst-target metric
table and quality indicators, and the calendar event cards. This pass also
made `renderPriceHistory` treat an empty price array as unavailable and fixed
the analyst-target quality indicators to parse currency-formatted values.
`tests/test_web_predictions.py` executes both `web/predictions.js` and the
`web/predictions.html` inline theme-toggle script, covering the stored theme,
the `prefers-color-scheme` fallback, click toggling, and the missing toggle
guard.

The local mypy slice in `mypy.ini` now covers `scripts/`, `request_metrics.py`,
the `ml` package, `flow_api.py`, `flow.py`, `db.py`, `fastapi_app.py`,
`api_errors.py`, `lazy_import.py`, `rate_limit.py`, `runtime_env.py`,
`job_lock.py`, `sp500_universe.py`, `market_data_fallback.py`,
`llm_backends.py`, and `db_timescale.py` in addition to `routers/` and
`app_version.py`. The three unused `# type: ignore[arg-type]` comments in
`clear_cache` were removed, and `tests/test_mypy_routers.py` checks the
configured scope offline. The widening landed in #311, #313 added `db.py`,
and #321 added `flow_api.py`, #322 added `flow.py`, #323 added
`request_metrics.py` and the `ml` package, and an earlier pass added `scripts/`.

Widening the mypy slice to `scripts/` is done. `scripts/daily_sync.py` now uses
a dedicated sentinel class for an omitted `last_date` and passes
`initial_period` directly instead of through an untyped keyword dict.
`tests/test_mypy_routers.py` now checks `scripts/` offline with the rest of the
configured scope (47 source files).

Full coverage of `ml/backtest.py` is also done.
`tests/test_ml_backtest_coverage.py` verifies that `max_train` caps every
fold's training window and leaves shorter windows unchanged; the unreachable
empty test-window guard was removed, and the module is now at 100%.

The README/mypy scope docs check is done. `tests/test_mypy_routers.py` parses
the scope paragraph in `README.md` and fails when any `mypy.ini` entry is
missing from it or when the README lists a stale entry that is no longer
configured.

The mypy path existence check is done. `tests/test_mypy_routers.py` now checks
offline that every path listed in `mypy.ini`'s `files` exists in the tree, so a
typo or renamed module fails without waiting for mypy. A companion test proves
the check reports missing paths.

The static-asset check is done. `tests/test_web_static_assets.py` parses every
`web/*.html` page with the standard-library HTML parser and checks every local
`src` and `href` against files under `web/` or registered GET routes, ignoring
external URLs and in-page fragments. Companion tests reject missing files,
directory escapes, unregistered routes, and empty references.

The navigation-link check is done. `tests/test_web_nav_links.py` extracts the
`NAV_LINKS` targets from `web/nav.js` with a regular expression and checks that
each one resolves to an existing top-level `web/*.html` page. Companion tests
reject missing pages, duplicates, external URLs, non-HTML targets, directory
escapes, and empty references.

The remaining `web/app.js` result-panel renderers are done.
`tests/test_web_app_result_panels.py` executes `renderTechnicalSignals`,
`renderDecisionSummary`, `renderTradingStrategy`, and `loadAIBuys` in Node
with deterministic DOM and fetch stubs. It covers the technical-signal cards,
cached, fetched, stale, malformed, and fallback decision summaries, trading
strategy variants, and the AI-buys response shapes, deduplication, display
caps, price and dividend decorations, click handling, and error path. The
pass also fixed the decision-summary stale-response guard to resolve the header
ticker, coerced non-string reason codes, escaped the strategy label and
confidence text, and filtered malformed AI-buys entries.

The README API route bullet check is done. `tests/test_api_docs_routes.py` now
parses every route bullet in the README API Endpoints section, strips query
strings and fragments, and fails when a documented method and path is missing
from `tests/snapshots/flow_api_routes.json`, duplicated, or malformed.
Companion tests prove stale, wrong-method, duplicate, and malformed bullets are
reported.

The Markdown relative-link check is done. `tests/test_markdown_local_links.py`
parses inline links, images, and reference definitions in `README.md` and
`docs/*.md` and fails when a relative target does not resolve to an existing
repository file. External URLs, protocol-relative URLs, in-page anchors, and
code blocks are ignored; missing files, empty targets, root-relative paths, and
directory escapes are reported. Companion tests cover the parser and each
failure mode. The check also caught and fixed two broken links in
`docs/MARKET_BRIEFING.md`.

The Market Briefing endpoint-table check is done.
`tests/test_market_briefing_docs_routes.py` parses the README's "Endpoints Used
by the Market Briefing" table offline, strips query strings and fragments, and
fails when a documented method and path is not a GET route in
`tests/snapshots/flow_api_routes.json`, is duplicated, or is malformed.
Companion tests cover the parser, header and separator rows, stale and
wrong-method routes (including a registered non-GET route), duplicates, and
malformed rows.

The remaining Markdown relative-link coverage is done.
`tests/test_markdown_local_links.py` now checks every tracked Markdown file,
including `CHANGELOG.md`, `DEPLOY.md`, `ROADMAP.md`,
`deploy/azure-compose/README.md`, and `tests/ui/README.md`, in addition to
`README.md` and `docs/*.md`. Companion tests prove that broken links in the
remaining and nested Markdown files are reported.

The `docs/MARKET_BRIEFING.md` endpoint-path check is done.
`tests/test_market_briefing_docs_routes.py` now extracts every `/api/...` path
from the guide, ignores the `/api/...` placeholder and external URLs, strips
query strings and fragments, and fails when a documented path is not a GET
route in `tests/snapshots/flow_api_routes.json`. Companion tests cover the
parser and stale and non-GET registered routes.

The `docs/ML_PREDICTIONS.md` route-table check is done.
`tests/test_ml_predictions_docs_routes.py` parses the `Method` and `Path` rows
from the API reference table offline, strips query strings and fragments, and
fails when a documented route is stale, uses a method other than GET, is
duplicated, or is malformed. Companion tests cover the parser and each failure
mode.

The navigation reachability check is done. `tests/test_web_nav_links.py` now
checks offline that every top-level `web/*.html` page appears in `NAV_LINKS` or
as an `ALIASES` key, and that each alias key names a real page while its target
is both a real page and a `NAV_LINKS` target. Companion tests cover the alias
parser, duplicate keys, missing and invalid pages, and unreachable pages.

The generic `web/app.js` request helpers are done.
`tests/test_web_app_requests.py` now executes `fetchData`, `hideCardIfEmpty`,
and `fetchStockSnapshot` in Node with a deterministic DOM and fetch stubs. It
covers the API base URL prefix, signal forwarding, success rendering, the
HTTP-error, malformed-JSON, and network-error paths, abort handling, card
hiding with and without an enclosing card, ticker encoding, query
construction, and snapshot error rejection.

The README test-path check is done. `tests/test_readme_test_paths.py`
extracts every `tests/...py` path named in `README.md` offline and fails when
one does not resolve to an existing file in the repository. Paths in commands,
code spans, labels, and pytest node ids are covered. Companion tests reject
missing files, directories, and path escapes, and prove the extractor finds
paths in commands, spans, and labels.

The `web/app.js` deferred section loading and load-session helpers are covered
in Node. `tests/test_web_app_deferred_loaders.py` executes
`beginNewLoadSession`, `registerDeferredSectionLoader`,
`triggerDeferredSectionLoader`, `initializeDeferredSectionLoading`, and
`resetDeferredSectionLoaders` with deterministic DOM and observer stubs. It
covers loader validation and replacement, one-shot asynchronous triggering,
rejection reporting, `IntersectionObserver` targeting and cleanup, the
no-observer fallback, reset behavior, and aborting the previous session while
ignoring an abort error from it.

The results section navigation is covered in Node.
`tests/test_web_app_section_nav.py` executes `initializeResultsSectionNav`
with deterministic DOM and observer stubs. It covers section-chip clicks that
trigger registered deferred loaders once, the 120px scroll offset, active-chip
state, chips with missing or empty targets, and intersection updates that follow
the most visible intersecting section while ignoring non-intersecting entries
and blank ids.

The visited, recent, and portfolio context helpers are covered in Node.
`tests/test_web_app_visited_context.py` executes `getVisitedTickers`,
`markTickerVisited`, `pushRecentTicker`, `getRecentTickers`, and
`buildPortfolioContext` with deterministic DOM and in-memory storage. It covers
local and session storage read and write fallbacks, malformed stored values,
normalization and deduplication, the 40-entry visited, 10-entry recent, and
8-peer display limits, and the active-ticker exclusion.

The error banner and PDF export guards are covered in Node.
`tests/test_web_app_error_pdf.py` executes `showError`, `hideError`, and
`exportResultsToPdf` with deterministic DOM and library stubs. It covers the
banner text and class state, the missing-library and missing-container notices,
single- and multi-page PDF rendering, empty AI-card removal, filename
sanitization, wrapper cleanup, and the failure alert.

The news-sentiment loaders in `web/app.js` are covered in Node.
`tests/test_web_app_news_loaders.py` executes `initializeNewsSentiment`,
`loadNewsSentiment`, and `loadNewsSentimentBackground` with deterministic DOM
and fetch stubs. It covers the initial button wiring, ticker encoding, loading
state, escaped success render, HTTP and network failures, the retry button,
background sentiment application and chart refresh, silent HTTP failure and
abort paths, missing button or chart guards, and malformed JSON.

The trend prediction renderer in `web/app.js` is covered in Node.
`tests/test_web_app_trend_prediction.py` executes `renderTrendPrediction` with
deterministic DOM and indicator payloads. It covers the missing-container and
empty-input guards, bullish, bearish, neutral, and no-signal states, the banner
copy, colors, signal counts, and key-signal list, indicator threshold
boundaries, and partial indicator payloads.

The page transitions and ticker clicks in `web/app.js` are covered in Node.
`tests/test_web_app_transitions.py` executes `showLandingPage`,
`showResultsPage`, and `handleTickerClick` with deterministic DOM and loader
stubs. It covers the landing and results class changes, ticker input clearing
and focus, the stock loader calls, error banner clearing, and the empty-ticker
guard.

The compare-set controls and ticker mutation helpers in `web/app.js` are
covered in Node. `tests/test_web_app_compare_controls.py` executes
`saveCompareTickers`, `addTickerToCompare`, `removeTickerFromCompare`,
`clearCompareTickers`, `renderCompareSetsMarkup`, `wireCompareSetActions`,
`normalizeCompareTicker`, and `normalizeCompareSetName` with deterministic DOM
and in-memory storage. It covers normalization, the three-ticker cap,
active-ticker exclusion, duplicate move-to-front behavior, escaped saved-set
markup, blank-name guards, and load/delete click handling.

The compare data, price-series, and sparkline loaders in `web/app.js` are
covered in Node. `tests/test_web_app_compare_loaders.py` executes
`fetchCompareRecord`, `fetchPriceHistorySeries`, `populateSparklineNode`, and
`populateSparklineNodes` with a deterministic DOM and fake `fetch`. It covers
active-ticker data shortcuts, cache hits, URL encoding, HTTP, network, and
malformed-JSON fallbacks, loading states, the empty-series fallback, and
disconnected nodes.

The revisit-marker and compare-state storage helpers in `web/app.js` are
covered in Node. `tests/test_web_app_state_storage.py` executes
`isRevisitMarkersEnabled`, `getLastViewSnapshots`, `getCompareTickers`, and
`saveCompareSets` with a deterministic DOM and in-memory storage. It covers
defaults, local and session storage fallbacks, unrecognized flag values,
malformed stored JSON, the twelve-set cap, storage read and write failures,
and storage round trips.

The search and stock-load helpers in `web/app.js` are covered in Node.
`tests/test_web_app_search_stock_loaders.py` executes `handleSearch`,
`loadAllStocks`, and `loadStockData` with a deterministic DOM, in-memory
storage, and fetch stubs. It covers search validation, landing-page ticker
extraction and caps, results-page rendering, deferred section loaders,
snapshot fallbacks, HTTP failures, and aborted loads. The pass also ignores
malformed landing-screen entries and tolerates a missing stock header.

The standalone decision-summary fallback in `web/app.js` is covered in Node.
`tests/test_web_app_decision_summary_fallback.py` executes
`renderDecisionSummaryFallback` with deterministic DOM stubs. It covers the
missing-container guard, the RSI, MACD, moving-average, and P/E thresholds,
bullish, bearish, and neutral action labels, the three-note cap, and malformed
indicator and fundamentals payloads. The pass also ignores malformed
indicators, non-finite indicator values, malformed fundamentals, and malformed
current prices.

The shared `web/app.js` shell is covered in Node.
`tests/test_web_app_shell.py` executes `getPreferredTheme`, `applyTheme`,
`toggleTheme`, `initTheme`, and `highlightActiveNavLink` with a deterministic
DOM and in-memory storage. It covers stored-theme priority, system preference,
the light fallback without `matchMedia`, an empty saved theme, toggling both
ways, a page without the toggle button, the `DOMContentLoaded` path, and
active-link highlighting including the root-path `index.html` fallback.

The `web/app.js` HTML escaping gap is closed. `escapeHtml` now escapes
ampersands, angle brackets, double quotes, and single quotes, and returns an
empty string for nullish input, matching the other page scripts. The
fundamentals recommendation label, metric-table values, calendar event dates,
and price-history chart dates and news-marker titles now pass through it
before markup or attribute insertion. The Node renderer tests pin the escaped
output.

The remaining inline page scripts were audited for escaping gaps. The
fundamental screener now escapes provider-derived ticker, company, sector, and
recommendation values in its table markup, attributes, badge, and fetch error
text. The optimizer escapes ticker labels in its optimal and minimum-volatility
weight rows, the volatility page escapes analysis error messages, and the
backtest trade log and strategy comparison escape provider dates and ticker
labels. The other remaining inline scripts interpolate only local constants or
numeric formatting into markup, or write through `textContent`; the three
holdings pages stay out of this pass until
[#262](https://github.com/Greg-2600/oobir/pull/262) merges or closes. The
existing Node tests for the screener, optimizer, volatility, and backtest pages
now cover quote-bearing and markup-bearing values.

The documentation test-path check is done. `tests/test_doc_test_paths.py`
extracts every `tests/...py` path named in `docs/*.md`, `DEPLOY.md`, and
`tests/ui/README.md` offline and fails when one does not resolve to an existing
test file. Paths in commands, code spans, labels, and pytest node ids are
covered, while placeholders such as `tests/...py` are ignored. Companion tests
reject missing files, directories, and paths escaping `tests/` or the
repository.

The price-history query-parameter validation item from the last Next list is
done. `GET /api/price-history/{symbol}` now requires supplied `start` and `end`
values to be real `YYYY-MM-DD` calendar dates, returns HTTP 422 for malformed
or impossible dates and for `start > end` before looking up the provider, and
keeps equal-boundary and open-ended windows working.
`tests/test_data_routes_coverage.py` and `tests/test_flow_api_coverage.py`
cover invalid formats, impossible calendar dates, reversed bounds, boundary
dates, and the filtered payload paths.

The ML horizon query-validation item from the Next list is done.
`GET /api/predict/{symbol}`, `GET /api/predict/{symbol}/backtest`, and
`GET /api/batch/predict` now bound their optional `horizon` parameter to 1..60
with FastAPI query validation, returning HTTP 422 for out-of-range and
non-numeric values before any ML work while preserving the omitted-horizon
default. `tests/test_ml.py` and `tests/test_api_error_handling.py` cover 0, 61,
non-numeric values, the 1 and 60 boundaries, and the omitted default.

The remaining six items in the 17 December Next queue are also done. #364
hardened `localStorage` and theme access across the shared shell, search,
sectors, and
non-holdings inline scripts and added throwing-storage coverage; #365 extended
the unique-ID check to every `web/*.html` page; #366 guarded non-finite
formatters and decision-summary values; #367 added zero, flat, and empty guards
to `web/sectors.js`; #368 added stale-response and abort guards to
`renderTradingStrategy` and `renderDecisionSummary`; and #369 finished the
non-holdings heading-order fixes and extended
`tests/test_web_a11y_heading_order.py`. The three holdings pages remain
untouched for #262.

The inline page-loader stale-response item from the 18 December Next queue is
done. `web/screener.html` `fetchData`, `web/options.html` `loadOptionChain`,
`web/compare-sectors.html` `loadAndCompare`, `web/calendar.html`
`fetchEarnings` and `loadSpyChart`, and `web/economic-calendar.html`
`loadEarnings` abort the previous request and ignore stale successes, stale
errors, and `AbortError`. The matching Node tests cover out-of-order payloads
and aborted loads. Holdings pages stay untouched for #262.

The non-finite formatter item from the 18 December Next queue is done.
`web/money-flow.html` and `web/stocks.html` reject non-finite currency,
large-number, and percent values and keep the `N/A` fallback.
`web/screener.html` does the same for `fmtCurrency`, `fmtNum`, `fmtPct`, and
`fmtPrice`, keeping `—`. The `web/app.js` fundamentals header guards
`formatLarge` and beta, and skips a 52-week position that would not be a
finite percentage. The option-chain `formatNum`, `formatInt`, and `formatIV`
helpers keep `—`. Node tests pin the finite scales and the non-finite
fallbacks. Holdings pages stay untouched for #262.

The generated `target="_blank"` link item from the 18 December Next queue is
done. The company website link in `renderFundamentals`, the price-history
news marker, and the news article titles in `web/app.js` now include
`rel="noopener noreferrer"`, matching `web/news-timeline.html`. Node tests in
`tests/test_web_app_fundamentals_related.py`,
`tests/test_web_app_price_history_targets_calendar.py`, and
`tests/test_web_app_news_sentiment.py` pin the rendered attributes, and
`tests/test_ui_static_files.py` checks that literal `target="_blank"` markup
in `web/*.html` also includes `noopener`. Holdings pages stay untouched for #262.

The request-queue abort and Retry-After item from the 18 December Next queue
is done. `web/request-queue.js` `fetchWithRetry` rethrows `AbortError`
immediately, checks `options.signal.aborted` before each attempt and after
every retry sleep, and caps numeric and HTTP-date `Retry-After` values at the
8 second backoff ceiling (`MAX_BACKOFF_MS`). `fetchPriceHistoryBatch` accepts
an optional `options.signal` and forwards it on the batch request and on each
per-symbol fallback request. An abort rejects the call and does not retry or
fall back. `tests/test_web_request_queue.py` covers pre-aborted requests,
abort during sleep, aborted batch fallback, and oversized `Retry-After`.
Holdings pages stay untouched for #262.

The API query and batch validation item from the 18 December Next queue is
done. `GET /api/predict/{symbol}/features` bounds `top_n` with FastAPI `Query`
(`ge=1`, `le=50`, default 5), so negative, zero, and oversized values return
HTTP 422 before any model load. `_normalize_batch_symbols` deduplicates
symbols after normalization, keeps first-seen order, and still rejects lists
longer than 500 symbols. Batch fundamentals, price history, calendar, and
predict requests therefore do not repeat lookups or provider calls for the
same ticker. `tests/test_ml.py`, `tests/test_api_error_handling.py`, and
`tests/test_batch_export.py` cover invalid `top_n` bounds, the default, and
duplicate batch lists.

The README test snapshot and validation-bounds item from the 18 December Next
queue is done in #377. `README.md` now reports 1,817 passing tests (1,827
collected, 10 skipped) and 98.11% coverage, and its `price-history`, `predict`,
`predict/backtest`, `predict/features`, and `batch/predict` bullets document
the date window, the `horizon` 1..60 bound, the `top_n` 1..50 bound, and the
matching HTTP 422 behaviour. `docs/ML_PREDICTIONS.md` lists the same date,
`horizon`, and `top_n` validation bounds on its 422 status row, and
`tests/test_ml_predictions_docs.py` pins both the guide row and the README
validation bounds. Because #377 added those docs tests after refreshing the
README, the measured run below records 1,819 passing tests.

## Next

The previous Next queue is complete: #371 bounded `top_n` and deduplicated batch
symbols, #372 through #375 finished the remaining non-holdings browser fixes,
pull request #376 recorded the API validation item as done, and #377 refreshed
the README test snapshot and validation bounds. The queue below is refreshed
from `main` at `30542cc` and leaves the three pages touched by
[#262](https://github.com/Greg-2600/oobir/pull/262) alone. It also avoids
infrastructure, DNS, CI workflow, Dockerfile, secret, and paid-resource changes.

1. **(S)** Validate external link schemes before rendering provider URLs.
   `web/app.js` (`renderFundamentals`, `renderPriceHistory`, and `renderNews`)
   and `web/news-timeline.html` escape provider-derived website and news links
   with `escapeHtml`, but do not reject `javascript:`, `data:`, or other
   non-HTTP schemes. Add a shared helper that accepts only `http://` and
   `https://` URLs (missing or unsafe values render as plain text or an inert
   placeholder), apply it to every provider link before it becomes an `href`,
   and cover safe, missing, and hostile schemes in
   `tests/test_web_app_fundamentals_related.py`,
   `tests/test_web_app_price_history_targets_calendar.py`,
   `tests/test_web_app_news_sentiment.py`, and
   `tests/test_web_news_timeline.py`. Leave the three holdings pages to #262.
2. **(S)** Normalize and validate `POST /api/cache-flush` query parameters.
   `routers/system.py` validates a non-blank `symbol` with
   `api_errors.is_valid_symbol` only, so `symbol=aapl` passes and reaches
   `db.clear_cache` in lowercase, clearing nothing while returning HTTP 200.
   A blank supplied `symbol=` or `endpoint=` also reaches `db.clear_cache` as
   an empty string, which treats it as omitted and clears the entire cache.
   Use `api_errors.require_symbol` when a symbol is supplied, trim and
   normalize the optional `endpoint` name, reject supplied blank values, and
   add tests for lowercase, whitespace, blank, and invalid endpoint or symbol
   values in `tests/test_system_router_coverage.py` or
   `tests/test_flow_api_coverage.py`.
3. **(S)** Surface SQLite cache failures on cache management endpoints.
   `db.get_cache_stats` returns `{"error": ...}` and `db.clear_cache` /
   `db.clear_expired_cache` return `0` when SQLite fails, so
   `GET /api/cache-info`, `GET /api/cache/stats`, `POST /api/cache-flush`, and
   the two cache `DELETE` routes can report HTTP 200 with zero counts or raw
   error text instead of a classified 503. Add a strict error path while
   keeping `check_cache_health` degraded reporting intact, map failures through
   `api_errors.raise_for_unexpected` without leaking exception text, and cover
   database outages in `tests/test_db_coverage.py`,
   `tests/test_cache_layer.py`, `tests/test_system_router_coverage.py`, and
   `tests/test_flow_api_coverage.py`.
4. **(S)** Extend the offline docs test-path check to the remaining tracked
   Markdown files. `tests/test_doc_test_paths.py` covers `docs/*.md`,
   `DEPLOY.md`, and `tests/ui/README.md`, while `tests/test_readme_test_paths.py`
   covers `README.md`; `ROADMAP.md`, `CHANGELOG.md`, and `AGENTS.md` are not
   checked, so a renamed test file could leave their `tests/...py` references
   stale. Reuse the extractor and path-escape checks for those files (or fold
   them into one shared helper), add companion tests for missing paths and
   placeholders, and keep placeholder notation ignored.
5. **(S)** Refresh the README test snapshot after #377's new docs tests.
   `README.md` still reports 1,817 passing tests (1,827 collected, 10 skipped)
   while the 18 December run below measures 1,819 passing tests (1,829
   collected, 10 skipped) and 98.11% coverage, because #377 added its
   `tests/test_ml_predictions_docs.py` cases after updating the badge and
   quality paragraph. Update the badge and the code-coverage bullet to 1,819
   passing and 1,829 collected, keeping 98.11% coverage, and leave
   `tests/test_readme_public_counts.py` as the understated-snapshot contract.

The server holdings store is in this pull request. The remaining Node coverage
for the three holdings pages' inline scripts, and the coverage-floor change,
stay under [Later](#later).

## Later

1. **(L)** Store portfolio, watchlist, and dividend holdings on the server, done
   for the running app and Compose in #262. `GET` and `PUT /api/holdings/{kind}`
   read and replace one list in `holdings.json`. The three pages still download
   and restore a versioned JSON backup through `web/holdings-transfer.js`, and
   `web/holdings-sync.js` keeps a browser copy in step with the server. Compose
   `web/nginx.conf` forwards that `PUT`. `deploy/k8s/web.yaml` is unchanged, so
   that proxy still returns 405 and the page keeps the browser copy.
   `tests/test_holdings_api.py` and `tests/test_holdings_sync.py` cover the
   store, the routes, and the sync decisions.
2. **(S)** Execute the portfolio, watchlist, and dividends inline page scripts
   in Node, and finish their heading-level and storage-guard updates. #262
   edits all three pages; this item is the follow-up once that pull request
   merges.
3. **(S)** Raise `--cov-fail-under` in `.github/workflows/ci.yml` from 81. The
   18 December run measures 98.11% with the same flags, so a drop of more than
   17 points still passes. This is a maintainer decision and a CI workflow
   change; automated roadmap pull requests should leave the workflow untouched.

Applying `deploy/k8s/` is no longer the production step. The Azure VM now uses
`deploy/azure-compose/`, and `deploy/k8s/` stays as rollback material.

## Quality and DevOps

Measured on 18 December 2026 from this tree, using a virtualenv installed from
`requirements.txt` and `dev-requirements.txt` on CPython 3.13.5. CI runs this
suite on 3.13. The command matches the test job, including the coverage floor:

```bash
python -m pytest --ignore=tests/ui --cov=. --cov-report=term --cov-fail-under=81
```

| Result | Value |
| --- | --- |
| Passed | 1,819 |
| Skipped | 10 |
| Failed | 0 |
| Warnings | 2 |
| Statements | 22,362 |
| Missed | 422 |
| Coverage | 98.11% |
| Floor in `ci.yml` | 81% |

The 10 skips are the whole of `tests/test_postgres_integration.py`. The skip
reason is that PostgreSQL server binaries are not installed
(`OOBIR_TEST_PG_BINDIR` was unset). Every application module in that 18 December measurement is at 100%,
including `ml/backtest.py` (79 statements). `flow_api.py` (924 statements),
`flow.py` (1,138 statements), `db_timescale.py` (139 statements),
`scripts/daily_sync.py` (491 statements),
`routers/market_data.py`, `routers/ml.py`, `routers/screener.py`,
`llm_backends.py`, `market_data_fallback.py`, `ml/config.py`, `ml/explore.py`,
and `ml/labels.py` are at 100%.

This run reported two third-party `DeprecationWarning`s: yfinance's
`Ticker.fast_info` deprecation in
`tests/test_batch_export.py::TestHealthEndpoints::test_health_deps_endpoint`,
and `opentelemetry._logs` in `tests/test_fastapi_telemetry.py`. #219 removed
the project-originated pandas and FastAPI warnings, and #236 closes yfinance's
thread-local SQLite caches after provider calls.

`ci.yml` runs Ruff check, Ruff format, ESLint, ShellCheck, Hadolint, yamllint,
actionlint, markdownlint, SQLFluff, and pytest. markdownlint's glob is
`README.md` and `docs/**/*.md`, so this root file is outside that job.
`dev-requirements.txt` includes mypy and Black. `tests/test_mypy_routers.py`
runs mypy over the configured slice (`routers/`, `ml/`, `scripts/`,
`app_version.py`, `request_metrics.py`, `db.py`, `flow_api.py`, `flow.py`, and
the eleven runtime and data helpers) offline and checks the README scope
paragraph against `mypy.ini`, but no workflow runs mypy or Black as its own
step.
The README's quality section lists only the gates CI runs: Ruff, npm,
ShellCheck, yamllint, markdownlint, SQLFluff, Bandit, and pytest.

`security.yml` runs on push, pull request, a Monday cron, and
`workflow_dispatch`. Selenium smoke is manual. It runs two tests in
`tests/ui/test_ui.py`: the since-last-view badge, and the revisit-marker
toggle. Dependabot's weekly Monday updates cover pip, npm, Docker, and GitHub
Actions.

Open pull requests are listed under [Current state](#current-state).

## Known risks

- yfinance is still the primary market-data source. Stooq is a fallback for the
  UI price-history route and the ML price-history path (#110, #265). ML history
  uses it after a stale-cache miss and before surfacing HTTP 503. A stale SQLite
  entry is served when a fetch fails (#97). Throttling and transport errors
  become HTTP 503 (#85) when no fallback has data. Compose has no `extra_hosts`
  entries.
- Development mode, the default when `OOBIR_ENV` is unset, falls back to a
  built-in API key and a built-in database password when those variables are
  empty. `production` and `prod` refuse to start without them (#125). Compose
  requires both variables and defaults `OOBIR_ENV` to `development`, and it
  publishes the API on host port 2010. That port does not apply the nginx
  method filter. Health probes and the read-only cache stats routes stay public;
  #225 requires `X-API-Key` for `POST /api/cache-flush` and the two cache
  `DELETE` routes on both ports. The web proxy blocks those writes with 405.
  `PUT /api/holdings/{kind}` is the exception on the Compose proxy.
- `models/` is gitignored. The registry and the weekday trainer write local
  artifacts. A new environment has no model file until something trains one.
  `GET /health/deps` reports `ml_model` as `ready` with its registry version or
  `missing` (predictions then use the trend baseline), so an operator can tell
  which path is active without opening the models directory; a missing artifact
  does not fail the health check.
- The Azure production path is the Compose stack under `deploy/azure-compose/`
  (#282). `deploy/k8s/` remains rollback material. The k8s app image is pinned
  to one digest, while `timescale/timescaledb:latest-pg16`, `nginx:alpine`, and
  `ollama/ollama:latest` float. The manifests are unapplied. Compose Postgres
  has no memory limit. The k8s Postgres limit is 1Gi. `docs/AZURE_K3S.md`
  describes the `netweather` node as amd64 with 4 GB. The README says a full
  daily sync and an ML train or backtest should not run at the same time on a
  small host.
- Browser coverage in CI is still the two manual Selenium tests in
  `tests/ui/test_ui.py` (the since-last-view badge and the revisit-marker
  toggle). `web/app.js` is 4,051 lines. The shared mobile nav from #136 has a
  separate manual Selenium test, `tests/ui/test_nav_mobile.py`, which drives a
  375 by 812 viewport and is not part of `ui-selenium.yml`; the default suite's
  `tests/test_nav_mobile.py` executes the same menu open, Escape, and resize
  behavior in Node. `tests/test_web_api_base.py` executes `web/config.js`,
  `tests/test_web_version_footer.py` runs the shared `web/nav.js` version
  footer, `tests/test_web_predictions.py` executes `web/predictions.js` and
  the `web/predictions.html` inline theme-toggle script,
  `tests/test_web_request_queue.py` executes `web/request-queue.js`,
  `tests/test_holdings_transfer.py` executes `web/holdings-transfer.js`,
  `tests/test_web_since_last_view.py` executes the `web/app.js` since-last-view
  and revisit-marker helpers, `tests/test_web_app_shell.py` executes the shared
  theme initialization, toggle, and active-nav shell, and
  `tests/test_web_app_compare_radar.py`
  executes the `web/app.js` compare, radar, sparkline, and exploration-rail
  helpers, `tests/test_web_app_fundamentals_related.py` executes the
  fundamentals, related-stock, and number-format helpers, and
  `tests/test_web_app_price_history_targets_calendar.py` executes the
  price-history, analyst-target, and calendar renderers, and
  `tests/test_web_app_news_sentiment.py` executes the news and sentiment
  renderers, and `tests/test_web_app_option_chain.py` executes the option-chain
  renderer, and `tests/test_web_app_result_panels.py` executes the
  technical-signal, decision-summary, trading-strategy, and AI-buys result
  panels, `tests/test_web_app_error_pdf.py` executes the error banner and
  PDF export guards, `tests/test_web_app_trend_prediction.py` executes the
  trend prediction renderer, `tests/test_web_app_transitions.py` executes the
  landing and results page transitions and `handleTickerClick`,
  `tests/test_web_app_compare_controls.py` executes the compare-set controls
  and ticker mutation helpers, `tests/test_web_app_compare_loaders.py`
  executes the compare data, price-series, and sparkline loaders, and
  `tests/test_web_app_state_storage.py` executes the revisit-marker and
  compare-state storage helpers,
  `tests/test_web_app_search_stock_loaders.py` executes the search and
  stock-load helpers, and `tests/test_web_app_decision_summary_fallback.py`
  executes the standalone decision-summary fallback. Browser code
  now executes in Node for the shared
  scripts and the data pages, including `web/backtest.html`,
  `web/correlation-matrix.html`, `web/dashboard.html`,
  `web/economic-calendar.html`, `web/calendar.html`, `web/correlations.html`,
  `web/compare-sectors.html`, `web/screener.html`, `web/news-timeline.html`,
  `web/money-flow.html`, `web/search.html`, `web/optimizer.html`,
  `web/options.html`, `web/volatility.html`, `web/stocks.html`,
  `web/commodities.html`, `web/crypto.html`, `web/markets.html`,
  `web/metals.html`, `web/predictions.html`, `web/sector-rotation.html`,
  `web/sectors.js`, and `web/predictions.js`. The three holdings pages that
  #262 edits still have static-only or request-focused coverage; they are
  under [Later](#later).
- When the telemetry guard in `fastapi_app.py` trips, FastAPI's native tracing,
  metrics, and logs are turned off for that process. `GET /metrics` still
  reports the in-process counters and exports
  `oobir_fastapi_native_telemetry_enabled` (`1` enabled, `0` disabled), so an
  operator can see why native telemetry is missing.
  `tests/test_request_metrics.py` covers both states.
- The README's badge and testing paragraph report 1,817 passing tests
  (1,827 collected, 10 skipped) and 98.11% coverage, while the 18 December run
  measures 1,819 passing tests (1,829 collected, 10 skipped) and 98.11%
  coverage. The figures are a snapshot, not a live lock;
  `tests/test_readme_public_counts.py` only rejects an overstated suite. The
  coverage floor in `ci.yml` is still 81%.
- A root `.mailmap` folds the historical human author names Gregory Baker, Greg
  Baker, Greg, and greg into `Gregory Baker <gregbakerstl@gmail.com>`, so
  `git shortlog` reports one contributor. `dependabot[bot]` and agent co-author
  identities stay separate. `tests/test_mailmap.py` pins the mapping offline.
