"""FastAPI application exposing flow.py functions as REST endpoints.

Includes API key authentication, rate limiting, structured logging,
circuit breakers for external APIs, and comprehensive health checks.
"""

import collections
import json
import logging
import math
import os
import re
import time
import uuid
from contextlib import asynccontextmanager
from datetime import date, datetime
from typing import Any

import pybreaker
from fastapi import (
    FastAPI,
    HTTPException,
    Request,
)
from fastapi.middleware.cors import CORSMiddleware
from fastapi.middleware.gzip import GZipMiddleware
from fastapi.responses import JSONResponse
from slowapi import _rate_limit_exceeded_handler
from slowapi.errors import RateLimitExceeded
from starlette.exceptions import HTTPException as StarletteHTTPException
from starlette.routing import Match

import api_errors
import app_version
import db
import db_timescale
import flow
import llm_backends
import market_data_fallback
import ml
import runtime_env
from fastapi_app import build_fastapi
from lazy_import import LazyModule
from rate_limit import limiter
from request_metrics import REQUEST_METRICS
from routers.ai import router as ai_router
from routers.batch_export import router as batch_export_router
from routers.cache import router as cache_router
from routers.database import router as database_router
from routers.holdings import router as holdings_router
from routers.market_data import router as market_data_router
from routers.metrics import router as metrics_router
from routers.ml import router as ml_router
from routers.screener import router as screener_router
from routers.strategy import router as strategy_router
from routers.system import router as system_router

# Numeric libraries are imported on first use. Cached JSON and health requests
# should not pay for numpy/pandas in every API worker.
np = LazyModule("numpy")
pd = LazyModule("pandas")

breaker_ollama = pybreaker.CircuitBreaker(fail_max=5, reset_timeout=60, exclude=[])
breaker_yfinance = pybreaker.CircuitBreaker(fail_max=5, reset_timeout=60, exclude=[])


# Helper to convert non-JSON-serializable objects to strings
def serialize_value(obj):  # pylint: disable=too-many-return-statements
    """Recursively convert non-JSON-serializable objects to strings."""
    if isinstance(obj, dict):
        return {str(k): serialize_value(v) for k, v in obj.items()}
    if isinstance(obj, (list, tuple)):
        return [serialize_value(item) for item in obj]
    if isinstance(obj, (date, datetime)):
        return obj.isoformat()
    if isinstance(obj, float):
        # Handle NaN and Infinity without importing numpy/pandas for plain JSON.
        if math.isnan(obj):
            return None
        if math.isinf(obj):
            return "Infinity" if obj > 0 else "-Infinity"
        return float(obj)
    if isinstance(obj, int):
        return int(obj)
    if hasattr(obj, "isoformat"):  # pandas Timestamp, datetime-like
        return obj.isoformat()
    if obj is None or isinstance(obj, str):
        return obj
    # Only reach for the numeric libraries when an object really is a scalar
    # from numpy/pandas. Ordinary cached JSON never gets here.
    obj_module = type(obj).__module__
    if obj_module == "numpy" or obj_module.startswith("numpy."):
        if isinstance(obj, np.floating):
            value = float(obj)
            if math.isnan(value):
                return None
            if math.isinf(value):
                return "Infinity" if value > 0 else "-Infinity"
            return value
        if isinstance(obj, np.integer):
            return int(obj)
    if (obj_module == "pandas" or obj_module.startswith("pandas.")) and isinstance(
        obj, (pd.Timestamp, pd.Timedelta)
    ):
        return str(obj)
    return obj


# Initialize logging
logging.basicConfig(
    level=logging.INFO, format="%(asctime)s - %(name)s - %(levelname)s - %(message)s"
)
logger = logging.getLogger(__name__)


@asynccontextmanager
async def lifespan(_app: FastAPI):
    """Initialize and cleanup services for app lifecycle."""
    logger.info("Starting OOBIR API...")
    logger.info("Database cache initialized")
    if llm_backends.ai_enabled():
        try:
            flow.ensure_ai_backend()
            logger.info(
                "AI analysis enabled with backend: %s",
                llm_backends.selected_backend_name(),
            )
        except Exception as exc:  # pylint: disable=broad-except
            logger.warning("AI analysis enabled but backend is not ready: %s", str(exc))
    else:
        logger.info("AI analysis disabled")
    yield
    logger.info("Shutting down OOBIR API...")


# Initialize FastAPI app. build_fastapi turns native telemetry off when this
# FastAPI/OpenTelemetry pair would raise TypeError from get_logger on request.
app = build_fastapi(
    title="OOBIR Stock Analysis API",
    description="REST API for stock analysis and AI recommendations",
    version=app_version.APP_VERSION,
    lifespan=lifespan,
)

app.state.limiter = limiter

# CORS for web UI (allow local and LAN UI origins by default)
DEFAULT_ALLOWED_ORIGINS = [
    "http://localhost",
    "http://localhost:8080",
    "http://localhost:8081",
    "http://127.0.0.1",
    "http://127.0.0.1:8080",
    "http://127.0.0.1:8081",
    "http://192.168.1.248",
    "http://192.168.1.248:8080",
    "http://192.168.1.248:8081",
    "http://192.168.1.248:2009",
    "http://localhost:2009",
    "http://127.0.0.1:2009",
]


def cors_origins_from_env(raw_origins: str | None) -> tuple[list[str], bool]:
    """Resolve CORS origins and credential support from OOBIR_CORS_ORIGINS.

    An unset or empty value keeps the default origin list. Entries are trimmed
    and blank entries ignored. A wildcard origin disables credentials because
    browsers never allow `Access-Control-Allow-Origin: *` with credentials.
    """
    if not raw_origins:
        return list(DEFAULT_ALLOWED_ORIGINS), True

    origins = [origin.strip() for origin in raw_origins.split(",") if origin.strip()]
    if not origins:
        return list(DEFAULT_ALLOWED_ORIGINS), True

    allow_credentials = "*" not in origins
    if not allow_credentials:
        logger.warning(
            "OOBIR_CORS_ORIGINS contains '*'; credentialed CORS requests disabled"
        )
    return origins, allow_credentials


allowed_origins, allow_credentials = cors_origins_from_env(
    os.getenv("OOBIR_CORS_ORIGINS")
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=allowed_origins,
    allow_credentials=allow_credentials,
    allow_methods=["GET"],
    allow_headers=["*"],
)

# Compress larger JSON responses to reduce page-load transfer time.
app.add_middleware(GZipMiddleware, minimum_size=1024)

# Set Ollama host from environment or use default
OLLAMA_HOST = os.getenv("OLLAMA_HOST", "http://ollama:11434")
logger.info("Ollama host configured: %s", OLLAMA_HOST)


def _ai_backend_label() -> str:
    """Return the configured AI backend name, or 'none' when AI is off."""
    if not llm_backends.ai_enabled():
        return "none"
    return llm_backends.selected_backend_name()


def _ollama_probe_status(timeout: float = 2.0) -> str:
    """Probe Ollama without exposing host or credential details."""
    try:
        import requests  # pylint: disable=import-outside-toplevel

        response = requests.get(f"{OLLAMA_HOST}/api/tags", timeout=timeout)
        if response.status_code == 200:
            return "healthy"
        return f"unhealthy ({response.status_code})"
    except Exception:  # pylint: disable=broad-except
        return "unavailable"


