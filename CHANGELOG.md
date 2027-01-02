# Changelog

All notable changes to OOBIR are documented in this file.

The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.1.0/),
and this project follows [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

## [Unreleased]

### Added

- Server copies of portfolio, watchlist, and dividend holdings
  ([#262](https://github.com/Greg-2600/oobir/pull/262)).
  `GET` and `PUT /api/holdings/{kind}` read and replace one list in
  `holdings.json` (`OOBIR_HOLDINGS_PATH` selects another file). The three
  pages keep a browser copy and save it when the list changes. A newer
  server copy loads on the next visit, including in another browser.
  Compose nginx forwards that `PUT`. Compose does not mount a volume for
  the file, so a new container starts empty until a browser that still
  has the list opens the page. The Kubernetes web manifest is
  unchanged and still returns 405, so those pages keep the browser copy.
  Saving a watchlist alert no longer stops before the list refreshes.
- `tests/test_ml_labels_edges.py` now also covers deterministic offline
  edge cases for `ml/labels.py`: single-row and short series, non-numeric
  `Close` values, interior NaN closes that break the horizon comparison,
  zero-horizon labelling (all-FLAT with a dead-band, all-DOWN without),
  and a degenerate negative margin that collapses every label to DOWN.
- `tests/test_job_lock.py` now covers the remaining `job_lock.py` lock
  lifecycle paths: the lock is released when the lock body raises, an
  unlock from a non-owner file descriptor does not release the owner's
  lock, a second acquisition in the same process raises `LockBusy`, a
  crashed holder process leaves no stale lock behind, and a lock held by
  another process is reported as busy.
- `tests/test_doc_test_paths.py` now also checks offline that `tests/...py`
  paths named in `ROADMAP.md`, `CHANGELOG.md`, and `AGENTS.md` resolve to
  existing test files, reusing the extractor and path-escape checks
  ([#383](https://github.com/Greg-2600/oobir/pull/383)).
- `tests/test_web_app_decision_summary_fallback.py` executes the standalone
  `web/app.js` decision-summary fallback (`renderDecisionSummaryFallback`) in
  Node. It covers the missing-container guard, the RSI, MACD, moving-average,
  and P/E thresholds, bullish, bearish, and neutral action labels, the note
  cap, and malformed indicator and fundamentals payloads. Malformed indicators,
  non-finite values, and malformed fundamentals are now ignored instead of
  producing stray signals or throwing.
- `tests/test_web_app_search_stock_loaders.py` executes the `web/app.js`
  search and stock-load helpers (`handleSearch`, `loadAllStocks`, and
  `loadStockData`) in Node. It covers search validation, landing-page ticker
  extraction and caps, results-page rendering, deferred section loaders,
  snapshot fallbacks, HTTP failures, and aborted loads. Landing-screen
  extraction now ignores malformed entries and the stock header tolerates a
  missing element.
- `tests/test_web_app_state_storage.py` executes the `web/app.js`
  revisit-marker and compare-state storage helpers (`isRevisitMarkersEnabled`,
  `getLastViewSnapshots`, `getCompareTickers`, and `saveCompareSets`) in Node.
  It covers defaults, local/session fallbacks, malformed stored JSON, the
  twelve-set cap, storage failures, and storage round trips.
- `tests/test_web_app_compare_loaders.py` executes the `web/app.js` compare
  data, price-series, and sparkline loaders (`fetchCompareRecord`,
  `fetchPriceHistorySeries`, `populateSparklineNode`, and
  `populateSparklineNodes`) in Node. It covers cache hits, URL encoding,
  HTTP-error, network-error, and malformed-JSON fallbacks, loading states,
  and disconnected nodes.
- `tests/test_web_app_compare_controls.py` executes the `web/app.js` compare-set
  controls and ticker mutation helpers (`saveCompareTickers`,
  `addTickerToCompare`, `removeTickerFromCompare`, `clearCompareTickers`,
  `renderCompareSetsMarkup`, `wireCompareSetActions`,
  `normalizeCompareTicker`, and `normalizeCompareSetName`) in Node. It covers
  normalization, the three-ticker cap and active-ticker exclusion, duplicate
  move-to-front behavior, escaped saved-set markup, and load/delete click
  handling.
- `tests/test_web_app_transitions.py` executes the `web/app.js` landing and
  results page transitions and ticker clicks (`showLandingPage`,
  `showResultsPage`, and `handleTickerClick`) in Node. It covers the view class
  changes, ticker input clearing and focus, loader calls, error banner clearing,
  and the empty-ticker guard.
- `tests/test_web_app_error_pdf.py` executes the `web/app.js` error banner and
  PDF export helpers (`showError`, `hideError`, and `exportResultsToPdf`) in
  Node. It covers the banner text and class state, the missing-library and
  missing-container notices, single- and multi-page PDF rendering, empty AI-card
  removal, filename sanitization, wrapper cleanup, and the failure alert.
- `tests/test_web_app_news_loaders.py` executes the `web/app.js` news-sentiment
  loaders (`initializeNewsSentiment`, `loadNewsSentiment`, and
  `loadNewsSentimentBackground`) in Node. It covers the initial button wiring,
  ticker encoding, loading state, escaped success render, HTTP and network
  failures, the retry button, background sentiment application and chart
  refresh, silent HTTP failure and abort paths, missing button or chart guards,
  and malformed JSON.
- `tests/test_web_app_trend_prediction.py` executes the `web/app.js` trend
  prediction renderer (`renderTrendPrediction`) in Node. It covers the
  missing-container and empty-input guards, bullish, bearish, neutral, and
  no-signal states, the banner copy, colors, signal counts and key-signal list,
  indicator threshold boundaries, and partial indicator payloads.
- `tests/test_web_app_visited_context.py` executes the `web/app.js` visited and
  recent ticker helpers (`getVisitedTickers`, `markTickerVisited`,
  `pushRecentTicker`, `getRecentTickers`) and `buildPortfolioContext` in Node.
  It covers local and session storage fallbacks, normalization, deduplication,
  the 40-entry visited, 10-entry recent, and 8-peer display limits, and the
  active-ticker exclusion.
- `tests/test_web_app_section_nav.py` executes the `web/app.js` results section
  navigation in Node. It covers section-chip clicks that trigger deferred
  loaders, the 120px scroll offset, active-chip state, missing and empty
  targets, and `IntersectionObserver` updates for the most visible intersecting
  section.
- `tests/test_web_app_deferred_loaders.py` executes the `web/app.js` deferred
  section loader and new-load-session helpers in Node. It covers loader
  registration, one-shot asynchronous triggering, rejection reporting,
  `IntersectionObserver` targeting and cleanup, the no-observer fallback,
  reset behavior, and aborting the previous load session.
- `tests/test_doc_test_paths.py` checks offline that every `tests/...py` path
  named in `docs/*.md`, `DEPLOY.md`, and `tests/ui/README.md` resolves to an
  existing test file. Commands, code spans, labels, and pytest node ids are
  covered, placeholders are ignored, and companion tests reject missing files,
  directories, and path escapes.
- `tests/test_readme_test_paths.py` checks offline that every `tests/...py`
  path named in `README.md` resolves to an existing file in the repository,
  including paths in commands, code spans, labels, and pytest node ids.
  Companion tests reject missing files, directories, and path escapes.
- `tests/test_web_app_requests.py` now executes the generic `web/app.js`
  request helpers in Node. It covers `fetchData` success, HTTP, malformed-JSON,
  network, and abort handling, `hideCardIfEmpty` with and without a card, and
  `fetchStockSnapshot` URL construction, signal forwarding, success, and error
  rejection.
- Offline Node coverage for the shared `web/app.js` shell.
  `tests/test_web_app_shell.py` executes theme initialization and toggling
  (stored theme, system preference, light fallback, missing `matchMedia`, and
  missing toggle button), the `DOMContentLoaded` deferral, and active-navigation
  highlighting including the root-path `index.html` fallback.
- `tests/test_web_nav_links.py` now checks offline that every top-level
  `web/*.html` page is reachable from `NAV_LINKS` or `ALIASES`, and that every
  alias key and target names an existing page and a `NAV_LINKS` target.
  Companion tests cover the alias parser, duplicate keys, missing pages,
  invalid keys and targets, and unreachable pages.
- `tests/test_ml_predictions_docs_routes.py` checks offline that the `Method`
  and `Path` rows in the `docs/ML_PREDICTIONS.md` API reference table match GET
  routes in `tests/snapshots/flow_api_routes.json`. Query strings and fragments
  are stripped, and stale, wrong-method, duplicate, or malformed rows fail.
  Companion tests cover the parser and each failure mode.
- `tests/test_market_briefing_docs_routes.py` now also checks every `/api/...`
  endpoint path in `docs/MARKET_BRIEFING.md` against GET routes in
  `tests/snapshots/flow_api_routes.json`. Query strings and fragments are
  ignored, the `/api/...` placeholder and external URLs are skipped, and stale
  or non-GET paths fail. Companion tests cover the parser and failure modes.
- `tests/test_markdown_local_links.py` now checks every tracked Markdown file,
  including `CHANGELOG.md`, `DEPLOY.md`, `ROADMAP.md`,
  `deploy/azure-compose/README.md`, and `tests/ui/README.md`, in addition to
  `README.md` and `docs/*.md`. Companion tests prove that broken links in the
  remaining and nested Markdown files are reported.
- `tests/test_market_briefing_docs_routes.py` checks offline that every route
  in the README's "Endpoints Used by the Market Briefing" table matches a GET
  route in `tests/snapshots/flow_api_routes.json`. Query strings and fragments
  are ignored, and stale, non-GET, duplicate, and malformed rows fail.
  Companion tests cover the parser, including header and separator rows, and
  each failure mode.
- `tests/test_markdown_local_links.py` checks offline that every relative
  Markdown link, image, and reference definition in `README.md` and
  `docs/*.md` resolves to an existing repository file. External URLs,
  protocol-relative URLs, in-page anchors, and code blocks are ignored, while
  missing files, empty targets, root-relative paths, and directory escapes are
  reported. The check also fixed two broken links in
  `docs/MARKET_BRIEFING.md`.
- `tests/test_api_docs_routes.py` now parses every route bullet in the README
  API Endpoints section and fails when a documented method and path is missing
  from `tests/snapshots/flow_api_routes.json`, duplicated, or malformed.
  Query strings and fragments are ignored. Companion tests cover the parser and
  stale, wrong-method, duplicate, and malformed bullets.
- Offline Node coverage for the remaining result-panel renderers in
  `web/app.js`. `tests/test_web_app_result_panels.py` uses a deterministic DOM
  and fetch stubs to cover the technical-signal cards, the decision summary
  (cached, fetched, stale, malformed, and fallback paths), the trading-strategy
  panel, and the landing-page AI-buys loader.
- `tests/test_web_nav_links.py` checks offline that every target in
  `web/nav.js`'s `NAV_LINKS` array resolves to an existing top-level
  `web/*.html` page. Companion tests cover duplicates, external URLs, non-HTML
  targets, directory escapes, missing pages, empty targets, and missing array
  declarations.
- `tests/test_web_static_assets.py` checks offline that every local `src` and
  `href` in `web/*.html` points to a file under `web/` or a registered GET
  route. Companion tests cover external URLs, in-page fragments, query
  strings, missing assets, directory escapes, unregistered routes, and empty
  references.
- `tests/test_mypy_routers.py` now checks offline that every path listed in
  `mypy.ini`'s `files` exists in the tree, so a typo or renamed module fails
  before mypy runs. A companion test exercises the check with a missing path.
- The mypy scope paragraph in `README.md` is checked offline against
  `mypy.ini`. `tests/test_mypy_routers.py` fails when a configured entry is
  missing from the README or the README lists an entry no longer in the
  configuration.
- Full coverage for `ml/backtest.py`. `tests/test_ml_backtest_coverage.py` now
  verifies that `max_train` caps each fold's training window and leaves shorter
  windows unchanged, and the unreachable empty test-window guard was removed.
- Offline Node coverage for the option-chain renderer in `web/app.js`.
  `tests/test_web_app_option_chain.py` uses a deterministic DOM to cover empty
  and malformed payloads, columns-to-rows conversion, call and put merging,
  side labels, summary statistics and quality indicators, table formatting, and
  the 15-row cap per side. The option summary indicators now parse
  comma-formatted counts and percentage implied volatility correctly.
- Offline Node coverage for the news and sentiment renderers in `web/app.js`.
  `tests/test_web_app_news_sentiment.py` uses a deterministic DOM and in-memory
  storage to cover empty and malformed article payloads, nested Yahoo article
  shapes, escaping, the five-article display cap, chart marker storage, the
  sentiment labels, and the `applyNewsSentiment` / `renderNewsSentiment`
  handoff.
- Offline Node coverage for the price-history, analyst-target, and calendar
  renderers in `web/app.js`.
  `tests/test_web_app_price_history_targets_calendar.py` uses a deterministic
  DOM and in-memory storage to cover empty and malformed payload fallbacks, the
  price trend summary and candlestick/indicator chart markup, news markers,
  the analyst-target metric table and quality indicators, and the calendar
  event cards.
- Offline Node coverage for the fundamentals header, stat bar, metric table,
  related-stock cards, and number formatters in `web/app.js`.
  `tests/test_web_app_fundamentals_related.py` uses a deterministic DOM and
  in-memory storage to cover missing and malformed payloads, escaped company
  and related-stock text, metric quality indicators, sparkline fallbacks, and
  the related-stock open and compare actions.
- `tests/test_selenium_docs.py` pins the Selenium testing documentation to the
  manual `workflow_dispatch`-only `ui-selenium.yml` workflow. The README and
  `tests/ui/README.md` no longer call Selenium a push or pull-request CI gate,
  and they document the offline Node mobile-nav test in
  `tests/test_nav_mobile.py` separately from the manual Selenium test in
  `tests/ui/test_nav_mobile.py`.
- Offline Node coverage for the dashboard, market-data, and sector page
  scripts. `tests/test_web_dashboard.py`,
  `tests/test_web_economic_calendar.py`, `tests/test_web_calendar.py`,
  `tests/test_web_correlations.py`, `tests/test_web_compare_sectors.py`,
  `tests/test_web_screener.py`, `tests/test_web_news_timeline.py`,
  `tests/test_web_money_flow.py`, `tests/test_web_search.py`,
  `tests/test_web_commodities.py`, `tests/test_web_crypto_markets_metals.py`,
  and `tests/test_web_sector_rotation.py` execute the real inline scripts with
  deterministic DOMs and stubs, so no browser or network is required.
- Offline Node coverage for the results-page compare panel, market radar,
  sparkline, and exploration rail in `web/app.js`.
  `tests/test_web_app_compare_radar.py` covers the snapshot and ranking maths,
  empty and malformed fallbacks, saved compare sets, compare-table formatting,
  and click handlers. The radar gainer/loser class now follows the snapshot's
  `changePct` instead of a missing `change` field.
- Offline Node coverage for the since-last-view badge and revisit markers in
  `web/app.js`. `tests/test_web_since_last_view.py` uses a fixed clock and
  in-memory storage to cover the snapshot schema, relative-time labels, badge
  markup, storage fallbacks, and the revisit toggle without a browser
  (roadmap Known risks #5).
- The `web/predictions.html` inline theme-toggle script now runs in Node under
  `tests/test_web_predictions.py`. A deterministic DOM and in-memory storage
  cover the stored `oobir_theme`, the `prefers-color-scheme` fallback, click
  toggling, and the missing toggle element guard.
- Offline Node coverage for the AI Predictions page in `web/predictions.js`.
  `tests/test_web_predictions.py` executes the real script with a small DOM,
  a fake canvas, and a stubbed `fetch`. It covers option loading, feature
  chips, knob presets and reset, ticker resolution, explore requests, the
  prediction and backtest panels, class balance, chart and tooltip rendering,
  and the HTTP, non-JSON, network, and missing-data fallbacks
  (roadmap Known risks #5).
- Offline Node coverage for the shared version footer in `web/nav.js`.
  `tests/test_web_version_footer.py` executes the script with a stubbed
  `fetch` and checks the page-origin URL, `no-store` cache policy, safe
  version and commit rendering, and the non-2xx, bad-JSON, network-failure,
  and `file:` fallbacks (roadmap Known risks #7).
- `GET /metrics` exports the last `GET /health/deps` result for each dependency.
  `oobir_dependency_up` is `1` or `0`, `oobir_dependency_last_check_latency_seconds`
  is that check's latency in seconds, and
  `oobir_dependency_last_success_timestamp_seconds` is the unix time of the last
  up check. A missing ML model is `0` on the gauge and still does not fail
  `/health/deps`.
- The Stooq price-history fallback also feeds the ML price-history path. When
  Yahoo Finance raises a throttling or transport error, the TimescaleDB query
  is empty, and no stale ML cache entry exists, the API caches Stooq rows under
  `ml-price-history` so predictions and backtests can keep running
  (roadmap Known risks #1).
- `GET /health/deps` reports a top-level `ml_model` status. It is `ready` with
  the newest registry version when `models/model.joblib` exists, or `missing`
  when a fresh environment has no trained artifact and predictions use the
  trend baseline. A missing model does not fail the health check
  (roadmap Known risks #3).
- `oobir_fastapi_native_telemetry_enabled` on `GET /metrics` reports whether
  FastAPI's native tracing, metrics, and logs are enabled (`1`) or were
  disabled by the `fastapi_app.py` guard (`0`), so operators can see why native
  telemetry is unavailable. The in-process request metrics are unchanged.
- Local mypy check for `routers/` and `app_version.py`
  ([#259](https://github.com/Greg-2600/oobir/pull/259)).
  `mypy.ini` is the config, `python -m mypy` is the command, and
  `tests/test_mypy_routers.py` runs that scope offline, skipping when mypy
  is not installed. Third-party libraries without stubs use
  `ignore_missing_imports`. No workflow runs mypy as its own step.
- `GET /api/version` identifies the running build
  ([#255](https://github.com/Greg-2600/oobir/pull/255)).
  `version` is the product version (`APP_VERSION`, the same value as the
  FastAPI app and the newest
  released changelog heading). `commit` is `OOBIR_GIT_SHA` when that variable
  is a single token of up to 64 letters, digits, dots, underscores, or
  hyphens, and `unknown` when it is absent, blank, or anything else. The
  shared page footer in `web/nav.js` requests the route on the page origin,
  so the existing web proxy forwards it. Dockerfiles, workflows, and
  Kubernetes manifests are unchanged and do not set the variable.
- Offline DOM accessibility rules for every page under `web/`
  ([#252](https://github.com/Greg-2600/oobir/pull/252)).
  `tests/test_web_a11y_dom.py` parses the static HTML with `html.parser`
  and checks one heading, a skip link, labels, alt text, table header
  scope, button names, and the document language. No browser is required.
- Manual Selenium coverage for the shared mobile nav at a 375 by 812
  viewport
  ([#249](https://github.com/Greg-2600/oobir/pull/249)).
  `tests/ui/test_nav_mobile.py` serves `search.html` and
  `dividends.html` from `web/`, stubs `/api/`, and checks the toggle,
  Escape, keyboard reach, and a resize back to the desktop layout. The
  tests skip when no browser is installed and stay out of the default
  pytest run.
- JSON export and import for portfolio, watchlist, and dividend holdings
  ([#247](https://github.com/Greg-2600/oobir/pull/247)).
  Each page downloads a versioned backup and can merge it into the saved
  list or replace that list after confirmation.
- CI gates for linting, static analysis, and tests
  ([#76](https://github.com/Greg-2600/oobir/pull/76)).
- In-process Prometheus metrics at `GET /metrics`
  ([#88](https://github.com/Greg-2600/oobir/pull/88)).
- Cache and database status in `GET /health/deps`
  ([#83](https://github.com/Greg-2600/oobir/pull/83)).
- PostgreSQL/TimescaleDB integration tests that skip when server binaries are
  unavailable ([#99](https://github.com/Greg-2600/oobir/pull/99)), plus
  performance regression tests for the batch export and screener routes
  ([#95](https://github.com/Greg-2600/oobir/pull/95)).
- Pluggable market-data and LLM provider interfaces
  ([#111](https://github.com/Greg-2600/oobir/pull/111)).
- Persisted ML model registry
  ([#106](https://github.com/Greg-2600/oobir/pull/106)) and weekday scheduled
  retraining ([#108](https://github.com/Greg-2600/oobir/pull/108)).
- Stooq price-history fallback for yfinance outages
  ([#110](https://github.com/Greg-2600/oobir/pull/110)).
- Configurable API CORS origins
  ([#81](https://github.com/Greg-2600/oobir/pull/81)).
- Heavy-job locks and resource limits for sync and ML work
  ([#127](https://github.com/Greg-2600/oobir/pull/127)).
- Unapplied Azure k3s manifests and deployment notes
  ([#128](https://github.com/Greg-2600/oobir/pull/128)).
- S&P 500 preloading in the daily sync, with a checked-in constituent list
  fallback ([#194](https://github.com/Greg-2600/oobir/pull/194)).
- Shared web navigation through `web/nav.js`, with a mobile-friendly layout
  ([#136](https://github.com/Greg-2600/oobir/pull/136)).
- Documentation for operations, observability, API versioning, the stock
  snapshot, the decision engine, related stocks, the ML backtest threshold, the
  API key requirement, and the CI lint/test gates
  ([#77](https://github.com/Greg-2600/oobir/pull/77),
  [#91](https://github.com/Greg-2600/oobir/pull/91),
  [#93](https://github.com/Greg-2600/oobir/pull/93),
  [#121](https://github.com/Greg-2600/oobir/pull/121),
  [#124](https://github.com/Greg-2600/oobir/pull/124),
  [#131](https://github.com/Greg-2600/oobir/pull/131),
  [#154](https://github.com/Greg-2600/oobir/pull/154),
  [#190](https://github.com/Greg-2600/oobir/pull/190),
  [#205](https://github.com/Greg-2600/oobir/pull/205)).
- The December 2026 roadmap
  ([#147](https://github.com/Greg-2600/oobir/pull/147)).
- A Zenodo DOI, `CITATION.cff` release metadata, and GitHub Linguist rules for
  the vendored web assets
  ([#71](https://github.com/Greg-2600/oobir/pull/71),
  [#74](https://github.com/Greg-2600/oobir/pull/74)).

### Changed

- `ROADMAP.md` marks the API query and batch validation item done. The Next
  queue keeps the remaining README validation item.
- `ROADMAP.md` marks the request-queue abort and Retry-After cap done. The
  Next queue keeps the remaining two items.
- `ROADMAP.md` marks the generated `target="_blank"` link guards done. The
  Next queue keeps the remaining three items.
- `ROADMAP.md` marks the non-finite formatter guards done. The Next queue
  keeps the remaining four items.
- `ROADMAP.md` marks the inline page-loader stale-response guards done. The
  Next queue keeps the remaining five items.
- `ROADMAP.md` is refreshed from `main` at `a629df4` (18 December 2026). The
  remaining six items from the previous Next queue (#364 through #369) are
  recorded as done, the merged #354 row is removed from the open-PR table, and
  the new Next queue lists six small or medium items covering remaining query and batch
  validation, non-finite inline formatters, request-queue abort handling,
  stale-response guards in inline loaders, generated `target="_blank"` link
  hardening, and README/route validation documentation.
- `ROADMAP.md` is refreshed from `main` at `420e462` (17 December 2026). The
  previous Next queue is marked complete, the open-PR table includes #354, and
  the new Next queue lists eight small or medium items covering price-history
  date validation, ML horizon bounds, browser storage/theme hardening,
  finite-number formatters, stale async response guards, remaining heading-order
  fixes, all-page duplicate-ID checks, and sectors zero-data guards.
- The local mypy slice now covers the `scripts/` directory in addition to the
  routers, the `ml` package, the version helper, the helpers, `flow_api.py`, and
  `flow.py`. `scripts/daily_sync.py` now types its omitted-last-date sentinel as
  a dedicated class and calls `sync_prices` without an untyped keyword dict, so
  the widened scope passes with 47 source files, and
  `tests/test_mypy_routers.py` locks the configured `scripts` entry.
- The local mypy slice now covers `request_metrics.py` and the `ml` package in
  addition to the routers, the version helper, the helpers, `flow_api.py`, and
  `flow.py`. No source changes were needed for the widened scope, which now
  passes with 38 source files, and `tests/test_mypy_routers.py` locks the
  configured `ml` and `request_metrics.py` entries.
- The local mypy slice now covers `flow.py` in addition to the routers, the
  version helper, the helpers, and `flow_api.py`. The unused ignore in
  `_market_data_error_types` was removed, the fundamentals summary narrows its
  market-cap value before dividing, the technical-indicator mapping is typed as
  floats or None, and the trading-strategy exit targets are typed explicitly.
  `tests/test_mypy_routers.py` checks `flow.py` offline too.
- The local mypy slice now covers `flow_api.py` in addition to the routers,
  the version helper, and the other helpers. The reused loop variable in
  `_prefetch_portfolio_market_data` was renamed from `rows` to `history_rows`
  so its price-history rows no longer conflict with the fundamentals mapping
  type, and `tests/test_mypy_routers.py` checks `flow_api.py` offline too.
- The local mypy slice now covers `db.py` in addition to the routers, the
  version helper, and the other helpers. The three unused
  `# type: ignore[arg-type]` comments in `clear_cache` are gone, so
  `tests/test_mypy_routers.py` checks `db.py` offline too. `flow_api.py` stays
  outside the slice.
- The local mypy slice now covers `fastapi_app.py`, `api_errors.py`,
  `lazy_import.py`, `rate_limit.py`, `runtime_env.py`, `job_lock.py`,
  `sp500_universe.py`, `market_data_fallback.py`, `llm_backends.py`, and
  `db_timescale.py` in addition to `routers/` and `app_version.py`.
  `flow_api.py` stays outside the slice. `tests/test_mypy_routers.py`
  runs the configured scope offline.
- The README deployment section links the AWS default path (`DEPLOY.md` and
  `docs/AWS_CUTOVER.md`), the Azure Compose production stack for the 2 GiB VM,
  and the k3s manifests that remain rollback material.
  `tests/test_deployment_docs.py` keeps those links and labels honest.
- The README Tests badge and testing paragraph report the offline suite snapshot:
  1,819 passing tests (1,829 collected, 10 skipped) and 98.11% coverage
  ([#380](https://github.com/Greg-2600/oobir/pull/380)). The figures are not a
  live lock.
- AI analysis is opt-in and selects Ollama or an OpenAI-compatible backend
  through environment variables
  ([#126](https://github.com/Greg-2600/oobir/pull/126)).
- Batch ticker lists are validated and capped at 500 symbols
  ([#117](https://github.com/Greg-2600/oobir/pull/117)).
- The web proxy injects `X-API-Key` for `GET` and `HEAD` only and enforces
  per-client rate limits
  ([#134](https://github.com/Greg-2600/oobir/pull/134)).
- Cache, database, system/health, trading/decision, AI, ML, market-data,
  screener, and batch/export endpoints were extracted from `flow_api.py` into
  routers ([#139](https://github.com/Greg-2600/oobir/pull/139),
  [#143](https://github.com/Greg-2600/oobir/pull/143),
  [#145](https://github.com/Greg-2600/oobir/pull/145),
  [#162](https://github.com/Greg-2600/oobir/pull/162),
  [#163](https://github.com/Greg-2600/oobir/pull/163),
  [#164](https://github.com/Greg-2600/oobir/pull/164),
  [#170](https://github.com/Greg-2600/oobir/pull/170),
  [#178](https://github.com/Greg-2600/oobir/pull/178),
  [#182](https://github.com/Greg-2600/oobir/pull/182)).
- The Azure manifests raise the Postgres memory limit to 1 GiB and pin the app
  image digest ([#135](https://github.com/Greg-2600/oobir/pull/135)).
- Web pages were reviewed for contrast, tap targets, and headings
  ([#148](https://github.com/Greg-2600/oobir/pull/148)).
- Production mode fails closed when `OOBIR_API_KEYS` or `PGPASSWORD` is missing
  ([#125](https://github.com/Greg-2600/oobir/pull/125)).
- The money-flow screener validates its period and direction
  ([#119](https://github.com/Greg-2600/oobir/pull/119)).
- Compose nginx points at the app service the compose file defines
  ([#161](https://github.com/Greg-2600/oobir/pull/161)).
- The web UI loads batch fundamentals through the read-only
  `GET /api/batch/fundamentals?symbols=` route and parses the symbol-keyed
  response ([#156](https://github.com/Greg-2600/oobir/pull/156),
  [#158](https://github.com/Greg-2600/oobir/pull/158)).
- The web UI resolves its API base from one shared configuration instead of a
  hardcoded port ([#201](https://github.com/Greg-2600/oobir/pull/201)).
- The image, CI, and README use the same Python 3.13 version
  ([#90](https://github.com/Greg-2600/oobir/pull/90)).
- README public counts were refreshed
  ([#159](https://github.com/Greg-2600/oobir/pull/159)).
- The unused `/ws/prices/{symbol}` WebSocket placeholder was removed. It never
  pushed prices, no web page connected to it, and neither web proxy forwarded
  `/ws/` ([#160](https://github.com/Greg-2600/oobir/pull/160)).

### Fixed

- `job_lock.file_lock` now verifies that the file it just locked is still the
  file at the lock path and retries when the lock file was removed or replaced
  during the acquisition, raising `LockReplaced` after three attempts. A job
  can no longer run on an orphaned lock while another job locks a recreated
  file. Locks remain kernel `flock` locks with no PID, timestamp, or age-based
  expiry: the OS releases a crashed holder and a wall-clock change cannot
  expire a live lock. `docs/OPERATIONS.md` tells operators not to delete the
  lock file. `tests/test_job_lock_121816.py` covers a killed holder, old and
  future-dated lock files, replaced and repeatedly removed lock files,
  contention without retry, and the close-on-exec lock descriptor.

- `market_data_fallback.py` now treats provider exceptions, invalid provider
  entries, malformed CSV payloads, and malformed provider row lists as misses
  so the next provider in the chain can run. Failure warnings log only the
  exception type instead of exception details or payload contents. Offline
  tests in `tests/test_market_data_fallback_121816.py` cover these paths.
- Batch and export routes now reject blank, malformed, and repeated
  `symbols`/`format` query parameters with a classified HTTP 400 from
  `api_errors`. Blank comma-separated tokens and repeated query keys no longer
  fall through or get ignored; POST batch bodies report the shared invalid
  symbol detail. Offline coverage lives in
  `tests/test_batch_export_params_121816.py`.
- Provider-supplied website and news links in `web/app.js` and
  `web/news-timeline.html` now pass through a shared `safeExternalUrl` guard
  that accepts only absolute `http://` and `https://` URLs. Missing or unsafe
  schemes such as `javascript:` and `data:` render as plain text or inert
  markers instead of `href` targets. Node tests in
  `tests/test_web_app_fundamentals_related.py`,
  `tests/test_web_app_price_history_targets_calendar.py`,
  `tests/test_web_app_news_sentiment.py`, and
  `tests/test_web_news_timeline.py` cover safe, missing, and hostile schemes
  ([#381](https://github.com/Greg-2600/oobir/pull/381)).
- `POST /api/cache-flush` now normalizes supplied symbols and endpoint names
  and returns HTTP 400 for blank or malformed values before clearing the cache,
  preventing invalid filters from falling through to a full cache wipe
  ([#382](https://github.com/Greg-2600/oobir/pull/382)).
- `web/request-queue.js` stops retrying aborted requests and caps server
  `Retry-After` delays. `fetchWithRetry` rethrows `AbortError` immediately and
  checks `options.signal.aborted` before each attempt and after retry sleeps.
  Numeric and HTTP-date `Retry-After` values are capped at the existing 8
  second backoff ceiling. `fetchPriceHistoryBatch` accepts an optional signal,
  forwards it through the batch and per-symbol paths, and does not retry or
  fall back after an abort. Node tests in `tests/test_web_request_queue.py`
  cover pre-aborted requests, abort during sleep, aborted batch fallback, and
  oversized `Retry-After`.
- Company website links, price-history news markers, and news article titles
  generated by `web/app.js` now set `rel="noopener noreferrer"` on every
  `target="_blank"` anchor, matching `web/news-timeline.html`. Node tests in
  `tests/test_web_app_fundamentals_related.py`,
  `tests/test_web_app_price_history_targets_calendar.py`, and
  `tests/test_web_app_news_sentiment.py` pin the rendered attributes.
  `tests/test_ui_static_files.py` checks that literal `target="_blank"` markup
  in `web/*.html` also includes `noopener`.
- Money-flow, stocks, and screener number formatters, and the `web/app.js`
  fundamentals-header and option-chain helpers, now ignore non-finite and
  non-numeric values. `formatCurrency`, `formatLargeNumber`, `formatPercent`,
  `fmtCurrency`, `fmtNum`, `fmtPct`, `fmtPrice`, `formatLarge`, beta,
  `formatNum`, `formatInt`, and `formatIV` use `Number.isFinite(Number(value))`
  and keep their existing `N/A` or `—` fallbacks, so those inputs no longer
  render `$Infinity`, `$NaN`, or `NaN%`. The fundamentals 52-week position is
  omitted when the price or either bound is non-finite, including a flat range
  that would divide by zero. Node tests in `tests/test_web_money_flow.py`,
  `tests/test_web_stocks_requests.py`, `tests/test_web_screener.py`,
  `tests/test_web_app_fundamentals_related.py`, and
  `tests/test_web_app_option_chain.py` cover the finite scales and the
  non-finite fallbacks.
- The screener, options, sector-compare, calendar, and economic-calendar
  loaders ignore superseded responses. `fetchData`, `loadOptionChain`,
  `loadAndCompare`, `fetchEarnings`, `loadSpyChart`, and `loadEarnings` abort
  the previous request and drop stale successes, stale errors, and
  `AbortError`s, so a late response cannot overwrite a newer table, chain,
  sector comparison, or chart, and an aborted load does not flash an error
  banner. Node tests in `tests/test_web_screener.py`,
  `tests/test_web_options.py`, `tests/test_web_compare_sectors.py`,
  `tests/test_web_calendar.py`, and `tests/test_web_economic_calendar.py`
  cover out-of-order payloads and aborted loads.
- `GET /api/predict/{symbol}`, `GET /api/predict/{symbol}/backtest`, and
  `GET /api/batch/predict` now bound their optional `horizon` query parameter
  to 1..60, matching `ExploreParams`. Out-of-range and non-numeric values return
  HTTP 422 before any ML work runs, while omitting `horizon` keeps the existing
  default behavior. `tests/test_ml.py` and `tests/test_api_error_handling.py`
  cover 0, 61, non-numeric values, the 1 and 60 boundaries, and the omitted
  default.
- `GET /api/price-history/{symbol}` now validates optional `start` and `end`
  query bounds as strict `YYYY-MM-DD` calendar dates and rejects reversed
  windows (`start > end`) with HTTP 422 before calling the data provider.
  Equal-boundary and open-ended windows still filter as before. The new route
  tests in `tests/test_data_routes_coverage.py` and
  `tests/test_flow_api_coverage.py` cover malformed formats, impossible dates,
  reversed bounds without a provider call, equal boundaries, leap days, and
  single-sided or absent filters.
- The remaining inline page scripts now escape dynamic values before inserting
  them into markup or attributes. `web/screener.html` escapes provider-derived
  ticker, company, sector, and recommendation values plus its fetch error text;
  `web/optimizer.html` escapes ticker labels in both weight renderers;
  `web/volatility.html` escapes analysis error messages; and `web/backtest.html`
  escapes trade dates and strategy ticker labels. The existing Node tests in
  `tests/test_web_screener.py`, `tests/test_web_optimizer.py`,
  `tests/test_web_volatility.py`, and `tests/test_web_backtest.py` now cover
  quote-bearing and markup-bearing values.
- `web/app.js` now escapes ampersands, angle brackets, double quotes, and
  single quotes for every value, and treats nullish input as an empty string,
  matching the other page scripts. The fundamentals recommendation label,
  metric-table values, calendar event dates, and price-history chart dates and
  news-marker titles are escaped before insertion into markup or attributes.
  `tests/test_web_app_fundamentals_related.py`,
  `tests/test_web_app_price_history_targets_calendar.py`, and
  `tests/test_web_app_news_sentiment.py` pin the escaped output.
- The decision summary stale-response guard resolves the ticker from the stock
  header when no current ticker is set, and coerces non-string reason codes
  before escaping. The trading-strategy panel escapes its strategy label and
  confidence text, and the AI-buys loader ignores malformed stock entries
  instead of failing the whole strip. `tests/test_web_app_result_panels.py`
  pins these paths.
- The price-history renderer treats an empty price array as unavailable
  instead of throwing while reading the latest and oldest rows, and the
  analyst-target quality indicators parse currency-formatted values instead of
  marking every target as bearish.
  `tests/test_web_app_price_history_targets_calendar.py` pins both paths.
- The company summary escapes the sector and industry labels before inserting
  them into its markup, so provider text cannot add elements to the results
  page. `tests/test_web_app_fundamentals_related.py` pins the escaped output.
- The shared web API base resolver ignores a `window.OOBIR_API_BASE` value
  that is not an absolute `http://` or `https://` URL, matching the README and
  the query and meta overrides. `tests/test_web_api_base.py` runs
  `web/config.js` in Node under the default pytest command, so the precedence
  and validation paths are covered in CI without a browser
  (roadmap Known risks #5).
- Widening the viewport closes the shared mobile nav and keeps the link list
  available to assistive technology. The narrow menu had been marked
  `aria-hidden` on the way back to the wide layout, which hides links that
  CSS is showing.
- The money-flow screener scores dollar flow as price change times volume.
  Day quotes use `regularMarketChange` as dollars (falling back to the percent
  only when that field is absent). Multi-day `in` keeps gainers and `out`
  keeps losers, each ranked by the largest absolute dollar flow.
- Market-aware cache entries expire at the 9:30 AM America/New_York session
  open, including after the close, and stay valid overnight until the next
  open or the 24-hour cap. `DELETE /api/cache/expired` removes those
  session-stale rows. Timestamps are compared in UTC, so a container clock
  that is not Eastern Time no longer shifts the session.
- `POST /api/cache-flush`, `DELETE /api/cache/{symbol}`, and
  `DELETE /api/cache/expired` require `X-API-Key`. Read-only
  `GET /api/cache/stats` and `GET /api/cache-info` stay open with the health
  routes. The published API port does not apply the web proxy's method filter,
  so those writes were previously anonymous.
- yfinance throttling and transport failures return HTTP 503
  ([#85](https://github.com/Greg-2600/oobir/pull/85)), and stale cache entries
  are served when the provider is unavailable
  ([#97](https://github.com/Greg-2600/oobir/pull/97)).
- Unexpected 500 responses no longer leak internal details
  ([#115](https://github.com/Greg-2600/oobir/pull/115)), and symbol or
  dependency failures return JSON 4xx/503 responses
  ([#149](https://github.com/Greg-2600/oobir/pull/149)).
- FastAPI's native telemetry is skipped when OpenTelemetry's `get_logger` would
  raise a `TypeError`
  ([#146](https://github.com/Greg-2600/oobir/pull/146)).
- A hardcoded API key was removed from two web pages
  ([#133](https://github.com/Greg-2600/oobir/pull/133)).
- Sync scripts reject tickers that could escape the data directory
  ([#186](https://github.com/Greg-2600/oobir/pull/186)).
- `ml.dataset` no longer reorders rows when sorting the index
  ([#120](https://github.com/Greg-2600/oobir/pull/120)).
- The daily sync includes today by passing `end = today + 1` to yfinance
  ([#198](https://github.com/Greg-2600/oobir/pull/198)).
- The briefing and news views restore titles, sentiment, movers, ML signals, and
  earnings, and ignore incomplete price rows
  ([#195](https://github.com/Greg-2600/oobir/pull/195),
  [#196](https://github.com/Greg-2600/oobir/pull/196)).
- Web pages load all mini charts with one batch price-history request and retry
  after a 429 response ([#203](https://github.com/Greg-2600/oobir/pull/203)).
- Stocks pages no longer call unregistered featured-ticker or screener routes
  ([#156](https://github.com/Greg-2600/oobir/pull/156)).
- `GET /api/predict/{symbol}/features` bounds `top_n` to 1..50 with HTTP 422
  validation before the model loads, and batch endpoints deduplicate normalized
  ticker symbols in first-seen order before cache, database, or provider work.

### Performance

- Optional heavy dependencies are lazy-loaded, so idle API workers do not
  import yfinance, pandas, numpy, scikit-learn, HTTP clients, or PostgreSQL
  clients until a route needs them
  ([#152](https://github.com/Greg-2600/oobir/pull/152),
  [#177](https://github.com/Greg-2600/oobir/pull/177),
  [#179](https://github.com/Greg-2600/oobir/pull/179),
  [#206](https://github.com/Greg-2600/oobir/pull/206)).
- Batch fundamentals and price histories use one database query, related-stock
  fundamentals project only the needed fields, and portfolio market data and
  prediction histories are prefetched
  ([#183](https://github.com/Greg-2600/oobir/pull/183),
  [#185](https://github.com/Greg-2600/oobir/pull/185),
  [#189](https://github.com/Greg-2600/oobir/pull/189),
  [#191](https://github.com/Greg-2600/oobir/pull/191),
  [#209](https://github.com/Greg-2600/oobir/pull/209)).
- Money-flow rows and quotes are reused across limits, directions, and
  screeners instead of fetched per symbol
  ([#187](https://github.com/Greg-2600/oobir/pull/187),
  [#204](https://github.com/Greg-2600/oobir/pull/204)).
- The database screener keeps pandas and numpy out of its request path
  ([#200](https://github.com/Greg-2600/oobir/pull/200)), and the sync upserts
  only new technical-indicator rows
  ([#207](https://github.com/Greg-2600/oobir/pull/207)).
- The loaded ML predictor is cached across requests
  ([#208](https://github.com/Greg-2600/oobir/pull/208)), and the in-memory LRU
  cache is bounded by payload bytes
  ([#181](https://github.com/Greg-2600/oobir/pull/181)).
- Decision-engine payloads are cached by symbol and normalized portfolio, so a
  repeated stock-page or snapshot request reuses the computed decision instead
  of reading fundamentals and price history again and rescoring the symbol.

## [1.0.0] - 2026-11-04

### Added

- First tagged release: the FastAPI REST API, the `flow.py` CLI, the static web
  UI, ML price-direction models with walk-forward backtesting, the SQLite
  cache, TimescaleDB helpers, Docker Compose deployment, and project
  documentation.

[Unreleased]: https://github.com/Greg-2600/oobir/compare/v1.0.0...HEAD
[1.0.0]: https://github.com/Greg-2600/oobir/releases/tag/v1.0.0
