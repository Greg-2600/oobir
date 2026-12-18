"""Map API failures to stable JSON error bodies.

Unexpected bugs stay HTTP 500 with a generic detail. Provider, cache, and
database outages become HTTP 503. Malformed tickers become HTTP 400. None of
these responses include the raw exception text.
"""

from __future__ import annotations

import json
import re
import sqlite3

from fastapi import HTTPException

import flow
from lazy_import import LazyModule

# The HTTP client is only needed while classifying transport failures. Idle
# workers should not pay its import cost (urllib3, charset detection, certifi)
# just to serve cached JSON or a health check.
requests = LazyModule("requests")

SYMBOL_PATTERN = re.compile(r"^[A-Z0-9^][A-Z0-9.\-=^]{0,14}$")
ENDPOINT_PATTERN = re.compile(r"^[a-z0-9][a-z0-9-]{0,63}$")
INVALID_SYMBOL_DETAIL = "Ticker symbol is not valid"
INVALID_ENDPOINT_DETAIL = "Cache endpoint is not valid"
INVALID_FORMAT_DETAIL = "Format must be 'csv' or 'json'"
REPEATED_QUERY_PARAMETER_DETAIL = "Query parameter must not be repeated"
SERVICE_UNAVAILABLE = "A required data service is unavailable"
MARKET_DATA_UNREADABLE = "Market data response could not be read"
INTERNAL_ERROR = "Internal server error"


def is_valid_symbol(symbol: object) -> bool:
    """Return whether ``symbol`` matches the ticker pattern after normalization."""
    if not isinstance(symbol, str):
        return False
    return SYMBOL_PATTERN.fullmatch(symbol.strip().upper()) is not None


def require_symbol(symbol: str) -> str:
    """Return a stripped uppercase ticker or raise HTTP 400."""
    if not is_valid_symbol(symbol):
        raise HTTPException(status_code=400, detail=INVALID_SYMBOL_DETAIL)
    return symbol.strip().upper()


def normalize_endpoint(endpoint: str) -> str:
    """Return a stripped lowercase cache endpoint or raise HTTP 400."""
    normalized = endpoint.strip().lower()
    if ENDPOINT_PATTERN.fullmatch(normalized) is None:
        raise HTTPException(status_code=400, detail=INVALID_ENDPOINT_DETAIL)
    return normalized


def require_format(format_value: str) -> str:
    """Return an export format or raise HTTP 400 for anything but csv/json."""
    if format_value not in ("csv", "json"):
        raise HTTPException(status_code=400, detail=INVALID_FORMAT_DETAIL)
    return format_value


def parse_symbol_query(values: list[str]) -> list[str]:
    """Parse one comma-separated symbol query value into normalized tickers.

    Missing, repeated, blank, and malformed query values are rejected with
    HTTP 400 instead of being ignored.
    """
    if len(values) > 1:
        raise HTTPException(status_code=400, detail=REPEATED_QUERY_PARAMETER_DETAIL)
    if not values or not values[0].strip():
        raise HTTPException(status_code=400, detail=INVALID_SYMBOL_DETAIL)
    symbols = []
    for item in values[0].split(","):
        token = item.strip()
        if not token or not is_valid_symbol(token):
            raise HTTPException(status_code=400, detail=INVALID_SYMBOL_DETAIL)
        symbols.append(token.upper())
    return symbols


def parse_format_query(values: list[str], default: str = "csv") -> str:
    """Parse one export format query value, defaulting when omitted."""
    if len(values) > 1:
        raise HTTPException(status_code=400, detail=REPEATED_QUERY_PARAMETER_DETAIL)
    return require_format(values[0] if values else default)


def require_symbol_list(raw: str) -> None:
    """Reject a comma-separated ticker list that contains a bad symbol."""
    if not isinstance(raw, str) or not raw.strip():
        return
    for item in raw.split(","):
        token = item.strip()
        if token and not is_valid_symbol(token):
            raise HTTPException(status_code=400, detail=INVALID_SYMBOL_DETAIL)


def is_unavailable(exc: BaseException) -> bool:
    """Return whether ``exc`` means a dependency cannot be reached."""
    if isinstance(exc, (sqlite3.OperationalError, TimeoutError, ConnectionError)):
        return True
    if isinstance(
        exc,
        (requests.exceptions.ConnectionError, requests.exceptions.Timeout),
    ):
        return True
    try:
        import psycopg2
    except ImportError:  # pragma: no cover - psycopg2 is a runtime dependency
        return False
    return isinstance(exc, (psycopg2.OperationalError, psycopg2.InterfaceError))


def client_message(exc: BaseException) -> str:
    """Return a client-facing message that does not include exception text."""
    if isinstance(exc, flow.MarketDataError):
        return str(exc)
    if isinstance(exc, json.JSONDecodeError):
        return MARKET_DATA_UNREADABLE
    if isinstance(exc, HTTPException) and isinstance(exc.detail, str):
        return exc.detail
    if is_unavailable(exc):
        return SERVICE_UNAVAILABLE
    return INTERNAL_ERROR


def raise_for_unexpected(exc: BaseException) -> None:
    """Re-raise classified failures and hide unexpected exception text."""
    if isinstance(exc, HTTPException):
        raise exc
    if isinstance(exc, flow.MarketDataError):
        raise exc
    if isinstance(exc, json.JSONDecodeError):
        raise HTTPException(status_code=503, detail=MARKET_DATA_UNREADABLE) from exc
    if is_unavailable(exc):
        raise HTTPException(status_code=503, detail=SERVICE_UNAVAILABLE) from exc
    raise HTTPException(status_code=500, detail=INTERNAL_ERROR) from exc