def _ai_health_payload() -> dict[str, Any]:
    """Return non-fatal AI health details for the main health routes."""
    ai_enabled = llm_backends.ai_enabled()
    return {
        "ai_enabled": ai_enabled,
        "ai_backend": _ai_backend_label(),
        "ollama_status": _ollama_probe_status() if ai_enabled else "disabled",
    }


PRICE_HISTORY_WINDOW = 121
MAX_BATCH_SYMBOLS = 500
_SYMBOL_PATTERN = api_errors.SYMBOL_PATTERN

API_KEYS = runtime_env.resolve_api_keys()
_CORRELATION_ID_PATTERN = re.compile(r"^[A-Za-z0-9._:-]{1,128}$")


@app.middleware("http")
async def add_correlation_id(request: Request, call_next):
    """Add correlation ID to each request for tracing."""
    incoming_id = request.headers.get("X-Correlation-ID")
    if incoming_id and _CORRELATION_ID_PATTERN.fullmatch(incoming_id):
        correlation_id = incoming_id
    else:
        correlation_id = str(uuid.uuid4())
    request.state.correlation_id = correlation_id
    response = await call_next(request)
    response.headers["X-Correlation-ID"] = correlation_id
    logger.info(
        "request_started",
        extra={
            "correlation_id": correlation_id,
            "method": request.method,
            "path": request.url.path,
            "client": request.client.host if request.client else None,
        },
    )
    return response


def _iter_registered_routes(routes):
    """Yield routes from included routers as well as the app itself."""
    for route in routes:
        original_router = getattr(route, "original_router", None)
        if original_router is not None:
            yield from _iter_registered_routes(original_router.routes)
        else:
            yield route


def _matched_path_symbol(request: Request) -> str | None:
    """Return the symbol path parameter from the first fully matched route."""
    for candidate in _iter_registered_routes(request.app.routes):
        match, child_scope = candidate.matches(request.scope)
        if match != Match.FULL:
            continue
        params = child_scope.get("path_params") or {}
        symbol = params.get("symbol")
        if isinstance(symbol, str):
            return symbol
        return None
    return None


@app.middleware("http")
async def reject_invalid_symbol(request: Request, call_next):
    """Reject malformed ticker path parameters before the handler runs."""
    symbol = _matched_path_symbol(request)
    if symbol is not None and not api_errors.is_valid_symbol(symbol):
        return JSONResponse(
            status_code=400,
            content={"detail": api_errors.INVALID_SYMBOL_DETAIL},
        )
    return await call_next(request)


# Read-only cache inspection stays open, in the same way health probes do.
# Cache flush and cache deletes do not: the published API port has no web
# proxy in front of it, so those writes would otherwise be anonymous.
_PUBLIC_CACHE_READS = frozenset({"/api/cache/stats", "/api/cache-info"})


def _is_public_api_path(path: str, method: str) -> bool:
    """Return True for API routes that do not require an API key."""
    if path.startswith("/api/health"):
        return True
    return method in {"GET", "HEAD"} and path in _PUBLIC_CACHE_READS


@app.middleware("http")
async def require_api_key_middleware(request: Request, call_next):
    """Require an API key on data routes, cache writes, and /metrics.

    Health probes and the read-only cache stats routes stay open. Cache flush
    and cache deletes require a key because the published API port does not
    apply the web proxy's GET/HEAD filter.
    """
    path = request.url.path
    protected = (
        path.startswith("/api/") and not _is_public_api_path(path, request.method)
    ) or path == "/metrics"
    if protected and os.getenv("OOBIR_AUTH_ENABLED", "true").lower() != "false":
        api_key = request.headers.get("X-API-Key")
        if not api_key:
            return JSONResponse(
                status_code=401, content={"detail": "Missing X-API-Key header"}
            )
        if api_key not in API_KEYS:
            return JSONResponse(status_code=403, content={"detail": "Invalid API key"})
    return await call_next(request)


def _route_template(request: Request) -> str:
    """Resolve a bounded route template, never the raw request path."""
    template = getattr(request.scope.get("route"), "path", None)
    if isinstance(template, str):
        return template
    for candidate in _iter_registered_routes(request.app.routes):
        match, _ = candidate.matches(request.scope)
        if match in (Match.FULL, Match.PARTIAL):
            template = getattr(candidate, "path", None)
            if isinstance(template, str):
                return template
    return "unmatched"


@app.middleware("http")
async def record_request_metrics(request: Request, call_next):
    """Record counts, status classes, and latency for every HTTP request."""
    started = time.perf_counter()
    try:
        response = await call_next(request)
    except Exception:
        REQUEST_METRICS.record(
            request.method, _route_template(request), 500, time.perf_counter() - started
        )
        raise
    REQUEST_METRICS.record(
        request.method,
        _route_template(request),
        response.status_code,
        time.perf_counter() - started,
    )
    return response


app.add_exception_handler(RateLimitExceeded, _rate_limit_exceeded_handler)  # type: ignore[arg-type]


@app.exception_handler(StarletteHTTPException)
async def http_exception_handler(_request: Request, exc: StarletteHTTPException):
    """Return HTTP errors without leaking internal details for 500 responses.

    Endpoints deliberately include safe, client-facing messages on 4xx and
    selected 5xx (422/503) responses. A bare 500 is an unexpected failure, so
    its exception text is logged server-side and replaced with a generic body.
    """
    detail = exc.detail
    if exc.status_code == 500:
        logger.error("Unhandled API error: %s", exc.detail)
        detail = "Internal server error"
    return JSONResponse(
        status_code=exc.status_code,
        content={"detail": detail},
        headers=getattr(exc, "headers", None),
    )


@app.exception_handler(flow.MarketDataError)
async def market_data_error_handler(_request: Request, exc: flow.MarketDataError):
    """Return 503 for genuine Yahoo Finance throttling or transport failures."""
    headers = {}
    if exc.retry_after is not None:
        headers["Retry-After"] = str(int(exc.retry_after))
    return JSONResponse(
        status_code=503,
        content={"detail": str(exc)},
        headers=headers,
    )


@app.exception_handler(Exception)
async def unhandled_exception_handler(_request: Request, exc: Exception):
    """Return a JSON body for failures that escaped a route handler."""
    logger.exception("Unhandled API error")
    if isinstance(exc, json.JSONDecodeError):
        return JSONResponse(
            status_code=503,
            content={"detail": api_errors.MARKET_DATA_UNREADABLE},
        )
    if api_errors.is_unavailable(exc):
        return JSONResponse(
            status_code=503,
            content={"detail": api_errors.SERVICE_UNAVAILABLE},
        )
    return JSONResponse(
        status_code=500,
        content={"detail": api_errors.INTERNAL_ERROR},
    )


# System/Cache Endpoints

app.include_router(system_router)

# ── Prometheus Metrics Endpoint ─────────────────────────────────────────────

app.include_router(metrics_router)


def _call_flow(flow_function, *args, **kwargs):
    """Call a flow helper and let genuine yfinance failures propagate."""
    try:
        with flow.raise_market_data_errors():
            return flow_function(*args, **kwargs)
    finally:
        # Provider helpers run on API worker threads. Close any SQLite cache
        # connections yfinance opened there before the thread state is dropped.
        flow.close_yfinance_sqlite_caches()


