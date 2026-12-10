# Changelog

All notable changes to OOBIR are documented in this file.

The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.1.0/),
and this project follows [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

## [Unreleased]

### Added

- CI gates for linting, static analysis, and tests (#76).
- In-process Prometheus metrics at `GET /metrics` (#88).
- Cache and database status in `GET /health/deps` (#83).
- PostgreSQL/TimescaleDB integration tests that skip when server binaries are
  unavailable (#99).
- Pluggable market-data and LLM provider interfaces (#111).
- Persisted ML model registry (#106) and weekday scheduled retraining (#108).
- Stooq price-history fallback for yfinance outages (#110).
- Configurable API CORS origins (#81).
- Heavy-job locks and resource limits for sync and ML work (#127).
- Unapplied Azure k3s manifests and deployment notes (#128).
- Documentation for operations, observability, API versioning, the stock
  snapshot, the decision engine, and related stocks (#77, #91, #93, #121,
  #124, #131).
- The December 2026 roadmap (#147).
- A Zenodo DOI and `CITATION.cff` release metadata (#71).

### Changed

- AI analysis is opt-in and selects Ollama or an OpenAI-compatible backend
  through environment variables (#126).
- Batch ticker lists are validated and capped at 500 symbols (#117).
- The web proxy injects `X-API-Key` for `GET` and `HEAD` only and enforces
  per-client rate limits (#134).
- Cache, database, and system/health endpoints were extracted from
  `flow_api.py` into routers (#139, #143, #145).
- The Azure manifests raise the Postgres memory limit to 1 GiB and pin the app
  image digest (#135).
- Web navigation is shared through `web/nav.js` and the layout is mobile
  friendly (#136).
- Web pages were reviewed for contrast, tap targets, and headings (#148).
- The `ml` package imports its submodules lazily, so the API no longer loads
  scikit-learn at startup when no ML route is used.

### Removed

- The unused `/ws/prices/{symbol}` WebSocket placeholder. It never pushed
  prices, no web page connected to it, and neither web proxy forwarded `/ws/`.

### Fixed

- yfinance throttling and transport failures return HTTP 503 (#85), stale cache
  entries are served when the provider is unavailable (#97).
- Unexpected 500 responses no longer leak internal details (#115), and symbol or
  dependency failures return JSON 4xx/503 responses (#149).
- FastAPI's native telemetry is skipped when OpenTelemetry's `get_logger` would
  raise a `TypeError` (#146).
- A hardcoded API key was removed from two web pages (#133).
- Portfolio, watchlist, and dividend pages load batch fundamentals through the
  read-only `GET /api/batch/fundamentals?symbols=` route, and the stocks pages
  no longer call unregistered screener or featured-ticker routes.
- `ml.dataset` no longer reorders rows when sorting the index (#120).

### Security

- Production mode fails closed when `OOBIR_API_KEYS` or `PGPASSWORD` is missing
  (#125).
- The money-flow screener validates its period and direction (#119).

## [1.0.0] - 2026-11-04

### Added

- First tagged release: the FastAPI REST API, the `flow.py` CLI, the static web
  UI, ML price-direction models with walk-forward backtesting, the SQLite
  cache, TimescaleDB helpers, Docker Compose deployment, and project
  documentation.

[Unreleased]: https://github.com/Greg-2600/oobir/compare/v1.0.0...HEAD
[1.0.0]: https://github.com/Greg-2600/oobir/releases/tag/v1.0.0
