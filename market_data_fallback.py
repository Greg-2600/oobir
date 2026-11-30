"""Fallback market-data providers used when yfinance is unavailable.

The primary provider for price history is yfinance. When Yahoo Finance is
throttling or unreachable and the SQLite cache has no stale payload, the API
can fall back to Stooq's free daily CSV endpoint so the dashboard still has
recent bars to render. The fallback is best effort: any failure returns ``None``
and the caller keeps its normal 503 handling.
"""

from __future__ import annotations

import csv
import io
import logging
import re

import requests

logger = logging.getLogger(__name__)

STOOQ_CSV_URL = "https://stooq.com/q/d/l/"
STOOQ_TIMEOUT_SECONDS = 5
STOOQ_PROVIDER_NAME = "stooq"

_SYMBOL_RE = re.compile(r"^[A-Z0-9][A-Z0-9.\-]{0,19}$")


def _stooq_symbol(symbol: str) -> str | None:
    """Map a plain US ticker to Stooq's ``symbol.us`` form, or return None."""
    candidate = symbol.strip().upper()
    if not _SYMBOL_RE.fullmatch(candidate):
        return None
    # Stooq uses different namespaces for crypto and indices; skip those rather
    # than guessing and returning the wrong instrument.
    if candidate.endswith("-USD") or candidate.startswith("^"):
        return None
    return f"{candidate.lower()}.us"


def _number(value):
    """Convert a CSV cell to a number, preserving missing values as None."""
    if value is None:
        return None
    text = str(value).strip()
    if not text:
        return None
    try:
        return float(text)
    except ValueError:
        return None


def _parse_stooq_csv(text: str) -> list[dict]:
    """Parse Stooq's daily CSV into the row shape used by the price-history API."""
    reader = csv.DictReader(io.StringIO(text))
    fieldnames = reader.fieldnames or []
    if "Date" not in fieldnames or "Close" not in fieldnames:
        return []

    rows = []
    for raw in reader:
        close = _number(raw.get("Close"))
        if close is None:
            continue
        rows.append(
            {
                "Date": raw.get("Date", ""),
                "Open": _number(raw.get("Open")),
                "High": _number(raw.get("High")),
                "Low": _number(raw.get("Low")),
                "Close": close,
                "Volume": _number(raw.get("Volume")),
                "Dividends": 0.0,
                "Stock Splits": 0.0,
            }
        )
    return rows


def fetch_price_history(symbol: str, max_rows: int = 121) -> list[dict] | None:
    """Fetch daily price history from Stooq as a fallback provider.

    Args:
        symbol: Ticker symbol requested by the caller.
        max_rows: Keep only the most recent rows, matching the UI window.

    Returns:
        A list of price rows, or None when the symbol is unsupported or the
        provider is unavailable.
    """
    stooq_symbol = _stooq_symbol(symbol)
    if stooq_symbol is None:
        return None

    try:
        response = requests.get(
            STOOQ_CSV_URL,
            params={"s": stooq_symbol, "i": "d"},
            timeout=STOOQ_TIMEOUT_SECONDS,
        )
        response.raise_for_status()
    except Exception as exc:  # pylint: disable=broad-except
        logger.warning(
            "Fallback price-history provider %s failed for %s: %s",
            STOOQ_PROVIDER_NAME,
            symbol,
            str(exc),
        )
        return None

    rows = _parse_stooq_csv(response.text)
    if not rows:
        logger.warning(
            "Fallback price-history provider %s returned no rows for %s",
            STOOQ_PROVIDER_NAME,
            symbol,
        )
        return None

    if max_rows > 0:
        rows = rows[-max_rows:]
    return rows