def with_cache(endpoint: str, symbol: str, flow_function, *args, **kwargs):
    """
    Wrapper to check cache before calling flow function.

    Args:
        endpoint: Endpoint name for cache key
        symbol: Stock ticker symbol
        flow_function: Function from flow.py to call if cache miss
        *args, **kwargs: Arguments to pass to flow_function

    Returns:
        Cached data or fresh data from flow_function
    """
    # Try to get from cache first
    cached_data = db.get_cached_data(endpoint, symbol)
    if cached_data is not None:
        logger.info(f"Returning cached data for {endpoint}/{symbol}")
        return cached_data

    # Cache miss - call the actual function
    logger.info(f"Cache miss for {endpoint}/{symbol}, fetching fresh data")
    try:
        result = _call_flow(flow_function, symbol, *args, **kwargs)
    except flow.MarketDataError:
        stale = db.get_stale_cached_data(endpoint, symbol)
        if stale is not None:
            logger.warning(
                "Serving stale cache for %s/%s after market data failure",
                endpoint,
                symbol,
            )
            return stale
        raise

    # Parse JSON string if needed
    if isinstance(result, str):
        result = json.loads(result)

    # Serialize and cache the result
    serialized_result = serialize_value(result)
    db.set_cached_data(endpoint, serialized_result, symbol)

    return serialized_result


def normalize_price_history_payload(payload):
    """Trim price-history payloads to the most recent chart window."""
    if isinstance(payload, list):
        return payload[-PRICE_HISTORY_WINDOW:]

    if isinstance(payload, dict):
        data = payload.get("data")
        if isinstance(data, list):
            trimmed_data = data[-PRICE_HISTORY_WINDOW:]
            if len(trimmed_data) != len(data):
                normalized = dict(payload)
                normalized["data"] = trimmed_data
                return normalized

    return payload


def _price_history_from_provider(symbol: str):
    """Resolve price history from the market-data provider after DB misses."""
    try:
        result = _call_flow(flow.get_price_history, symbol)
    except flow.MarketDataError:
        stale = db.get_stale_cached_data("price-history", symbol)
        if stale is not None:
            logger.warning(
                "Serving stale price history for %s after market data failure",
                symbol,
            )
            return normalize_price_history_payload(stale)
        fallback_rows = market_data_fallback.fetch_price_history(
            symbol, max_rows=PRICE_HISTORY_WINDOW
        )
        if fallback_rows:
            logger.warning(
                "Serving fallback price history for %s after market data failure",
                symbol,
            )
            payload = normalize_price_history_payload({"data": fallback_rows})
            db.set_cached_data("price-history", payload, symbol)
            return payload
        raise
    if isinstance(result, str):
        result = json.loads(result)
    result = normalize_price_history_payload(result)
    serialized_result = serialize_value(result)
    db.set_cached_data("price-history", serialized_result, symbol)
    return serialized_result


def get_price_history_payload(symbol: str):
    """Return a trimmed price-history payload, caching the trimmed response."""
    cached_data = db.get_cached_data("price-history", symbol)
    if cached_data is not None:
        trimmed_cached = normalize_price_history_payload(cached_data)
        if trimmed_cached != cached_data:
            db.set_cached_data("price-history", trimmed_cached, symbol)
        return trimmed_cached

    # Prefer stored historical data from TimescaleDB, fallback to yfinance.
    try:
        conn = db_timescale.get_conn()
        try:
            db_rows = db_timescale.fetch_price_history(
                conn,
                symbol,
                limit=PRICE_HISTORY_WINDOW,
            )
        finally:
            conn.close()
    except Exception as exc:  # pylint: disable=broad-except
        logger.warning(
            "DB price-history lookup failed for %s, falling back: %s",
            symbol,
            str(exc),
        )
        db_rows = []

    if db_rows:
        payload = normalize_price_history_payload({"data": serialize_value(db_rows)})
        db.set_cached_data("price-history", payload, symbol)
        return payload

    return _price_history_from_provider(symbol)


def with_ai_cache(endpoint: str, symbol: str, flow_function, *args, **kwargs):
    """Wrapper to cache AI responses while ensuring a backend is available."""
    if not llm_backends.ai_enabled():
        raise HTTPException(status_code=503, detail=llm_backends.AI_DISABLED_DETAIL)

    if llm_backends.selected_backend_name() != "ollama":
        try:
            flow.ensure_ai_backend()
        except flow.AIUnavailableError as exc:
            raise HTTPException(status_code=503, detail=str(exc)) from exc

    cached_data = db.get_cached_data(endpoint, symbol)
    if cached_data is not None:
        logger.info("Returning cached AI data for %s/%s", endpoint, symbol)
        return cached_data

    logger.info("Cache miss for %s/%s, calling AI model", endpoint, symbol)

    result = _call_flow(flow_function, symbol, *args, **kwargs)
    if result is None:
        logger.error("AI endpoint %s returned None for %s", endpoint, symbol)
        detail = flow.ai_backend_error() or (
            "AI analysis is unavailable: no usable backend returned a response."
        )
        raise HTTPException(status_code=503, detail=detail) from None

    # AI functions return plain strings, not JSON strings
    # Only attempt JSON parsing if it looks like JSON (starts with { or [)
    if isinstance(result, str) and result.strip().startswith(("{", "[")):
        try:
            result = json.loads(result)
        except json.JSONDecodeError:
            # If JSON parsing fails, keep as plain string
            pass

    serialized_result = serialize_value(result)
    logger.info("Caching AI response for %s/%s", endpoint, symbol)
    db.set_cached_data(endpoint, serialized_result, symbol, market_aware=True)
    return serialized_result


def _extract_fundamentals_payload(db_result: dict | None, symbol: str) -> dict:
    """Normalize DB fundamentals row into a payload suitable for scoring."""
    if not isinstance(db_result, dict):
        return {"symbol": symbol}

    payload = db_result
    if isinstance(db_result.get("raw_info"), dict):
        payload = db_result["raw_info"]

    if "symbol" not in payload:
        payload = {**payload, "symbol": symbol}

    if "pe_ratio" not in payload:
        payload["pe_ratio"] = payload.get("trailingPE") or payload.get("trailing_pe")
    if "market_cap" not in payload:
        payload["market_cap"] = payload.get("marketCap") or payload.get("market_cap")

    return payload


def _to_float(value, default=0.0):
    """Convert to a finite float with fallback.

    Provider payloads and stored rows can carry NaN or Infinity when an
    upstream price row is incomplete. Those values are not JSON compliant and
    also defeat guards such as ``price <= 0`` because NaN compares false, so
    treat them like any other unusable value.
    """
    try:
        if value is None:
            return default
        result = float(value)
    except (TypeError, ValueError):
        return default
    return result if math.isfinite(result) else default


