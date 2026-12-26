# OOBIR Operations Guide

This is the operational reference for the Docker Compose stack and the Python
processes it runs. It covers the published ports, environment variables, cache
and data paths, and the `daily-sync` container. Every value below comes from
`docker-compose.yml`, the `Dockerfile`, or the application code.

## Services and ports

| Compose service | Container | Host port | Container port | Role |
| --------------- | --------- | --------- | -------------- | ---- |
| `web` | `oobir_web` | `2009` | `80` | Nginx static UI and reverse proxy |
| `app` | `oobir_app` | `2010` | `2009` | FastAPI application |
| `oobir_ollama` | `oobir_ollama` | `11436` | `11434` | Optional local Ollama model server (`ollama` profile) |
| `postgres` | `oobir_postgres` | none | `5432` | TimescaleDB/PostgreSQL |
| `daily-sync` | `oobir_daily_sync` | none | none | Weekday data sync scheduler |

The API container always listens on `2009` because the `Dockerfile` runs Uvicorn
with `--port 2009` and exposes that port. The committed Compose file publishes
it on host port `2010`; other deployments may map a different host port, such as
`8180`, to container port `2009`. The web container serves the UI on host port
`2009`; its Nginx configuration proxies `/api/`, `/docs`, `/openapi.json`, and
`/redoc` to the API through the Compose service name at `app:2009`. That name is
defined by the `app` service in `docker-compose.yml`, so the proxy does not
depend on a hard-coded container address.

### Web UI API base

The browser UI does not use a fixed API port. `web/config.js` resolves one
shared base URL and sets both `window.OOBIR_API_BASE` and
`window.CONFIG.API_BASE_URL`. Resolution order:

1. `window.OOBIR_API_BASE` if it is set before `config.js` loads, with the
   same absolute `http://` or `https://` validation as the other overrides.
2. The `api_base` query parameter, for example
   `?api_base=http://192.168.1.50:8180`. Only absolute `http://` or `https://`
   URLs are accepted.
3. `<meta name="oobir-api-base" content="http://...">` on the page, with the
   same URL validation.
4. The page origin, which works because Nginx proxies `/api/` on the web
   container.

Trailing slashes are removed. For `file:` URLs the resolver uses an empty base
so requests stay relative.

Serve the UI through the web container and leave the override unset by default.
If the UI is not served through that Nginx container, for example on a LAN host
where the API is published on port `8180` rather than Compose's default `2010`,
open the page with `?api_base=http://<lan-host>:8180`, where `8180` is the host
port mapped to the API container's port `2009`. Cross-origin browser calls also
require the UI origin to be listed in `OOBIR_CORS_ORIGINS`.

The web container also receives `OOBIR_API_KEYS` and adds `X-API-Key` to proxied
API requests. Only `GET` and `HEAD` requests receive the key, plus `PUT` on
`/api/holdings/` so the portfolio, watchlist, and dividend pages can save a
list. Every other method on `/api/` returns HTTP 405, so public visitors can
read data and update those three lists, but cannot inject or clear the cache.
The key stays inside nginx and never reaches the browser. The
entrypoint script uses the first key from the comma separated list and the
template is rendered at container start. General `/api/` traffic is limited to
about 5 requests per second per client IP with a burst of 10, and heavy routes
are limited to about 1 request per second with a burst of 3. Over limit requests
return HTTP 429. The heavy routes are `/api/ml/`, `/api/predict/`,
`/api/price-history/`, `/api/option-chain/`, and
`/api/export/price-history/`. `GET /api/health` is exempt from the shared limit.

PostgreSQL publishes no host port. The `postgres` service is reachable only on
the Compose network as `postgres:5432`; do not add a `5432:5432` mapping. The
`oobir_ollama` service is optional and belongs to the `ollama` profile, so a
default `docker compose up` starts without it. Enable it with
`docker compose --profile ollama up -d --build`; when enabled the app reaches it
at `http://oobir_ollama:11434`.

Compose does not define `extra_hosts` entries. The previous hard-coded Yahoo
Finance IP pins are gone; name resolution uses the container DNS settings
instead of fixed addresses.

