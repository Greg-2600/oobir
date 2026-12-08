"""Pluggable market-data providers used when yfinance is unavailable.

The primary provider for price history is yfinance. When Yahoo Finance is
throttling or unreachable and the SQLite cache has no stale payload, the API
can fall back to other providers so the dashboard still has recent bars to
render. Stooq's free daily CSV endpoint is registered by default; additional
providers can be added with :func:`register_price_history_provider`.

Providers are tried in registration order. A provider returns a list of rows in
the same shape as the price-history API, or ``None``/an empty list to let the
next provider try. Any failure is logged and treated as a miss, so one broken
provider cannot take down the whole fallback chain.
"""

from __future__ import annotations

import csv
import io
import logging
import re
import threading
from collections.abc import Callable, Iterable, Sequence
from dataclasses import dataclass

from lazy_import import LazyModule

# The fallback provider is a cold path. Import the HTTP client only when a
# fallback fetch actually runs instead of on every API worker startup.
requests = LazyModule("requests")

logger = logging.getLogger(__name__)

STOOQ_CSV_URL = "https://stooq.com/q/d/l/"
STOOQ_TIMEOUT_SECONDS = 5
STOOQ_PROVIDER_NAME = "stooq"

_SYMBOL_RE = re.compile(r"^[A-Z0-9][A-Z0-9.\-]{0,19}$")


@dataclass(frozen=True)
class PriceHistoryProvider:
    """A named callable that can fetch price-history rows.

    Attributes:
        name: Stable identifier used for registration and logging.
        fetch: Callable accepting ``(symbol, max_rows)`` and returning rows or
            ``None`` when the provider has no data.
    """

    name: str
    fetch: Callable[[str, int], list[dict] | None]


_PROVIDERS: list[PriceHistoryProvider] = []
_PROVIDERS_LOCK = threading.RLock()


def _validate_provider(provider: PriceHistoryProvider) -> None:
    if not isinstance(provider, PriceHistoryProvider):
        raise TypeError("provider must be a PriceHistoryProvider")
    if not provider.name or not provider.name.strip():
        raise ValueError("provider name must not be empty")
    if not callable(provider.fetch):
        raise TypeError("provider fetch must be callable")


def register_price_history_provider(
    provider: PriceHistoryProvider,
    *,
    replace: bool = False,
    prepend: bool = False,
) -> PriceHistoryProvider:
    """Register a fallback price-history provider.

    Args:
        provider: Provider instance to add to the chain.
        replace: Replace an existing provider with the same name instead of
            raising ``ValueError``.
        prepend: Insert the provider before existing entries, making it the
            first fallback tried.

    Returns:
        The registered provider, to support fluent setup.
    """
    _validate_provider(provider)
    with _PROVIDERS_LOCK:
        existing = next((p for p in _PROVIDERS if p.name == provider.name), None)
        if existing is not None and not replace:
            raise ValueError(f"provider already registered: {provider.name}")
        if existing is not None:
            _PROVIDERS.remove(existing)
        if prepend:
            _PROVIDERS.insert(0, provider)
        else:
            _PROVIDERS.append(provider)
    return provider


def unregister_price_history_provider(name: str) -> bool:
    """Remove a provider by name and return whether it was registered."""
    with _PROVIDERS_LOCK:
        existing = next((p for p in _PROVIDERS if p.name == name), None)
        if existing is None:
            return False
        _PROVIDERS.remove(existing)
        return True


def available_price_history_providers() -> tuple[str, ...]:
    """Return the registered provider names in fallback order."""
    with _PROVIDERS_LOCK:
        return tuple(provider.name for provider in _PROVIDERS)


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


def _fetch_from_stooq(symbol: str, max_rows: int = 121) -> list[dict] | None:
    """Fetch daily price history from Stooq's free CSV endpoint."""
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
    return rows


def fetch_price_history(
    symbol: str,
    max_rows: int = 121,
    providers: Sequence[PriceHistoryProvider] | None = None,
) -> list[dict] | None:
    """Fetch daily price history from the first provider that has data.

    Args:
        symbol: Ticker symbol requested by the caller.
        max_rows: Keep only the most recent rows, matching the UI window. A
            value of ``0`` or less keeps every row.
        providers: Optional explicit provider chain. When omitted, the
            registered providers are tried in order.

    Returns:
        A list of price rows, or None when no provider has data.
    """
    selected: Iterable[PriceHistoryProvider]
    if providers is None:
        with _PROVIDERS_LOCK:
            selected = tuple(_PROVIDERS)
    else:
        selected = tuple(providers)

    for provider in selected:
        try:
            rows = provider.fetch(symbol, max_rows)
        except Exception as exc:  # pylint: disable=broad-except
            logger.warning(
                "Price-history provider %s failed for %s: %s",
                provider.name,
                symbol,
                str(exc),
            )
            continue
        if rows:
            return rows[-max_rows:] if max_rows > 0 else rows
    return None


register_price_history_provider(
    PriceHistoryProvider(STOOQ_PROVIDER_NAME, _fetch_from_stooq)
)