def _feature_vector(payload: dict) -> dict:
    """Build normalized feature vector used by related-stock similarity."""
    current_price = _to_float(
        payload.get("currentPrice")
        or payload.get("current_price")
        or payload.get("regularMarketPrice")
    )
    previous_close = _to_float(
        payload.get("regularMarketPreviousClose")
        or payload.get("regular_market_previous_close")
        or payload.get("previousClose")
        or payload.get("previous_close")
    )
    if previous_close <= 0:
        previous_close = current_price

    volume_value = _to_float(
        payload.get("averageVolume")
        or payload.get("average_volume")
        or payload.get("averageDailyVolume10Day")
        or payload.get("average_daily_volume_10day")
        or payload.get("volume")
    )

    dividend_yield = _to_float(
        payload.get("dividendYield")
        or payload.get("dividend_yield")
        or payload.get("trailingAnnualDividendYield")
        or payload.get("trailing_annual_dividend_yield")
    )
    has_dividend = dividend_yield > 0

    change_pct = 0.0
    if previous_close > 0 and current_price > 0:
        change_pct = ((current_price - previous_close) / previous_close) * 100.0

    return {
        "price": current_price,
        "change_pct": change_pct,
        "volume": volume_value,
        "dividend_yield": dividend_yield,
        "has_dividend": has_dividend,
    }


def _similarity_score(base: dict, candidate: dict) -> float:
    """Lower score means more similar."""
    base_price = max(base.get("price", 0.0), 1e-9)
    cand_price = max(candidate.get("price", 0.0), 1e-9)
    price_distance = abs(math.log10(base_price) - math.log10(cand_price))

    change_distance = min(
        abs(base.get("change_pct", 0.0) - candidate.get("change_pct", 0.0)) / 12.0,
        3.0,
    )

    base_volume = max(base.get("volume", 0.0), 1e-9)
    cand_volume = max(candidate.get("volume", 0.0), 1e-9)
    volume_distance = abs(math.log10(base_volume) - math.log10(cand_volume))

    dividend_penalty = (
        0.0
        if base.get("has_dividend", False) == candidate.get("has_dividend", False)
        else 0.35
    )

    return (
        price_distance * 0.45
        + change_distance * 0.35
        + volume_distance * 0.15
        + dividend_penalty * 0.05
    )


def _similarity_reason(base: dict, candidate: dict) -> str:
    """Create short human-readable reason for why candidate is related."""
    reasons = []

    if abs(base.get("change_pct", 0.0) - candidate.get("change_pct", 0.0)) < 2.5:
        reasons.append("similar daily price move")

    if (
        abs(
            math.log10(max(base.get("price", 0.0), 1e-9))
            - math.log10(max(candidate.get("price", 0.0), 1e-9))
        )
        < 0.35
    ):
        reasons.append("similar price range")

    if (
        abs(
            math.log10(max(base.get("volume", 0.0), 1e-9))
            - math.log10(max(candidate.get("volume", 0.0), 1e-9))
        )
        < 0.6
    ):
        reasons.append("comparable trading volume")

    if base.get("has_dividend", False) == candidate.get("has_dividend", False):
        if base.get("has_dividend", False):
            reasons.append("both pay dividends")
        else:
            reasons.append("both are non-dividend names")

    if not reasons:
        return "overlapping price/volume profile"
    return ", ".join(reasons[:2])


def _fundamentals_payload_from_db_row(db_result: dict, symbol: str):
    """Normalize a stored fundamentals row into the API payload."""
    payload = db_result
    if isinstance(db_result, dict) and isinstance(db_result.get("raw_info"), dict):
        payload = db_result["raw_info"]

    if isinstance(payload, dict) and "symbol" not in payload:
        payload = {**payload, "symbol": symbol}

    # Preserve legacy field aliases expected by existing clients/tests.
    if isinstance(payload, dict):
        if "pe_ratio" not in payload:
            payload["pe_ratio"] = payload.get("trailingPE") or payload.get(
                "trailing_pe"
            )
        if "market_cap" not in payload:
            payload["market_cap"] = payload.get("marketCap") or payload.get(
                "market_cap"
            )

    return payload


def get_fundamentals_payload(symbol: str):
    """Return fundamentals payload with DB-first strategy and cache."""
    cached = db.get_cached_data("fundamentals", symbol)
    if cached is not None:
        return cached

    # Prefer stored fundamentals from TimescaleDB, fallback to yfinance.
    try:
        conn = db_timescale.get_conn()
        try:
            db_result = db_timescale.fetch_latest_fundamentals(conn, symbol)
        finally:
            conn.close()
    except Exception as exc:  # pylint: disable=broad-except
        logger.warning(
            "DB fundamentals lookup failed for %s, falling back: %s",
            symbol,
            str(exc),
        )
        db_result = None

    if db_result is not None:
        payload = _fundamentals_payload_from_db_row(db_result, symbol)
        serialized = serialize_value(payload)
        db.set_cached_data("fundamentals", serialized, symbol)
        return serialized

    result = with_cache("fundamentals", symbol, flow.get_fundamentals)
    if isinstance(result, str):
        result = json.loads(result)
    return result


def _related_stocks_cache_endpoint(limit: int, excluded: set[str]) -> str:
    """Return a stable cache endpoint for a related-stocks payload.

    The result depends on the requested limit and the excluded symbols, not
    their order in the query string, so sort the exclusions before building the
    key. The row symbol stays the base ticker so cache deletes by symbol keep
    working.
    """
    return f"related-stocks:{limit}:" + ",".join(sorted(excluded))


def get_related_stocks_payload(symbol: str, limit: int, exclude: str):
    """Return related stocks payload used by both standalone and snapshot endpoints."""
    excluded = {value.strip().upper() for value in exclude.split(",") if value.strip()}
    excluded.add(symbol)

    # Every miss scans and scores the full fundamentals universe. The stock
    # page asks for this payload on each visit, so reuse the last result for the
    # same ticker/limit/exclude set until the market-aware cache expires.
    cache_endpoint = _related_stocks_cache_endpoint(limit, excluded)
    cached = db.get_cached_data(cache_endpoint, symbol)
    if cached is not None:
        return cached

    conn = db_timescale.get_conn()
    try:
        # One lean query serves both the base row and every candidate. The
        # helper projects only the raw_info keys scored below, so a snapshot
        # does not deserialize the full fundamentals document for every ticker.
        candidate_rows = {}
        for row in db_timescale.fetch_related_fundamentals(conn):
            ticker = str(row.get("ticker") or "").upper()
            if ticker:
                candidate_rows[ticker] = row

        base_row = candidate_rows.get(symbol)
        base_payload = _extract_fundamentals_payload(base_row, symbol)
        base_features = _feature_vector(base_payload)

        # If base ticker lacks fundamentals, fallback to flow data.
        if base_features["price"] <= 0:
            raw = _call_flow(flow.get_fundamentals, symbol)
            parsed = json.loads(raw) if isinstance(raw, str) else (raw or {})
            base_payload = parsed if isinstance(parsed, dict) else {"symbol": symbol}
            base_features = _feature_vector(base_payload)

        candidate_tickers = sorted(candidate_rows)
        scored = []

        for candidate_ticker in candidate_tickers:
            cand = candidate_ticker
            if cand in excluded:
                continue

            cand_row = candidate_rows.get(cand)
            cand_payload = _extract_fundamentals_payload(cand_row, cand)
            cand_features = _feature_vector(cand_payload)

            if cand_features["price"] <= 0:
                continue

            score = _similarity_score(base_features, cand_features)
            scored.append(
                {
                    "ticker": cand,
                    "name": cand_payload.get("shortName")
                    or cand_payload.get("longName")
                    or cand,
                    "score": round(score, 4),
                    "reason": _similarity_reason(base_features, cand_features),
                    "price": round(cand_features["price"], 2),
                    "change_pct": round(cand_features["change_pct"], 2),
                    "dividend_yield": round(cand_features["dividend_yield"] * 100.0, 2),
                    "has_dividend": cand_features["has_dividend"],
                    "link": f"index.html?ticker={cand}",
                }
            )

        scored.sort(key=lambda row: row["score"])
        result = scored[:limit]
        payload = {"symbol": symbol, "related": result}
        db.set_cached_data(cache_endpoint, payload, symbol)
        return payload
    finally:
        conn.close()