When running the API directly instead of through Compose, `python flow_api.py`
uses `HOST` and `PORT` from the environment. The code defaults are
`127.0.0.1:8000`, which applies only to that direct run, not to the UI or the
Docker stack. The Docker command does not use these variables; it always starts
Uvicorn on `0.0.0.0:2009`, and `web/config.js` resolves the browser's API base as
described above.

## Environment variables

### API and authentication

| Variable | Used by | Behaviour |
| -------- | ------- | --------- |
| `OOBIR_ENV` | `runtime_env.py` | Selects runtime mode. Unset or empty means `development`; `development` and `dev` are development mode. `production` and `prod` are production mode, which fails closed when required credentials are missing. |
| `OOBIR_API_KEYS` | `flow_api.py`, web nginx | Comma separated list of accepted keys; whitespace is trimmed and empty entries ignored. The web entrypoint uses the first key for the nginx proxy. In development mode an unset or empty value falls back to the built in development key. In production mode an unset or empty value makes startup fail. Compose requires the variable and does not provide a default. |
| `OOBIR_AUTH_ENABLED` | `flow_api.py` | Defaults to enabled. Set to `false` to disable key checks. When enabled, requests to `/api/*` require the `X-API-Key` header, except `/api/health*` and the read-only cache reads `GET /api/cache/stats` and `GET /api/cache-info`. Cache flush and cache deletes require the key. |
| `OOBIR_GIT_SHA` | `app_version.py` | Optional git commit reported by `GET /api/version`. Unset, blank, or any value that is not one token of 1–64 letters, digits, dots, underscores, or hyphens is reported as `unknown`. Images, workflows, and manifests do not set this variable. |
| `OOBIR_CORS_ORIGINS` | `flow_api.py` | Comma-separated list of origins allowed by CORS, for example `https://ui.example.com,https://admin.example.com`. Whitespace around entries is trimmed and empty entries are ignored. If unset or empty, the built-in local and LAN origin list is used unchanged. Setting `*` allows any origin and automatically turns off credentialed CORS requests. |
| `OLLAMA_HOST` | `flow.py`, `flow_api.py` | Ollama base URL. Code default is `http://ollama:11434`; the `Dockerfile` and Compose set `http://oobir_ollama:11434` for the app. |
| `OOBIR_AI_ENABLED` | `flow_api.py`, `flow.py` | AI analysis is off unless this is `1` or `true` (case insensitive). When off, the API starts without Ollama or a hosted key and AI routes return HTTP 503. |
| `OOBIR_LLM_BACKEND` | `flow.py`, `llm_backends.py` | Backend selected when AI is enabled. Defaults to `ollama`; `openai_compatible` enables the hosted HTTP backend. |
| `OOBIR_LLM_BASE_URL` | `llm_backends.py` | OpenAI-compatible base URL, for example `https://provider.example/v1`. Required for `openai_compatible`. |
| `OOBIR_LLM_MODEL` | `llm_backends.py` | Model name sent to the OpenAI-compatible endpoint. Required for `openai_compatible`. |
| `OOBIR_LLM_API_KEY` / `OPENAI_API_KEY` | `llm_backends.py` | API key for the hosted backend. `OOBIR_LLM_API_KEY` is preferred; `OPENAI_API_KEY` is accepted as a fallback. Never commit or log either value. |
| `HOST` | `flow_api.py` (`__main__`) | Bind address for a direct `python flow_api.py` run. Default `127.0.0.1`. |
| `PORT` | `flow_api.py` (`__main__`) | Bind port for a direct `python flow_api.py` run. Default `8000`. |

Never commit API key values. Supply `OOBIR_API_KEYS` through the environment or
your deployment secret store.

Browsers reject `Access-Control-Allow-Origin: *` together with credentials, so
a wildcard in `OOBIR_CORS_ORIGINS` disables `allow_credentials`. Use explicit
origins for clients that send cookies or `Authorization` headers.

