"""Cache management endpoints."""

import logging

from fastapi import APIRouter
from fastapi.responses import JSONResponse

import api_errors
import db

logger = logging.getLogger(__name__)

router = APIRouter()


@router.get("/api/cache/stats")
def get_cache_stats():
    """Get cache statistics."""
    logger.info("Cache stats requested")
    try:
        stats = db.get_cache_stats(strict=True)
        return JSONResponse(content=stats)
    except Exception as exc:  # pylint: disable=broad-except
        logger.error("Error getting cache stats: %s", str(exc))
        api_errors.raise_for_unexpected(exc)


@router.delete("/api/cache/expired")
def clear_expired_cache():
    """Clear all expired cache entries."""
    logger.info("Clearing expired cache entries")
    try:
        deleted_count = db.clear_expired_cache(strict=True)
        return JSONResponse(
            content={
                "deleted_entries": deleted_count,
                "message": f"Cleared {deleted_count} expired cache entries",
            }
        )
    except Exception as exc:  # pylint: disable=broad-except
        logger.error("Error clearing expired cache: %s", str(exc))
        api_errors.raise_for_unexpected(exc)


@router.delete("/api/cache/{symbol}")
def clear_symbol_cache(symbol: str):
    """Clear cache for a specific symbol."""
    symbol = api_errors.require_symbol(symbol)
    logger.info("Clearing cache for %s", symbol)
    try:
        deleted_count = db.clear_symbol_cache(symbol, strict=True)
        return JSONResponse(
            content={
                "symbol": symbol,
                "deleted_entries": deleted_count,
                "message": f"Cleared {deleted_count} cache entries for {symbol}",
            }
        )
    except Exception as exc:  # pylint: disable=broad-except
        logger.error("Error clearing cache for %s: %s", symbol, str(exc))
        api_errors.raise_for_unexpected(exc)