def _compute_rsi(closes: list[float], period: int = 14) -> float | None:
    """Compute a simple RSI value from close prices."""
    if len(closes) < period + 1:
        return None

    deltas = [closes[i] - closes[i - 1] for i in range(1, len(closes))]
    gains = [max(delta, 0.0) for delta in deltas]
    losses = [abs(min(delta, 0.0)) for delta in deltas]

    avg_gain = sum(gains[-period:]) / period
    avg_loss = sum(losses[-period:]) / period
    if avg_loss <= 1e-12:
        return 100.0

    rs = avg_gain / avg_loss
    return 100.0 - (100.0 / (1.0 + rs))


def _population_stddev(values: list[float]) -> float:
    """Return the population standard deviation with plain floats.

    The decision engine runs on every stock page. NumPy's ``std`` was the only
    reason the web path imported the numeric stack, so keep this small helper
    dependency-free. It matches ``numpy.std`` (``ddof=0``) for finite lists.
    """
    count = len(values)
    if not count:
        return 0.0
    mean = sum(values) / count
    return math.sqrt(sum((value - mean) ** 2 for value in values) / count)


def _pearson_correlation(left: list[float], right: list[float]) -> float:
    """Return Pearson's r for equal-length series, or NaN when undefined."""
    count = min(len(left), len(right))
    if count < 2:
        return math.nan
    left = left[:count]
    right = right[:count]
    left_mean = sum(left) / count
    right_mean = sum(right) / count
    left_ss = sum((value - left_mean) ** 2 for value in left)
    right_ss = sum((value - right_mean) ** 2 for value in right)
    if left_ss <= 1e-24 or right_ss <= 1e-24:
        return math.nan
    denominator = math.sqrt(left_ss * right_ss)
    if not math.isfinite(denominator):
        return math.nan
    covariance = sum(
        (left_value - left_mean) * (right_value - right_mean)
        for left_value, right_value in zip(left, right)
    )
    return covariance / denominator


def _normalize_batch_symbols(symbols: list[str]) -> list[str]:
    """Validate, normalize, and deduplicate ticker symbols from a batch body."""
    if not symbols:
        raise HTTPException(
            status_code=422, detail="At least one ticker symbol is required"
        )
    if len(symbols) > MAX_BATCH_SYMBOLS:
        raise HTTPException(
            status_code=422,
            detail=f"At most {MAX_BATCH_SYMBOLS} ticker symbols are allowed",
        )

    normalized = []
    seen = set()
    for index, symbol in enumerate(symbols):
        if not isinstance(symbol, str):
            raise HTTPException(
                status_code=400,
                detail=f"Ticker symbol at index {index} must be a string",
            )
        candidate = symbol.strip().upper()
        if not _SYMBOL_PATTERN.fullmatch(candidate):
            raise HTTPException(
                status_code=400,
                detail=f"Ticker symbol at index {index} is not valid",
            )
        if candidate not in seen:
            seen.add(candidate)
            normalized.append(candidate)
    return normalized


def _batch_fundamentals_response(symbols: list[str]) -> JSONResponse:
    """Build a fundamentals payload for a validated batch of ticker symbols.

    Warm cache entries are served directly. Cold symbols are looked up in one
    TimescaleDB query instead of opening a connection per ticker, then only the
    symbols still missing fall back to the single-symbol path (and yfinance).
    """
    symbols = _normalize_batch_symbols(symbols)
    cached_results = {}
    missing = []
    for symbol in symbols:
        cached = db.get_cached_data("fundamentals", symbol)
        if cached is not None:
            cached_results[symbol] = cached
        else:
            missing.append(symbol)

    bulk_rows = {}
    if missing:
        try:
            conn = db_timescale.get_conn()
            try:
                bulk_rows = db_timescale.fetch_latest_fundamentals_bulk(conn, missing)
            finally:
                conn.close()
        except Exception as exc:  # pylint: disable=broad-except
            logger.warning(
                "Batch fundamentals lookup failed, falling back per symbol: %s", exc
            )

    results = dict(cached_results)
    for symbol in missing:
        row = bulk_rows.get(symbol)
        if row is not None:
            try:
                payload = _fundamentals_payload_from_db_row(row, symbol)
                serialized = serialize_value(payload)
                db.set_cached_data("fundamentals", serialized, symbol)
                results[symbol] = serialized
                continue
            except Exception as exc:  # pylint: disable=broad-except
                logger.error("Batch fundamentals failed for %s: %s", symbol, exc)
                message = api_errors.client_message(exc)
                results[symbol] = {"error": message, "detail": message}
                continue

        try:
            results[symbol] = get_fundamentals_payload(symbol)
        except Exception as exc:  # pylint: disable=broad-except
            logger.error("Batch fundamentals failed for %s: %s", symbol, exc)
            message = api_errors.client_message(exc)
            results[symbol] = {"error": message, "detail": message}

    # Keep the response keyed in request order when cache hits and misses are
    # resolved on different paths. A fully cold batch already has that order.
    if cached_results:
        results = {symbol: results[symbol] for symbol in symbols if symbol in results}
    return JSONResponse(content=results)


def _batch_price_history_response(symbols: list[str]) -> JSONResponse:
    """Build a price-history payload for a validated batch of ticker symbols.

    Warm cache entries are served directly. Cold symbols are looked up in one
    TimescaleDB query instead of opening a connection per ticker, then only the
    symbols still missing fall back to the provider path.
    """
    symbols = _normalize_batch_symbols(symbols)
    cached_results = {}
    missing = []
    for symbol in symbols:
        cached = db.get_cached_data("price-history", symbol)
        if cached is not None:
            trimmed = normalize_price_history_payload(cached)
            if trimmed != cached:
                db.set_cached_data("price-history", trimmed, symbol)
            cached_results[symbol] = trimmed
        else:
            missing.append(symbol)

    bulk_rows = {}
    bulk_failed = False
    if missing:
        try:
            conn = db_timescale.get_conn()
            try:
                bulk_rows = db_timescale.fetch_price_history_bulk(
                    conn, missing, limit=PRICE_HISTORY_WINDOW
                )
            finally:
                conn.close()
        except Exception as exc:  # pylint: disable=broad-except
            bulk_failed = True
            logger.warning(
                "Batch price-history lookup failed, falling back per symbol: %s", exc
            )

    results = dict(cached_results)
    for symbol in missing:
        rows = bulk_rows.get(symbol) if not bulk_failed else None
        try:
            if rows:
                payload = normalize_price_history_payload(
                    {"data": serialize_value(rows)}
                )
                db.set_cached_data("price-history", payload, symbol)
                results[symbol] = payload
            elif bulk_failed:
                # The bulk query failed, so let the single-symbol path retry
                # the database before falling back to the provider.
                results[symbol] = get_price_history_payload(symbol)
            else:
                # The bulk query succeeded but has no rows for this symbol.
                results[symbol] = _price_history_from_provider(symbol)
        except Exception as exc:  # pylint: disable=broad-except
            logger.error("Batch price history failed for %s: %s", symbol, exc)
            message = api_errors.client_message(exc)
            results[symbol] = {"error": message, "detail": message}

    # Keep the response keyed in request order when cache hits and misses are
    # resolved on different paths. A fully cold batch already has that order.
    if cached_results:
        results = {symbol: results[symbol] for symbol in symbols if symbol in results}
    return JSONResponse(content=results)


