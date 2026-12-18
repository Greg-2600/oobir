"""System, health, and legacy cache endpoints."""

import concurrent.futures
import logging
import os
import time
from typing import Any

from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import JSONResponse

import api_errors
import app_version
import db
import db_timescale
import flow_api
import llm_backends
import ml
import request_metrics

logger = logging.getLogger(__name__)

router = APIRouter()

# Bound the /health/deps Yahoo Finance probe. yfinance has no request timeout
# on the fast_info property, so a stalled connection could otherwise hold a
# sync worker open indefinitely.
YFINANCE_HEALTH_TIMEOUT_SECONDS = 5


def _probe_yfinance_once() -> None:
    """Touch a tiny quote to confirm Yahoo Finance is reachable."""
    import yfinance as yf  # pylint: disable=import-outside-toplevel

    _ = yf.Ticker("AAPL").fast_info


def _probe_yfinance(timeout: float | None = None) -> bool:
    """Return whether the yfinance probe finishes within ``timeout`` seconds."""
    if timeout is None:
        timeout = YFINANCE_HEALTH_TIMEOUT_SECONDS
    executor = concurrent.futures.ThreadPoolExecutor(max_workers=1)
    future = None
    try:
        future = executor.submit(_probe_yfinance_once)
        future.result(timeout=timeout)
        return True
    except concurrent.futures.TimeoutError:
        logger.warning("yfinance health probe timed out after %ss", timeout)
        return False
    except Exception:  # pylint: disable=broad-except
        return False
    finally:
        if future is not None:
            future.cancel()
        # Do not wait for a provider call that is still blocked: the health
        # request has a bounded budget and must return now.
        executor.shutdown(wait=False)


@router.get("/api/health")
def health_endpoint():
    """Health check endpoint."""
    return {
        "status": "ok",
        "service": "OOBIR Stock Analysis API",
        **flow_api._ai_health_payload(),
    }


@router.get("/api/version")
def version_endpoint():
    """Return the running product version and git commit.

    ``version`` is the ``APP_VERSION`` constant. ``commit`` is the optional
    ``OOBIR_GIT_SHA`` environment variable, or ``unknown`` when that variable
    is absent, blank, or not a single safe token.
    """
    return app_version.version_payload()


@router.get("/api/cache-info")
def cache_info():
    """Get cache information."""
    try:
        return db.get_cache_stats(strict=True)
    except Exception as exc:  # pylint: disable=broad-except
        logger.error("Cache info failed: %s", exc)
        api_errors.raise_for_unexpected(exc)


@router.post("/api/cache-flush")
def flush_cache(endpoint: str | None = None, symbol: str | None = None):
    """
    Clear cache entries.

    Query Parameters:
        endpoint: Optional endpoint name to clear (e.g., 'price-history')
        symbol: Optional stock symbol to clear (e.g., 'AAPL')

    If both are omitted, entire cache is cleared.
    """
    if symbol is not None and symbol.strip() and not api_errors.is_valid_symbol(symbol):
        raise HTTPException(status_code=400, detail=api_errors.INVALID_SYMBOL_DETAIL)
    try:
        count = db.clear_cache(endpoint=endpoint, symbol=symbol, strict=True)
    except Exception as exc:  # pylint: disable=broad-except
        logger.error("Cache flush failed: %s", exc)
        api_errors.raise_for_unexpected(exc)
    return {"cleared": count, "message": f"Cleared {count} cache entries"}


@router.get("/")
def root():
    """API root endpoint."""
    return {
        "message": "OOBIR Stock Analysis API",
        "docs": "/docs",
        "redoc": "/redoc",
        "ollama_host": flow_api.OLLAMA_HOST,
    }


@router.get("/health")
def health_check():
    """Basic health check endpoint."""
    logger.info("Health check requested")
    return {
        "status": "healthy",
        "service": "oobir-api",
        "ollama_configured": flow_api.OLLAMA_HOST,
        **flow_api._ai_health_payload(),
    }


def _ollama_error_response(content: dict[str, Any]) -> JSONResponse:
    """Return an Ollama failure body with the shared JSON detail field."""
    body = dict(content)
    body["detail"] = str(body.get("error") or "Ollama health check failed")
    return JSONResponse(status_code=503, content=body)


