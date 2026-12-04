"""System, health, and legacy cache endpoints."""

import logging
from typing import Any

import yfinance as yf
from fastapi import APIRouter, Request
from fastapi.responses import JSONResponse

import db
import db_timescale
import flow_api
import llm_backends

logger = logging.getLogger(__name__)

router = APIRouter()


@router.get("/api/health")
def health_endpoint():
    """Health check endpoint."""
    return {
        "status": "ok",
        "service": "OOBIR Stock Analysis API",
        **flow_api._ai_health_payload(),
    }


@router.get("/api/cache-info")
def cache_info():
    """Get cache information."""
    return db.get_cache_stats()


@router.post("/api/cache-flush")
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
        return JSONResponse(
            status_code=503,
            content={
                "status": "degraded",
                "ollama_host": flow_api.OLLAMA_HOST,
                "ollama_reachable": True,
                "ollama_response_code": response.status_code,
                "error": "Ollama returned unexpected status code",
            },
        )
    except requests.exceptions.Timeout:  # pylint: disable=broad-except
        logger.error("Ollama health check timeout: %s", flow_api.OLLAMA_HOST)
        return JSONResponse(
            status_code=503,
            content={
                "status": "unhealthy",
                "ollama_host": flow_api.OLLAMA_HOST,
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
                "ollama_host": flow_api.OLLAMA_HOST,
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
                "ollama_host": flow_api.OLLAMA_HOST,
                "error": str(exc),
            },
        )


@router.get("/health/deps")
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
    ai_backend = flow_api._ai_backend_label()
    if not ai_enabled:
        ollama_status = "disabled"
        ollama_required = False
    else:
        ollama_status = flow_api._ollama_probe_status(timeout=5)
        ollama_required = ai_backend == "ollama"
        if ollama_required and ollama_status != "healthy":
            all_healthy = False
    deps["ollama"] = {"status": ollama_status, "host": flow_api.OLLAMA_HOST}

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