def _batch_calendar_response(symbols: list[str]) -> JSONResponse:
    """Build a calendar payload for a validated batch of ticker symbols.

    Each symbol goes through the same cached path as the single-symbol route,
    but a provider failure only affects that symbol's entry.
    """
    symbols = _normalize_batch_symbols(symbols)
    results = {}
    for symbol in symbols:
        try:
            results[symbol] = with_cache("calendar", symbol, flow.get_calendar)
        except Exception as exc:  # pylint: disable=broad-except
            logger.error("Batch calendar failed for %s: %s", symbol, exc)
            message = api_errors.client_message(exc)
            results[symbol] = {"error": message, "detail": message}
    return JSONResponse(content=results)


def _parse_portfolio_tickers(portfolio: str, symbol: str) -> list[str]:
    """Parse comma-separated portfolio tickers and exclude current symbol."""
    api_errors.require_symbol_list(portfolio)
    values = [
        item.strip().upper() for item in (portfolio or "").split(",") if item.strip()
    ]
    unique = []
    for value in values:
        if value == symbol:
            continue
        if value in unique:
            continue
        unique.append(value)
    return unique[:12]


def _extract_close_series(payload) -> list[float]:
    """Extract close price series from price-history payload."""
    rows: list[dict[str, Any]] = []
    if isinstance(payload, dict):
        rows = payload.get("data") or []
    elif isinstance(payload, list):
        rows = payload

    closes = []
    for row in rows:
        if not isinstance(row, dict):
            continue
        close_value = _to_float(row.get("Close") or row.get("close"), default=0.0)
        if close_value > 0:
            closes.append(close_value)
    return closes


def _prefetch_portfolio_market_data(tickers: list[str]) -> None:
    """Warm the fundamentals and price-history caches for portfolio holdings.

    The decision engine needs both payloads for every holding. Resolving them
    one at a time opens a TimescaleDB connection per symbol and query, so a
    twelve-ticker portfolio can open two dozen connections for one request.
    Fetch each collection in a single bulk query on one connection instead,
    then store the results under the same cache keys the per-symbol helpers
    read. Missing or failed lookups stay uncached and fall back to the existing
    per-symbol path.
    """
    if not tickers or not db_timescale.is_configured():
        return

    missing_fundamentals = [
        ticker
        for ticker in tickers
        if db.get_cached_data("fundamentals", ticker) is None
    ]
    missing_price_history = [
        ticker
        for ticker in tickers
        if db.get_cached_data("price-history", ticker) is None
    ]
    if not missing_fundamentals and not missing_price_history:
        return

    try:
        conn = db_timescale.get_conn()
    except Exception as exc:  # pylint: disable=broad-except
        logger.warning(
            "Portfolio market-data prefetch failed, falling back per symbol: %s",
            exc,
        )
        return

    try:
        if missing_fundamentals:
            try:
                rows = db_timescale.fetch_latest_fundamentals_bulk(
                    conn, missing_fundamentals
                )
            except Exception as exc:  # pylint: disable=broad-except
                logger.warning(
                    "Portfolio fundamentals prefetch failed for %d symbols: %s",
                    len(missing_fundamentals),
                    exc,
                )
            else:
                for ticker in missing_fundamentals:
                    row = rows.get(ticker)
                    if row is None:
                        continue
                    try:
                        payload = serialize_value(
                            _fundamentals_payload_from_db_row(row, ticker)
                        )
                        db.set_cached_data("fundamentals", payload, ticker)
                    except Exception as exc:  # pylint: disable=broad-except
                        logger.warning(
                            "Portfolio fundamentals prefetch failed for %s: %s",
                            ticker,
                            exc,
                        )

        if missing_price_history:
            try:
                histories = db_timescale.fetch_price_history_bulk(
                    conn,
                    missing_price_history,
                    limit=PRICE_HISTORY_WINDOW,
                )
            except Exception as exc:  # pylint: disable=broad-except
                logger.warning(
                    "Portfolio price-history prefetch failed for %d symbols: %s",
                    len(missing_price_history),
                    exc,
                )
            else:
                for ticker, history_rows in histories.items():
                    if not history_rows:
                        continue
                    payload = normalize_price_history_payload(
                        {"data": serialize_value(history_rows)}
                    )
                    db.set_cached_data("price-history", payload, ticker)
    finally:
        conn.close()


def _decision_engine_cache_endpoint(portfolio_tickers: list[str]) -> str:
    """Return a stable cache endpoint for a decision-engine payload.

    The score depends on the set of holdings, not their order, so the sorted
    tickers form the endpoint. The row symbol stays the requested symbol, which
    keeps ``DELETE /api/cache/{symbol}`` effective for these derived entries.
    """
    if not portfolio_tickers:
        return "decision-engine"
    return "decision-engine:" + ",".join(portfolio_tickers)


