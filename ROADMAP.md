# OOBIR roadmap (December 2026)

This is the roadmap for `main` at `cc7944e` (10 December 2026). It replaces the November plan in pull request [#75](https://github.com/Greg-2600/oobir/pull/75), which was closed on 4 December 2026 without merging. There was no `ROADMAP.md` on `main` before this file.

Sizes used below:

- **S**: one small pull request, a few files.
- **M**: one focused pull request across a module and its tests.
- **L**: more than one pull request, or a move of a large part of `flow_api.py`.

## Current state

OOBIR is a FastAPI service, a CLI in `flow.py`, a static UI in `web/`, an `ml/` package, a SQLite cache, TimescaleDB helpers, weekday sync scripts, Docker Compose, and unapplied Kubernetes manifests under `deploy/k8s/`. AI analysis stays off unless `OOBIR_AI_ENABLED` is true. The image (`python:3.13-slim`), every CI workflow (`python-version: "3.13"`), and the README (`Python 3.13+`) now agree on Python 3.13; #90 finished that alignment.

`flow_api.py` is 1,696 lines. Every route group is included from `routers/`:

| Router | File | Lines | What it serves |
| --- | --- | --- | --- |
| AI | `routers/ai.py` | 228 | The nine `/api/ai/` routes |
| Batch and export | `routers/batch_export.py` | 224 | The `/api/batch/` and `/api/export/` routes |
| Cache | `routers/cache.py` | 61 | `/api/cache/stats` and the two `DELETE` cache routes |
| Database | `routers/database.py` | 280 | `/api/fundamentals-db`, `/api/fundamentals-db/sectors`, `/api/fundamentals-db/{symbol}`, `/api/db/stats` |
| Market data | `routers/market_data.py` | 644 | `/api/fundamentals/{symbol}` through `/api/stock-snapshot/{symbol}`, 14 routes |
| Metrics | `routers/metrics.py` | 17 | `GET /metrics` |
| ML | `routers/ml.py` | 381 | The five `/api/ml/` and `/api/predict/` routes |
| Screener | `routers/screener.py` | 121 | `/api/screen-undervalued` and `/api/screener/money-flow` |
| Strategy | `routers/strategy.py` | 49 | `/api/trading-strategy/{symbol}` and `/api/decision-engine/{symbol}` |
| System | `routers/system.py` | 249 | `/api/health`, `/api/version`, `/api/cache-info`, `/api/cache-flush`, `/`, `/health`, `/health/ollama`, `/health/deps` |

No route handler is defined on the app object any more. `flow_api.py` keeps the middleware, the lifespan, the exception handlers, and the helpers the routers import. `fastapi_app.py` (47 lines) builds the FastAPI app and turns native telemetry off when OpenTelemetry's `get_logger` would raise `TypeError` on FastAPI's positional call. In-process Prometheus text at `GET /metrics` is unchanged.

`tests/snapshots/flow_api_routes.json` is the route table that `tests/test_flow_api_route_table.py` locks to the running app. It lists 60 routes. Four are FastAPI documentation routes (`/openapi.json`, `/docs`, `/docs/oauth2-redirect`, `/redoc`). The other 56 are application routes: 51 under `/api/`, plus `/`, `/health`, `/health/ollama`, `/health/deps`, and `/metrics`. The README now says 51 endpoints in every public section, matching the 51 `/api/` routes, and `tests/test_readme_public_counts.py` plus `tests/test_api_docs_routes.py` pin that contract. `GET /api/version` is one of those routes, added in #255. It returns the product version and the optional `OOBIR_GIT_SHA` commit (`unknown` when the variable is absent). Dockerfiles, workflows, and the Kubernetes manifests do not set that variable.

The web UI is 26 HTML pages. All 26 load `web/nav.js`. That script builds one list of 24 links, with Briefing last, and collapses it under `max-width: 768px`. It also appends a shared footer that requests `GET /api/version` on the page origin, so the existing web proxy forwards the call. `web/app.js` is 3,958 lines.

Compose publishes the UI on host port 2009 and the API on host port 2010. `web/nginx.conf` proxies `/api/`, `/docs`, `/openapi.json`, and `/redoc` to `http://app:2009`, the Compose service name; `deploy/k8s/web.yaml` proxies to `http://oobir-app:2009`. No fixed container address is needed any more (#161). The nginx config accepts only `GET` and `HEAD` on `/api/` and returns 405 for every other method. It injects `X-API-Key` from the first entry in `OOBIR_API_KEYS`. General `/api/` traffic is limited to 5 requests per second per client with a burst of 10. `/api/ml/`, `/api/predict/`, `/api/price-history/`, `/api/option-chain/`, and `/api/export/price-history/` are limited to 1 request per second with a burst of 3. `GET /api/health` is exempt from that limit. The three `POST` routes and two `DELETE` cache routes in the snapshot are therefore unreachable through the web proxy. They remain reachable on the API port.

Portfolio, watchlist, and dividend holdings are stored in `localStorage`. The unused `/ws/prices/{symbol}` websocket placeholder was removed in #160; nothing under `web/` or either proxy config references it.

`docs/AZURE_K3S.md` says the manifests have not been applied. Postgres there requests 512Mi and limits memory to 1Gi. The app, daily-sync, and web manifests pin `ghcr.io/greg-2600/oobir` to digest `sha256:1d9a2560171f86270fafc8503880c00f9bc8494bc4600983810bcd26ce707ce4`. Compose does not set a Postgres memory limit. `.github/workflows/publish-image.yml` builds `linux/amd64` and pushes `ghcr.io/greg-2600/oobir` on `v*` tags and on `workflow_dispatch`. The workflow file has no `environment` key. The README says publishing waits for operator approval. Tag `v1.0.0` exists. `CHANGELOG.md` follows Keep a Changelog and records the changes since that tag.

Open pull requests at the time of writing:

| PR | What it contains | How it compares with `main` |
| --- | --- | --- |
| [#231](https://github.com/Greg-2600/oobir/pull/231) | Batch price downloads and inserts per sync run | Touches `scripts/daily_sync.py` and its tests only. |
| [#73](https://github.com/Greg-2600/oobir/pull/73) | Keep Selenium UI smoke manual only and restrict workflow permissions | Touches `ui-selenium.yml` and two SQLite WAL files. |
| [#165](https://github.com/Greg-2600/oobir/pull/165), [#166](https://github.com/Greg-2600/oobir/pull/166), [#167](https://github.com/Greg-2600/oobir/pull/167), [#168](https://github.com/Greg-2600/oobir/pull/168), [#169](https://github.com/Greg-2600/oobir/pull/169), [#171](https://github.com/Greg-2600/oobir/pull/171), [#172](https://github.com/Greg-2600/oobir/pull/172), [#173](https://github.com/Greg-2600/oobir/pull/173), [#175](https://github.com/Greg-2600/oobir/pull/175), [#176](https://github.com/Greg-2600/oobir/pull/176) | Ten dependabot bumps | pip, npm, and GitHub Actions updates; no roadmap overlap. |

## Done since November

From 1 November through 4 December 2026, `main` gained the CI gate the November plan was waiting on, then the security, data, and router work below. Pull request numbers are the ones in the merge commits on `main`.

**CI and security.** #76 (25 November) added the lint, static-analysis, and test workflows that are on `main` now, including the 81% coverage floor. The security workflow runs CodeQL for Python and JavaScript/TypeScript, Bandit, and Gitleaks. Dependabot is configured for pip, npm, Docker, and GitHub Actions. #125 fails closed when production is missing `OOBIR_API_KEYS` or `PGPASSWORD`. #115 returns a generic body on unexpected 500s. #117 caps batch ticker lists. #119 checks the money-flow period and direction. #81 makes CORS origins configurable. #133 removed a hardcoded API key from `web/dashboard.html` and `web/economic-calendar.html`. #134 makes nginx add the API key for `GET` and `HEAD` only, and adds the rate limits above.

**Data and AI.** #85 maps yfinance throttling and transport failures to 503. #97 serves a stale cache entry when yfinance is unavailable. #110 adds a Stooq fallback for price history. #111 adds provider interfaces for market data and LLMs. #126 makes AI opt-in and selects Ollama or an OpenAI-compatible backend with environment variables. Compose no longer pins Yahoo addresses in `extra_hosts`.

**API shape.** #139 extracted the cache router, #143 the database router, and #145 the system and health router. #146 skips FastAPI's native telemetry when that call would crash. #88 added `GET /metrics`. #83 extended `/health/deps` to the cache and the database. Docs on `main` cover operations (#77), observability (#91), API versioning (#93), the stock snapshot (#121), the decision engine (#124), and related stocks (#131).

**ML, sync, and deploy.** #106 added the model registry. #108 added weekday retraining. #127 added sync and ML resource limits and the heavy-job lock. #99 added PostgreSQL integration tests that skip when no server binaries are installed. #95 added performance tests for batch export and the screener. #128 added the unapplied Azure k3s manifests. #135 raised the Postgres memory limit to 1Gi and pinned the app image digest. #129 added the amd64 GHCR publish workflow. #136 replaced per-page nav blocks with `web/nav.js` and mobile layout rules in `web/styles.css`.

Coverage-focused test pull requests continued through #144 on 4 December. The measured total is in [Quality and DevOps](#quality-and-devops).

After that snapshot, merged #208 through #232 continued the same lines. #208, #209, #215, #217, and #227 pushed the API, ML, sync, and cache footprint work further. #211, #212, #213, and #220 pinned browser routes, refreshed README counts, added the changelog, and synced the documented endpoint list. #214 finished the router extraction with `routers/metrics.py`. #216, #219, and #232 raised coverage, removed project-originated pytest warnings, and reused trained ML models across tests. #221 through #230 fixed AI and health timeouts, cache expiry, money-flow ranking, sync date and insert bounds, duplicate web requests, contrast, heading order, and non-finite values. #90 aligned Python on 3.13, #160 removed the unused websocket placeholder, and #74 marked `web/**` linguist-vendored.

## Now

All five items in the previous Now queue are done:

1. **(M)** Make the browser calls match a route the web proxy can serve, done in #156 and #158, with the route contract added in #211. `GET /api/batch/fundamentals?symbols=` backs `web/portfolio.html`, `web/watchlist.html`, and `web/dividends.html`. `web/stocks.html` and `web/app.js` call `GET /api/screen-undervalued`; `/api/featured-tickers` and `/api/screen-undervalued-growth` are gone. `tests/test_web_client_routes.py` pins every `/api/` literal under `web/` to a registered GET route, and `tests/test_ui_static_files.py` keeps the page-level contracts.
2. **(S)** Give Compose nginx an upstream the compose file defines, done in #161. `web/nginx.conf` sends every proxied location to `http://app:2009`, and `docker-compose.yml` defines the `app` service. `deploy/k8s/web.yaml` uses `http://oobir-app:2009`.
3. **(S)** Finish extracting routers from `flow_api.py`, done across #139, #143, #145, #162, #163, #164, #170, #178, #182, and #214. All route groups now live under `routers/`: cache, database, system and health, market data, the screeners, the nine `/api/ai/` routes, trading strategy and the decision engine, the five ML routes, batch and export, and `GET /metrics`. `flow_api.py` keeps only middleware, the lifespan, the exception handlers, and shared helpers. `tests/test_flow_api_route_table.py` pins each group to its router.
4. **(S)** Use one Python version in the image, in CI, and in the README, done in #90. The image is `python:3.13-slim`, every workflow uses `3.13`, the README says 3.13+, and `tests/test_python_version_alignment.py` locks it.
5. **(M)** Preload S&P 500 members in the daily sync (issue [#193](https://github.com/Greg-2600/oobir/issues/193)), done in #194. When no tickers are given, add up to 50 members that are not stored yet and fetch about one year of prices for each new member. The constituent list comes from Wikipedia when it is valid and from the checked in `sp500_tickers.txt` otherwise. Preload can be turned off with an environment variable or a command line flag.

The two gaps found on 10 December are closed:

1. **(S)** Refresh the README test badge and testing paragraph, done in #244. The badge and testing paragraph now report this run: 1,456 passed (1,466 collected), 10 skipped, and 97.94% coverage. Those figures are a snapshot. They are not locked to the live collected count. #242 pinned the badge that way and was closed, because every later pull request that adds a test would fail until the README was edited.
2. **(S)** Close the last pytest warning, done in #236. #219 removed the project-originated pandas and FastAPI warnings. The remaining `ResourceWarning` came from yfinance's thread-local SQLite cache. The run below reported no warnings.
3. **(S)** Check static page accessibility offline, done in #252. `tests/test_web_a11y_dom.py` parses every `web/*.html` page with `html.parser` and does not open a browser. Each page needs one `h1`, a skip link to main content, a label or `aria-label` on form controls, `alt` on images, `scope` on table headers, an accessible name on buttons, and `lang` on `<html>`. The README quality section lists the same rules.

## Next

1. **(S)** Raise `--cov-fail-under` in `.github/workflows/ci.yml` from 81. This run measured 97.94% with the same flags, so a drop of more than 16 points still passes. Pick the new floor from a run on the CI Python, 3.13; this measurement used 3.13.18.
2. **(S)** Add a contract test that the README's `Tests` badge matches the collected test count. Not taken. #212 refreshed the prose and the badge drifted again, but #242 and the first draft of #244 showed that failing CI whenever the collected count changes is more friction than value.
3. **(S)** Add a changelog, done in #213. `CHANGELOG.md` uses Keep a Changelog format with an Unreleased section and a `v1.0.0` entry, and the README links to it.

## Later

1. **(L)** Store portfolio, watchlist, and dividend holdings on the server. Export and import landed: `web/portfolio.html`, `web/watchlist.html`, and `web/dividends.html` download and restore a versioned JSON backup through `web/holdings-transfer.js`. Those lists still live in `localStorage` only, and server-side storage remains. `tests/test_holdings_transfer.py` exercises the shared script offline.
2. **(M)** Add browser coverage for the shared mobile nav, done in #249. `tests/ui/test_nav_mobile.py` loads `search.html` and `dividends.html` from `web/` in a real browser at 375 by 812. The toggle is visible and the link list is collapsed, a click sets `aria-expanded`, Escape closes the menu and returns focus to the toggle, Tab reaches a nav link while it is open, and a wider window restores the desktop link list. A local server stubs `/api/`, so the run does not call a live market-data host. The test uses the `tests/ui` driver fixtures and skips when no browser is available. The default pytest command still passes `--ignore=tests/ui`. `ui-selenium.yml` is unchanged and still runs only the two smoke tests in `tests/ui/test_ui.py`. `tests/test_nav_mobile.py` still runs the same open, Escape, and resize checks in Node.

Applying `deploy/k8s/` remains the operator step in `docs/AZURE_K3S.md`: the manifests stay unapplied until that rollout is approved.

## Quality and DevOps

Measured on 11 December 2026 from this tree, using a virtualenv installed from `requirements.txt` and `dev-requirements.txt` on CPython 3.13.18. CI runs this suite on 3.13. The command matches the test job, including the coverage floor:

```bash
python -m pytest --ignore=tests/ui --cov=. --cov-report=term --cov-fail-under=81
```

| Result | Value |
| --- | --- |
| Passed | 1,456 |
| Skipped | 10 |
| Failed | 0 |
| Warnings | 0 |
| Statements | 18,636 |
| Missed | 384 |
| Coverage | 97.94% |
| Floor in `ci.yml` | 81% |

The 10 skips are the whole of `tests/test_postgres_integration.py`. The skip reason is that PostgreSQL server binaries are not installed (`OOBIR_TEST_PG_BINDIR` was unset). `db_timescale.py` is at 99% in this run (139 statements, 1 missed). The integration module itself reports 21% because those tests did not execute. `tests/ui` is excluded here, as in CI.

`routers/screener.py` is the lowest application module at 98% (59 statements, 1 missed). `flow.py` and `db_timescale.py` are at 99% (1,130 statements with 4 missed, and 139 statements with 1 missed). `flow_api.py` (914 statements), `routers/market_data.py` (330 statements), `routers/ml.py` (218 statements), `llm_backends.py`, and `market_data_fallback.py` are at 100%. `ml/config.py`, `ml/explore.py`, and `ml/labels.py` are at 100% as well.

This run reported no warnings. #219 removed the project-originated pandas and FastAPI warnings, and #236 closes yfinance's thread-local SQLite caches after provider calls.

`ci.yml` runs Ruff check, Ruff format, ESLint, ShellCheck, Hadolint, yamllint, actionlint, markdownlint, SQLFluff, and pytest. markdownlint's glob is `README.md` and `docs/**/*.md`, so this root file is outside that job. `dev-requirements.txt` includes mypy and Black, but no workflow runs either. The README's quality section lists only the gates CI runs: Ruff, npm, ShellCheck, yamllint, markdownlint, SQLFluff, Bandit, and pytest.

`security.yml` runs on push, pull request, a Monday cron, and `workflow_dispatch`. Selenium smoke is manual. It runs two tests in `tests/ui/test_ui.py`: the since-last-view badge, and the revisit-marker toggle. Dependabot's weekly Monday updates cover pip, npm, Docker, and GitHub Actions.

Open pull requests are listed under [Current state](#current-state).

## Known risks

- yfinance is still the primary market-data source. Stooq is a fallback for the UI price-history route and the ML price-history path (#110); ML history uses it after a stale-cache miss and before surfacing HTTP 503. A stale SQLite entry is served when a fetch fails (#97). Throttling and transport errors become HTTP 503 (#85) when no fallback has data. Compose has no `extra_hosts` entries.
- Development mode, the default when `OOBIR_ENV` is unset, falls back to a built-in API key and a built-in database password when those variables are empty. `production` and `prod` refuse to start without them (#125). Compose requires both variables and defaults `OOBIR_ENV` to `development`, and it publishes the API on host port 2010. That port does not apply the nginx method filter. Health probes and the read-only cache stats routes stay public; #225 now requires `X-API-Key` for `POST /api/cache-flush` and the two cache `DELETE` routes on both ports. The web proxy blocks those writes with 405.
- `models/` is gitignored. The registry and the weekday trainer write local artifacts. A new environment has no model file until something trains one. `GET /health/deps` now reports `ml_model` as `ready` with its registry version or `missing` (predictions then use the trend baseline), so an operator can tell which path is active without opening the models directory; a missing artifact does not fail the health check.
- The k8s app image is pinned to one digest, while `timescale/timescaledb:latest-pg16`, `nginx:alpine`, and `ollama/ollama:latest` float. The manifests are unapplied. Compose Postgres has no memory limit. The k8s Postgres limit is 1Gi. `docs/AZURE_K3S.md` describes the `netweather` node as amd64 with 4 GB. The README says a full daily sync and an ML train or backtest should not run at the same time on a small host, and it describes the sync limits as protection on a 4 GB server.
- CI browser coverage is still the two manual Selenium tests in `tests/ui/test_ui.py` (the since-last-view badge and the revisit-marker toggle). `web/app.js` is 3,958 lines. The shared mobile nav from #136 now has a separate manual Selenium test, `tests/ui/test_nav_mobile.py`, which drives a 375 by 812 viewport. That test is not part of `ui-selenium.yml`. `tests/test_web_api_base.py` now executes `web/config.js` in Node under the default pytest command, so the shared API-base override precedence and URL validation run in CI without a browser. `tests/test_web_version_footer.py` runs the shared `web/nav.js` version footer in Node, covering its request URL, cache policy, payload validation, and failure fallbacks. `tests/test_web_predictions.py` executes `web/predictions.js` in Node, covering model-option loading, feature chips, presets, ticker selection, explore requests, the result panels and chart, the tooltip, and the failure fallbacks. `tests/test_web_since_last_view.py` executes the `web/app.js` since-last-view and revisit-marker helpers in Node with a fixed clock and in-memory storage, covering the snapshot schema, relative-time labels, badge markup, storage fallbacks, and the toggle, so the two Selenium cases have offline counterparts.
- When the telemetry guard in `fastapi_app.py` trips, FastAPI's native tracing, metrics, and logs are turned off for that process. `GET /metrics` still reports the in-process counters and now exports `oobir_fastapi_native_telemetry_enabled` (`1` enabled, `0` disabled), so an operator can see why native telemetry is missing. `tests/test_request_metrics.py` covers both states.
- The README's badge and testing paragraph reported 1,353 passing tests and 97.76% coverage after #212. #244 refreshed them to 1,456 passing tests and 97.94% coverage. The figures are a snapshot, not a live lock. The coverage floor in `ci.yml` is still 81%.
- A root `.mailmap` folds the historical human author names Gregory Baker, Greg Baker, Greg, and greg into `Gregory Baker <gregbakerstl@gmail.com>`, so `git shortlog` reports one contributor. `dependabot[bot]` and agent co-author identities stay separate. `tests/test_mailmap.py` pins the mapping offline.
