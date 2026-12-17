# AGENTS.md

Agent guide for working on OOBIR. Read this before changing files.

## Project

OOBIR is a stock analysis platform with a FastAPI REST API, a Python CLI,
a static HTML/CSS/JavaScript web UI, and a scikit-learn price-direction model.
Market data comes from yfinance with a Stooq fallback; AI analysis is off by
default unless `OOBIR_AI_ENABLED` is true. Python 3.13+ is required.

## Repository layout

- `flow.py` - CLI and shared analysis helpers.
- `flow_api.py` - FastAPI app, middleware, auth, and shared route helpers.
- `fastapi_app.py` - Builds the FastAPI app object.
- `routers/` - Route modules included by the app (AI, data, ML, system, etc.).
- `web/` - Static web UI pages, `app.js`, `nav.js`, styles, and nginx config.
- `ml/` - Model training, features, labels, backtest, and registry code.
- `db.py`, `db_timescale.py`, `db/init/` - SQLite cache, TimescaleDB helpers,
  and Postgres/TimescaleDB schema SQL.
- `scripts/` - Data load, sync, indicator, and scheduler scripts.
- `docs/` - Operations, API versioning, deployment, and feature guides.
- `tests/` - Pytest suite, offline Node UI tests, snapshots, and manual
  Selenium tests under `tests/ui/`.
- `deploy/`, `Dockerfile`, `docker-compose.yml` - Container and deploy config.
- `.github/workflows/` - CI, security, image publish, and manual UI workflows.
- Config: `.ruff.toml`, `mypy.ini`, `pytest.ini`, `eslint.config.cjs`,
  `.markdownlint-cli2.jsonc`, `.yamllint`, `.sqlfluff`, `package.json`,
  `requirements.txt`, `dev-requirements.txt`.

## Setup and commands

Create a virtual environment and install dependencies:

```bash
python3 -m venv venv
source venv/bin/activate
pip install -r requirements.txt -r dev-requirements.txt
```

Node is optional for tests and required for JS lint and builds:

```bash
npm ci --no-audit --no-fund
npm run lint:js
npm run build
```

Run tests offline. Tests mock market data, Ollama, and the database; do not
require live services or network access:

```bash
# Quick suite (excludes browser Selenium tests)
python -m pytest --ignore=tests/ui -q

# CI gate with coverage floor
python -m pytest --ignore=tests/ui --cov=. --cov-fail-under=81

# Single file or docs contracts
python -m pytest tests/test_changelog.py -q
python -m pytest tests/test_markdown_local_links.py tests/test_api_docs_routes.py -q
```

Linters and formatters (run what is installed locally):

```bash
ruff check .
ruff format --check .
python -m mypy
shellcheck -x scripts/*.sh tests/scripts/*.sh
yamllint .github docker-compose.yml deploy/aws/docker-compose.yml deploy/azure-compose/docker-compose.yml deploy/azure-compose/monitoring
sqlfluff lint db/init
npx markdownlint-cli2 "README.md" "docs/**/*.md"
npx markdownlint-cli2 AGENTS.md
bandit -q -r . -x ./.git,./tests,./node_modules
```

`tests/ui/` holds Selenium tests that need a browser and are excluded from
the CI suite. Offline Node tests execute `web/*.js` with `vm` and skip when
`node` is not installed.

## Code style and conventions

- Python: format with `ruff format`, lint with `ruff check`; keep type hints
  and clear docstrings. `python -m mypy` uses the scope in `mypy.ini`.
- Add new API routes in `routers/` and include routers in `flow_api.py`; do
  not add route handlers directly to the app object.
- Keep AI disabled by default. Never hardcode secrets, API keys, or tokens.
- JavaScript in `web/` is browser script code. Match ESLint rules (`eqeqeq`,
  no undefined globals); prefix intentionally unused names with `_`.
- Web pages must load `web/nav.js` and meet the offline accessibility and
  static-asset checks: `lang`, one `h1`, skip link, labeled controls, image
  `alt`, table header `scope`, and linked files that exist.
- SQL in `db/init/` is PostgreSQL and must pass `sqlfluff lint db/init`.

## Testing expectations

- Keep tests offline and deterministic. Stub or patch network, LLM, and
  database calls; use `tmp_path`, `monkeypatch`, and `unittest.mock`.
- Add or update tests for every behaviour change, including error paths.
- Docs are contract-tested: `tests/test_changelog.py`, `tests/test_app_version.py`,
  `tests/test_markdown_local_links.py`, and route-doc tests compare README and
  `docs/` tables against `tests/snapshots/flow_api_routes.json`. Update the
  snapshot only for real route changes.
- Tests skip optional tools such as mypy or Node when unavailable; avoid
  treating skipped coverage as proof that a change works.

## Documentation conventions

- `CHANGELOG.md` follows Keep a Changelog: add bullets under
  `## [Unreleased]` in the appropriate section. Keep version headings
  newest-first with dates and matching GitHub link references. The newest
  released heading must match `APP_VERSION` in `app_version.py`.
- Update `ROADMAP.md` when roadmap status changes, matching its dated snapshot
  style. Do not rewrite unrelated history.
- Markdown uses the repo config: `MD013` line length is off and `MD024`
  allows duplicate headings in different sections. Run markdownlint on any
  Markdown you edit. Relative links in tracked docs must point to existing
  repository files.

## Lessons and gotchas

- Merge or rebase conflicts usually appear only in `CHANGELOG.md` and
  `ROADMAP.md`; resolve them by keeping both sides, then rerun lint and tests.
- Tools may be missing locally: `ruff`, `mypy`, `shellcheck`, `sqlfluff`,
  `yamllint`, `markdownlint-cli2`, Node, or browsers. Install them in the venv
  or via npm; never fake a passing gate.
- The default pytest suite redirects the SQLite cache to a temporary file in
  `tests/conftest.py`; do not point tests at a real database.
- CI markdown lint currently targets `README.md`, `DEPLOY.md`, and
  `docs/**/*.md`; lint `AGENTS.md` explicitly when editing it.
- Version and route documentation is pinned by tests. Changing version strings,
  API routes, or README API tables usually requires matching updates across
  code, docs, tests, and snapshots.
- Do not commit `.env`, `cache.db`, `node_modules/`, `web/dist/`, `venv/`,
  `.venv/`, model artifacts, or coverage output.

## Do not change without owner approval

- CI workflows under `.github/workflows/`.
- Deploy configuration under `deploy/`, `Dockerfile`, Compose files, or
  deployment docs and scripts.
- Secrets, credentials, tokens, or authentication behavior.
- Licenses and citation metadata (`LICENSE`, `CITATION.cff`).
- Database migrations and schema SQL under `db/init/`.
- Major dependency upgrades in `requirements.txt`, `dev-requirements.txt`,
  `package.json`, or `package-lock.json`.