def get_decision_engine_payload(
    symbol: str, portfolio_tickers: list[str] | None = None
):
    """Build deterministic investment decision payload with risk gating."""
    portfolio_tickers = sorted(portfolio_tickers or [])
    cache_endpoint = _decision_engine_cache_endpoint(portfolio_tickers)
    cached = db.get_cached_data(cache_endpoint, symbol)
    if cached is not None:
        return cached

    _prefetch_portfolio_market_data(portfolio_tickers)

    fundamentals = get_fundamentals_payload(symbol)
    price_payload = get_price_history_payload(symbol)

    closes = _extract_close_series(price_payload)

    latest_price = (
        closes[-1]
        if closes
        else _to_float(
            (fundamentals or {}).get("currentPrice")
            or (fundamentals or {}).get("current_price")
            or (fundamentals or {}).get("regularMarketPrice"),
            default=0.0,
        )
    )

    momentum_5 = 0.0
    momentum_20 = 0.0
    if len(closes) >= 6 and closes[-6] > 0:
        momentum_5 = ((closes[-1] - closes[-6]) / closes[-6]) * 100.0
    if len(closes) >= 21 and closes[-21] > 0:
        momentum_20 = ((closes[-1] - closes[-21]) / closes[-21]) * 100.0

    returns: list[float] = []
    if len(closes) >= 2:
        for idx in range(1, len(closes)):
            prev = closes[idx - 1]
            curr = closes[idx]
            if prev > 0:
                returns.append((curr - prev) / prev)

    annual_vol = 0.0
    if len(returns) >= 5:
        annual_vol = _population_stddev(returns) * math.sqrt(252.0)

    rsi = _compute_rsi(closes)

    pe_ratio = _to_float(
        (fundamentals or {}).get("trailingPE")
        or (fundamentals or {}).get("trailing_pe")
        or (fundamentals or {}).get("pe_ratio"),
        default=0.0,
    )
    dividend_yield = _to_float(
        (fundamentals or {}).get("dividendYield")
        or (fundamentals or {}).get("dividend_yield"),
        default=0.0,
    )
    return_on_equity = _to_float(
        (fundamentals or {}).get("returnOnEquity")
        or (fundamentals or {}).get("return_on_equity"),
        default=0.0,
    )

    momentum_score = max(-100.0, min(100.0, (momentum_20 * 3.2) + (momentum_5 * 1.4)))

    valuation_score = 0.0
    if pe_ratio > 0:
        if pe_ratio < 18:
            valuation_score = 55.0
        elif pe_ratio < 30:
            valuation_score = 20.0
        elif pe_ratio < 45:
            valuation_score = -10.0
        else:
            valuation_score = -45.0

    quality_score = max(-100.0, min(100.0, (return_on_equity - 0.12) * 500.0))
    income_score = max(-100.0, min(100.0, dividend_yield * 900.0))
    risk_score = max(-100.0, min(100.0, -annual_vol * 140.0))

    base_score = (
        momentum_score * 0.35
        + valuation_score * 0.25
        + quality_score * 0.20
        + income_score * 0.10
        + risk_score * 0.10
    )

    sector_penalty = 0.0
    corr_penalty = 0.0
    portfolio_notes: list[str] = []
    portfolio_data_complete = True

    if portfolio_tickers:
        target_sector = str(
            (fundamentals or {}).get("sector")
            or (fundamentals or {}).get("Sector")
            or ""
        )
        same_sector = 0
        max_abs_corr = 0.0

        base_returns = []
        if len(closes) >= 2:
            for idx in range(1, len(closes)):
                prev = closes[idx - 1]
                curr = closes[idx]
                if prev > 0:
                    base_returns.append((curr - prev) / prev)

        for holding in portfolio_tickers:
            try:
                h_fund = get_fundamentals_payload(holding)
                h_sector = str(
                    (h_fund or {}).get("sector") or (h_fund or {}).get("Sector") or ""
                )
                if (
                    target_sector
                    and h_sector
                    and h_sector.lower() == target_sector.lower()
                ):
                    same_sector += 1

                h_prices = _extract_close_series(get_price_history_payload(holding))
                h_returns = []
                if len(h_prices) >= 2:
                    for idx in range(1, len(h_prices)):
                        prev = h_prices[idx - 1]
                        curr = h_prices[idx]
                        if prev > 0:
                            h_returns.append((curr - prev) / prev)

                overlap = min(len(base_returns), len(h_returns), 30)
                if overlap >= 10:
                    base_slice = base_returns[-overlap:]
                    hold_slice = h_returns[-overlap:]
                    if (
                        _population_stddev(base_slice) > 1e-12
                        and _population_stddev(hold_slice) > 1e-12
                    ):
                        corr = _pearson_correlation(base_slice, hold_slice)
                        if not math.isnan(corr):
                            max_abs_corr = max(max_abs_corr, abs(corr))
            except Exception:  # nosec
                portfolio_data_complete = False
                continue

        if same_sector >= 2:
            sector_penalty = min(25.0, 8.0 * same_sector)
            portfolio_notes.append(
                f"Sector overlap detected with {same_sector} existing holdings."
            )

        if max_abs_corr >= 0.75:
            corr_penalty = min(25.0, (max_abs_corr - 0.75) * 100.0)
            portfolio_notes.append(
                f"High correlation to current holdings (max |rho|={max_abs_corr:.2f})."
            )

    weighted_score = base_score - sector_penalty - corr_penalty

    reason_codes: list[str] = []
    if momentum_score >= 25:
        reason_codes.append("MOMENTUM_POSITIVE")
    elif momentum_score <= -25:
        reason_codes.append("MOMENTUM_NEGATIVE")

    if valuation_score >= 30:
        reason_codes.append("VALUATION_ATTRACTIVE")
    elif valuation_score <= -20:
        reason_codes.append("VALUATION_STRETCHED")

    if quality_score >= 20:
        reason_codes.append("QUALITY_STRONG")
    elif quality_score <= -20:
        reason_codes.append("QUALITY_WEAK")

    if annual_vol >= 0.65:
        reason_codes.append("VOLATILITY_HIGH")

    risk_gates = {
        "weak_data": len(closes) < 40,
        "volatility_high": annual_vol >= 0.65,
        "valuation_stretched": pe_ratio >= 45,
        "rsi_overextended": bool(rsi is not None and (rsi >= 78 or rsi <= 22)),
    }

    confidence = 0.35
    if len(closes) >= 40:
        confidence += 0.20
    if pe_ratio > 0:
        confidence += 0.10
    if return_on_equity != 0:
        confidence += 0.10
    if abs(momentum_score) >= 25:
        confidence += 0.10
    if abs(weighted_score) >= 30:
        confidence += 0.10
    if risk_gates["volatility_high"]:
        confidence -= 0.10
    if risk_gates["weak_data"]:
        confidence -= 0.10
    if sector_penalty > 0 or corr_penalty > 0:
        confidence -= 0.08
    confidence = max(0.0, min(0.95, confidence))

    action = "WAIT"
    action_label = "WAIT"
    if not (risk_gates["weak_data"] or risk_gates["volatility_high"]):
        if weighted_score >= 25 and confidence >= 0.55:
            action = "CONSIDER_LONG"
            action_label = "CONSIDER LONG"
        elif weighted_score <= -25:
            action = "REDUCE_RISK"
            action_label = "REDUCE RISK"

    risk_notes: list[str] = []
    if risk_gates["weak_data"]:
        risk_notes.append("Limited price history; confidence reduced.")
    if risk_gates["volatility_high"]:
        risk_notes.append("Volatility is elevated; position sizing should be smaller.")
    if risk_gates["valuation_stretched"]:
        risk_notes.append("Valuation is stretched relative to baseline thresholds.")
    if risk_gates["rsi_overextended"]:
        risk_notes.append("RSI is near an extreme; pullback risk is higher.")
    risk_notes.extend(portfolio_notes)

    payload = {
        "symbol": symbol,
        "action": action,
        "action_label": action_label,
        "score": round(weighted_score, 2),
        "base_score": round(base_score, 2),
        "confidence": round(confidence, 2),
        "confidence_label": (
            "HIGH" if confidence >= 0.75 else "MEDIUM" if confidence >= 0.5 else "LOW"
        ),
        "risk_gates": risk_gates,
        "risk_notes": risk_notes,
        "reason_codes": reason_codes,
        "metrics": {
            "price": round(latest_price, 4),
            "momentum_5d_pct": round(momentum_5, 2),
            "momentum_20d_pct": round(momentum_20, 2),
            "annualized_volatility": round(annual_vol, 4),
            "rsi_14": round(rsi, 2) if rsi is not None else None,
            "pe_ratio": round(pe_ratio, 2) if pe_ratio else None,
            "dividend_yield": round(dividend_yield, 4) if dividend_yield else 0.0,
            "return_on_equity": (
                round(return_on_equity, 4) if return_on_equity else None
            ),
            "data_points": len(closes),
        },
        "component_scores": {
            "momentum": round(momentum_score, 2),
            "valuation": round(valuation_score, 2),
            "quality": round(quality_score, 2),
            "income": round(income_score, 2),
            "risk": round(risk_score, 2),
        },
        "portfolio_adjustments": {
            "tickers": portfolio_tickers,
            "sector_penalty": round(sector_penalty, 2),
            "correlation_penalty": round(corr_penalty, 2),
            "total_penalty": round(sector_penalty + corr_penalty, 2),
        },
    }

    # A failed holding lookup leaves a partial portfolio adjustment in the
    # payload. Do not pin that degraded result for the rest of the session.
    if portfolio_data_complete:
        db.set_cached_data(cache_endpoint, serialize_value(payload), symbol)
    return payload


