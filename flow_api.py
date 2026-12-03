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
from typing import Annotated, Any

import numpy as np
import pandas as pd
import pybreaker
import yfinance as yf
from fastapi import (
    Depends,
    FastAPI,
    HTTPException,
    Query,
    Request,
    WebSocket,
    WebSocketDisconnect,
)
from fastapi.middleware.cors import CORSMiddleware
from fastapi.middleware.gzip import GZipMiddleware
from fastapi.responses import JSONResponse, PlainTextResponse, StreamingResponse
from pydantic import BaseModel, field_validator
from slowapi import Limiter, _rate_limit_exceeded_handler
from slowapi.errors import RateLimitExceeded
from slowapi.util import get_remote_address
from starlette.exceptions import HTTPException as StarletteHTTPException
from starlette.routing import Match

import db
import db_timescale
import flow
import llm_backends
import market_data_fallback
import ml
import runtime_env
from request_metrics import PROMETHEUS_CONTENT_TYPE, REQUEST_METRICS

limiter = Limiter(key_func=get_remote_address)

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
    if isinstance(obj, (float, np.floating)):
        # Handle NaN and Infinity
        if pd.isna(obj):
            return None
        if np.isinf(obj):
            return "Infinity" if obj > 0 else "-Infinity"
        return float(obj)  # Convert numpy floats to Python float
    if isinstance(obj, (int, np.integer)):
        return int(obj)  # Convert numpy ints to Python int
    if hasattr(obj, "isoformat"):  # pandas Timestamp, datetime-like
        return obj.isoformat()
    if isinstance(obj, (pd.Timestamp, pd.Timedelta)):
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