Unexpected server failures return HTTP 500 with the generic detail
`Internal server error`. The original exception text is written to the server
log (keyed by the request's `X-Correlation-ID`) rather than the response, so
provider errors, paths and query fragments are not exposed to clients.
Deliberate client-facing messages on 4xx and selected 5xx responses are kept.

`flow.py` also derives `OLLAMA_URL` and `OLLAMA_BASE_URL` from the selected
Ollama host so the Ollama client sees a consistent setting.

AI analysis is opt-in. With `OOBIR_AI_ENABLED` unset, `0`, or `false`, the API
and web UI can start without Ollama or a hosted key. All `/api/ai/*` routes then
return HTTP 503 with an explicit "AI analysis is disabled" detail and no model
is called. Set `OOBIR_AI_ENABLED=true` to enable AI. The default local backend
is Ollama; set `OOBIR_LLM_BACKEND=openai_compatible` plus the base URL, model,
and key to use a hosted OpenAI-compatible endpoint instead. If AI is enabled but
the selected backend is missing configuration, AI routes return HTTP 503 with a
safe reason while the rest of the API keeps serving. Gemini is not built in;
point `openai_compatible` at a Gemini OpenAI-compatible gateway if needed.

### Compose environment requirements

Compose requires `POSTGRES_PASSWORD` and `OOBIR_API_KEYS` and fails immediately
when either is unset. `POSTGRES_PASSWORD` configures the `postgres` container
and is passed to the `app` and `daily-sync` services as `PGPASSWORD`; there is
no built-in Compose password default. `OOBIR_ENV` defaults to `development` for
Compose.

Copy the committed example and replace the placeholder values before starting:

```bash
cp .env.example .env
# edit .env and set strong, unique values for POSTGRES_PASSWORD and OOBIR_API_KEYS
docker compose up -d --build
```

`.env` is gitignored. Never commit a real `.env` or real credentials.

### Ollama container

| Variable | Set in | Purpose |
| -------- | ------ | ------- |
| `OLLAMA_ALLOW_HTTP` | `docker-compose.yml` | Allows plain HTTP for the Ollama server. |
| `OLLAMA_CONTEXT_SIZE` | `docker-compose.yml` | Sets the model context window. |
| `OLLAMA_HOST` | `docker-compose.yml`, `Dockerfile` | Address the app uses to reach Ollama, `http://oobir_ollama:11434`. |
| `OLLAMA_MODEL` | `docker-compose.yml` | Declared for the app service. The Python code currently uses a hard-coded model identifier in `flow.py`, so changing this variable alone does not change inference. |

The Ollama container only starts when the `ollama` profile is enabled. The app
service does not depend on it, so the rest of the stack runs without a local
model server.

### PostgreSQL and TimescaleDB

These variables are read by `db_timescale.py` and the scripts under `scripts/`.

| Variable | Default in code | Purpose |
| -------- | --------------- | ------- |
| `PGHOST` | `localhost` | Database host. Compose sets `postgres` for the app and daily-sync services. |
| `PGPORT` | `5432` | Database port. |
| `PGDATABASE` | `oobir` | Database name. |
| `PGUSER` | `oobir` | Database user. |
| `PGPASSWORD` | development value | Database password. Development mode falls back to `oobir`; production mode requires a non-empty value and fails while building connection settings if it is missing. Compose passes `POSTGRES_PASSWORD` here and has no default. |

The `postgres` container itself is configured with `POSTGRES_DB`,
`POSTGRES_USER`, and the required `POSTGRES_PASSWORD` from the environment.
The service has no host port mapping, so clients outside the Compose network
cannot connect to `5432` directly.

### Daily sync scheduler

| Variable | Default | Purpose |
| -------- | ------- | ------- |
| `SYNC_HOUR` | `18` | Hour (0-23) for the weekday run. |
| `SYNC_MINUTE` | `0` | Minute (0-59) for the weekday run. |
| `TZ` | system default | Timezone for the schedule. Compose sets `America/New_York`. |
| `SYNC_ON_STARTUP` | `0` | Set to `1` to run a sync immediately when the container starts. |
| `OOBIR_SYNC_BATCH_SIZE` | `50` | Tickers fetched per batch. A short pause between batches lets memory be released. |
| `OOBIR_SYNC_MAX_TICKERS` | `0` | Optional per-run ticker cap; `0` or unset means all tracked tickers. |
| `OOBIR_SYNC_BATCH_PAUSE` | `1.0` | Seconds to sleep between batches. |
| `OOBIR_SYNC_LOCK` | `oobir-daily-sync.lock` in the process temporary directory (`tempfile.gettempdir()`, often `/tmp`, overridable with `TMPDIR`) | Process lock. A second sync exits with status `75` without starting a fetch. |
| `OOBIR_HEAVY_JOB_LOCK` | unset (off) | Optional shared cross-guard. Set to a lock path, or to `1`/`true` for `oobir-heavy-job.lock` in the process temporary directory, on both the sync and API/ML process so sync and ML jobs reject each other. |

### Historical data bootstrap

`scripts/bootstrap_db_data.sh` accepts these optional environment variables:

| Variable | Default | Purpose |
| -------- | ------- | ------- |
| `BATCH_SIZE` | `50` | Number of tickers per fetch invocation. Falls back to `OOBIR_SYNC_BATCH_SIZE` when unset. |
| `OOBIR_SYNC_BATCH_SIZE` | `50` | Shared batch-size default for sync tooling when `BATCH_SIZE` is unset. |
| `APP_SERVICE` | `app` | Compose service used for the fetch/load steps. |
| `POSTGRES_SERVICE` | `postgres` | Compose service used for verification queries. |

### Machine learning

ML settings use the `OOOBIR_ML_*` prefix and are read in `ml/config.py`.

| Variable | Default | Purpose |
| -------- | ------- | ------- |
| `OOOBIR_ML_HORIZON` | `5` | Forward-return horizon in trading days. |
| `OOOBIR_ML_MARGIN` | `0.0` | Symmetric dead-band treated as `FLAT`. |
| `OOOBIR_ML_WINDOW` | `250` | Trailing feature window. |
| `OOOBIR_ML_MIN_HISTORY` | `120` | Minimum history rows for a prediction. |
| `OOOBIR_ML_MODEL_DIR` | `models/` under the current working directory | Model artifact directory. |
| `OOOBIR_ML_ENABLE` | `0` | Master switch for broader ML surfacing. |
| `OOOBIR_ML_BT_MIN_TRAIN` | `60` | Minimum walk-forward training rows. |
| `OOOBIR_ML_BT_FOLDS` | `3` | Default walk-forward folds. |
| `OOOBIR_ML_BT_MAX_TRAIN` | `200` | Cap on each fold's training window. |
| `OOOBIR_ML_MAX_CONCURRENT` | `1` | Heavy train/backtest jobs allowed at once in-process. A second job fails fast with HTTP 429 or a raised `HeavyJobBusy` error. |

## Data and LLM providers

Price-history fallbacks are pluggable. Stooq is registered by default, and the
API tries the registered providers in order when yfinance fails and no stale
cache entry exists. Register another source at startup, before serving
requests:

```python
from market_data_fallback import PriceHistoryProvider, register_price_history_provider


def fetch_from_example(symbol, max_rows):
    # Return rows in the price-history API shape, or None/[] to try the next
    # provider. Raise on transport errors; the registry logs and moves on.
    return provider_client.daily_bars(symbol, limit=max_rows)


register_price_history_provider(
    PriceHistoryProvider("example", fetch_from_example),
    prepend=True,
)
```

Use `available_price_history_providers()` to inspect the chain and
`unregister_price_history_provider(name)` to remove an entry. Provider calls
are best effort and never receive API keys from the application.

LLM chat backends are pluggable in the same way. Ollama is the default local
backend and is initialized lazily only when AI is enabled and
`OOBIR_LLM_BACKEND` is `ollama`. The built-in `openai_compatible` backend sends
chat completions over HTTP, reading its URL, model, and key from the
`OOBIR_LLM_*` variables above. To route an analysis call through a different
implementation, register an object with a `name` and a `chat(**kwargs)` method,
then wrap the call in `flow.use_llm_backend(name)`. The helper restores the
previous backend when the context exits:

```python
import llm_backends

llm_backends.register_backend(my_backend, replace=True)
```

The backend receives the same keyword arguments as `ollama.chat` (`model` and
`messages`). A backend that talks to a remote model is responsible for its own
credentials; keep keys in the deployment secret store rather than this
repository.

## Health checks

`GET /health` is a lightweight application check and `GET /health/ollama`
probes the Ollama service. `GET /api/health` adds `ai_enabled`, the configured
`ai_backend` name (or `none`), and `ollama_status`. `GET /health/deps` reports
the state of each dependency:

- `ollama` probes the Ollama tags endpoint only when AI is enabled. When AI is
  off it is reported as `disabled` and never fails the main health check. When
  AI is on and Ollama is the selected backend, an unreachable Ollama degrades
  the check; a hosted backend does not require Ollama.
- `cache` opens the SQLite cache and runs a trivial `SELECT 1` query, then
  includes the usual cache statistics.
- `timescale` probes PostgreSQL/TimescaleDB only when at least one of
  `PGHOST`, `PGPORT`, `PGDATABASE`, `PGUSER`, or `PGPASSWORD` is set. It uses a
  two-second connection timeout and reports `ok`, `degraded`, or
  `unconfigured`.
- `yfinance` reports `healthy` or `degraded` for the Yahoo Finance client.

The response also has a top-level `ml_model` field. It reports `ready` with the
newest registry version when `models/model.joblib` exists, or `missing` when a
fresh environment has no trained artifact. A missing model does not fail the
check because the prediction routes fall back to the transparent trend
baseline.

The endpoint returns HTTP 503 when the required AI backend, the cache, or a
configured database is degraded. An unconfigured database and AI being off do
not fail the check. Dependency errors are reduced to a status and a generic
error label, so passwords, API keys, hosts, and connection strings are never
included in the response.

Each check also updates three gauges on `GET /metrics`: `oobir_dependency_up`,
`oobir_dependency_last_check_latency_seconds`, and
`oobir_dependency_last_success_timestamp_seconds`. See
[Request metrics](#request-metrics).

## Build identity

`GET /api/version` returns the product version and the git commit of the
running process. `version` matches the FastAPI `app.version`. `commit` reads
`OOBIR_GIT_SHA` and is `unknown` when that variable is absent, blank, or not a
single safe token. The route requires `X-API-Key`, the same as other
non-health `/api/*` routes.

The web UI footer calls this path on the page origin. Nginx proxies `/api/`
and injects the key, so a browser on the UI port does not send a key itself.
`tests/test_web_version_footer.py` executes the footer in Node with a stubbed
`fetch`, so the request and its fallbacks run in the default suite without a
browser. A direct check against the API port sends the key:

```bash
curl -fsS -H "X-API-Key: $OOBIR_API_KEY" http://127.0.0.1:2010/api/version
```

Through the web proxy the key is injected:

```bash
curl -fsS http://127.0.0.1:2009/api/version
```

## Request metrics

`GET /metrics` exposes lightweight in-process request metrics in Prometheus text
format (`text/plain; version=0.0.4; charset=utf-8`). It is not a health route:
when `OOBIR_AUTH_ENABLED` is not `false`, it requires the same `X-API-Key` header
as other non-health endpoints. The web container's Nginx config does not proxy
it, so scrape the app port directly.

The endpoint exposes the request families below, the FastAPI native-telemetry
gauge, and three dependency-health gauges. Dependency gauges are updated when
`GET /health/deps` runs and keep that sample until the next check. They are in
memory per process and reset on restart.

- `oobir_http_requests_total`: request count labelled with `method`, `route`,
  and `status_class` (`2xx`, `3xx`, `4xx`, `5xx`, or `other`).
- `oobir_http_request_errors_total`: requests in the `4xx`, `5xx`, or `other`
  classes, with the same labels.
- `oobir_http_request_duration_seconds`: a summary with `_count` and `_sum`
  samples per `method` and `route`; divide the sum by the count for mean latency.
- `oobir_fastapi_native_telemetry_enabled`: a gauge that is `1` when any of
  FastAPI's native tracing, metrics, or logs are enabled and `0` when
  `fastapi_app.py` disabled all three because OpenTelemetry's `get_logger`
  rejects FastAPI's positional call. The gauge is omitted on FastAPI builds
  that do not have native telemetry. The in-process request counters above
  still work when the guard trips.
- `oobir_dependency_up`: gauge labelled with `dependency` (`cache`, `ml_model`,
  `ollama`, `timescale`, `yfinance`). `1` is up and `0` is down.
- `oobir_dependency_last_check_latency_seconds`: latency of that last check, in
  seconds, with the same `dependency` label.
- `oobir_dependency_last_success_timestamp_seconds`: unix timestamp of the last
  check that was up, with the same label. It stays at the previous success, or
  `0` when that dependency has not been up since the process started.

A dependency is up for `healthy` or `disabled` Ollama, an `ok` cache, `ok` or
`unconfigured` TimescaleDB, `healthy` yfinance, and a `ready` ML model. A
missing model is `0` on the gauge and does not by itself fail `/health/deps`,
because predictions use the trend baseline. Disabled Ollama and an unconfigured
database are up.

`route` is the route template (for example `/api/fundamentals/{symbol}`), and
unmatched requests use `unmatched` instead of the raw URL, keeping label
cardinality bounded. Counters are in memory per process and reset on restart;
they are not aggregated across replicas.

## Dashboards and alerts

The HTTP request families above support a small Prometheus and Grafana setup
without a sidecar. Scrape the application port directly (Nginx does not proxy
`/metrics`) and pass the API key from your secret store in the scrape header;
never commit a real key to the scrape configuration:

```yaml
scrape_configs:
  - job_name: oobir
    metrics_path: /metrics
    scrape_interval: 15s
    static_configs:
      - targets: ["app:2009"]
    headers:
      X-API-Key: "<api-key-from-secret-store>"
```

Suggested dashboard panels, using the exact sample names exposed by the app:

| Panel | PromQL |
| ----- | ------ |
| Requests per second by status class | `sum by (status_class) (rate(oobir_http_requests_total[5m]))` |
| 5xx share of traffic | `sum(rate(oobir_http_request_errors_total{status_class="5xx"}[5m])) / sum(rate(oobir_http_requests_total[5m]))` |
| Mean request latency in seconds | `sum(rate(oobir_http_request_duration_seconds_sum[5m])) / sum(rate(oobir_http_request_duration_seconds_count[5m]))` |
| Slowest routes by mean latency | `topk(5, sum by (route) (rate(oobir_http_request_duration_seconds_sum[5m])) / sum by (route) (rate(oobir_http_request_duration_seconds_count[5m])))` |

The duration metric is a summary that exposes only `_sum` and `_count`, so
these panels show mean latency rather than percentiles. Add a histogram metric
if p95 or p99 latency is required. Rate queries stay empty while the service
receives no traffic, which is expected.

Two starter alerts cover the common failure modes:

```yaml
groups:
  - name: oobir
    rules:
      - alert: OobirHigh5xxRate
        expr: |
          sum(rate(oobir_http_request_errors_total{status_class="5xx"}[5m]))
            / sum(rate(oobir_http_requests_total[5m])) > 0.05
        for: 10m
        labels:
          severity: warning
        annotations:
          summary: OOBIR is returning more than 5% 5xx responses
      - alert: OobirSlowRequests
        expr: |
          sum(rate(oobir_http_request_duration_seconds_sum[5m]))
            / sum(rate(oobir_http_request_duration_seconds_count[5m])) > 2
        for: 10m
        labels:
          severity: warning
        annotations:
          summary: OOBIR mean request latency is above 2 seconds
```

`GET /health/deps` is unauthenticated and refreshes the dependency gauges above.
A scheduled probe such as `curl -fsS http://app:2009/health/deps` keeps those
samples current and returns HTTP 503 when Ollama, the cache, or a configured
database is degraded. Alert on `oobir_dependency_up == 0` for a dependency that
should be up, or on `time() - oobir_dependency_last_success_timestamp_seconds > 300`
when a check has not succeeded for five minutes. When investigating an alert,
use the `X-Correlation-ID` response header: the app logs the same value with
each `request_started` event so a client report can be matched to a server-side
log line.

## Cache and data paths

| Path | Location | Notes |
| ---- | -------- | ----- |
| SQLite response cache | `cache.db` beside `db.py`; in the app container `/home/app/oobir/cache.db` | Auto-created by `db.py`, gitignored, with a 500-entry, 16 MiB in-memory LRU in front of it. Compose does not mount it as a volume. |
| ML model artifacts | `OOOBIR_ML_MODEL_DIR`, default `models/` under the working directory | `model.joblib` and `meta.json`; gitignored and not mounted by Compose. |
| Historical data staging | `historical_data/` at the repository root | Used by the fetch/load scripts; gitignored and excluded from the Docker build context. |
| Ollama models | Named volume `ollama_data` mounted at `/var/lib/ollama` | Persists downloaded models when the optional `ollama` profile is enabled. |
| PostgreSQL data | Named volume `postgres_data` mounted at `/var/lib/postgresql/data` | Persists database contents. |
| Database init scripts | Bind mount `./db/init` at `/docker-entrypoint-initdb.d` | Run by the Postgres image on first initialization. |
| Web assets | Bind mount `./web` at `/usr/share/nginx/html` | Served by Nginx. |
| Nginx configuration | Bind mount `./web/nginx.conf` at `/etc/nginx/templates/default.conf.template`, `./web/00-ratelimit.conf` at `/etc/nginx/conf.d/00-ratelimit.conf`, and `./web/05-derive-proxy-key.envsh` at `/docker-entrypoint.d/05-derive-proxy-key.envsh` (read only) | Template rendering, API key injection, rate limits, proxy and cache header rules. |

Because the SQLite cache, ML artifacts, and historical data are not named
volumes, they do not survive container removal unless you add a bind mount or
named volume for them.

When Yahoo Finance throttles or is unreachable, data endpoints fall back to the
last cached payload even if it is past its normal expiry. The response is served
with a warning in the application log, and the next successful provider call
refreshes the cache. Stale rows remain until that refresh or until
`clear_expired_cache()` removes them during normal maintenance.

If no cached payload exists, the `/api/price-history/{symbol}` route tries
Stooq's free daily CSV endpoint as a secondary provider before returning 503.
The fallback is best effort, applies only to plain US tickers, and logs a
warning when it is used or fails.

The ML price-history path uses the same fallback. When Yahoo Finance raises a
throttling or transport error, the TimescaleDB query is empty, and no stale
`ml-price-history` entry exists, the API caches Stooq rows under that key so
predictions, backtests, and the model lab can continue. Unsupported symbols
still return the market-data error.

## Daily sync container

The `daily-sync` service uses the same image as `app`, runs
`python scripts/daily_sync_scheduler.py`, depends on `postgres`, and restarts
unless stopped. It publishes no ports. The scheduler runs weekdays at the
configured `SYNC_HOUR`/`SYNC_MINUTE` in the configured `TZ` and skips weekends.

Each run calls `scripts/daily_sync.py`, which:

- Fetches end-of-day prices and back-fills gaps.
- Refreshes fundamentals.
- Recomputes technical indicators.

Runs are capped so they fit on a small server. Prices and fundamentals are
processed in batches of `OOBIR_SYNC_BATCH_SIZE` (default `50`) with an
`OOBIR_SYNC_BATCH_PAUSE` (default `1.0` second) between batches, and
`OOBIR_SYNC_MAX_TICKERS` can cap a single run. The run holds
`OOBIR_SYNC_LOCK` (default `oobir-daily-sync.lock` in the process temporary
directory, `tempfile.gettempdir()`, often `/tmp` and overridable with `TMPDIR`)
for its whole duration; a second sync logs the lock path and exits with status `75` before
connecting to the database or fetching anything. The OS releases the lock when
the process exits, including after an error, so a crashed sync leaves no stale
lock behind. A busy lock always belongs to a running process: never delete the
lock file to clear it, because the next job would lock a new file and run next
to the active holder. Locks do not expire by age, so clock changes do not
affect them.

Do not run a full daily sync and an ML train/backtest at the same time on a
4 GB host. For an explicit cross-guard, set `OOBIR_HEAVY_JOB_LOCK` to the same
path on the sync and API/ML processes (or `1` for the default path). While one
holds the shared lock, the other refuses to start: the sync exits non-zero and
the ML API returns HTTP 429.

Manual runs from the host:

```bash
# Sync all tracked tickers
docker compose exec daily-sync python scripts/daily_sync.py

# Sync specific tickers only
docker compose exec daily-sync python scripts/daily_sync.py AAPL MSFT TSLA

# Prices only or fundamentals only
docker compose exec daily-sync python scripts/daily_sync.py --prices-only
docker compose exec daily-sync python scripts/daily_sync.py --fundamentals-only
```

The service reads the `PG*` variables listed above. It does not need an API key
or access to Ollama.

## Related documentation

- [README](../README.md) for quick start and feature overview.
- [ML_PREDICTIONS.md](ML_PREDICTIONS.md) for the ML pipeline and model lab.
- [MARKET_BRIEFING.md](MARKET_BRIEFING.md) for the market briefing dashboard.
