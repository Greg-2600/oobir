# OOBIR roadmap (December 2026)

This is the roadmap for `main` at `4500207` (4 December 2026). It replaces the November plan in open pull request [#75](https://github.com/Greg-2600/oobir/pull/75), which is still open and is not on `main`. There was no `ROADMAP.md` on `main` before this file.

Sizes used below:

- **S**: one small pull request, a few files.
- **M**: one focused pull request across a module and its tests.
- **L**: more than one pull request, or a move of a large part of `flow_api.py`.

## Current state

OOBIR is a FastAPI service, a CLI in `flow.py`, a static UI in `web/`, an `ml/` package, a SQLite cache, TimescaleDB helpers, weekday sync scripts, Docker Compose, and unapplied Kubernetes manifests under `deploy/k8s/`. AI analysis stays off unless `OOBIR_AI_ENABLED` is true. The image build is `python:3.15-slim`. CI, the security workflow, and the Selenium workflow set `python-version` to `3.13`. The README still says Python 3.11+.

`flow_api.py` is 2,272 lines. Three routers are included from it:

| Router | File | Lines | What it serves |
| --- | --- | --- | --- |
| Cache | `routers/cache.py` | 59 | `/api/cache/stats`, symbol delete, expired delete |
| Database | `routers/database.py` | 269 | `/api/fundamentals-db`, `/api/db/stats` |
| System | `routers/system.py` | 192 | `/api/health`, `/health`, `/health/ollama`, `/health/deps`, `/`, `/api/cache-info`, `POST /api/cache-flush` |

Market-data, screener, AI, ML, trading, decision, batch, and export handlers are still functions on the app in `flow_api.py`. So is `GET /metrics`. `fastapi_app.py` (42 lines) builds the FastAPI app and turns native telemetry off when OpenTelemetry's `get_logger` would raise `TypeError` on FastAPI's positional call. In-process Prometheus text at `GET /metrics` is unchanged.

`tests/snapshots/flow_api_routes.json` is the route table `tests/test_flow_api_route_table.py` locks to the running app. It lists 56 routes. Four are FastAPI documentation routes (`/openapi.json`, `/docs`, `/docs/oauth2-redirect`, `/redoc`). The other 52 are application routes: 46 under `/api/`, plus `/`, `/health`, `/health/ollama`, `/health/deps`, `/metrics`, and websocket `/ws/prices/{symbol}`. The README describes the API as 44 endpoints, as 30 endpoints, and as 40+ endpoints in different sections.

The web UI is 26 HTML pages. All 26 load `web/nav.js`. That script builds one list of 26 links, with Briefing last, and collapses it under `max-width: 768px`. `web/app.js` is 3,935 lines.

Compose publishes the UI on host port 2009 and the API on host port 2010. `web/nginx.conf` proxies `/api/`, `/docs`, `/openapi.json`, and `/redoc` to `http://172.24.0.2:2009`. `docker-compose.yml` does not assign that address. `deploy/k8s/web.yaml` proxies to `http://oobir-app:2009`. The nginx config accepts only `GET` and `HEAD` on `/api/` and returns 405 for every other method. It injects `X-API-Key` from the first entry in `OOBIR_API_KEYS`. General `/api/` traffic is limited to 5 requests per second per client with a burst of 10. `/api/ml/`, `/api/predict/`, `/api/price-history/`, `/api/option-chain/`, and `/api/export/price-history/` are limited to 1 request per second with a burst of 3. `GET /api/health` is exempt from that limit. The three `POST` routes and two `DELETE` cache routes in the snapshot are therefore unreachable through the web proxy. They remain reachable on the API port.

Portfolio, watchlist, and dividend holdings are stored in `localStorage`. The websocket handler accepts a connection and answers `ping` with `pong`. Its docstring says it does not push prices. No file under `web/` references it, and neither nginx config proxies `/ws/`.

`docs/AZURE_K3S.md` says the manifests have not been applied. Postgres there requests 512Mi and limits memory to 1Gi. The app, daily-sync, and web manifests pin `ghcr.io/greg-2600/oobir` to digest `sha256:1d9a2560171f86270fafc8503880c00f9bc8494bc4600983810bcd26ce707ce4`. Compose does not set a Postgres memory limit. `.github/workflows/publish-image.yml` builds `linux/amd64` and pushes `ghcr.io/greg-2600/oobir` on `v*` tags and on `workflow_dispatch`. The workflow file has no `environment` key. The README says publishing waits for operator approval. Tag `v1.0.0` exists. The repository has no `CHANGELOG` file.

Five pull requests are open:

| PR | What it contains | How it compares with `main` |
| --- | --- | --- |
| [#90](https://github.com/Greg-2600/oobir/pull/90) | Pin the image and the README to Python 3.13 and add a version test | Still different. The image is 3.15, CI is 3.13, the README says 3.11+. |
| [#75](https://github.com/Greg-2600/oobir/pull/75) | November `ROADMAP.md` | Still open. This file is the replacement. |
| [#72](https://github.com/Greg-2600/oobir/pull/72) | A `tests.yml` workflow on Python 3.13, and `os.makedirs` for the model directory inside `Predictor.save` | `ci.yml` already runs pytest, from #76. `default_model_path()` already creates `models/`. |
| [#73](https://github.com/Greg-2600/oobir/pull/73) | Manual Selenium, `contents: read`, cancel stale runs | `ui-selenium.yml` is already `workflow_dispatch` only, with `contents: read` and a concurrency group. |
| [#74](https://github.com/Greg-2600/oobir/pull/74) | `.gitattributes` marking `web/**` linguist-vendored | `main` has no `.gitattributes`. |

## Done since November

From 1 November through 4 December 2026, `main` gained the CI gate the November plan was waiting on, then the security, data, and router work below. Pull request numbers are the ones in the merge commits on `main`.

**CI and security.** #76 (25 November) added the lint, static-analysis, and test workflows that are on `main` now, including the 81% coverage floor. The security workflow runs CodeQL for Python and JavaScript/TypeScript, Bandit, and Gitleaks. Dependabot is configured for pip, npm, Docker, and GitHub Actions. #125 fails closed when production is missing `OOBIR_API_KEYS` or `PGPASSWORD`. #115 returns a generic body on unexpected 500s. #117 caps batch ticker lists. #119 checks the money-flow period and direction. #81 makes CORS origins configurable. #133 removed a hardcoded API key from `web/dashboard.html` and `web/economic-calendar.html`. #134 makes nginx add the API key for `GET` and `HEAD` only, and adds the rate limits above.

**Data and AI.** #85 maps yfinance throttling and transport failures to 503. #97 serves a stale cache entry when yfinance is unavailable. #110 adds a Stooq fallback for price history. #111 adds provider interfaces for market data and LLMs. #126 makes AI opt-in and selects Ollama or an OpenAI-compatible backend with environment variables. Compose no longer pins Yahoo addresses in `extra_hosts`.

**API shape.** #139 extracted the cache router, #143 the database router, and #145 the system and health router. #146 skips FastAPI's native telemetry when that call would crash. #88 added `GET /metrics`. #83 extended `/health/deps` to the cache and the database. Docs on `main` cover operations (#77), observability (#91), API versioning (#93), the stock snapshot (#121), the decision engine (#124), and related stocks (#131).

**ML, sync, and deploy.** #106 added the model registry. #108 added weekday retraining. #127 added sync and ML resource limits and the heavy-job lock. #99 added PostgreSQL integration tests that skip when no server binaries are installed. #95 added performance tests for batch export and the screener. #128 added the unapplied Azure k3s manifests. #135 raised the Postgres memory limit to 1Gi and pinned the app image digest. #129 added the amd64 GHCR publish workflow. #136 replaced per-page nav blocks with `web/nav.js` and mobile layout rules in `web/styles.css`.

Coverage-focused test pull requests continued through #144 on 4 December. The measured total is in [Quality and DevOps](#quality-and-devops).

## Now

1. **(M)** Make the browser calls match a route the web proxy can serve. `web/portfolio.html` and `web/watchlist.html` send `GET /api/batch/fundamentals?symbols=`. The registered route is `POST /api/batch/fundamentals` with a JSON array, and nginx returns 405 for `POST`. `web/dividends.html` sends that `POST` twice. `web/stocks.html` fetches `/api/featured-tickers`, which is not in the route snapshot; on a non-OK response the page uses an empty list. `web/stocks.html` and `web/app.js` (two call sites) fetch `/api/screen-undervalued-growth`, which is also absent. `GET /api/screen-undervalued` does exist.
2. **(S)** Give Compose nginx an upstream the compose file defines. `web/nginx.conf` sends every proxied location to `http://172.24.0.2:2009`. `docker-compose.yml` has no address, subnet, or network alias for that IP. `deploy/k8s/web.yaml` already uses `http://oobir-app:2009`.
3. **(L)** Keep extracting routers from `flow_api.py`, one group per pull request, in the style of #139, #143, and #145. Still on the app object: symbol data from `/api/fundamentals/{symbol}` through `/api/stock-snapshot/{symbol}`, both screeners, nine `/api/ai/` routes, trading strategy, the decision engine, five ML routes, both batch posts, and both export routes. `tests/test_stock_snapshot_docs.py`, `tests/test_related_stocks_docs.py`, and `tests/test_decision_engine_docs.py` search `flow_api.py` for the `@app.get` lines, so those assertions move with the handlers. The route snapshot has to keep the same paths. Middleware, the lifespan, and `GET /metrics` can stay in `flow_api.py` for this pass.
4. **(S)** Use one Python version in the image, in CI, and in the README. Today those are 3.15, 3.13, and 3.11+. Pull request #90 is the open proposal: `python:3.13-slim`, README text updated to 3.13+, and `tests/test_python_version_alignment.py`.
5. **(M)** Preload S&P 500 members in the daily sync (issue [#193](https://github.com/Greg-2600/oobir/issues/193)), done, merged in pull request #194. When no tickers are given, add up to 50 members that are not stored yet and fetch about one year of prices for each new member. The constituent list comes from Wikipedia when it is valid and from the checked in `sp500_tickers.txt` otherwise. Preload can be turned off with an environment variable or a command line flag.

## Next

1. **(M)** Correct the README's public counts, done. The badge now reports 1,353 passing tests (1,363 collected, 10 skipped), the testing section reports 97.76% coverage, and `flow_api.py` is listed at 98%. The footer says December 2026. The endpoint claims now consistently use the 50 routes under `/api/` in the snapshot. The doc tests in `tests/test_stock_snapshot_docs.py`, `tests/test_related_stocks_docs.py`, `tests/test_decision_engine_docs.py`, `tests/test_api_versioning_docs.py`, and `tests/test_operations_observability_docs.py` lock specific README sentences, and those contracts still pass.
2. **(S)** Raise `--cov-fail-under` in `.github/workflows/ci.yml` from 81. This run measured 97.25% with the same flags, so a drop of more than 16 points still passes. Pick the new floor from a run on the CI Python, which is 3.13. This measurement used 3.12.3.
3. **(S)** Add a changelog. Tag `v1.0.0` is present, `publish-image.yml` runs when a `v*` tag is pushed, and the tree has no `CHANGELOG` file.

## Later

1. **(L)** Store portfolio, watchlist, and dividend holdings on the server. `web/portfolio.html`, `web/watchlist.html`, and `web/dividends.html` persist those lists in `localStorage` only.
2. **(M)** Decide what `/ws/prices/{symbol}` is for. The handler accepts the socket and replies `pong` to `ping`. The docstring says live prices are not pushed. No page calls it, and neither `web/nginx.conf` nor `deploy/k8s/web.yaml` proxies `/ws/`.

Applying `deploy/k8s/` remains the operator step in `docs/AZURE_K3S.md`: the manifests stay unapplied until that rollout is approved.

## Quality and DevOps

Measured on 4 December 2026 from a clean tree at `4500207`, using a virtualenv installed from `requirements.txt` and `dev-requirements.txt` on CPython 3.12.3. CI runs this suite on 3.13. The command matches the test job, including the coverage floor:

```bash
python -m pytest --ignore=tests/ui --cov=. --cov-report=term --cov-fail-under=81
```

| Result | Value |
| --- | --- |
| Passed | 1,110 |
| Skipped | 10 |
| Failed | 0 |
| Subtests passed | 211 |
| Warnings | 73 |
| Duration | 61.85s |
| Statements | 14,228 |
| Missed | 391 |
| Coverage | 97.25% |
| Floor in `ci.yml` | 81% |

The 10 skips are the whole of `tests/test_postgres_integration.py`. The skip reason is that PostgreSQL server binaries are not installed (`OOBIR_TEST_PG_BINDIR` was unset). `db_timescale.py` is at 100% in this run (112 statements). The integration module itself reports 21% because those tests did not execute. `tests/ui` is excluded here, as in CI.

`flow.py` is the lowest application module at 95% (1,070 statements, 52 missed). `flow_api.py` is at 99% (1,267 statements, 14 missed). `llm_backends.py` and `market_data_fallback.py` are at 97%. The routers are at 99% or 100%.

Of the 73 warnings, 68 are `Pandas4Warning` from `Series.values` inside `tests/test_ml.py` under pandas 3.1. Four more are `RuntimeWarning` (`invalid value encountered in log`) from the backtest tests in that file. The last is the FastAPI import warning that `opentelemetry._logs` is deprecated.

`ci.yml` runs Ruff check, Ruff format, ESLint, ShellCheck, Hadolint, yamllint, actionlint, markdownlint, SQLFluff, and pytest. markdownlint's glob is `README.md` and `docs/**/*.md`, so this root file is outside that job. `dev-requirements.txt` includes mypy and Black. No workflow runs either. The README's quality section still shows `black`, `mypy`, `bandit`, and `pylint` commands.

`security.yml` runs on push, pull request, a Monday cron, and `workflow_dispatch`. Selenium smoke is manual. It runs two tests in `tests/ui/test_ui.py`: the since-last-view badge, and the revisit-marker toggle. Dependabot's weekly Monday updates cover pip, npm, Docker, and GitHub Actions.

Pull request #74 is still the open three-line `.gitattributes` change. #72, #73, and #75 overlap work already described above.

## Known risks

- yfinance is still the primary market-data source. Stooq is a fallback for price history only (#110). A stale SQLite entry is served when a fetch fails (#97). Throttling and transport errors become HTTP 503 (#85). Compose has no `extra_hosts` entries.
- Development mode, the default when `OOBIR_ENV` is unset, falls back to a built-in API key and a built-in database password when those variables are empty. `production` and `prod` refuse to start without them (#125). Compose requires both variables and defaults `OOBIR_ENV` to `development`, and it publishes the API on host port 2010. That port does not apply the nginx method filter. The app skips the API key for `/api/health*` and for `/api/cache*`, so `POST /api/cache-flush` on port 2010 does not require a key. The web proxy blocks that `POST` with 405.
- `web/nginx.conf` targets `172.24.0.2`, which `docker-compose.yml` does not assign. A Compose network address is assigned when the project starts.
- The image, CI, and README name three different Python versions (3.15, 3.13, and 3.11+). This coverage run used 3.12.3.
- Portfolio and watchlist batch loads use a `GET` the API does not register. Dividend loads `POST` through a proxy that allows only `GET` and `HEAD`. Stocks and `app.js` call `/api/featured-tickers` and `/api/screen-undervalued-growth`, which are not registered.
- `models/` is gitignored. The registry and the weekday trainer write local artifacts. A new environment has no model file until something trains one.
- The k8s app image is pinned to one digest, while `timescale/timescaledb:latest-pg16`, `nginx:alpine`, and `ollama/ollama:latest` float. The manifests are unapplied. Compose Postgres has no memory limit. The k8s Postgres limit is 1Gi. `docs/AZURE_K3S.md` describes the `netweather` node as amd64 with 4 GB. The README says a full daily sync and an ML train or backtest should not run at the same time on a small host, and it describes the sync limits as protection on a 4 GB server.
- Browser coverage is the two manual Selenium tests. `web/app.js` is 3,935 lines, and the shared mobile nav from #136 is not one of those two tests.
- When the telemetry guard in `fastapi_app.py` trips, FastAPI's native tracing, metrics, and logs are turned off for that process. `GET /metrics` still reports the in-process counters.
- The README's October 2026 test and coverage figures do not match this run (1,110 passed, 10 skipped, 97.25%).
- `git shortlog` on `main` lists the author strings Gregory Baker, Greg Baker, Greg, greg, and dependabot[bot].