# Initialize FastAPI app
app = FastAPI(
    title="OOBIR Stock Analysis API",
    description="REST API for stock analysis and AI recommendations",
    version="1.0.0",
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
MONEY_FLOW_PERIODS = ("day", "week", "month", "3month", "6month", "year")
MONEY_FLOW_DIRECTIONS = ("in", "out")
_SYMBOL_PATTERN = re.compile(r"^[A-Z0-9^][A-Z0-9.\-=^]{0,14}$")

API_KEYS = runtime_env.resolve_api_keys()


@app.middleware("http")
async def add_correlation_id(request: Request, call_next):
    """Add correlation ID to each request for tracing."""
    correlation_id = request.headers.get("X-Correlation-ID", str(uuid.uuid4()))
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


@app.middleware("http")
async def require_api_key_middleware(request: Request, call_next):
    """Enforce API key authentication on all non-health API endpoints and /metrics."""
    path = request.url.path
    protected = (
        path.startswith("/api/")
        and not path.startswith("/api/health")
        and not path.startswith("/api/cache")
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
    for candidate in request.app.routes:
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


class ExploreParams(BaseModel):
    model_name: str = "hist_gbm"
    horizon: int = 5
    margin: float = 0.0
    feature_groups: str = ""
    folds: int = 3
    max_train: int = 200

    @field_validator("model_name")
    @classmethod
    def validate_model_name(cls, v):
        valid = ("hist_gbm", "random_forest", "extra_trees", "logistic")
        if v not in valid:
            raise HTTPException(
                status_code=422, detail=f"model_name must be one of {valid}"
            )
        return v

    @field_validator("horizon")
    @classmethod
    def validate_horizon(cls, v):
        if not 1 <= v <= 60:
            raise HTTPException(
                status_code=422, detail="horizon must be between 1 and 60"
            )
        return v

    @field_validator("margin")
    @classmethod
    def validate_margin(cls, v):
        if not 0.0 <= v <= 0.10:
            raise HTTPException(
                status_code=422, detail="margin must be between 0.0 and 0.10"
            )
        return v

    @field_validator("folds")
    @classmethod
    def validate_folds(cls, v):
        if not 2 <= v <= 10:
            raise HTTPException(
                status_code=422, detail="folds must be between 2 and 10"
            )
        return v

    @field_validator("max_train")
    @classmethod
    def validate_max_train(cls, v):
        if not 60 <= v <= 2000:
            raise HTTPException(
                status_code=422, detail="max_train must be between 60 and 2000"
            )
        return v


# System/Cache Endpoints
@app.get("/api/health")
def health_endpoint():
    """Health check endpoint."""
    return {
        "status": "ok",
        "service": "OOBIR Stock Analysis API",
        **_ai_health_payload(),
    }


@app.get("/api/cache-info")
def cache_info():
    """Get cache information."""
    return db.get_cache_stats()


@app.post("/api/cache-flush")
def flush_cache(endpoint: str | None = None, symbol: str | None = None):
    """
    Clear cache entries.

    Query Parameters:
        endpoint: Optional endpoint name to clear (e.g., 'price-history')
        symbol: Optional stock symbol to clear (e.g., 'AAPL')

    If both are omitted, entire cache is cleared.
    """
    count = db.clear_cache(endpoint=endpoint, symbol=symbol)
    return {"cleared": count, "message": f"Cleared {count} cache entries"}


@app.get("/")
def root():
    """API root endpoint."""
    return {
        "message": "OOBIR Stock Analysis API",
        "docs": "/docs",
        "redoc": "/redoc",
        "ollama_host": OLLAMA_HOST,
    }


@app.get("/health")
def health_check():
    """Basic health check endpoint."""
    logger.info("Health check requested")
    return {
        "status": "healthy",
        "service": "oobir-api",
        "ollama_configured": OLLAMA_HOST,
        **_ai_health_payload(),
    }


@app.get("/health/ollama")
def health_check_ollama():
    """Health check endpoint that tests Ollama connectivity."""
    logger.info("Ollama health check requested")
    try:
        import requests  # pylint: disable=import-outside-toplevel

        response = requests.get(f"{OLLAMA_HOST}/api/tags", timeout=5)
        if response.status_code == 200:
            logger.info("Ollama health check: OK")
            return {
                "status": "healthy",
                "ollama_host": OLLAMA_HOST,
                "ollama_reachable": True,
                "ollama_response_code": 200,
            }
        logger.warning("Ollama returned non-200: %s", response.status_code)
        return JSONResponse(
            status_code=503,
            content={
                "status": "degraded",
                "ollama_host": OLLAMA_HOST,
                "ollama_reachable": True,
                "ollama_response_code": response.status_code,
                "error": "Ollama returned unexpected status code",
            },
        )
    except requests.exceptions.Timeout:  # pylint: disable=broad-except
        logger.error("Ollama health check timeout: %s", OLLAMA_HOST)
        return JSONResponse(
            status_code=503,
            content={
                "status": "unhealthy",
                "ollama_host": OLLAMA_HOST,
                "ollama_reachable": False,
                "error": "Timeout connecting to Ollama",
            },
        )
    except requests.exceptions.ConnectionError as exc:
        logger.error("Ollama health check connection error: %s", str(exc))
        return JSONResponse(
            status_code=503,
            content={
                "status": "unhealthy",
                "ollama_host": OLLAMA_HOST,
                "ollama_reachable": False,
                "error": f"Cannot connect to Ollama: {exc!s}",
            },
        )
    except Exception as exc:  # pylint: disable=broad-except
        logger.error("Ollama health check failed: %s", str(exc))
        return JSONResponse(
            status_code=503,
            content={
                "status": "unhealthy",
                "ollama_host": OLLAMA_HOST,
                "error": str(exc),
            },
        )


@app.get("/health/deps")
def health_check_deps(request: Request):
    """
    Detailed health check for all dependencies.

    Returns status of:
    - yfinance (Yahoo Finance API)
    - TimescaleDB (PostgreSQL), only when configured
    - Ollama (LLM service)
    - SQLite cache
    """
    deps: dict[str, Any] = {}
    all_healthy = True

    ai_enabled = llm_backends.ai_enabled()
    ai_backend = _ai_backend_label()
    if not ai_enabled:
        ollama_status = "disabled"
        ollama_required = False
    else:
        ollama_status = _ollama_probe_status(timeout=5)
        ollama_required = ai_backend == "ollama"
        if ollama_required and ollama_status != "healthy":
            all_healthy = False
    deps["ollama"] = {"status": ollama_status, "host": OLLAMA_HOST}

    cache_health = db.check_cache_health()
    deps["cache"] = cache_health
    if cache_health["status"] != "ok":
        all_healthy = False

    timescale_health = db_timescale.check_health()
    deps["timescale"] = timescale_health
    if timescale_health["status"] == "degraded":
        all_healthy = False

    yfinance_status = "healthy"
    try:
        test_ticker = yf.Ticker("AAPL")
        _ = test_ticker.fast_info
        deps["yfinance"] = {"status": yfinance_status}
    except Exception:
        yfinance_status = "degraded"
        deps["yfinance"] = {
            "status": yfinance_status,
            "note": "May still work but Yahoo Finance is slow/unavailable",
        }

    status_code = 200 if all_healthy else 503
    return JSONResponse(
        status_code=status_code,
        content={
            "status": "healthy" if all_healthy else "degraded",
            "ai_enabled": ai_enabled,
            "ai_backend": ai_backend,
            "dependencies": deps,
        },
    )


@app.get("/metrics")
def metrics_endpoint() -> PlainTextResponse:
    """Expose in-process request metrics in Prometheus text format."""
    return PlainTextResponse(
        REQUEST_METRICS.render(), media_type=PROMETHEUS_CONTENT_TYPE
    )


def _call_flow(flow_function, *args, **kwargs):
    """Call a flow helper and let genuine yfinance failures propagate."""
    with flow.raise_market_data_errors():
        return flow_function(*args, **kwargs)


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
    """Convert to float with fallback."""
    try:
        if value is None:
            return default
        return float(value)
    except (TypeError, ValueError):
        return default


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

        serialized = serialize_value(payload)
        db.set_cached_data("fundamentals", serialized, symbol)
        return serialized

    result = with_cache("fundamentals", symbol, flow.get_fundamentals)
    if isinstance(result, str):
        result = json.loads(result)
    return result


def get_related_stocks_payload(symbol: str, limit: int, exclude: str):
    """Return related stocks payload used by both standalone and snapshot endpoints."""
    excluded = {value.strip().upper() for value in exclude.split(",") if value.strip()}
    excluded.add(symbol)

    conn = db_timescale.get_conn()
    try:
        base_row = db_timescale.fetch_latest_fundamentals(conn, symbol)
        base_payload = _extract_fundamentals_payload(base_row, symbol)
        base_features = _feature_vector(base_payload)

        # If base ticker lacks fundamentals, fallback to flow data.
        if base_features["price"] <= 0:
            raw = _call_flow(flow.get_fundamentals, symbol)
            parsed = json.loads(raw) if isinstance(raw, str) else (raw or {})
            base_payload = parsed if isinstance(parsed, dict) else {"symbol": symbol}
            base_features = _feature_vector(base_payload)

        candidate_tickers = [
            ticker.upper() for ticker in db_timescale.list_fundamental_tickers(conn)
        ]
        candidate_rows = db_timescale.fetch_latest_fundamentals_bulk(
            conn,
            candidate_tickers,
        )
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
        return {"symbol": symbol, "related": result}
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


def _normalize_batch_symbols(symbols: list[str]) -> list[str]:
    """Validate and normalize ticker symbols from a batch request body."""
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
    for index, symbol in enumerate(symbols):
        if not isinstance(symbol, str):
            raise HTTPException(
                status_code=422,
                detail=f"Ticker symbol at index {index} must be a string",
            )
        candidate = symbol.strip().upper()
        if not _SYMBOL_PATTERN.fullmatch(candidate):
            raise HTTPException(
                status_code=422,
                detail=f"Ticker symbol at index {index} is not valid",
            )
        normalized.append(candidate)
    return normalized


def _parse_portfolio_tickers(portfolio: str, symbol: str) -> list[str]:
    """Parse comma-separated portfolio tickers and exclude current symbol."""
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


def get_decision_engine_payload(
    symbol: str, portfolio_tickers: list[str] | None = None
):
    """Build deterministic investment decision payload with risk gating."""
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
        annual_vol = float(np.std(returns) * np.sqrt(252.0))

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

    portfolio_tickers = portfolio_tickers or []
    sector_penalty = 0.0
    corr_penalty = 0.0
    portfolio_notes: list[str] = []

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
                    base_slice = np.array(base_returns[-overlap:])
                    hold_slice = np.array(h_returns[-overlap:])
                    if np.std(base_slice) > 1e-12 and np.std(hold_slice) > 1e-12:
                        corr = float(np.corrcoef(base_slice, hold_slice)[0, 1])
                        if not np.isnan(corr):
                            max_abs_corr = max(max_abs_corr, abs(corr))
            except Exception:  # nosec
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

    return {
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


# ============================================================================
# Data Endpoints
# ============================================================================


@app.get("/api/fundamentals/{symbol}")
def get_fundamentals(symbol: str):
    """Get fundamentals for a given stock symbol."""
    symbol = symbol.upper()
    logger.info("Fetching fundamentals for %s", symbol)
    try:
        result = get_fundamentals_payload(symbol)
        return JSONResponse(content=result)
    except flow.MarketDataError:
        raise
    except Exception as exc:  # pylint: disable=broad-except
        logger.error("Error fetching fundamentals for %s: %s", symbol, str(exc))
        raise HTTPException(status_code=500, detail=str(exc)) from exc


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
                raise mapped from exc
            logger.warning("ML yfinance history failed for %s: %s", symbol, str(exc))
            return None

    if payload is not None:
        db.set_cached_data("ml-price-history", payload, symbol)
    return payload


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


@app.get("/api/ml/options")
def ml_options():
    """Return selectable model families, feature groups, and default knobs."""
    return JSONResponse(
        content={
            "models": ml.explore.available_models(),
            "feature_groups": ml.explore.available_feature_groups(),
            "defaults": ml.explore.default_knobs(),
            "bounds": {
                "horizon": [ml.explore.HORIZON_MIN, ml.explore.HORIZON_MAX],
                "margin": [ml.explore.MARGIN_MIN, ml.explore.MARGIN_MAX],
                "folds": [ml.explore.FOLDS_MIN, ml.explore.FOLDS_MAX],
                "max_train": [ml.explore.MAX_TRAIN_MIN, ml.explore.MAX_TRAIN_MAX],
            },
        }
    )


@app.get("/api/predict/{symbol}")
def predict_symbol(symbol: str, horizon: int | None = None):
    """Return a trained ML directional prediction for a symbol."""
    symbol = symbol.upper()
    logger.info("ML predict requested for %s", symbol)
    try:
        frame = _ml_price_frame(symbol)
        predictor = _require_predictor()
        vector, _ = ml.features.make_feature_vector(frame)
        probs = predictor.predict_proba(vector)
        direction = predictor.predict_direction(vector)
        low = {k.lower(): v for k, v in probs.items()}
        resolved_horizon = horizon if horizon is not None else ml.config.HORIZON_DAYS
        return JSONResponse(
            content={
                "symbol": symbol,
                "direction": direction,
                "probability": round(max(probs.values()), 4),
                "prob_up": round(low.get("up", 0.0), 4),
                "prob_flat": round(low.get("flat", 0.0), 4),
                "prob_down": round(low.get("down", 0.0), 4),
                "horizon_days": resolved_horizon,
                "confidence": predictor.confidence(
                    low.get("up", 0.0), low.get("down", 0.0), low.get("flat", 0.0)
                ),
                "model_version": predictor.version,
                "trained_on": predictor.trained_on,
            }
        )
    except HTTPException:
        raise
    except flow.MarketDataError:
        raise
    except Exception as exc:  # pylint: disable=broad-except
        logger.error("ML predict error for %s: %s", symbol, str(exc))
        raise HTTPException(status_code=500, detail=str(exc)) from exc


@app.get("/api/predict/{symbol}/backtest")
def predict_backtest(symbol: str, horizon: int | None = None):
    """Run a walk-forward backtest for a single symbol and report metrics.

    Backtests refit several models and are comparatively expensive, so results
    are cached per (symbol, horizon) under the ``ml-backtest`` endpoint key.
    """
    symbol = symbol.upper()
    resolved = horizon if horizon is not None else ml.config.HORIZON_DAYS
    cache_key = f"{symbol}:{resolved}"
    cached = db.get_cached_data("ml-backtest", cache_key)
    if cached is not None:
        return JSONResponse(content=cached)

    logger.info("ML backtest requested for %s (horizon=%s)", symbol, resolved)
    try:
        frame = _ml_price_frame(symbol)
        df = ml.labels.build_labelled_frame(frame, horizon)
        metrics = ml.backtest.run_backtest(df, horizon=horizon)
        metrics["symbol"] = symbol
        try:
            db.set_cached_data("ml-backtest", metrics, cache_key)
        except Exception as exc:  # pylint: disable=broad-except
            logger.warning("Failed to cache ML backtest for %s: %s", symbol, exc)
        return JSONResponse(content=metrics)
    except HTTPException:
        raise
    except flow.MarketDataError:
        raise
    except ml.limits.HeavyJobBusy as exc:
        raise HTTPException(status_code=429, detail=str(exc)) from exc
    except Exception as exc:  # pylint: disable=broad-except
        logger.error("ML backtest error for %s: %s", symbol, str(exc))
        raise HTTPException(status_code=500, detail=str(exc)) from exc


@app.get("/api/predict/{symbol}/explore")
def predict_explore(symbol: str, params: Annotated[ExploreParams, Depends()]):
    """Run an interactive model-lab experiment for a symbol from UI knobs.

    Trains a fresh model for the requested configuration and returns the live
    prediction, per-model feature drivers, class balance, and a walk-forward
    backtest -- all pure scikit-learn.
    """
    model_name = params.model_name
    horizon = params.horizon
    margin = params.margin
    feature_groups = params.feature_groups
    folds = params.folds
    max_train = params.max_train
    symbol = symbol.upper()
    logger.info(
        "ML explore for %s (model=%s horizon=%s margin=%s groups=%s)",
        symbol,
        model_name,
        horizon,
        margin,
        feature_groups or "all",
    )
    cache_key = "|".join(
        [
            symbol,
            str(model_name),
            str(horizon),
            str(margin),
            str(feature_groups),
            str(folds),
            str(max_train),
        ]
    )
    cached = _explore_cache_get(cache_key)
    if cached is not None:
        return JSONResponse(content=cached)
    try:
        payload = get_ml_price_history_payload(symbol)
        frame = ml.dataset.payload_to_frame(payload)
        if frame is None or len(frame) < ml.config.MIN_HISTORY:
            raise HTTPException(
                status_code=422,
                detail=f"Insufficient history for {symbol}; need at least "
                f"{ml.config.MIN_HISTORY} rows",
            )
        knobs = {
            "model_name": model_name,
            "horizon": horizon,
            "margin": margin,
            "feature_groups": [g for g in feature_groups.split(",") if g],
            "folds": folds,
            "max_train": max_train,
        }
        result = ml.explore.explore(frame, knobs)
        result["symbol"] = symbol
        result["cached"] = False
        _explore_cache_put(cache_key, result)
        return JSONResponse(content=result)
    except HTTPException:
        raise
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    except ml.limits.HeavyJobBusy as exc:
        raise HTTPException(status_code=429, detail=str(exc)) from exc
    except Exception as exc:  # pylint: disable=broad-except
        logger.error("ML explore error for %s: %s", symbol, str(exc))
        raise HTTPException(status_code=500, detail=str(exc)) from exc


@app.get("/api/predict/{symbol}/features")
def predict_features(symbol: str, top_n: int = 5):
    """Return the top model feature contributions for a symbol."""
    symbol = symbol.upper()
    logger.info("ML features requested for %s", symbol)
    try:
        _ml_price_frame(symbol)
        predictor = _require_predictor()
        return JSONResponse(
            content={
                "symbol": symbol,
                "features": ml.model.Predictor.feature_importance(predictor, top_n),
                "model_version": predictor.version,
            }
        )
    except HTTPException:
        raise
    except flow.MarketDataError:
        raise
    except Exception as exc:  # pylint: disable=broad-except
        logger.error("ML features error for %s: %s", symbol, str(exc))
        raise HTTPException(status_code=500, detail=str(exc)) from exc


@app.get("/api/price-history/{symbol}")
def get_price_history(symbol: str, start: str | None = None, end: str | None = None):
    """Get historical price data for a given stock symbol."""
    symbol = symbol.upper()
    logger.info("Fetching price history for %s (start=%s, end=%s)", symbol, start, end)
    try:
        result = get_price_history_payload(symbol)
        if start or end:
            data = result.get("data") or result
            if isinstance(data, list):
                if start:
                    data = [r for r in data if r.get("Date", "")[:10] >= start]
                if end:
                    data = [r for r in data if r.get("Date", "")[:10] <= end]
            result = {"data": data} if "data" in result else data
        return JSONResponse(content=result)
    except flow.MarketDataError:
        raise
    except Exception as exc:  # pylint: disable=broad-except
        logger.error("Error fetching price history for %s: %s", symbol, str(exc))
        raise HTTPException(status_code=500, detail=str(exc)) from exc


@app.get("/api/analyst-targets/{symbol}")
def get_analyst_targets(symbol: str):
    """Get analyst price targets for a given stock symbol."""
    logger.info("Fetching analyst targets for %s", symbol)
    try:
        result = with_cache("analyst-targets", symbol, flow.get_analyst_price_targets)
        return JSONResponse(content=result)
    except flow.MarketDataError:
        raise
    except Exception as exc:  # pylint: disable=broad-except
        logger.error("Error fetching analyst targets for %s: %s", symbol, str(exc))
        raise HTTPException(status_code=500, detail=str(exc)) from exc


@app.get("/api/calendar/{symbol}")
def get_calendar(symbol: str):
    """Get earnings calendar for a given stock symbol."""
    logger.info("Fetching calendar for %s", symbol)
    try:
        result = with_cache("calendar", symbol, flow.get_calendar)
        return JSONResponse(content=result)
    except flow.MarketDataError:
        raise
    except Exception as exc:  # pylint: disable=broad-except
        logger.error("Error fetching calendar for %s: %s", symbol, str(exc))
        raise HTTPException(status_code=500, detail=str(exc)) from exc


@app.get("/api/balance-sheet/{symbol}")
def get_balance_sheet(symbol: str):
    """Get balance sheet data for a given stock symbol."""
    logger.info("Fetching balance sheet for %s", symbol)
    try:
        result = with_cache("balance-sheet", symbol, flow.get_balance_sheet)
        return JSONResponse(content=result)
    except flow.MarketDataError:
        raise
    except Exception as exc:  # pylint: disable=broad-except
        logger.error("Error fetching balance sheet for %s: %s", symbol, str(exc))
        raise HTTPException(status_code=500, detail=str(exc)) from exc


@app.get("/api/income-stmt/{symbol}")
def get_income_stmt(symbol: str):
    """Get quarterly income statement for a given stock symbol."""
    logger.info("Fetching income statement for %s", symbol)
    try:
        result = with_cache("income-stmt", symbol, flow.get_quarterly_income_stmt)
        return JSONResponse(content=result)
    except flow.MarketDataError:
        raise
    except Exception as exc:  # pylint: disable=broad-except
        logger.error("Error fetching income statement for %s: %s", symbol, str(exc))
        raise HTTPException(status_code=500, detail=str(exc)) from exc


@app.get("/api/news/{symbol}")
def get_news(symbol: str):
    """Get news for a given stock symbol."""
    logger.info("Fetching news for %s", symbol)
    try:
        result = with_cache("news", symbol, flow.get_news)
        return JSONResponse(content=result)
    except flow.MarketDataError:
        raise
    except Exception as exc:  # pylint: disable=broad-except
        logger.error("Error fetching news for %s: %s", symbol, str(exc))
        raise HTTPException(status_code=500, detail=str(exc)) from exc


@app.get("/api/option-chain/{symbol}")
def get_option_chain(symbol: str):
    """Get option chain for a stock."""
    logger.info("Fetching option chain for %s", symbol)
    try:
        result = with_cache("option-chain", symbol, flow.get_option_chain)
        result = serialize_value(result)
        return JSONResponse(content=result)
    except flow.MarketDataError:
        raise
    except Exception as exc:  # pylint: disable=broad-except
        logger.error("Error fetching option chain for %s: %s", symbol, str(exc))
        raise HTTPException(status_code=500, detail=str(exc)) from exc


@app.get("/api/recommendations/{symbol}")
def get_recommendations(symbol: str):
    """Get analyst recommendations summary (strong buy/buy/hold/sell/strong sell by period)."""
    symbol = symbol.upper()
    logger.info("Fetching recommendations for %s", symbol)
    try:
        result = with_cache("recommendations", symbol, flow.get_recommendations)
        if result is None:
            raise HTTPException(status_code=404, detail="Recommendations not found")
        return JSONResponse(content=serialize_value(result))
    except HTTPException:
        raise
    except flow.MarketDataError:
        raise
    except Exception as exc:  # pylint: disable=broad-except
        logger.error("Error fetching recommendations for %s: %s", symbol, str(exc))
        raise HTTPException(status_code=500, detail=str(exc)) from exc


@app.get("/api/institutional-holders/{symbol}")
def get_institutional_holders(symbol: str):
    """Get top institutional shareholders for a stock."""
    symbol = symbol.upper()
    logger.info("Fetching institutional holders for %s", symbol)
    try:
        result = with_cache(
            "institutional-holders", symbol, flow.get_institutional_holders
        )
        if result is None:
            raise HTTPException(
                status_code=404, detail="Institutional holders not found"
            )
        return JSONResponse(content=serialize_value(result))
    except HTTPException:
        raise
    except flow.MarketDataError:
        raise
    except Exception as exc:  # pylint: disable=broad-except
        logger.error(
            "Error fetching institutional holders for %s: %s", symbol, str(exc)
        )
        raise HTTPException(status_code=500, detail=str(exc)) from exc


@app.get("/api/insider-transactions/{symbol}")
def get_insider_transactions(symbol: str):
    """Get recent insider transactions for a stock."""
    symbol = symbol.upper()
    logger.info("Fetching insider transactions for %s", symbol)
    try:
        result = with_cache(
            "insider-transactions", symbol, flow.get_insider_transactions
        )
        if result is None:
            raise HTTPException(
                status_code=404, detail="Insider transactions not found"
            )
        return JSONResponse(content=serialize_value(result))
    except HTTPException:
        raise
    except flow.MarketDataError:
        raise
    except Exception as exc:  # pylint: disable=broad-except
        logger.error("Error fetching insider transactions for %s: %s", symbol, str(exc))
        raise HTTPException(status_code=500, detail=str(exc)) from exc


@app.get("/api/analyst-upgrades/{symbol}")
def get_analyst_upgrades(symbol: str):
    """Get recent analyst upgrades, downgrades, and price target changes."""
    symbol = symbol.upper()
    logger.info("Fetching analyst upgrades/downgrades for %s", symbol)
    try:
        result = with_cache(
            "analyst-upgrades", symbol, flow.get_analyst_upgrades_downgrades
        )
        if result is None:
            raise HTTPException(status_code=404, detail="Analyst upgrades not found")
        return JSONResponse(content=serialize_value(result))
    except HTTPException:
        raise
    except flow.MarketDataError:
        raise
    except Exception as exc:  # pylint: disable=broad-except
        logger.error("Error fetching analyst upgrades for %s: %s", symbol, str(exc))
        raise HTTPException(status_code=500, detail=str(exc)) from exc


@app.get("/api/related-stocks/{symbol}")
def get_related_stocks(
    symbol: str,
    limit: int = Query(default=3, ge=1, le=10),
    exclude: str = "",
):
    """Get a small set of related stocks for exploration without loops.

    Relatedness is based on price level, recent % move, volume profile,
    and dividend profile similarity.
    """
    symbol = symbol.upper()
    logger.info("Fetching related stocks for %s", symbol)
    try:
        result = get_related_stocks_payload(symbol, limit, exclude)
        return JSONResponse(content=result)
    except flow.MarketDataError:
        raise
    except Exception as exc:  # pylint: disable=broad-except
        logger.error("Error fetching related stocks for %s: %s", symbol, str(exc))
        raise HTTPException(status_code=500, detail=str(exc)) from exc


@app.get("/api/stock-snapshot/{symbol}")
def get_stock_snapshot(
    symbol: str,
    related_limit: int = Query(default=3, ge=1, le=10),
    exclude: str = "",
    portfolio: str = "",
):
    """Return a single payload for initial stock page rendering."""
    symbol = symbol.upper()
    logger.info("Fetching stock snapshot for %s", symbol)
    portfolio_tickers = _parse_portfolio_tickers(portfolio, symbol)

    snapshot: dict[str, Any] = {
        "symbol": symbol,
        "fundamentals": None,
        "price_history": None,
        "news": None,
        "analyst_targets": None,
        "calendar": None,
        "option_chain": None,
        "related_stocks": None,
        "decision_engine": None,
        "section_errors": {},
    }

    section_getters = {
        "fundamentals": lambda: get_fundamentals_payload(symbol),
        "price_history": lambda: get_price_history_payload(symbol),
        "news": lambda: with_cache("news", symbol, flow.get_news),
        "analyst_targets": lambda: with_cache(
            "analyst-targets", symbol, flow.get_analyst_price_targets
        ),
        "calendar": lambda: with_cache("calendar", symbol, flow.get_calendar),
        "option_chain": lambda: serialize_value(
            with_cache("option-chain", symbol, flow.get_option_chain)
        ),
        "related_stocks": lambda: get_related_stocks_payload(
            symbol,
            related_limit,
            exclude,
        ),
        "decision_engine": lambda: get_decision_engine_payload(
            symbol, portfolio_tickers
        ),
    }

    for section, getter in section_getters.items():
        try:
            snapshot[section] = getter()
        except flow.MarketDataError:
            raise
        except Exception as exc:  # pylint: disable=broad-except
            logger.warning(
                "Snapshot section failed for %s/%s: %s",
                symbol,
                section,
                str(exc),
            )
            snapshot["section_errors"][section] = str(exc)  # type: ignore[index]

    return JSONResponse(content=snapshot)


@app.get("/api/screen-undervalued")
def get_screen_undervalued_large_caps():
    """Get screen of undervalued large cap stocks."""
    logger.info("Fetching undervalued large caps screen")
    try:
        # Check cache first
        cached_data = db.get_cached_data("screen-undervalued", "ALL")
        if cached_data is not None:
            logger.info("Returning cached data for screen-undervalued")
            return JSONResponse(content=cached_data)

        # Cache miss - fetch fresh data
        logger.info("Cache miss for screen-undervalued, fetching fresh data")
        result = _call_flow(flow.get_screen_undervalued_large_caps)

        # Cache the result
        db.set_cached_data("screen-undervalued", result, "ALL")

        return JSONResponse(content=result)
    except flow.MarketDataError:
        raise
    except Exception as exc:  # pylint: disable=broad-except
        logger.error("Error fetching undervalued screen: %s", str(exc))
        raise HTTPException(status_code=500, detail=str(exc)) from exc


@app.get("/api/screener/money-flow")
def get_money_flow_screener(
    period: str = Query(
        default="day",
        description="Time period: 'day', 'week', 'month', '3month', '6month', 'year'",
    ),
    direction: str = Query(
        default="in",
        description="Flow direction: 'in' for money in (gainers), 'out' for money out (losers)",
    ),
    limit: int = Query(
        default=25, ge=1, le=100, description="Number of results to return"
    ),
):
    """Get top stocks by money flow (net dollar volume) for a given period.

    Money flow is calculated as price change * volume, showing where money is
    flowing in (buying) or out (selling) of stocks.

    - period: 'day' (today), 'week' (5d), 'month' (1m), '3month' (3m), '6month' (6m), 'year' (1y)
    - direction: 'in' = top gainers by dollar volume, 'out' = top losers by dollar volume
    """
    period = period.strip().lower()
    direction = direction.strip().lower()
    if period not in MONEY_FLOW_PERIODS:
        raise HTTPException(
            status_code=400,
            detail=("period must be one of: " + ", ".join(MONEY_FLOW_PERIODS)),
        )
    if direction not in MONEY_FLOW_DIRECTIONS:
        raise HTTPException(status_code=400, detail="direction must be 'in' or 'out'")

    logger.info(
        "Money flow screener requested: period=%s, direction=%s, limit=%d",
        period,
        direction,
        limit,
    )

    try:
        cached_key = f"{period}-{direction}-{limit}"
        cached_data = db.get_cached_data("money-flow", cached_key)
        if cached_data is not None:
            logger.info("Returning cached money-flow data")
            return JSONResponse(content=cached_data)

        result = _call_flow(flow.get_money_flow_stocks, period, direction, limit)

        db.set_cached_data("money-flow", result, cached_key)
        return JSONResponse(content=result)
    except flow.MarketDataError:
        raise
    except Exception as exc:  # pylint: disable=broad-except
        logger.error("Error in money-flow screener: %s", str(exc))
        raise HTTPException(status_code=500, detail=str(exc)) from exc


# ============================================================================
# Cache Management Endpoints
# ============================================================================


@app.get("/api/cache/stats")
def get_cache_stats():
    """Get cache statistics."""
    logger.info("Cache stats requested")
    try:
        stats = db.get_cache_stats()
        return JSONResponse(content=stats)
    except Exception as exc:  # pylint: disable=broad-except
        logger.error("Error getting cache stats: %s", str(exc))
        raise HTTPException(status_code=500, detail=str(exc)) from exc


@app.delete("/api/cache/{symbol}")
def clear_symbol_cache(symbol: str):
    """Clear cache for a specific symbol."""
    logger.info("Clearing cache for %s", symbol)
    try:
        deleted_count = db.clear_symbol_cache(symbol)
        return JSONResponse(
            content={
                "symbol": symbol,
                "deleted_entries": deleted_count,
                "message": f"Cleared {deleted_count} cache entries for {symbol}",
            }
        )
    except Exception as exc:  # pylint: disable=broad-except
        logger.error("Error clearing cache for %s: %s", symbol, str(exc))
        raise HTTPException(status_code=500, detail=str(exc)) from exc


@app.delete("/api/cache/expired")
def clear_expired_cache():
    """Clear all expired cache entries."""
    logger.info("Clearing expired cache entries")
    try:
        deleted_count = db.clear_expired_cache()
        return JSONResponse(
            content={
                "deleted_entries": deleted_count,
                "message": f"Cleared {deleted_count} expired cache entries",
            }
        )
    except Exception as exc:  # pylint: disable=broad-except
        logger.error("Error clearing expired cache: %s", str(exc))
        raise HTTPException(status_code=500, detail=str(exc)) from exc


# ============================================================================
# AI Analysis Endpoints (requires Ollama)
# ============================================================================


@app.get("/api/ai/fundamental-analysis/{symbol}")
def get_ai_fundamental_analysis(symbol: str):
    """Get AI analysis of fundamentals for a stock."""
    logger.info("AI fundamental analysis requested for %s", symbol)
    try:
        result = with_ai_cache(
            "ai-fundamental-analysis", symbol, flow.get_ai_fundamental_analysis
        )
        logger.info("Successfully generated AI fundamental analysis for %s", symbol)
        return JSONResponse(content=result)
    except HTTPException:
        raise
    except flow.MarketDataError:
        raise
    except Exception as exc:  # pylint: disable=broad-except
        logger.error("Error in AI fundamental analysis for %s: %s", symbol, str(exc))
        raise HTTPException(status_code=500, detail=str(exc)) from exc


@app.get("/api/ai/balance-sheet-analysis/{symbol}")
def get_ai_balance_sheet_analysis(symbol: str):
    """Get AI analysis of balance sheet for a stock."""
    logger.info("AI balance sheet analysis requested for %s", symbol)
    try:
        result = with_ai_cache(
            "ai-balance-sheet-analysis", symbol, flow.get_ai_balance_sheet_analysis
        )
        logger.info("Successfully generated AI balance sheet analysis for %s", symbol)
        return JSONResponse(content=result)
    except HTTPException:
        raise
    except flow.MarketDataError:
        raise
    except Exception as exc:  # pylint: disable=broad-except
        logger.error("Error in AI balance sheet analysis for %s: %s", symbol, str(exc))
        raise HTTPException(status_code=500, detail=str(exc)) from exc


@app.get("/api/ai/income-stmt-analysis/{symbol}")
def get_ai_quarterly_income_stm_analysis(symbol: str):
    """Get AI analysis of income statement for a stock."""
    logger.info("AI income statement analysis requested for %s", symbol)
    try:
        result = with_ai_cache(
            "ai-income-stmt-analysis", symbol, flow.get_ai_quarterly_income_stm_analysis
        )
        logger.info(
            "Successfully generated AI income statement analysis for %s", symbol
        )
        return JSONResponse(content=result)
    except HTTPException:
        raise
    except flow.MarketDataError:
        raise
    except Exception as exc:  # pylint: disable=broad-except
        logger.error(
            "Error in AI income statement analysis for %s: %s", symbol, str(exc)
        )
        raise HTTPException(status_code=500, detail=str(exc)) from exc


@app.get("/api/ai/technical-analysis/{symbol}")
def get_ai_technical_analysis(symbol: str):
    """Get AI technical analysis for a stock."""
    logger.info("AI technical analysis requested for %s", symbol)
    try:
        result = with_ai_cache(
            "ai-technical-analysis", symbol, flow.get_ai_technical_analysis
        )
        logger.info("Successfully generated AI technical analysis for %s", symbol)
        return JSONResponse(content=result)
    except HTTPException:
        raise
    except flow.MarketDataError:
        raise
    except Exception as exc:  # pylint: disable=broad-except
        logger.error("Error in AI technical analysis for %s: %s", symbol, str(exc))
        raise HTTPException(status_code=500, detail=str(exc)) from exc


@app.get("/api/ai/action-recommendation/{symbol}")
def get_ai_action_recommendation(symbol: str):
    """Get AI action recommendation (buy/sell/hold) for a stock."""
    logger.info("AI action recommendation requested for %s", symbol)
    try:
        result = with_ai_cache(
            "ai-action-recommendation", symbol, flow.get_ai_action_recommendation
        )
        logger.info("Successfully generated AI action recommendation for %s", symbol)
        return JSONResponse(content=result)
    except HTTPException:
        raise
    except flow.MarketDataError:
        raise
    except Exception as exc:  # pylint: disable=broad-except
        logger.error("Error in AI action recommendation for %s: %s", symbol, str(exc))
        raise HTTPException(status_code=500, detail=str(exc)) from exc


@app.get("/api/ai/action-recommendation-sentence/{symbol}")
def get_ai_action_recommendation_sentence(symbol: str):
    """Get AI action recommendation with reasoning for a stock."""
    logger.info("AI action recommendation sentence requested for %s", symbol)
    try:
        result = with_ai_cache(
            "ai-action-recommendation-sentence",
            symbol,
            flow.get_ai_action_recommendation_sentence,
        )
        logger.info(
            "Successfully generated AI action recommendation sentence for %s", symbol
        )
        return JSONResponse(content=result)
    except HTTPException:
        raise
    except flow.MarketDataError:
        raise
    except Exception as exc:  # pylint: disable=broad-except
        logger.error(
            "Error in AI action recommendation sentence for %s: %s", symbol, str(exc)
        )
        raise HTTPException(status_code=500, detail=str(exc)) from exc


@app.get("/api/ai/action-recommendation-word/{symbol}")
def get_ai_action_recommendation_single_word(symbol: str):
    """Get AI action recommendation as a single word for a stock."""
    logger.info("AI action recommendation word requested for %s", symbol)
    try:
        result = with_ai_cache(
            "ai-action-recommendation-word",
            symbol,
            flow.get_ai_action_recommendation_single_word,
        )
        logger.info(
            "Successfully generated AI action recommendation word for %s", symbol
        )
        return JSONResponse(content=result)
    except HTTPException:
        raise
    except flow.MarketDataError:
        raise
    except Exception as exc:  # pylint: disable=broad-except
        logger.error(
            "Error in AI action recommendation word for %s: %s", symbol, str(exc)
        )
        raise HTTPException(status_code=500, detail=str(exc)) from exc


@app.get("/api/ai/news-sentiment/{symbol}")
def get_ai_news_sentiment(symbol: str):
    """Get AI analysis of news sentiment for a stock.

    Times out after 30 seconds to prevent hanging.
    """
    import concurrent.futures

    logger.info("AI news sentiment requested for %s", symbol)
    try:
        with concurrent.futures.ThreadPoolExecutor() as executor:
            future = executor.submit(
                with_ai_cache, "ai-news-sentiment", symbol, flow.get_ai_news_sentiment
            )
            try:
                result = future.result(timeout=30)
                logger.info("Successfully generated AI news sentiment for %s", symbol)
                return JSONResponse(content=result)
            except concurrent.futures.TimeoutError:
                logger.warning("News sentiment analysis timed out for %s", symbol)
                raise HTTPException(
                    status_code=504,
                    detail="News sentiment analysis timed out. Please try again.",
                ) from None
    except HTTPException:
        raise
    except flow.MarketDataError:
        raise
    except Exception as exc:  # pylint: disable=broad-except
        logger.error("Error in AI news sentiment for %s: %s", symbol, str(exc))
        raise HTTPException(status_code=500, detail=str(exc)) from exc


@app.get("/api/ai/full-report/{symbol}")
def get_ai_full_report(symbol: str):
    """Get comprehensive AI report for a stock."""
    logger.info("AI full report requested for %s", symbol)
    try:
        result = with_ai_cache("ai-full-report", symbol, flow.get_ai_full_report)
        logger.info("Successfully generated AI full report for %s", symbol)
        return JSONResponse(content=result)
    except HTTPException:
        raise
    except flow.MarketDataError:
        raise
    except Exception as exc:  # pylint: disable=broad-except
        logger.error("Error in AI full report for %s: %s", symbol, str(exc))
        raise HTTPException(status_code=500, detail=str(exc)) from exc


@app.get("/api/trading-strategy/{symbol}")
def get_trading_strategy(symbol: str):
    """Get trading strategy with entry/exit targets, stop loss, and timeframe."""
    logger.info("Trading strategy requested for %s", symbol)
    try:
        result = with_cache("trading-strategy", symbol, flow.get_trading_strategy)
        logger.info("Successfully generated trading strategy for %s", symbol)
        return JSONResponse(content=result)
    except flow.MarketDataError:
        raise
    except Exception as exc:  # pylint: disable=broad-except
        logger.error("Error generating trading strategy for %s: %s", symbol, str(exc))
        raise HTTPException(status_code=500, detail=str(exc)) from exc


@app.get("/api/decision-engine/{symbol}")
def get_decision_engine(symbol: str, portfolio: str = ""):
    """Return deterministic decision score with confidence and risk gates."""
    symbol = symbol.upper()
    logger.info("Decision engine requested for %s", symbol)
    try:
        payload = get_decision_engine_payload(
            symbol,
            _parse_portfolio_tickers(portfolio, symbol),
        )
        return JSONResponse(content=payload)
    except flow.MarketDataError:
        raise
    except Exception as exc:  # pylint: disable=broad-except
        logger.error("Decision engine error for %s: %s", symbol, str(exc))
        raise HTTPException(status_code=500, detail=str(exc)) from exc


# ── Fundamental Screener Endpoints ──────────────────────────────────────────


@app.get("/api/fundamentals-db")
def list_fundamentals_db(
    sector: str | None = None,
    min_market_cap: float | None = None,
    max_pe: float | None = None,
    min_dividend_yield: float | None = None,
    min_roe: float | None = None,
    max_debt_to_equity: float | None = None,
    sort_by: str = "market_cap",
    sort_dir: str = "desc",
    limit: int = 100,
):
    """Search and filter stocks by fundamental metrics stored in the database."""
    logger.info("Fundamental screener query: sector=%s sort=%s", sector, sort_by)

    allowed_sort_cols = {
        "market_cap",
        "trailing_pe",
        "forward_pe",
        "dividend_yield",
        "return_on_equity",
        "profit_margins",
        "revenue_growth",
        "debt_to_equity",
        "current_price",
        "ticker",
        "peg_ratio",
        "price_to_book",
        "earnings_growth",
        "free_cashflow",
    }
    if sort_by not in allowed_sort_cols:
        sort_by = "market_cap"
    if sort_dir not in ("asc", "desc"):
        sort_dir = "desc"
    if limit < 1 or limit > 500:
        limit = 100

    # Build query with filters
    conditions = []
    params: list = []

    if sector:
        conditions.append("sector = %s")
        params.append(sector)
    if min_market_cap is not None:
        conditions.append("market_cap >= %s")
        params.append(min_market_cap)
    if max_pe is not None:
        conditions.append("trailing_pe <= %s AND trailing_pe > 0")
        params.append(max_pe)
    if min_dividend_yield is not None:
        conditions.append("dividend_yield >= %s")
        params.append(min_dividend_yield)
    if min_roe is not None:
        conditions.append("return_on_equity >= %s")
        params.append(min_roe)
    if max_debt_to_equity is not None:
        conditions.append("debt_to_equity <= %s")
        params.append(max_debt_to_equity)

    base_sql = """
        WITH latest AS (
            SELECT DISTINCT ON (ticker)
                ticker, short_name, long_name, sector, industry, exchange, currency,
                market_cap, enterprise_value,
                trailing_pe, forward_pe, peg_ratio, price_to_book, price_to_sales,
                trailing_eps, forward_eps,
                profit_margins, operating_margins, gross_margins,
                return_on_equity, return_on_assets,
                total_revenue, revenue_growth, earnings_growth,
                ebitda, free_cashflow,
                total_cash, total_debt, current_ratio, debt_to_equity,
                dividend_yield, dividend_rate, payout_ratio,
                current_price, previous_close,
                fifty_two_week_high, fifty_two_week_low,
                fifty_day_average, two_hundred_day_average,
                target_mean_price, recommendation_key, number_of_analyst_opinions,
                fetched_at
            FROM fundamentals
            WHERE ticker IS NOT NULL
    """

    try:
        conn = db_timescale.get_conn()
        try:
            from psycopg2 import sql as psql  # pylint: disable=import-outside-toplevel
            from psycopg2.extras import (
                RealDictCursor,
            )  # pylint: disable=import-outside-toplevel

            query = psql.SQL(base_sql)
            if conditions:
                query += psql.SQL(" AND ") + psql.SQL(" AND ").join(
                    psql.SQL(condition) for condition in conditions
                )
            query += psql.SQL("""
                    ORDER BY ticker, fetched_at DESC
                )
                SELECT * FROM latest
                ORDER BY {sort_col} {sort_dir} NULLS LAST
                LIMIT %s
                """).format(
                sort_col=psql.Identifier(sort_by),
                sort_dir=psql.SQL(sort_dir.upper()),
            )

            query_params = [*params, limit]

            with conn.cursor(cursor_factory=RealDictCursor) as cur:
                cur.execute(query, query_params)
                rows = cur.fetchall()

            results = []
            for row in rows:
                d = dict(row)
                for k, v in d.items():
                    if isinstance(v, datetime):
                        d[k] = v.isoformat()
                    elif isinstance(v, (float, np.floating)) and pd.isna(v):
                        d[k] = None
                results.append(d)

            return JSONResponse(content={"count": len(results), "results": results})
        finally:
            conn.close()
    except Exception as exc:  # pylint: disable=broad-except
        logger.error("Fundamental screener error: %s", str(exc))
        raise HTTPException(status_code=500, detail=str(exc)) from exc


@app.get("/api/fundamentals-db/sectors")
def list_sectors():
    """Return distinct sectors from the fundamentals database."""
    try:
        conn = db_timescale.get_conn()
        try:
            with conn.cursor() as cur:
                cur.execute(
                    "SELECT DISTINCT sector FROM fundamentals WHERE sector IS NOT NULL ORDER BY sector"
                )
                sectors = [r[0] for r in cur.fetchall()]
            return JSONResponse(content={"sectors": sectors})
        finally:
            conn.close()
    except Exception as exc:  # pylint: disable=broad-except
        logger.error("Error listing sectors: %s", str(exc))
        raise HTTPException(status_code=500, detail=str(exc)) from exc


@app.get("/api/fundamentals-db/{symbol}")
def get_fundamentals_db(symbol: str):
    """Get stored fundamental data for a specific ticker."""
    logger.info("DB fundamentals requested for %s", symbol)
    try:
        conn = db_timescale.get_conn()
        try:
            result = db_timescale.fetch_latest_fundamentals(conn, symbol.upper())
            if result is None:
                raise HTTPException(
                    status_code=404, detail=f"No fundamental data for {symbol}"
                )
            return JSONResponse(content=result)
        finally:
            conn.close()
    except HTTPException:
        raise
    except flow.MarketDataError:
        raise
    except Exception as exc:  # pylint: disable=broad-except
        logger.error("Error fetching DB fundamentals for %s: %s", symbol, str(exc))
        raise HTTPException(status_code=500, detail=str(exc)) from exc


@app.get("/api/db/stats")
def get_db_stats():
    """Return data freshness and row counts for all TimescaleDB tables."""
    try:
        conn = db_timescale.get_conn()
        try:
            from psycopg2.extras import (
                RealDictCursor,
            )  # pylint: disable=import-outside-toplevel

            with conn.cursor(cursor_factory=RealDictCursor) as cur:
                cur.execute("""
                    SELECT
                        COUNT(*) AS total_rows,
                        COUNT(DISTINCT ticker) AS tickers,
                        MAX(date)::date AS most_recent_date,
                        MIN(date)::date AS oldest_date
                    FROM price_history
                """)
                ph = dict(cur.fetchone())

                cur.execute("""
                    SELECT
                        COUNT(*) AS total_rows,
                        COUNT(DISTINCT ticker) AS tickers,
                        MAX(fetched_at) AS last_fetched
                    FROM fundamentals
                """)
                fu = dict(cur.fetchone())

                cur.execute("""
                    SELECT
                        COUNT(*) AS total_rows,
                        COUNT(DISTINCT ticker) AS tickers,
                        MAX(date)::date AS most_recent_date
                    FROM technical_indicators
                """)
                ti = dict(cur.fetchone())

                cur.execute("""
                    SELECT ticker, MAX(date)::date AS last_date
                    FROM price_history
                    GROUP BY ticker
                    ORDER BY last_date ASC
                    LIMIT 5
                """)
                stale = [dict(r) for r in cur.fetchall()]

            # Serialize datetimes
            for d in [ph, fu, ti]:
                for k, v in d.items():
                    if isinstance(v, datetime) or hasattr(v, "isoformat"):
                        d[k] = v.isoformat()
            for row in stale:
                for k, v in row.items():
                    if hasattr(v, "isoformat"):
                        row[k] = v.isoformat()

            return JSONResponse(
                content={
                    "price_history": {
                        k: int(v) if isinstance(v, int) else v for k, v in ph.items()
                    },
                    "fundamentals": {
                        k: int(v) if isinstance(v, int) else v for k, v in fu.items()
                    },
                    "technical_indicators": {
                        k: int(v) if isinstance(v, int) else v for k, v in ti.items()
                    },
                    "stalest_tickers": stale,
                }
            )
        finally:
            conn.close()
    except Exception as exc:  # pylint: disable=broad-except
        logger.error("DB stats error: %s", str(exc))
        raise HTTPException(status_code=500, detail=str(exc)) from exc


@limiter.limit("10/minute")
@app.post("/api/batch/fundamentals")
def get_batch_fundamentals(request: Request, symbols: list[str]):
    """
    Get fundamentals for multiple tickers efficiently.

    Request body: JSON array of ticker symbols, e.g. ["AAPL", "GOOGL", "MSFT"].
    Up to 500 symbols per request; each must match a US ticker pattern.

    Returns:
        Dict mapping each symbol to its fundamentals payload
    """
    symbols = _normalize_batch_symbols(symbols)
    results = {}
    for symbol in symbols:
        try:
            results[symbol] = get_fundamentals_payload(symbol)
        except Exception as exc:
            results[symbol] = {"error": str(exc)}
    return JSONResponse(content=results)


@limiter.limit("10/minute")
@app.post("/api/batch/price-history")
def get_batch_price_history(request: Request, symbols: list[str]):
    """
    Get price history for multiple tickers efficiently.

    Request body: JSON array of ticker symbols, e.g. ["AAPL", "GOOGL", "MSFT"].
    Up to 500 symbols per request; each must match a US ticker pattern.

    Returns:
        Dict mapping each symbol to its price history payload
    """
    symbols = _normalize_batch_symbols(symbols)
    results = {}
    for symbol in symbols:
        try:
            results[symbol] = get_price_history_payload(symbol)
        except Exception as exc:
            results[symbol] = {"error": str(exc)}
    return JSONResponse(content=results)


@limiter.limit("30/minute")
@app.get("/api/export/fundamentals/{symbol}")
def export_fundamentals(request: Request, symbol: str, format: str = "csv"):
    """
    Export fundamentals data as CSV or JSON.

    Query Parameters:
        symbol: Stock ticker symbol
        format: Export format - 'csv' or 'json' (default: csv)
    """
    symbol = symbol.upper()
    if format not in ("csv", "json"):
        raise HTTPException(status_code=400, detail="Format must be 'csv' or 'json'")

    data = get_fundamentals_payload(symbol)

    if format == "json":
        return JSONResponse(content=data)

    import csv
    import io

    output = io.StringIO()
    if isinstance(data, dict):
        writer = csv.DictWriter(output, fieldnames=data.keys())
        writer.writeheader()
        writer.writerow(data)
    elif isinstance(data, list) and data and isinstance(data[0], dict):
        writer = csv.DictWriter(output, fieldnames=data[0].keys())
        writer.writeheader()
        writer.writerows(data)

    output.seek(0)
    return StreamingResponse(
        io.BytesIO(output.getvalue().encode()),
        media_type="text/csv",
        headers={
            "Content-Disposition": f"attachment; filename={symbol}_fundamentals.csv"
        },
    )


@limiter.limit("30/minute")
@app.get("/api/export/price-history/{symbol}")
def export_price_history(request: Request, symbol: str, format: str = "csv"):
    """
    Export price history data as CSV or JSON.

    Query Parameters:
        symbol: Stock ticker symbol
        format: Export format - 'csv' or 'json' (default: csv)
    """
    symbol = symbol.upper()
    if format not in ("csv", "json"):
        raise HTTPException(status_code=400, detail="Format must be 'csv' or 'json'")

    data = get_price_history_payload(symbol)

    if format == "json":
        return JSONResponse(content=data)

    import csv
    import io

    output = io.StringIO()
    if isinstance(data, dict) and "data" in data:
        rows = data["data"]
        if rows and isinstance(rows[0], dict):
            writer = csv.DictWriter(output, fieldnames=rows[0].keys())
            writer.writeheader()
            writer.writerows(rows)
    elif isinstance(data, list) and data and isinstance(data[0], dict):
        writer = csv.DictWriter(output, fieldnames=data[0].keys())
        writer.writeheader()
        writer.writerows(data)

    output.seek(0)
    return StreamingResponse(
        io.BytesIO(output.getvalue().encode()),
        media_type="text/csv",
        headers={
            "Content-Disposition": f"attachment; filename={symbol}_price_history.csv"
        },
    )


class ConnectionManager:
    """Manage WebSocket connections for real-time price updates."""

    def __init__(self):
        self.active_connections: dict[str, list[WebSocket]] = {}

    async def connect(self, websocket: WebSocket, symbol: str):
        await websocket.accept()
        if symbol.upper() not in self.active_connections:
            self.active_connections[symbol.upper()] = []
        self.active_connections[symbol.upper()].append(websocket)

    def disconnect(self, websocket: WebSocket, symbol: str):
        if symbol.upper() in self.active_connections:
            self.active_connections[symbol.upper()].remove(websocket)

    async def broadcast(self, symbol: str, message: str):
        if symbol.upper() in self.active_connections:
            for connection in self.active_connections[symbol.upper()]:
                try:
                    await connection.send_text(message)
                except Exception:  # nosec: B110
                    pass


manager = ConnectionManager()


@app.websocket("/ws/prices/{symbol}")
async def price_websocket(websocket: WebSocket, symbol: str):
    """
    WebSocket endpoint for real-time price updates.

    Connect via: ws://host/ws/prices/AAPL

    The server will broadcast price updates to all connected clients
    for the specified symbol. Note: This is a demonstration endpoint
    that accepts connections but does not yet push live price updates
    (requires a background task to poll yfinance and broadcast).
    """
    symbol = symbol.upper()
    await manager.connect(websocket, symbol)
    try:
        while True:
            data = await websocket.receive_text()
            if data == "ping":
                await websocket.send_text("pong")
    except WebSocketDisconnect:
        manager.disconnect(websocket, symbol)


if __name__ == "__main__":
    import uvicorn

    uvicorn.run(
        app,
        host=os.environ.get("HOST", "127.0.0.1"),
        port=int(os.environ.get("PORT", "8000")),
    )