@router.get("/health/ollama")
def health_check_ollama():
    """Health check endpoint that tests Ollama connectivity."""
    logger.info("Ollama health check requested")
    try:
        import requests  # pylint: disable=import-outside-toplevel

        response = requests.get(f"{flow_api.OLLAMA_HOST}/api/tags", timeout=5)
        if response.status_code == 200:
            logger.info("Ollama health check: OK")
            return {
                "status": "healthy",
                "ollama_host": flow_api.OLLAMA_HOST,
                "ollama_reachable": True,
                "ollama_response_code": 200,
            }
        logger.warning("Ollama returned non-200: %s", response.status_code)
        return _ollama_error_response(
            {
                "status": "degraded",
                "ollama_host": flow_api.OLLAMA_HOST,
                "ollama_reachable": True,
                "ollama_response_code": response.status_code,
                "error": "Ollama returned unexpected status code",
            }
        )
    except requests.exceptions.Timeout:  # pylint: disable=broad-except
        logger.error("Ollama health check timeout: %s", flow_api.OLLAMA_HOST)
        return _ollama_error_response(
            {
                "status": "unhealthy",
                "ollama_host": flow_api.OLLAMA_HOST,
                "ollama_reachable": False,
                "error": "Timeout connecting to Ollama",
            }
        )
    except requests.exceptions.ConnectionError as exc:
        logger.error("Ollama health check connection error: %s", type(exc).__name__)
        return _ollama_error_response(
            {
                "status": "unhealthy",
                "ollama_host": flow_api.OLLAMA_HOST,
                "ollama_reachable": False,
                "error": "Cannot connect to Ollama",
            }
        )
    except Exception as exc:  # pylint: disable=broad-except
        logger.error("Ollama health check failed: %s", type(exc).__name__)
        return _ollama_error_response(
            {
                "status": "unhealthy",
                "ollama_host": flow_api.OLLAMA_HOST,
                "error": "Ollama health check failed",
            }
        )


def _record_dependency_check(name: str, status: object, started: float) -> None:
    """Remember one dependency check for the Prometheus metrics endpoint."""
    text = status if isinstance(status, str) else ""
    request_metrics.DEPENDENCY_HEALTH.record(
        name,
        text,
        time.perf_counter() - started,
    )


def _ml_model_status() -> dict[str, Any]:
    """Report whether the persisted model used by the prediction routes exists.

    A missing artifact is expected on a fresh checkout and is not a health
    failure: ``/api/predict/{symbol}`` falls back to the trend baseline. The
    field exists so an operator can tell which path is serving predictions
    without opening the models directory.
    """
    artifact = os.path.join(ml.config.MODEL_DIR, "model.joblib")
    if not os.path.exists(artifact):
        return {
            "status": "missing",
            "note": "No saved model; predictions use the trend baseline.",
        }
    entry = ml.registry.latest_model()
    return {"status": "ready", "version": entry.get("version") if entry else None}


@router.get("/health/deps")
def health_check_deps(request: Request):
    """
    Detailed health check for all dependencies.

    Returns status of:
    - yfinance (Yahoo Finance API)
    - TimescaleDB (PostgreSQL), only when configured
    - Ollama (LLM service)
    - SQLite cache

    Each check is recorded for ``GET /metrics`` as an up/down gauge, the check
    latency in seconds, and the unix time of the last success.
    """
    deps: dict[str, Any] = {}
    all_healthy = True

    started = time.perf_counter()
    ai_enabled = llm_backends.ai_enabled()
    ai_backend = flow_api._ai_backend_label()
    if not ai_enabled:
        ollama_status = "disabled"
        ollama_required = False
    else:
        ollama_status = flow_api._ollama_probe_status(timeout=5)
        ollama_required = ai_backend == "ollama"
        if ollama_required and ollama_status != "healthy":
            all_healthy = False
    _record_dependency_check("ollama", ollama_status, started)
    deps["ollama"] = {"status": ollama_status, "host": flow_api.OLLAMA_HOST}

    started = time.perf_counter()
    cache_health = db.check_cache_health()
    _record_dependency_check("cache", cache_health.get("status"), started)
    deps["cache"] = cache_health
    if cache_health["status"] != "ok":
        all_healthy = False

    started = time.perf_counter()
    timescale_health = db_timescale.check_health()
    _record_dependency_check("timescale", timescale_health.get("status"), started)
    deps["timescale"] = timescale_health
    if timescale_health["status"] == "degraded":
        all_healthy = False

    started = time.perf_counter()
    if _probe_yfinance():
        deps["yfinance"] = {"status": "healthy"}
    else:
        deps["yfinance"] = {
            "status": "degraded",
            "note": "May still work but Yahoo Finance is slow/unavailable",
        }
    _record_dependency_check("yfinance", deps["yfinance"].get("status"), started)

    started = time.perf_counter()
    ml_model = _ml_model_status()
    _record_dependency_check("ml_model", ml_model.get("status"), started)

    status_code = 200 if all_healthy else 503
    return JSONResponse(
        status_code=status_code,
        content={
            "status": "healthy" if all_healthy else "degraded",
            "ai_enabled": ai_enabled,
            "ai_backend": ai_backend,
            "ml_model": ml_model,
            "dependencies": deps,
        },
    )