# ============================================================================
# Data Endpoints
# ============================================================================

app.include_router(market_data_router)


# ── ML Prediction Endpoints ─────────────────────────────────────────────────
# Pure scikit-learn inference -- no LLM/Ollama calls at request time.

ML_HISTORY_LIMIT = 2000
ML_HISTORY_DAYS = 8 * 365

# Explore retrains a model per request; cache identical configurations in
# memory so repeated runs and preset toggles are instant. Bounded FIFO.
_ML_EXPLORE_CACHE: "collections.OrderedDict[str, dict]" = collections.OrderedDict()
_ML_EXPLORE_CACHE_MAX = 128


def _explore_cache_get(key: str):
    payload = _ML_EXPLORE_CACHE.get(key)
    if payload is None:
        return None
    _ML_EXPLORE_CACHE.move_to_end(key)
    return payload


def _explore_cache_put(key: str, payload: dict):
    _ML_EXPLORE_CACHE[key] = payload
    _ML_EXPLORE_CACHE.move_to_end(key)
    while len(_ML_EXPLORE_CACHE) > _ML_EXPLORE_CACHE_MAX:
        _ML_EXPLORE_CACHE.popitem(last=False)


def get_ml_price_history_payload(symbol: str):
    """Fetch a long price-history window for ML (unlike the 121-day UI trim).

    Prefers stored TimescaleDB rows, then falls back to yfinance with a long
    period so backtests and feature vectors have enough context. Cached under
    the ``ml-price-history`` endpoint key.
    """
    cached = db.get_cached_data("ml-price-history", symbol)
    if cached is not None:
        return cached

    payload = None
    try:
        conn = db_timescale.get_conn()
        try:
            db_rows = db_timescale.fetch_price_history(
                conn, symbol, limit=ML_HISTORY_LIMIT, since_days=ML_HISTORY_DAYS
            )
        finally:
            conn.close()
        if db_rows:
            payload = serialize_value({"data": db_rows})
    except Exception as exc:  # pylint: disable=broad-except
        logger.warning("ML DB price-history lookup failed for %s: %s", symbol, str(exc))

    if payload is None:
        try:
            import yfinance as yf

            ticker = yf.Ticker(symbol)
            history = ticker.history(period="5y")
            payload = serialize_value(json.loads(history.to_json(orient="table")))
        except Exception as exc:  # pylint: disable=broad-except
            mapped = flow.market_data_error_for(exc)
            if mapped is not None:
                stale = db.get_stale_cached_data("ml-price-history", symbol)
                if stale is not None:
                    logger.warning(
                        "Serving stale ML price history for %s after market data "
                        "failure",
                        symbol,
                    )
                    return stale
                fallback_rows = market_data_fallback.fetch_price_history(
                    symbol, max_rows=ML_HISTORY_LIMIT
                )
                if fallback_rows:
                    logger.warning(
                        "Serving fallback ML price history for %s after market data "
                        "failure",
                        symbol,
                    )
                    payload = serialize_value({"data": fallback_rows})
                    db.set_cached_data("ml-price-history", payload, symbol)
                    return payload
                raise mapped from exc
            logger.warning("ML yfinance history failed for %s: %s", symbol, str(exc))
            return None

    if payload is not None:
        db.set_cached_data("ml-price-history", payload, symbol)
    return payload


def _prefetch_ml_price_history(tickers: list[str]) -> None:
    """Warm the long ML price-history cache for a batch in one query.

    ``/api/batch/predict`` predicts each symbol independently. Without this
    prefetch every cold symbol opens its own TimescaleDB connection and runs
    its own history query, so a 500-symbol batch can open 500 connections for
    one request. Fetch all missing tickers with one bulk query and store the
    rows under the same cache key the per-symbol helper reads. Symbols the
    bulk query cannot resolve keep the existing per-symbol fallback.
    """
    if not tickers or not db_timescale.is_configured():
        return

    missing = [
        ticker
        for ticker in tickers
        if db.get_cached_data("ml-price-history", ticker) is None
    ]
    if not missing:
        return

    try:
        conn = db_timescale.get_conn()
        try:
            histories = db_timescale.fetch_price_history_bulk(
                conn, missing, limit=ML_HISTORY_LIMIT
            )
        finally:
            conn.close()
    except Exception as exc:  # pylint: disable=broad-except
        logger.warning(
            "Batch ML price-history lookup failed, falling back per symbol: %s",
            exc,
        )
        return

    for ticker, rows in histories.items():
        if not rows:
            continue
        payload = serialize_value({"data": rows})
        db.set_cached_data("ml-price-history", payload, ticker)


def _ml_price_frame(symbol: str):
    """Return an ML-ready OHLCV DataFrame for a symbol or raise HTTPException."""
    payload = get_ml_price_history_payload(symbol)
    frame = ml.dataset.payload_to_frame(payload)
    if frame is None or len(frame) < ml.config.MIN_HISTORY:
        raise HTTPException(
            status_code=422,
            detail=f"Insufficient history for {symbol}; need at least "
            f"{ml.config.MIN_HISTORY} rows",
        )
    return frame


def _require_predictor():
    try:
        return ml.model.Predictor.load()
    except FileNotFoundError as exc:  # pylint: disable=broad-except
        raise HTTPException(
            status_code=503,
            detail="ML model not trained yet. Run `python -m ml train`.",
        ) from exc


# ── Machine Learning Endpoints ──────────────────────────────────────────────

app.include_router(ml_router)


# ── Screener Endpoints ─────────────────────────────────────────────────────

app.include_router(screener_router)


# ============================================================================
# Cache Management Endpoints
# ============================================================================

app.include_router(cache_router)


# ── AI Analysis Endpoints ──────────────────────────────────────────────────

app.include_router(ai_router)

# ── Trading Strategy and Decision Engine Endpoints ──────────────────────────

app.include_router(strategy_router)


# ── Fundamental Screener and Database Endpoints ─────────────────────────────

app.include_router(database_router)


# ── Batch and Export Endpoints ──────────────────────────────────────────────

app.include_router(batch_export_router)

# Portfolio, watchlist, and dividend lists. The browser still keeps a local
# copy and sends it here when the page saves.
app.include_router(holdings_router)


if __name__ == "__main__":
    import uvicorn

    uvicorn.run(
        app,
        host=os.environ.get("HOST", "127.0.0.1"),
        port=int(os.environ.get("PORT", "8000")),
    )
