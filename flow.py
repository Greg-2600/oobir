#!/usr/bin/env python3
"""Stock analysis and AI-driven insights module using yfinance and Ollama.

This module provides functions to fetch financial data for stocks using yfinance,
perform technical and fundamental analysis, and generate AI-driven insights using
Ollama LLM integration.
"""

# pylint: disable=global-statement,import-outside-toplevel,no-member

import contextlib
import contextvars
import inspect
import json
import os
import sys
from datetime import date, datetime
from typing import Any

import llm_backends
from lazy_import import LazyModule

# pandas is only needed while processing price and statement frames. Importing
# it at module load would add its full dependency graph to every idle worker.
pd = LazyModule("pandas")

# yfinance pulls in a large dependency graph (curl_cffi, bs4, ...). Import it on
# first use so an idle API process that never fetches market data stays small.
_YFINANCE = None
_MARKET_DATA_ERROR_TYPES = None


def _yfinance():
    """Return the yfinance module, importing it on first use."""
    global _YFINANCE
    if _YFINANCE is None:
        import yfinance

        _YFINANCE = yfinance
    return _YFINANCE


def close_yfinance_sqlite_caches():
    """Close yfinance's thread-local SQLite caches on the current thread.

    yfinance keeps cookies, timezones and ISIN lookups in SQLite databases whose
    connections live in thread-local state. API routes run synchronous flow
    helpers on worker threads; when such a thread exits, its last reference to
    an open connection can disappear and CPython reports
    ``ResourceWarning: unclosed database``. Closing the caches here, on the
    thread that used yfinance, releases the handle deterministically.
    """
    cache_module = sys.modules.get("yfinance.cache")
    if cache_module is None:
        return

    for manager_name in ("_CookieDBManager", "_TzDBManager", "_ISINDBManager"):
        manager = getattr(cache_module, manager_name, None)
        close_db = getattr(manager, "close_db", None)
        if close_db is not None:
            close_db()


def __getattr__(name):
    """Expose ``flow.yf`` lazily without importing yfinance at module load."""
    if name == "yf":
        return _yfinance()
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")


# Point ollama client to the docker sidecar container by default.
# Can be overridden with OLLAMA_HOST env var.
_default_ollama = os.environ.get("OLLAMA_HOST", "http://ollama:11434")
os.environ.setdefault("OLLAMA_HOST", _default_ollama)
os.environ.setdefault("OLLAMA_URL", _default_ollama)
os.environ.setdefault("OLLAMA_BASE_URL", _default_ollama)

# Defer importing `ollama.chat` until after any CLI `--host` override so the
# environment variables can be set first. `ensure_ollama()` will import and
# cache the `chat` callable in `_CHAT`.
_CHAT = None
_CHAT_RESPONSE = None

# Optional per-context override set by ``use_llm_backend``. When unset, the
# analysis helpers keep using the historical ``_CHAT`` callable.
_LLM_BACKEND = contextvars.ContextVar("oobir_llm_backend", default=None)


class AIUnavailableError(RuntimeError):
    """Raised when AI analysis is disabled or no usable backend is ready."""


class MarketDataError(Exception):
    """Raised when the market data provider is rate limiting or unreachable."""

    def __init__(self, message, retry_after=None):
        super().__init__(message)
        self.retry_after = retry_after


RATE_LIMIT_RETRY_AFTER = 60

_RAISE_MARKET_DATA_ERRORS = contextvars.ContextVar(
    "oobir_raise_market_data_errors", default=False
)


def _exception_type(module, name):
    """Return an exception class from a module/namespace when available."""
    exc_type = getattr(module, name, None) if module is not None else None
    return exc_type if isinstance(exc_type, type) else None


def _market_data_error_types():
    """Resolve throttling/HTTP/transport exceptions without eager imports.

    The provider exception classes live in yfinance, requests and curl_cffi.
    Only the error path needs them, so do the imports when an exception is
    actually classified rather than when the module is first imported.
    """
    global _MARKET_DATA_ERROR_TYPES
    if _MARKET_DATA_ERROR_TYPES is not None:
        return _MARKET_DATA_ERROR_TYPES

    try:
        from yfinance.exceptions import YFRateLimitError
    except Exception:  # pylint: disable=broad-except
        YFRateLimitError = None

    try:
        from requests import exceptions as requests_exceptions
    except Exception:  # pylint: disable=broad-except
        requests_exceptions = None  # type: ignore[assignment]

    try:
        from curl_cffi import requests as curl_requests
    except Exception:  # pylint: disable=broad-except
        curl_requests = None  # type: ignore[assignment]

    curl_exceptions = getattr(curl_requests, "exceptions", None)
    _MARKET_DATA_ERROR_TYPES = (
        tuple(exc_type for exc_type in (YFRateLimitError,) if exc_type is not None),
        tuple(
            exc_type
            for exc_type in (
                _exception_type(requests_exceptions, "HTTPError"),
                _exception_type(curl_exceptions, "HTTPError"),
            )
            if exc_type is not None
        ),
        tuple(
            exc_type
            for exc_type in (
                _exception_type(requests_exceptions, "ConnectionError"),
                _exception_type(requests_exceptions, "Timeout"),
                _exception_type(curl_exceptions, "ConnectionError"),
                _exception_type(curl_exceptions, "Timeout"),
            )
            if exc_type is not None
        ),
    )
    return _MARKET_DATA_ERROR_TYPES


def _is_http_429(exc):
    """Return True when an HTTP error carries a 429 response status."""
    _, http_error_types, _ = _market_data_error_types()
    if not isinstance(exc, http_error_types):
        return False
    response = getattr(exc, "response", None)
    return getattr(response, "status_code", None) == 429


def market_data_error_for(exc):
    """Map a yfinance transport/throttling exception to MarketDataError."""
    rate_limit_types, _, transport_error_types = _market_data_error_types()
    if isinstance(exc, rate_limit_types) or _is_http_429(exc):
        return MarketDataError(
            "Yahoo Finance is rate limiting requests. Please retry shortly.",
            retry_after=RATE_LIMIT_RETRY_AFTER,
        )
    if isinstance(exc, transport_error_types):
        return MarketDataError(
            "Yahoo Finance is unreachable right now. Please try again later."
        )
    return None


def _maybe_raise_market_data_error(exc):
    """Re-raise genuine yfinance failures only while the API requests it."""
    if not _RAISE_MARKET_DATA_ERRORS.get():
        return
    if isinstance(exc, MarketDataError):
        raise exc
    mapped = market_data_error_for(exc)
    if mapped is not None:
        raise mapped from exc


@contextlib.contextmanager
def raise_market_data_errors():
    """Enable type-based yfinance failure propagation for API calls."""
    token = _RAISE_MARKET_DATA_ERRORS.set(True)
    try:
        yield
    finally:
        _RAISE_MARKET_DATA_ERRORS.reset(token)


def ensure_ollama(host: str | None = None):
    """
    Initialize the Ollama client and configure the host environment variables.

    This function sets up the global Ollama chat client and ensures that
    OLLAMA_HOST, OLLAMA_URL, and OLLAMA_BASE_URL environment variables
    are properly configured for subsequent AI function calls.

    Parameters
    ----------
    host : str or None, optional
        The Ollama server URL (e.g., "http://localhost:11434").
        If provided, overrides any existing environment variables.
        If None, uses the existing OLLAMA_HOST env var or the default.

    Side Effects
    ------------
    - Sets OLLAMA_HOST, OLLAMA_URL, and OLLAMA_BASE_URL environment variables
    - Imports and initializes the global _chat function from ollama module
    - Initializes the global _ChatResponse type if available

    Notes
    -----
    - Should be called before any AI analysis functions
    - Safe to call multiple times; only imports ollama on first call
    - The default host is defined by _default_ollama module variable
    """
    global _CHAT, _CHAT_RESPONSE  # pylint: disable=global-statement,import-outside-toplevel
    if not llm_backends.ai_enabled():
        return
    if llm_backends.selected_backend_name() != "ollama":
        return
    if host:
        os.environ["OLLAMA_HOST"] = host
        os.environ["OLLAMA_URL"] = host
        os.environ["OLLAMA_BASE_URL"] = host

    # ensure defaults exist
    _host = os.environ.get("OLLAMA_HOST", _default_ollama)
    os.environ.setdefault("OLLAMA_HOST", _host)
    os.environ.setdefault("OLLAMA_URL", _host)
    os.environ.setdefault("OLLAMA_BASE_URL", _host)

    if _CHAT is None:
        from ollama import (
            chat as _chat_fn,
        )  # pylint: disable=import-outside-toplevel,no-member

        try:
            from ollama import (
                ChatResponse as _chat_resp,
            )  # pylint: disable=import-outside-toplevel,no-member

            _CHAT_RESPONSE = _chat_resp
        except Exception:  # pylint: disable=broad-except
            _CHAT_RESPONSE = None
        _CHAT = _chat_fn
        try:
            llm_backends.register_backend(
                llm_backends.CallableChatBackend("ollama", _chat_fn),
                default=True,
                replace=True,
            )
        except (TypeError, ValueError):  # pragma: no cover - defensive
            pass


def ensure_ai_backend():
    """Return a usable AI backend or raise :class:`AIUnavailableError`."""
    if not llm_backends.ai_enabled():
        raise AIUnavailableError(llm_backends.AI_DISABLED_DETAIL)

    name = llm_backends.selected_backend_name()
    backend = llm_backends.get_backend(name)
    if backend is not None:
        try:
            llm_backends.set_default_backend(name)
        except ValueError:  # pragma: no cover - defensive
            pass
        return backend

    if name == "ollama":
        try:
            ensure_ollama()
        except Exception as exc:  # pylint: disable=broad-except
            raise AIUnavailableError(
                "AI analysis is unavailable: backend 'ollama' could not be "
                "initialized. Check that Ollama is running."
            ) from exc
        backend = llm_backends.get_backend("ollama")
        if backend is not None:
            llm_backends.set_default_backend("ollama")
            return backend
        # Tests and embedders may inject the legacy callable without importing
        # the ollama package.
        if _CHAT is not None:
            return llm_backends.CallableChatBackend("ollama", _CHAT)
        raise AIUnavailableError(
            "AI analysis is unavailable: backend 'ollama' is not available. "
            "Check that Ollama is running."
        )

    if name == "openai_compatible":
        try:
            backend = llm_backends.register_openai_compatible_backend_from_env(
                replace=True
            )
        except (TypeError, ValueError) as exc:
            raise AIUnavailableError(
                "AI analysis is unavailable: backend 'openai_compatible' is not "
                f"configured ({exc})."
            ) from exc
        llm_backends.set_default_backend(backend.name)
        return backend

    if name == "gemini":
        raise AIUnavailableError(
            "AI analysis is unavailable: backend 'gemini' is not built in. Use "
            "OOBIR_LLM_BACKEND=openai_compatible with a Gemini OpenAI-compatible "
            "gateway instead."
        )

    raise AIUnavailableError(
        f"AI analysis is unavailable: backend '{name}' is not registered."
    )


def ai_backend_error() -> str | None:
    """Return a safe reason AI is unavailable, or None when it looks ready."""
    if not llm_backends.ai_enabled():
        return llm_backends.AI_DISABLED_DETAIL

    name = llm_backends.selected_backend_name()
    if llm_backends.get_backend(name) is not None:
        return None
    if name == "ollama":
        return (
            "AI analysis is unavailable: backend 'ollama' is not available. "
            "Check that Ollama is running."
        )
    if name == "openai_compatible":
        _, _, _, missing = llm_backends.openai_compatible_config_from_env()
        if missing:
            return (
                "AI analysis is unavailable: backend 'openai_compatible' is not "
                f"configured (missing {', '.join(missing)})."
            )
        return None
    return f"AI analysis is unavailable: backend '{name}' is not registered."


def _ensure_chat_backend():
    """Prepare whichever backend the analysis helpers should call."""
    selected = llm_backends.selected_backend_name()
    if llm_backends.get_backend(selected) is not None:
        return
    if selected == "ollama":
        ensure_ollama()
    else:
        ensure_ai_backend()


@contextlib.contextmanager
def use_llm_backend(name: str):
    """Route AI analysis calls through a registered backend for this context.

    Args:
        name: Name of a backend registered with :mod:`llm_backends`.

    Raises:
        ValueError: If no backend with that name is registered.
    """
    backend = llm_backends.get_backend(name)
    if backend is None:
        raise ValueError(f"unknown LLM backend: {name}")
    token = _LLM_BACKEND.set(backend)
    try:
        yield backend
    finally:
        _LLM_BACKEND.reset(token)


def _chat_completion(**kwargs):
    """Send a chat request through the active, selected, or legacy backend."""
    backend = _LLM_BACKEND.get()
    if backend is not None:
        return backend.chat(**kwargs)

    if llm_backends.ai_enabled():
        backend = llm_backends.get_backend(llm_backends.selected_backend_name())
        if backend is not None:
            return backend.chat(**kwargs)

    if _CHAT is not None:
        return _CHAT(**kwargs)

    backend = llm_backends.get_backend()
    if backend is not None:
        return backend.chat(**kwargs)
    raise RuntimeError("no AI chat backend is available")


# Suppress specific warnings by redirecting stderr
class DummyFile:  # pylint: disable=too-few-public-methods
    """Dummy file object to suppress warnings."""

    def write(self, x):
        """Discard written output."""


# Redirect stderr to suppress warnings
sys.stderr = DummyFile()


def get_fundamentals(ticker):
    """Retrieve company fundamentals for a given ticker and return them as a JSON string.

    Parameters
    ----------
    ticker : str
        Stock ticker symbol to query via yfinance.Ticker.

    Returns
    -------
    str or None
        A JSON-formatted string containing the ticker's fundamentals (from yfinance.Ticker.info)
        on success, or None if an exception occurs.

    Side effects
    ------------
    - Catches and prints any exceptions encountered while fetching data.

    Notes
    -----
    - Requires the yfinance package and the json module.
    - yfinance.Ticker.info performs network I/O and may return incomplete data or raise exceptions.
    """
    try:
        yf_obj = _yfinance().Ticker(ticker)
        fundamentals_json = json.dumps(yf_obj.info)
        return fundamentals_json

    except Exception as exc:  # pylint: disable=broad-except
        _maybe_raise_market_data_error(exc)
        print(f"An error occurred while fetching fundamentals: {exc}")
        return None


def get_price_history(ticker):
    """Retrieve the recent price history for a given ticker symbol and return it as a JSON string.

    Parameters
    ----------
    ticker : str
        Stock ticker symbol accepted by yfinance (e.g., "AAPL", "MSFT").

    Returns
    -------
    str or None
        A JSON string containing the price history in "table" orientation if successful.
        Returns None if an error occurs while fetching or serializing the data.

    Notes
    -----
    - Uses yfinance.Ticker(ticker).history(period="121d") to request the last 121 days of data.
    - Calls pandas.set_option('display.max_rows', None) as a side effect.
    - On error, the function prints an error message and returns None.
    - Requires the `yfinance` and `pandas` packages; yfinance is imported lazily.

    Example
    -------
    >>> json_str = get_price_history("AAPL")
    >>> isinstance(json_str, str)
    True
    """
    try:
        pd.set_option("display.max_rows", None)
        yf_obj = _yfinance().Ticker(ticker)
        price_history = yf_obj.history(period="121d")
        price_history_json = price_history.to_json(orient="table")
        return price_history_json

    except Exception as exc:  # pylint: disable=broad-except
        _maybe_raise_market_data_error(exc)
        print(f"An error occurred while fetching price_history: {exc}")
        return None


def get_analyst_price_targets(ticker):
    """Retrieve analyst price targets for a given ticker symbol.

    Parameters
    ----------
    ticker : str
        Stock ticker symbol understood by yfinance (e.g. "AAPL").

    Returns
    -------
    dict or object or None
                - dict: a dictionary representation of the analyst price targets
                    if conversion succeeds.
                - object: the original object returned by
                    yfinance.Ticker(...).analyst_price_targets (commonly a
                    pandas.DataFrame) if conversion to dict fails.
                - None: if an exception occurs while fetching data; an error
                    message is printed in this case.

    Notes
    -----
    - This function uses yfinance.Ticker(ticker).analyst_price_targets under the hood.
    - Exceptions raised by yfinance are caught; no exceptions are propagated.
    """
    try:
        yf_obj = _yfinance().Ticker(ticker)
        analyst_price_targets = yf_obj.analyst_price_targets
        try:
            return dict(analyst_price_targets)
        except Exception:  # pylint: disable=broad-except
            return analyst_price_targets

    except Exception as exc:  # pylint: disable=broad-except
        _maybe_raise_market_data_error(exc)
        print(f"An error occurred while fetching analyst_price_targets: {exc}")
        return None


def get_calendar(ticker):
    """Retrieve the calendar for a given ticker.

    Parameters
    ----------
    ticker : str
        Ticker symbol (passed to yfinance.Ticker).

    Returns
    -------
    dict or None
        A dictionary representation of the ticker's calendar. The function attempts
        the following in order:
          1. Return calendar.to_dict() if available.
          2. Return a dict where any date or datetime values are converted to ISO
             8601 strings.
          3. Return dict(calendar) as a last resort.
        If an unexpected error occurs while fetching the calendar, the function
        prints an error message and returns None.

    Notes
    -----
    - This function suppresses most internal exceptions and prefers returning a
      dictionary or None rather than raising.
    - Date and datetime objects in the calendar are converted to ISO format when
      the direct to_dict() call is not available.
    """
    try:
        yf_obj = _yfinance().Ticker(ticker)
        calendar = yf_obj.calendar
        try:
            return calendar.to_dict()  # pylint: disable=no-member
        except Exception:  # pylint: disable=broad-except
            try:
                return {
                    k: (v.isoformat() if isinstance(v, (date, datetime)) else v)
                    for k, v in dict(calendar).items()
                }
            except Exception:  # pylint: disable=broad-except
                return dict(calendar)

    except Exception as exc:  # pylint: disable=broad-except
        _maybe_raise_market_data_error(exc)
        print(f"An error occurred while fetching calendar: {exc}")
        return None


def get_quarterly_income_stmt(ticker):
    """Retrieve the quarterly income statement for a given ticker symbol using yfinance.

    Parameters
    ----------
    ticker : str
        The stock ticker symbol passed to yfinance.Ticker.

    Returns
    -------
    dict | object | None
        - dict: A dictionary representation of the quarterly income statement when
          the underlying object's `.to_dict()` call succeeds.
        - object: The raw object returned by yfinance (commonly a pandas DataFrame)
          if `.to_dict()` raises an exception.
        - None: If an error occurs while initializing yfinance.Ticker or accessing
          the quarterly income statement; an error message is printed to stdout.

    Notes
    -----
    - This function catches exceptions raised by yfinance and by `.to_dict()`. It
      prints an error message on failure and returns None.
    """
    try:
        yf_obj = _yfinance().Ticker(ticker)
        quarterly_income_stmt = yf_obj.quarterly_income_stmt
        try:
            # Convert Timestamp index to string to make it JSON-serializable
            quarterly_income_stmt.index = quarterly_income_stmt.index.astype(str)
            # Orient by index so top-level keys are dates as the UI expects
            return quarterly_income_stmt.to_dict(orient="index")
        except Exception:  # pylint: disable=broad-except
            return quarterly_income_stmt

    except Exception as exc:  # pylint: disable=broad-except
        _maybe_raise_market_data_error(exc)
        print(f"An error occurred while fetching quarterly_income_stmt: {exc}")
        return None


def get_option_chain(ticker):
    """Retrieve the option chain (calls) for a given ticker using yfinance.

    Parameters
    ----------
    ticker : str
        Stock ticker symbol (e.g. "AAPL").

    Returns
    -------
    dict or list or object or None
        - If successful, attempts to return the calls option chain as a dict via
          DataFrame.to_dict().
        - If that conversion fails, attempts to return a list of record dicts
          (using _asdict or dict on each record).
        - If those conversions fail, returns the raw option_chain object as returned
          by yfinance.
        - Returns None if an exception occurs while fetching data (an error message
          is printed).

    Notes
    -----
    - Uses the first available expiration date (yf.Ticker(ticker).options[0]).
    - Requires the yfinance package. Conversions are best-effort and exceptions
      are swallowed to provide a fallback value.
    """
    try:
        yf_obj = _yfinance().Ticker(ticker)
        option_chain = yf_obj.option_chain(yf_obj.options[0]).calls
        try:
            # Convert Timestamp index to string to make it JSON-serializable
            option_chain.index = option_chain.index.astype(str)
            return option_chain.to_dict()
        except Exception:  # pylint: disable=broad-except
            try:
                return [
                    r._asdict() if hasattr(r, "_asdict") else dict(r)
                    for r in option_chain
                ]
            except Exception:  # pylint: disable=broad-except
                return option_chain

    except Exception as exc:  # pylint: disable=broad-except
        _maybe_raise_market_data_error(exc)
        print(f"An error occurred while fetching option_chain: {exc}")
        return None


def get_recommendations(ticker):
    """Retrieve analyst recommendations summary for a given ticker.

    Returns strong buy / buy / hold / sell / strong sell counts by period."""
    try:
        yf_obj = _yfinance().Ticker(ticker)
        df = yf_obj.recommendations
        if df is None or df.empty:
            return None
        df.index = df.index.astype(str)
        return df.to_dict()
    except Exception as exc:  # pylint: disable=broad-except
        _maybe_raise_market_data_error(exc)
        print(f"An error occurred while fetching recommendations: {exc}")
        return None


def get_institutional_holders(ticker):
    """Retrieve top institutional shareholders for a given ticker."""
    try:
        yf_obj = _yfinance().Ticker(ticker)
        df = yf_obj.institutional_holders
        if df is None or df.empty:
            return None
        df.index = df.index.astype(str)
        return df.to_dict()
    except Exception as exc:  # pylint: disable=broad-except
        _maybe_raise_market_data_error(exc)
        print(f"An error occurred while fetching institutional holders: {exc}")
        return None


def get_insider_transactions(ticker):
    """Retrieve recent insider transactions for a given ticker."""
    try:
        yf_obj = _yfinance().Ticker(ticker)
        df = yf_obj.insider_transactions
        if df is None or df.empty:
            return None
        df.index = df.index.astype(str)
        return df.to_dict()
    except Exception as exc:  # pylint: disable=broad-except
        _maybe_raise_market_data_error(exc)
        print(f"An error occurred while fetching insider transactions: {exc}")
        return None


def get_analyst_upgrades_downgrades(ticker):
    """Retrieve recent analyst upgrades, downgrades, and price target changes."""
    try:
        yf_obj = _yfinance().Ticker(ticker)
        df = yf_obj.upgrades_downgrades
        if df is None or df.empty:
            return None
        df.index = df.index.astype(str)
        return df.to_dict()
    except Exception as exc:  # pylint: disable=broad-except
        _maybe_raise_market_data_error(exc)
        print(f"An error occurred while fetching analyst upgrades/downgrades: {exc}")
        return None


def get_news(ticker):
    """Retrieve news for a given ticker."""
    try:
        yf_obj = _yfinance().Ticker(ticker)
        news = yf_obj.get_news(count=5, tab="news")
        return news

    except Exception as exc:  # pylint: disable=broad-except
        _maybe_raise_market_data_error(exc)
        print(f"An error occurred while fetching news: {exc}")
        return None


def get_balance_sheet(ticker):
    """Retrieve the annual balance sheet for a given ticker.

    Parameters
    ----------
    ticker : str
        Stock ticker symbol accepted by yfinance (e.g., "AAPL").

    Returns
    -------
    dict | pandas.DataFrame | None
        - dict: the balance sheet converted from a pandas.DataFrame via
          DataFrame.to_dict()
        - pandas.DataFrame: the raw DataFrame if conversion to dict fails
        - None: if an exception occurs while fetching the data

    Behavior
    --------
    - Uses yfinance.Ticker(ticker).get_balance_sheet() to obtain the balance sheet.
    - Sets pandas display.max_rows to None (affects global pandas settings).
    - Catches exceptions during fetch, prints an error message, and returns None.

    Examples
    --------
    >>> get_balance_sheet("AAPL")
    {'Total Assets': {...}, ...}
    """
    try:
        pd.set_option("display.max_rows", None)
        yf_obj = _yfinance().Ticker(ticker)
        balance_sheet = yf_obj.get_balance_sheet()
        try:
            # Convert Timestamp index to string to make it JSON-serializable
            balance_sheet.index = balance_sheet.index.astype(str)
            # Orient by index so top-level keys are dates as the UI expects
            return balance_sheet.to_dict(orient="index")
        except Exception:  # pylint: disable=broad-except
            return balance_sheet

    except Exception as exc:  # pylint: disable=broad-except
        _maybe_raise_market_data_error(exc)
        print(f"An error occurred while fetching balance_sheet: {exc}")
        return None


def get_screen_undervalued_large_caps():
    """Retrieve stock screen of undervalued large cap stocks."""
    try:
        screen = _yfinance().screener.screen("undervalued_large_caps")
        tickers = [quote["symbol"] for quote in screen["quotes"]]
        return tickers

    except Exception as exc:  # pylint: disable=broad-except
        _maybe_raise_market_data_error(exc)
        print(f"An error occurred while fetching undervalued_large_caps: {exc}")
        return None


def _quote_dollar_change(quote):
    """Return the quote's price change in dollars.

    ``regularMarketChange`` is the currency change. When that field is missing,
    derive it from ``regularMarketChangePercent`` and the last price. A present
    change of zero stays zero and does not fall through to the percent.
    """
    if quote.get("regularMarketChange") is not None:
        change = _safe_float(quote.get("regularMarketChange"))
        return 0.0 if change is None else change
    price = _safe_float(quote.get("regularMarketPrice"))
    percent = _safe_float(quote.get("regularMarketChangePercent"))
    if price is None or percent is None:
        return 0.0
    return price * (percent / 100.0)


def _dollar_flow(price_change, volume):
    """Return signed dollar flow: price change times volume."""
    change = _safe_float(price_change)
    shares = _safe_float(volume)
    if not change or not shares:
        return 0.0
    return change * shares


def get_money_flow_stocks(period="day", direction="in", limit=25):
    """Get top stocks by money flow (net dollar volume) for a given period.

    Money flow is calculated as price change * volume, showing where money is
    flowing in (buying) or out (selling) of stocks.

    Parameters
    ----------
    period : str
        Time period - 'day', 'week', 'month', '3month', '6month', 'year'
    direction : str
        'in' for money flowing in (gainers), 'out' for money flowing out (losers)
    limit : int
        Number of results to return

    Returns
    -------
    list of dict with keys: symbol, shortName, regularMarketPrice,
        regularMarketChange, regularMarketChangePercent, regularMarketVolume,
        moneyFlow (signed price change in dollars times volume)
    """
    try:
        if period == "day":
            screen = _yfinance().screener.screen(
                "day_gainers" if direction == "in" else "day_losers", count=limit
            )
            results = []
            for quote in screen.get("quotes", [])[:limit]:
                price = quote.get("regularMarketPrice", 0)
                change = _quote_dollar_change(quote)
                volume = quote.get("regularMarketVolume", 0)
                money_flow = _dollar_flow(change, volume)

                results.append(
                    {
                        "symbol": quote.get("symbol", ""),
                        "shortName": quote.get(
                            "shortName", quote.get("displayName", "")
                        ),
                        "longName": quote.get("longName", ""),
                        "regularMarketPrice": price,
                        "regularMarketChange": change,
                        "regularMarketChangePercent": quote.get(
                            "regularMarketChangePercent", 0
                        ),
                        "regularMarketVolume": volume,
                        "averageDailyVolume3Month": quote.get(
                            "averageDailyVolume3Month", 0
                        ),
                        "marketCap": quote.get("marketCap", 0),
                        "moneyFlow": money_flow,
                        "exchange": quote.get("exchange", ""),
                        "quoteType": quote.get("quoteType", "EQUITY"),
                    }
                )
            return results

        rows = get_money_flow_rows(period)
        if rows is None:
            return None
        return sort_money_flow_rows(rows, direction, limit)

    except Exception as exc:  # pylint: disable=broad-except
        _maybe_raise_market_data_error(exc)
        print(f"An error occurred while fetching money flow stocks: {exc}")
        return None


def get_money_flow_rows(period="week"):
    """Fetch and score money-flow rows for a non-day period, unsorted.

    The provider work depends only on the period: both directions and every
    limit share the same active-ticker snapshot and histories. Callers sort and
    slice the returned rows per request so the expensive fetch can be cached
    once per period.
    """
    try:
        period_map = {
            "week": ("5d", 5),
            "month": ("1mo", 30),
            "3month": ("3mo", 90),
            "6month": ("6mo", 180),
            "year": ("1y", 365),
        }

        if period not in period_map:
            period = "week"

        yf_period, _days = period_map[period]

        screen = _yfinance().screener.screen("most_actives", count=100)
        quotes: dict[str, dict] = {}
        for quote in screen.get("quotes", []):
            if quote.get("quoteType") == "EQUITY":
                quotes.setdefault(quote["symbol"], quote)
        tickers = list(quotes)

        if not tickers:
            return []

        ticker_data = {}
        for ticker in tickers[:100]:
            try:
                quote = quotes.get(ticker, {})
                t = _yfinance().Ticker(ticker)
                hist = t.history(period=yf_period, auto_adjust=True)
                if len(hist) < 2:
                    continue

                start_price = hist["Close"].iloc[0]
                end_price = hist["Close"].iloc[-1]
                # The screen quote already carries the latest market price, so
                # reuse it instead of asking fast_info for another round trip
                # per ticker. Fall back to the history close when it is absent.
                current_price = quote.get("regularMarketPrice") or end_price

                if start_price <= 0:
                    continue

                period_return = ((end_price - start_price) / start_price) * 100
                avg_volume = hist["Volume"].mean() if "Volume" in hist.columns else 0
                money_flow = _dollar_flow(end_price - start_price, avg_volume)

                ticker_data[ticker] = {
                    "symbol": ticker,
                    "shortName": quote.get("shortName", quote.get("displayName", "")),
                    "longName": quote.get("longName", ""),
                    "regularMarketPrice": current_price,
                    "periodChange": period_return,
                    "periodChangePercent": period_return,
                    "regularMarketVolume": quote.get("regularMarketVolume", avg_volume),
                    "averageDailyVolume3Month": quote.get(
                        "averageDailyVolume3Month", avg_volume
                    ),
                    "marketCap": quote.get("marketCap", 0),
                    "moneyFlow": money_flow,
                    "exchange": quote.get("exchange", ""),
                    "quoteType": quote.get("quoteType", "EQUITY"),
                }
            # Skip tickers whose upstream data is incomplete.
            except Exception as exc:  # nosec B112
                _maybe_raise_market_data_error(exc)
                continue

        return list(ticker_data.values())

    except Exception as exc:  # pylint: disable=broad-except
        _maybe_raise_market_data_error(exc)
        print(f"An error occurred while fetching money flow rows: {exc}")
        return None


def sort_money_flow_rows(rows, direction, limit):
    """Keep rows that moved with ``direction`` and rank them by dollar flow.

    ``in`` is gainers (positive period change) and ``out`` is losers. Both
    directions are ordered by the absolute dollar flow, largest first, so a
    large loser is not reported as money flowing in.
    """
    want_gainers = direction == "in"
    selected = []
    for row in rows:
        change = _safe_float(row.get("periodChange"))
        if change is None or change == 0:
            continue
        if (change > 0) == want_gainers:
            selected.append(row)
    selected.sort(
        key=lambda row: abs(_safe_float(row.get("moneyFlow")) or 0.0),
        reverse=True,
    )
    return selected[:limit]


def _safe_float(value):
    try:
        val = float(value)
        if pd.isna(val):
            return None
        return val
    except Exception:  # pylint: disable=broad-except
        return None


def _format_money(value):
    if value is None:
        return "n/a"
    magnitude = abs(value)
    if magnitude >= 1e9:
        return f"${value / 1e9:.1f}B"
    if magnitude >= 1e6:
        return f"${value / 1e6:.1f}M"
    return f"${value:,.0f}"


def _format_ratio(value):
    if value is None:
        return "n/a"
    return f"{value:.2f}"


def _latest_balance_sheet_slice(balance_sheet):
    if balance_sheet is None:
        return None, None

    if isinstance(balance_sheet, pd.DataFrame):
        try:
            frame = balance_sheet.copy()
            frame.index = frame.index.astype(str)
            balance_sheet = frame.to_dict(orient="index")
        except Exception:  # pylint: disable=broad-except
            return None, None

    if not isinstance(balance_sheet, dict):
        return None, None

    if balance_sheet and all(isinstance(v, dict) for v in balance_sheet.values()):

        def _period_key(key):
            try:
                return pd.to_datetime(key)
            except Exception:  # pylint: disable=broad-except
                return key

        ordered = sorted(balance_sheet.keys(), key=_period_key, reverse=True)
        period = ordered[0]
        metrics = balance_sheet.get(period, {})
    else:
        period = "latest"
        metrics = balance_sheet

    if not isinstance(metrics, dict):
        return None, None

    return metrics, period


def _summarize_balance_sheet_for_prompt(balance_sheet):
    metrics, period = _latest_balance_sheet_slice(balance_sheet)
    if not metrics:
        return None, period

    def _get_value(*keys):
        for key in keys:
            if key in metrics:
                val = _safe_float(metrics.get(key))
                if val is not None:
                    return val
        return None

    def _round(val):
        if val is None:
            return None
        try:
            return round(float(val), 2)
        except Exception:  # pylint: disable=broad-except
            return None

    total_assets = _get_value("Total Assets", "TotalAssets")
    total_liabilities = _get_value("Total Liab", "Total Liabilities", "TotalLiab")
    equity = _get_value(
        "Total Stockholder Equity",
        "Total Stockholders Equity",
        "Stockholder Equity",
        "Total Equity",
    )
    current_assets = _get_value("Total Current Assets", "Current Assets")
    current_liabilities = _get_value("Total Current Liabilities", "Current Liabilities")
    cash = _get_value(
        "Cash And Cash Equivalents",
        "Cash And Cash Equivalents USD",
        "Cash",
        "Cash Equivalents",
    )
    long_debt = _get_value("Long Term Debt", "LongTermDebt")
    short_debt = _get_value(
        "Short Long Term Debt", "Short Term Debt", "Short Term Borrowings"
    )
    total_debt = _get_value("Total Debt")

    if total_debt is None and (long_debt is not None or short_debt is not None):
        total_debt = (long_debt or 0) + (short_debt or 0)

    working_capital = None
    if current_assets is not None and current_liabilities is not None:
        working_capital = current_assets - current_liabilities

    current_ratio = None
    if current_assets is not None and current_liabilities not in (None, 0):
        current_ratio = current_assets / current_liabilities

    cash_ratio = None
    if cash is not None and current_liabilities not in (None, 0):
        cash_ratio = cash / current_liabilities

    debt_to_equity = None
    if total_debt is not None and equity not in (None, 0):
        debt_to_equity = total_debt / equity

    net_debt = None
    if total_debt is not None and cash is not None:
        net_debt = total_debt - cash

    payload_metrics = {}

    for key, val in [
        ("total_assets", total_assets),
        ("total_liabilities", total_liabilities),
        ("equity", equity),
        ("current_assets", current_assets),
        ("current_liabilities", current_liabilities),
        ("working_capital", working_capital),
        ("cash", cash),
        ("total_debt", total_debt),
        ("net_debt", net_debt),
        ("current_ratio", current_ratio),
        ("cash_ratio", cash_ratio),
        ("debt_to_equity", debt_to_equity),
    ]:
        rounded = _round(val)
        if rounded is not None:
            payload_metrics[key] = rounded

    if not payload_metrics:
        return None, period

    return payload_metrics, period


def _render_balance_sheet_bullets(metrics):
    """Render a deterministic four-line Graham-style balance sheet summary."""
    current_ratio = metrics.get("current_ratio")
    cash_ratio = metrics.get("cash_ratio")
    working_capital = metrics.get("working_capital")
    equity = metrics.get("equity")
    total_assets = metrics.get("total_assets")
    total_liabilities = metrics.get("total_liabilities")
    debt_to_equity = metrics.get("debt_to_equity")
    net_debt = metrics.get("net_debt")
    total_debt = metrics.get("total_debt")

    liquidity_bits = []
    if current_ratio is not None:
        liquidity_bits.append(f"current ratio {current_ratio:.2f}")
    if cash_ratio is not None:
        liquidity_bits.append(f"cash ratio {cash_ratio:.2f}")
    if working_capital is not None:
        liquidity_bits.append(
            "positive working capital"
            if working_capital > 0
            else "working capital tight"
        )
    liquidity = (
        ", ".join(liquidity_bits)
        if liquidity_bits
        else "insufficient data on near-term coverage"
    )

    leverage_bits = []
    if debt_to_equity is not None:
        leverage_bits.append(f"D/E {debt_to_equity:.2f}")
    if total_debt is not None:
        leverage_bits.append(
            "net cash"
            if (net_debt is not None and net_debt < 0)
            else "net debt present"
        )
    if equity is not None:
        leverage_bits.append("equity positive" if equity > 0 else "equity negative")
    leverage = (
        ", ".join(leverage_bits) if leverage_bits else "unable to assess leverage"
    )

    margin_bits = []
    if equity is not None and total_assets not in (None, 0):
        margin_bits.append(f"equity {equity / total_assets:.0%} of assets")
    if total_assets is not None and total_liabilities not in (None, 0):
        margin_bits.append(
            f"assets/liabilities {total_assets / total_liabilities:.2f}x"
        )
    margin = (
        ", ".join(margin_bits) if margin_bits else "limited without price or earnings"
    )

    liquidity_line = f"Liquidity: {liquidity}"
    leverage_line = f"Leverage: {leverage}"
    margin_line = f"Margin of Safety: {margin}"

    liquidity_ok = current_ratio is not None and current_ratio >= 1.5
    leverage_ok = (
        (debt_to_equity is None or debt_to_equity <= 1.0)
        and (net_debt is None or net_debt <= 0)
        and (equity is None or equity > 0)
    )
    verdict = "VALUE" if liquidity_ok and leverage_ok else "INCONCLUSIVE"
    verdict_line = f"Verdict: {verdict}"

    return f"{liquidity_line}\n{leverage_line}\n{margin_line}\n{verdict_line}"


def _coerce_balance_sheet_response(metrics, raw_text):
    """Ensure balance sheet AI output is four labeled lines; otherwise synthesize it."""

    def _maybe_use_raw(text):
        if not text:
            return None
        lines = [ln.strip() for ln in text.splitlines() if ln.strip()]
        labels = ["liquidity", "leverage", "margin of safety", "verdict"]
        if len(lines) < 4:
            return None
        head = lines[:4]
        if all(head[i].lower().startswith(labels[i]) for i in range(4)):
            candidate = "\n".join(head)
            if len(candidate.replace("\n", " ").split()) <= 120:
                return candidate
        return None

    formatted = _maybe_use_raw(raw_text)
    if formatted:
        return formatted

    return _render_balance_sheet_bullets(metrics)


def get_ai_balance_sheet_analysis(ticker):
    """
    Generate an AI-driven analysis of a company's balance sheet.

    This function retrieves a company's balance sheet for the given ticker,
    ensures the local Ollama runtime is available, and sends a prompt to a
    configured LLM to produce valuation insights, fundamental analysis, and
    risk/reward commentary based on the retrieved balance sheet.

    Args:
        ticker (str): The security ticker symbol used to fetch the balance sheet.

    Returns:
        str or None: The textual analysis returned by the AI model on success,
        or None if an error occurred while fetching data or querying the model.

    Side effects:
        - Calls get_balance_sheet(ticker) to obtain financial data.
        - Calls ensure_ollama() to prepare the local LLM runtime.
        - Calls _chat(...) to send the prompt to the LLM; the prompt includes the
          retrieved balance sheet and instructs the model to adopt a specific
          expert persona.

    Errors:
        - Exceptions are caught internally; on exception the function prints an
          error message and returns None.

    Notes:
        - The prompt instructs the model to adopt the persona of a named historical
          investor. Output is AI-generated and may not reflect the views of that
          individual. Use the analysis as informational, not as definitive advice.
    """
    try:
        balance_sheet = get_balance_sheet(ticker)
        summary_metrics, period = _summarize_balance_sheet_for_prompt(balance_sheet)
        if not summary_metrics:
            return "Balance sheet data unavailable for analysis."

        summary_json = json.dumps(
            {
                "ticker": ticker,
                "period": period,
                "metrics": summary_metrics,
            },
            separators=(",", ":"),
        )

        _ensure_chat_backend()
        response = _chat_completion(
            model="huihui_ai/llama3.2-abliterate:3b",
            messages=[
                {
                    "role": "system",
                    "content": (
                        "You are a financial analyst following Benjamin Graham principles. "
                        "Evaluate the given balance sheet data ONLY. "
                        "Do NOT write code, ask questions, or provide calculations. "
                        "Respond with exactly four labeled lines: Liquidity, Leverage, Margin of Safety, Verdict. "
                        "The verdict must be VALUE or INCONCLUSIVE. Keep each line short."
                    ),
                },
                {
                    "role": "user",
                    "content": (
                        f"Analyze this balance sheet (JSON): {summary_json}\n\n"
                        "Respond with EXACTLY four labeled lines:\n"
                        "1. Liquidity: [current ratio, working capital, cash]\n"
                        "2. Leverage: [debt levels, D/E, net debt]\n"
                        "3. Margin of Safety: [equity cushion, asset coverage]\n"
                        "4. Verdict: VALUE or INCONCLUSIVE\n\n"
                        "No explanations or calculations; only four labeled lines."
                    ),
                },
            ],
        )

        balance_sheet_analysis = getattr(response, "message", response).content  # pylint: disable=no-member
        return _coerce_balance_sheet_response(summary_metrics, balance_sheet_analysis)

    except Exception as exc:  # pylint: disable=broad-except
        _maybe_raise_market_data_error(exc)
        print(f"An error occurred while performing balance_sheet_analysis: {exc}")
        return None


def get_ai_fundamental_analysis(ticker):
    """Ask an AI to perform a fundamentals-based analysis for a given ticker.

    This function:
    - Retrieves fundamentals for the provided ticker via get_fundamentals(ticker).
    - Ensures the Ollama runtime is available (ensure_ollama()).
    - Sends a prompt to an AI model (configured to respond as "Benjamin Graham")
        to produce expert insights on valuation metrics, fundamental analysis,
        and potential risks and rewards.
    - Extracts and returns the AI-generated message content.

    Parameters:
            ticker (str): The ticker symbol to analyze.

    Returns:
            Optional[str]: The AI-generated fundamental analysis text on success;
            None if an error occurs.

    Side effects:
            - Calls get_fundamentals, ensure_ollama, and _CHAT (may perform network/IO).
            - Prints an error message and returns None if an exception is raised.

    Notes:
            The function catches all exceptions and does not propagate them to the caller.
    """
    try:
        fundamentals = get_fundamentals(ticker)

        # Build a compact fundamentals summary for the AI prompt to keep token usage low.
        try:
            data = json.loads(fundamentals) if fundamentals else {}
        except Exception:
            data = {}

        keys = [
            "symbol",
            "shortName",
            "longName",
            "marketCap",
            "trailingPE",
            "forwardPE",
            "trailingEPS",
            "earningsQuarterlyGrowth",
            "revenue",
            "regularMarketPrice",
            "regularMarketPreviousClose",
            "fiftyTwoWeekHigh",
            "fiftyTwoWeekLow",
            "totalCash",
            "totalDebt",
            "ebitda",
            "freeCashflow",
            "profitMargins",
            "returnOnEquity",
            "pegRatio",
            "dividendYield",
        ]

        fundamentals_summary = {}
        for k in keys:
            if k in data:
                fundamentals_summary[k] = data.get(k)
            else:
                alt = next(
                    (key for key in data if key.lower() == k.lower()),
                    None,
                )
                if alt is not None:
                    fundamentals_summary[k] = data.get(alt)

        # Small helpful derived field
        market_cap = fundamentals_summary.get("marketCap")
        if "marketCap" in fundamentals_summary and isinstance(market_cap, (int, float)):
            fundamentals_summary["marketCapBillions"] = round(market_cap / 1e9, 2)

        fundamentals_summary_json = json.dumps(
            {"ticker": ticker, "fundamentals_summary": fundamentals_summary},
            separators=(",", ":"),
            ensure_ascii=False,
        )

        _ensure_chat_backend()
        messages = [
            {
                "role": "system",
                "content": (
                    "You are a concise financial analyst. Produce 4–6 short, plain bullet points. "
                    "Focus on valuation, balance-sheet strength, cash flow, and material risks. "
                    "Keep bullets factual and succinct."
                ),
            },
            {
                "role": "user",
                "content": (
                    f"Analyze this compact fundamentals JSON and respond with 4–6 concise bullets:\n{fundamentals_summary_json}"
                ),
            },
        ]
        response = _chat_completion(
            model="huihui_ai/llama3.2-abliterate:3b",
            messages=messages,
        )

        fundamental_analysis = getattr(response, "message", response).content  # pylint: disable=no-member
        return fundamental_analysis

    except Exception as exc:  # pylint: disable=broad-except
        _maybe_raise_market_data_error(exc)
        print(f"An error occurred while performing fundamental analysis: {exc}")
        return None


def get_ai_quarterly_income_stm_analysis(ticker):
    """Perform an AI-driven analysis of a company's quarterly income statement.

    Parameters
    ----------
    ticker : str
        The stock ticker symbol whose quarterly income statement will be fetched
        and analyzed.

    Returns
    -------
    str or None
        The AI-generated analysis text of the quarterly income statement, or None
        if an error occurred.

    Behavior
    --------
    - Fetches financial data via get_quarterly_income_stmt(ticker).
    - Ensures the Ollama environment is available by calling ensure_ollama().
    - Sends a prompt (framed as the Benjamin Graham persona) and the fetched
      statement to the _CHAT model 'huihui_ai/llama3.2-abliterate:3b'.
    - Extracts and returns the returned chat message content.

    Errors
    ------
    All exceptions are caught; errors are printed to stdout and the function
    returns None.

    Security/Privacy Notes
    ----------------------
    - The raw quarterly income statement is included in the model prompt; sanitize
      or redact sensitive information if required.
    - Using a persona in prompts may produce stylistic or interpretive content
      rather than authoritative financial advice; validate any investment guidance
      independently.
    """
    try:
        quarterly_income_stm = get_quarterly_income_stmt(ticker)

        def _latest_income_stmt_slice(income_stmt):
            if income_stmt is None:
                return None, None

            if isinstance(income_stmt, pd.DataFrame):
                try:
                    frame = income_stmt.copy()
                    frame.index = frame.index.astype(str)
                    income_stmt = frame.to_dict(orient="index")
                except Exception:
                    return None, None

            if not isinstance(income_stmt, dict):
                return None, None

            try:
                ordered = sorted(income_stmt.keys(), reverse=True)
                period = ordered[0] if ordered else "latest"
                metrics = income_stmt.get(period, {})
            except Exception:
                period = "latest"
                metrics = income_stmt

            if not isinstance(metrics, dict):
                return None, None

            return metrics, period

        def _summarize_income_stmt_for_prompt(income_stmt):
            metrics, period = _latest_income_stmt_slice(income_stmt)
            if not metrics:
                return None, period

            def _get_value(*keys):
                for key in keys:
                    if key in metrics:
                        return metrics.get(key)
                return None

            def _round(val):
                if val is None:
                    return None
                try:
                    return round(float(val), 2)
                except Exception:
                    return None

            revenue = _get_value("Total Revenue", "Revenue")
            gross_profit = _get_value("Gross Profit", "GrossProfit")
            operating_income = _get_value("Operating Income", "OperatingIncome")
            net_income = _get_value(
                "Net Income", "NetIncome", "Net Income Common Stockholders"
            )
            eps = _get_value("Diluted EPS", "Basic EPS", "Earnings Per Share")

            gross_margin = None
            operating_margin = None
            net_margin = None
            if revenue not in (None, 0):
                try:
                    gross_margin = (
                        (gross_profit or 0) / revenue
                        if gross_profit is not None
                        else None
                    )
                except Exception:
                    gross_margin = None
                try:
                    operating_margin = (
                        (operating_income or 0) / revenue
                        if operating_income is not None
                        else None
                    )
                except Exception:
                    operating_margin = None
                try:
                    net_margin = (
                        (net_income or 0) / revenue if net_income is not None else None
                    )
                except Exception:
                    net_margin = None

            payload_metrics = {}
            for key, val in [
                ("revenue", revenue),
                ("gross_profit", gross_profit),
                ("operating_income", operating_income),
                ("net_income", net_income),
                ("eps", eps),
                ("gross_margin", gross_margin),
                ("operating_margin", operating_margin),
                ("net_margin", net_margin),
            ]:
                rounded = _round(val)
                if rounded is not None:
                    payload_metrics[key] = rounded

            if not payload_metrics:
                return None, period

            return payload_metrics, period

        def _render_income_stmt_bullets(summary):
            revenue = summary.get("revenue")
            gross_margin = summary.get("gross_margin")
            operating_margin = summary.get("operating_margin")
            net_margin = summary.get("net_margin")
            net_income = summary.get("net_income")
            eps = summary.get("eps")

            rev_bit = (
                f"revenue ${revenue:,.0f}" if revenue is not None else "revenue n/a"
            )
            profit_bit = (
                f"net ${net_income:,.0f}" if net_income is not None else "net n/a"
            )
            margins = []
            if gross_margin is not None:
                margins.append(f"gross {gross_margin:.0%}")
            if operating_margin is not None:
                margins.append(f"operating {operating_margin:.0%}")
            if net_margin is not None:
                margins.append(f"net {net_margin:.0%}")
            margin_line = ", ".join(margins) if margins else "margins n/a"

            eps_bit = f"EPS {eps:.2f}" if eps is not None else "EPS n/a"

            healthy_profit = net_margin is not None and net_margin >= 0.15
            verdict = "VALUE" if healthy_profit else "INCONCLUSIVE"

            line1 = f"Revenue & Profitability: {rev_bit}, {profit_bit}"
            line2 = f"Margins: {margin_line}"
            line3 = f"Earnings: {eps_bit}"
            line4 = f"Verdict: {verdict}"
            return f"{line1}\n{line2}\n{line3}\n{line4}"

        def _coerce_income_stmt_response(summary, raw_text):
            def _maybe_use_raw(text):
                if not text:
                    return None
                lines = [ln.strip() for ln in text.splitlines() if ln.strip()]
                labels = [
                    "revenue & profitability",
                    "margins",
                    "earnings",
                    "verdict",
                ]
                if len(lines) < 4:
                    return None
                head = lines[:4]
                if all(head[i].lower().startswith(labels[i]) for i in range(4)):
                    candidate = "\n".join(head)
                    if len(candidate.replace("\n", " ").split()) <= 120:
                        return candidate
                return None

            formatted = _maybe_use_raw(raw_text)
            if formatted:
                return formatted
            return _render_income_stmt_bullets(summary)

        summary_metrics, period = _summarize_income_stmt_for_prompt(
            quarterly_income_stm
        )
        if not summary_metrics:
            return "Income statement data unavailable for analysis."

        summary_json = json.dumps(
            {
                "ticker": ticker,
                "period": period,
                "metrics": summary_metrics,
            },
            separators=(",", ":"),
        )

        _ensure_chat_backend()
        response = _chat_completion(
            model="huihui_ai/llama3.2-abliterate:3b",
            messages=[
                {
                    "role": "system",
                    "content": (
                        "You are a financial analyst following Benjamin Graham principles. "
                        "Evaluate ONLY the provided income statement metrics. "
                        "Do NOT write code, ask questions, or provide calculations. "
                        "Respond with exactly four labeled lines: Revenue & Profitability, Margins, Earnings, Verdict. "
                        "The verdict must be VALUE or INCONCLUSIVE. Keep lines concise."
                    ),
                },
                {
                    "role": "user",
                    "content": (
                        f"Analyze this income statement (JSON): {summary_json}\n\n"
                        "Respond with EXACTLY four labeled lines:\n"
                        "1. Revenue & Profitability: [revenue level, net income]\n"
                        "2. Margins: [gross, operating, net margins]\n"
                        "3. Earnings: [EPS or note if unavailable]\n"
                        "4. Verdict: VALUE or INCONCLUSIVE\n\n"
                        "No explanations or calculations; only four labeled lines."
                    ),
                },
            ],
        )

        ai_text = getattr(response, "message", response).content
        return _coerce_income_stmt_response(summary_metrics, ai_text)

    except Exception as exc:
        _maybe_raise_market_data_error(exc)
        print(f"An error occurred while performing income statement analysis: {exc}")
        return None


def _compute_technical_indicators(price_df):
    """
    Compute all technical indicators from price data and return as a dict.

    Returns:
        dict with keys: sma_20, sma_50, rsi, macd, macd_signal, bb_upper,
                        bb_lower, bb_mid, volume_avg, close_latest, volume_latest
        Values are None if calculation fails or data insufficient.
    """
    indicators: dict[str, float | None] = {
        "sma_20": None,
        "sma_50": None,
        "rsi": None,
        "macd": None,
        "macd_signal": None,
        "bb_upper": None,
        "bb_lower": None,
        "bb_mid": None,
        "volume_avg": None,
        "close_latest": None,
        "volume_latest": None,
    }

    try:
        if price_df is None or len(price_df) < 30:
            return indicators

        df = price_df.copy()

        if "Close" not in df.columns or "Volume" not in df.columns:
            return indicators

        close = df["Close"]
        volume = df["Volume"]

        indicators["close_latest"] = float(close.iloc[-1])
        indicators["volume_latest"] = float(volume.iloc[-1])

        df["SMA_20"] = close.rolling(window=20).mean()
        df["SMA_50"] = close.rolling(window=50).mean()
        indicators["sma_20"] = (
            float(df["SMA_20"].iloc[-1]) if not pd.isna(df["SMA_20"].iloc[-1]) else None
        )
        indicators["sma_50"] = (
            float(df["SMA_50"].iloc[-1]) if not pd.isna(df["SMA_50"].iloc[-1]) else None
        )

        delta = close.diff()
        gain = delta.where(delta > 0, 0).rolling(window=14).mean()
        loss = (-delta.where(delta < 0, 0)).rolling(window=14).mean()
        rs = gain / loss
        df["RSI"] = 100 - (100 / (1 + rs))
        indicators["rsi"] = (
            float(df["RSI"].iloc[-1]) if not pd.isna(df["RSI"].iloc[-1]) else None
        )

        ema_12 = close.ewm(span=12).mean()
        ema_26 = close.ewm(span=26).mean()
        df["MACD"] = ema_12 - ema_26
        df["MACD_Signal"] = df["MACD"].ewm(span=9).mean()
        indicators["macd"] = (
            float(df["MACD"].iloc[-1]) if not pd.isna(df["MACD"].iloc[-1]) else None
        )
        indicators["macd_signal"] = (
            float(df["MACD_Signal"].iloc[-1])
            if not pd.isna(df["MACD_Signal"].iloc[-1])
            else None
        )

        df["BB_SMA"] = close.rolling(window=20).mean()
        df["BB_STD"] = close.rolling(window=20).std()
        df["BB_Upper"] = df["BB_SMA"] + (df["BB_STD"] * 2)
        df["BB_Lower"] = df["BB_SMA"] - (df["BB_STD"] * 2)
        indicators["bb_upper"] = (
            float(df["BB_Upper"].iloc[-1])
            if not pd.isna(df["BB_Upper"].iloc[-1])
            else None
        )
        indicators["bb_mid"] = (
            float(df["BB_SMA"].iloc[-1]) if not pd.isna(df["BB_SMA"].iloc[-1]) else None
        )
        indicators["bb_lower"] = (
            float(df["BB_Lower"].iloc[-1])
            if not pd.isna(df["BB_Lower"].iloc[-1])
            else None
        )

        indicators["volume_avg"] = (
            float(volume.rolling(window=20).mean().iloc[-1])
            if not pd.isna(volume.rolling(window=20).mean().iloc[-1])
            else None
        )

    # Indicators are best effort; missing inputs should not fail analysis.
    except Exception:  # nosec B110
        pass

    return indicators


def _calculate_technical_indicators(price_df):
    """Calculate technical indicators from price data for analysis."""
    try:
        if price_df is None or len(price_df) < 30:
            return ""

        df = price_df.copy()

        # Ensure we have the required columns
        if "Close" not in df.columns or "Volume" not in df.columns:
            return ""

        indicators = []

        # Simple Moving Averages
        df["SMA_20"] = df["Close"].rolling(window=20).mean()
        df["SMA_50"] = df["Close"].rolling(window=50).mean()

        sma_20_latest = df["SMA_20"].iloc[-1]
        sma_50_latest = df["SMA_50"].iloc[-1]
        close_latest = df["Close"].iloc[-1]

        if not (pd.isna(sma_20_latest) or pd.isna(sma_50_latest)):
            indicators.append(f"- 20-day SMA: ${sma_20_latest:.2f}")
            indicators.append(f"- 50-day SMA: ${sma_50_latest:.2f}")

            if close_latest > sma_20_latest:
                indicators.append(
                    f"- Price is ABOVE 20-day SMA by ${close_latest - sma_20_latest:.2f}"
                )
            else:
                indicators.append(
                    f"- Price is BELOW 20-day SMA by ${sma_20_latest - close_latest:.2f}"
                )

            if sma_20_latest > sma_50_latest:
                indicators.append("- 20-day SMA > 50-day SMA (bullish)")
            else:
                indicators.append("- 20-day SMA < 50-day SMA (bearish)")

        # RSI (Relative Strength Index)
        delta = df["Close"].diff()
        gain = (delta.where(delta > 0, 0)).rolling(window=14).mean()
        loss = (-delta.where(delta < 0, 0)).rolling(window=14).mean()
        rs = gain / loss
        df["RSI"] = 100 - (100 / (1 + rs))

        rsi_latest = df["RSI"].iloc[-1]
        if not pd.isna(rsi_latest):
            indicators.append(f"- RSI (14): {rsi_latest:.2f}")
            if rsi_latest > 70:
                indicators.append("  → Overbought (RSI > 70)")
            elif rsi_latest < 30:
                indicators.append("  → Oversold (RSI < 30)")
            else:
                indicators.append("  → Neutral")

        # MACD (Moving Average Convergence Divergence)
        ema_12 = df["Close"].ewm(span=12).mean()
        ema_26 = df["Close"].ewm(span=26).mean()
        df["MACD"] = ema_12 - ema_26
        df["MACD_Signal"] = df["MACD"].ewm(span=9).mean()

        macd_latest = df["MACD"].iloc[-1]
        signal_latest = df["MACD_Signal"].iloc[-1]
        if not (pd.isna(macd_latest) or pd.isna(signal_latest)):
            indicators.append(f"- MACD: {macd_latest:.4f}")
            if macd_latest > signal_latest:
                indicators.append("  → MACD > Signal (bullish)")
            elif macd_latest < signal_latest:
                indicators.append("  → MACD < Signal (bearish)")

        # Bollinger Bands
        df["BB_SMA"] = df["Close"].rolling(window=20).mean()
        df["BB_STD"] = df["Close"].rolling(window=20).std()
        df["BB_Upper"] = df["BB_SMA"] + (df["BB_STD"] * 2)
        df["BB_Lower"] = df["BB_SMA"] - (df["BB_STD"] * 2)

        bb_upper = df["BB_Upper"].iloc[-1]
        bb_lower = df["BB_Lower"].iloc[-1]
        bb_mid = df["BB_SMA"].iloc[-1]
        if not (pd.isna(bb_upper) or pd.isna(bb_lower)):
            indicators.append(
                f"- Bollinger Bands (20,2): Upper=${bb_upper:.2f}, Mid=${bb_mid:.2f}, Lower=${bb_lower:.2f}"
            )
            if close_latest > bb_upper:
                indicators.append("  → Price above upper band (potential overbought)")
            elif close_latest < bb_lower:
                indicators.append("  → Price below lower band (potential oversold)")
            elif bb_upper > bb_lower:
                pct = (close_latest - bb_lower) / (bb_upper - bb_lower) * 100
                indicators.append(f"  → Price {pct:.1f}% within bands")
            else:
                indicators.append("  → Price at middle band")

        # Volume analysis
        volume_avg = df["Volume"].rolling(window=20).mean()
        volume_latest = df["Volume"].iloc[-1]
        if not (pd.isna(volume_latest) or pd.isna(volume_avg.iloc[-1])):
            vol_ratio = volume_latest / volume_avg.iloc[-1]
            indicators.append(f"- Current Volume: {volume_latest:,.0f}")
            indicators.append(f"- 20-day Avg Volume: {volume_avg.iloc[-1]:,.0f}")
            if vol_ratio > 1.5:
                indicators.append(f"  → Volume {vol_ratio:.1f}x average (HIGH)")
            elif vol_ratio < 0.7:
                indicators.append(f"  → Volume {vol_ratio:.1f}x average (LOW)")

        # Trend strength - compare recent closes
        recent_closes = df["Close"].tail(5)
        if len(recent_closes) > 0:
            recent_high = recent_closes.max()
            recent_low = recent_closes.min()
            if not (pd.isna(recent_high) or pd.isna(recent_low)):
                indicators.append(
                    f"- 5-day High: ${recent_high:.2f}, Low: ${recent_low:.2f}"
                )

        return "\n".join(indicators)

    except Exception as e:  # pylint: disable=broad-except
        print(f"Error calculating technical indicators: {e}")
        return ""


def get_ai_technical_analysis(ticker):
    """Perform AI-driven technical analysis on price data."""
    try:
        price_data = get_price_history(ticker)

        # Parse the price data to get the DataFrame for indicator calculation
        if price_data is None:
            return None

        price_dict = json.loads(price_data)
        price_df = pd.DataFrame(price_dict["data"])
        price_df["Date"] = pd.to_datetime(price_df["Date"])
        price_df = price_df.sort_values("Date")

        # Calculate technical indicators
        technical_indicators = _calculate_technical_indicators(price_df)

        _ensure_chat_backend()
        response = _chat_completion(
            model="huihui_ai/llama3.2-abliterate:3b",
            messages=[
                {
                    "role": "system",
                    "content": (
                        "You are a professional technical analyst. Analyze the "
                        "provided technical indicators and price data to identify "
                        "trends, support/resistance, momentum shifts, and actionable "
                        "signals. Be specific and data-driven."
                    ),
                },
                {
                    "role": "user",
                    "content": (
                        f"Analyze {ticker} technical setup based on these calculated indicators:\n\n"
                        f"{technical_indicators}\n\n"
                        "Based on these technical indicators, provide analysis of:\n"
                        "1. Current trend direction and strength\n"
                        "2. Key support and resistance levels\n"
                        "3. Momentum signals from RSI and MACD\n"
                        "4. Volume confirmation of price moves\n"
                        "5. Specific technical entry and exit levels\n"
                        "6. Risk/reward setup for trades\n"
                        "\nBe specific. Use the indicator values provided."
                    ),
                },
            ],
        )

        technical_analysis = getattr(response, "message", response).content  # pylint: disable=no-member
        return technical_analysis

    except Exception as exc:  # pylint: disable=broad-except
        _maybe_raise_market_data_error(exc)
        print(f"An error occurred while performing AI technical analysis: {exc}")
        return None


def get_ai_action_recommendation(ticker):
    """Generate AI recommendation to buy, sell, or hold a stock."""
    try:
        technical_analysis = get_ai_technical_analysis(ticker)
        fundamental_analysis = get_ai_fundamental_analysis(ticker)
        analyst_price_targets = get_analyst_price_targets(ticker)

        _ensure_chat_backend()
        response = _chat_completion(
            model="huihui_ai/llama3.2-abliterate:3b",
            messages=[
                {
                    "role": "user",
                    "content": (
                        "You are an expert and experienced stock broker specializing "
                        "in retirement accounts. Please analyze this information and "
                        "recommend to buy, sell, or hold: "
                        f"{ticker} {technical_analysis} {fundamental_analysis} {analyst_price_targets}"
                    ),
                }
            ],
        )

        action_analysis = getattr(response, "message", response).content  # pylint: disable=no-member
        return action_analysis
    except Exception as exc:  # pylint: disable=broad-except
        _maybe_raise_market_data_error(exc)
        print(f"An error occurred while performing AI action recommendation: {exc}")
        return None


def get_ai_action_recommendation_sentence(ticker):
    """Generate AI recommendation as a single sentence."""
    try:
        action_analysis = get_ai_action_recommendation(ticker)
        _ensure_chat_backend()
        response = _chat_completion(
            model="huihui_ai/llama3.2-abliterate:3b",
            messages=[
                {
                    "role": "user",
                    "content": (
                        "You are an expert editor. Please summarize this into a single "
                        "sentence, including the most important information needed to "
                        "make an actionable decision about buying, selling, or holding. "
                        f"{action_analysis}"
                    ),
                }
            ],
        )

        action_recommendation_summary_sentence = getattr(
            response, "message", response
        ).content  # pylint: disable=no-member
        return action_recommendation_summary_sentence

    except Exception as exc:  # pylint: disable=broad-except
        _maybe_raise_market_data_error(exc)
        print(f"An error occurred while performing AI action recommendation: {exc}")
        return None


def get_ai_action_recommendation_single_word(ticker):
    """Generate AI recommendation as a single word (BUY, SELL, or HOLD)."""
    try:
        action_analysis = get_ai_action_recommendation(ticker)
        _ensure_chat_backend()
        response = _chat_completion(
            model="huihui_ai/llama3.2-abliterate:3b",
            messages=[
                {
                    "role": "user",
                    "content": (
                        "You are producing input to a software program. Please "
                        "summarize this into a single word: either BUY, SELL, or HOLD. "
                        "Do not use any punctuation, use only upper case letters, and "
                        "do not say anything other than the single word or you will "
                        f"cause software bugs. {action_analysis}"
                    ),
                }
            ],
        )

        action_recommendation_single_word = getattr(
            response, "message", response
        ).content  # pylint: disable=no-member
        return action_recommendation_single_word

    except Exception as exc:  # pylint: disable=broad-except
        _maybe_raise_market_data_error(exc)
        print(f"An error occurred while performing AI action recommendation: {exc}")
        return None


def get_ai_news_sentiment(ticker):
    """Analyze news sentiment for a ticker using AI.

    Fetches recent news articles and uses AI to determine overall sentiment.
    Returns quickly with cached data or a default response if news fetch times out.
    """
    try:
        # Check cache first before fetching news
        import db as cache_db

        cached_news = cache_db.get_cached_data("news", ticker)
        if cached_news is not None:
            news = cached_news
        else:
            # Cache miss - fetch fresh news
            news = get_news(ticker)
            if news:
                cache_db.set_cached_data("news", news, ticker)

        if not news:
            return (
                "Unable to fetch recent news for sentiment analysis. Please try again."
            )

        # Extract summaries from news articles
        summaries = []
        for article in news:
            if isinstance(article, dict):
                content = article.get("content", {})
                if isinstance(content, dict):
                    summary = content.get("summary", "")
                    if summary:
                        summaries.append(summary)

        if not summaries:
            return "No news summaries available for analysis. Check back later for market news."

        # Combine summaries for AI analysis (use top 3 for speed)
        combined_news = "\n".join(summaries[:3])

        _ensure_chat_backend()
        response = _chat_completion(
            model="huihui_ai/llama3.2-abliterate:3b",
            messages=[
                {
                    "role": "user",
                    "content": (
                        "Based on the following recent news summaries, determine if the overall "
                        "sentiment is good or bad for investors. Respond in a single sentence "
                        "summarizing whether the news is positive, negative, or neutral for the stock. "
                        f"News summaries:\n{combined_news}"
                    ),
                }
            ],
        )

        sentiment = getattr(response, "message", response).content
        return sentiment

    except Exception as exc:  # pylint: disable=broad-except
        _maybe_raise_market_data_error(exc)
        print(f"An error occurred while analyzing news sentiment: {exc}")
        return None


def get_ai_full_report(ticker):
    """Generate comprehensive AI report based on all available information."""
    try:
        fundamental_analysis = get_ai_fundamental_analysis(ticker)
        technical_analysis = get_ai_technical_analysis(ticker)
        action_analysis = get_ai_action_recommendation(ticker)
        analyst_price_targets = get_analyst_price_targets(ticker)

        _ensure_chat_backend()
        response = _chat_completion(
            model="huihui_ai/llama3.2-abliterate:3b",
            messages=[
                {
                    "role": "user",
                    "content": (
                        "I am seeking an expert-level analysis of my recent financial "
                        "report, requiring a high degree of technical knowledge and "
                        "experience in public company valuation. Please provide a "
                        "detailed breakdown of revenue growth, profitability, cash flow, "
                        "or balance sheet trends, along with recommendations for "
                        "improvement. Ensure that your analysis is grounded in the "
                        "latest industry research and best practices. "
                        f"{ticker} {fundamental_analysis} {technical_analysis} "
                        f"{action_analysis} {analyst_price_targets}"
                    ),
                }
            ],
        )

        full_report = getattr(response, "message", response).content  # pylint: disable=no-member
        return full_report

    except Exception as exc:  # pylint: disable=broad-except
        _maybe_raise_market_data_error(exc)
        print(f"An error occurred while performing AI full report creation: {exc}")
        return None


def get_trading_strategy(ticker):
    """Generate trading strategy with entry/exit targets, stop loss, and timeframe.

    This function integrates:
    - Current price and technical indicators
    - Analyst price targets and estimates
    - Risk management parameters

    Returns a JSON object with:
    - current_price: Current stock price
    - entry_target: Recommended entry price
    - exit_targets: List of profit targets (conservative, moderate, aggressive)
    - stop_loss: Recommended stop loss price
    - risk_reward_ratio: Calculated risk/reward ratio
    - timeframe: Suggested holding period
    - strategy_type: LONG, SHORT, or WAIT
    - signals: List of supporting technical signals
    - confidence: Strategy confidence level (LOW, MEDIUM, HIGH)
    """
    try:
        # Gather necessary data
        price_data = get_price_history(ticker)
        analyst_targets = get_analyst_price_targets(ticker)

        # Parse price data
        if price_data is None:
            # Return a minimal response when data is unavailable
            return json.dumps(
                {
                    "ticker": ticker,
                    "strategy_type": "WAIT",
                    "confidence": "LOW",
                    "signals": ["Insufficient price data available"],
                    "error": "Unable to fetch price history for this ticker",
                },
                default=str,
            )

        price_dict = json.loads(price_data)
        if not price_dict.get("data") or len(price_dict["data"]) < 20:
            # Need at least 20 days of data for indicators
            return json.dumps(
                {
                    "ticker": ticker,
                    "strategy_type": "WAIT",
                    "confidence": "LOW",
                    "signals": ["Insufficient historical data"],
                    "error": "Need at least 20 days of price history",
                },
                default=str,
            )

        price_dict = json.loads(price_data)
        price_df = pd.DataFrame(price_dict["data"])
        price_df["Date"] = pd.to_datetime(price_df["Date"])
        price_df = price_df.sort_values("Date")

        current_price = float(price_df["Close"].iloc[-1])

        indicators = _compute_technical_indicators(price_df)

        sma_20 = (
            indicators["sma_20"] if indicators["sma_20"] is not None else current_price
        )
        sma_50 = (
            indicators["sma_50"] if indicators["sma_50"] is not None else current_price
        )
        rsi = indicators["rsi"] if indicators["rsi"] is not None else 50
        bb_upper = (
            indicators["bb_upper"]
            if indicators["bb_upper"] is not None
            else current_price * 1.05
        )
        bb_lower = (
            indicators["bb_lower"]
            if indicators["bb_lower"] is not None
            else current_price * 0.95
        )
        macd = indicators["macd"] if indicators["macd"] is not None else 0
        macd_signal = (
            indicators["macd_signal"] if indicators["macd_signal"] is not None else 0
        )

        signals = []
        bullish_count = 0
        bearish_count = 0

        # RSI signals
        if rsi < 30:
            signals.append("RSI oversold - potential buy")
            bullish_count += 2
        elif rsi < 40:
            signals.append("RSI approaching oversold")
            bullish_count += 1
        elif rsi > 70:
            signals.append("RSI overbought - potential sell")
            bearish_count += 2
        elif rsi > 60:
            signals.append("RSI approaching overbought")
            bearish_count += 1

        # Moving average signals
        if current_price > sma_20 > sma_50:
            signals.append("Price above both SMAs - bullish trend")
            bullish_count += 2
        elif current_price > sma_20:
            signals.append("Price above 20-day SMA")
            bullish_count += 1
        elif current_price < sma_20 < sma_50:
            signals.append("Price below both SMAs - bearish trend")
            bearish_count += 2
        elif current_price < sma_20:
            signals.append("Price below 20-day SMA")
            bearish_count += 1

        # MACD signals
        if macd > macd_signal:
            signals.append("MACD bullish crossover")
            bullish_count += 1
        elif macd < macd_signal:
            signals.append("MACD bearish crossover")
            bearish_count += 1

        # Bollinger Bands signals
        if current_price < bb_lower:
            signals.append("Price below lower Bollinger Band - oversold")
            bullish_count += 1
        elif current_price > bb_upper:
            signals.append("Price above upper Bollinger Band - overbought")
            bearish_count += 1

        # Parse analyst targets if available
        analyst_high = None
        analyst_low = None
        analyst_mean = None
        analyst_current = None

        if analyst_targets and isinstance(analyst_targets, dict):
            analyst_high = analyst_targets.get("high")
            analyst_low = analyst_targets.get("low")
            analyst_mean = analyst_targets.get("mean")
            analyst_current = analyst_targets.get("current")

        # Determine strategy type and confidence
        total_signals = bullish_count + bearish_count
        if total_signals == 0:
            strategy_type = "WAIT"
            confidence = "LOW"
        else:
            bullish_ratio = bullish_count / total_signals
            if bullish_ratio >= 0.65:
                strategy_type = "LONG"
                confidence = "HIGH" if bullish_ratio >= 0.75 else "MEDIUM"
            elif bullish_ratio <= 0.35:
                strategy_type = "SHORT"
                confidence = "HIGH" if bullish_ratio <= 0.25 else "MEDIUM"
            else:
                strategy_type = "WAIT"
                confidence = "LOW"

        # Calculate entry, exit, and stop loss levels
        exit_targets: list[dict[str, Any]] = []
        if strategy_type == "LONG":
            # Entry slightly above current support
            entry_target = round(max(bb_lower, sma_20 * 0.99), 2)

            # Stop loss below key support
            stop_loss = round(min(bb_lower * 0.98, sma_50 * 0.97), 2)

            # Exit targets
            conservative_target = round(current_price * 1.05, 2)  # 5% gain
            moderate_target = round(current_price * 1.10, 2)  # 10% gain
            aggressive_target = round(current_price * 1.20, 2)  # 20% gain

            # Use analyst targets if available and reasonable
            if analyst_mean and analyst_mean > current_price:
                moderate_target = round(analyst_mean, 2)
            if analyst_high and analyst_high > current_price:
                aggressive_target = round(min(analyst_high, current_price * 1.30), 2)

            exit_targets = [
                {
                    "level": "conservative",
                    "price": conservative_target,
                    "gain_pct": round(
                        ((conservative_target / current_price) - 1) * 100, 1
                    ),
                },
                {
                    "level": "moderate",
                    "price": moderate_target,
                    "gain_pct": round(((moderate_target / current_price) - 1) * 100, 1),
                },
                {
                    "level": "aggressive",
                    "price": aggressive_target,
                    "gain_pct": round(
                        ((aggressive_target / current_price) - 1) * 100, 1
                    ),
                },
            ]

            timeframe = "1-3 months" if confidence == "HIGH" else "3-6 months"

        elif strategy_type == "SHORT":
            # Entry slightly below current resistance
            entry_target = round(min(bb_upper, sma_20 * 1.01), 2)

            # Stop loss above key resistance
            stop_loss = round(max(bb_upper * 1.02, sma_50 * 1.03), 2)

            # Exit targets (for short positions, lower is better)
            conservative_target = round(current_price * 0.95, 2)  # 5% drop
            moderate_target = round(current_price * 0.90, 2)  # 10% drop
            aggressive_target = round(current_price * 0.80, 2)  # 20% drop

            # Use analyst targets if available and reasonable
            if analyst_mean and analyst_mean < current_price:
                moderate_target = round(analyst_mean, 2)
            if analyst_low and analyst_low < current_price:
                aggressive_target = round(max(analyst_low, current_price * 0.70), 2)

            exit_targets = [
                {
                    "level": "conservative",
                    "price": conservative_target,
                    "gain_pct": round(
                        ((current_price / conservative_target) - 1) * 100, 1
                    ),
                },
                {
                    "level": "moderate",
                    "price": moderate_target,
                    "gain_pct": round(((current_price / moderate_target) - 1) * 100, 1),
                },
                {
                    "level": "aggressive",
                    "price": aggressive_target,
                    "gain_pct": round(
                        ((current_price / aggressive_target) - 1) * 100, 1
                    ),
                },
            ]

            timeframe = "1-2 months" if confidence == "HIGH" else "2-4 months"

        else:  # WAIT
            entry_target = round(current_price, 2)
            stop_loss = None
            exit_targets = []
            timeframe = "Wait for clearer signals"

        # Calculate risk/reward ratio
        risk_reward_ratio = None
        if stop_loss and len(exit_targets) > 0:
            risk = abs(current_price - stop_loss)
            reward = abs(
                exit_targets[1]["price"] - current_price
            )  # Use moderate target
            if risk > 0:
                risk_reward_ratio = round(reward / risk, 2)

        # Build result
        result = {
            "ticker": ticker,
            "current_price": round(current_price, 2),
            "strategy_type": strategy_type,
            "confidence": confidence,
            "entry_target": entry_target,
            "exit_targets": exit_targets,
            "stop_loss": stop_loss,
            "risk_reward_ratio": risk_reward_ratio,
            "timeframe": timeframe,
            "signals": signals,
            "technical_levels": {
                "sma_20": round(sma_20, 2),
                "sma_50": round(sma_50, 2),
                "rsi": round(rsi, 1),
                "bb_upper": round(bb_upper, 2),
                "bb_lower": round(bb_lower, 2),
            },
            "analyst_targets": (
                {
                    "high": analyst_high,
                    "mean": analyst_mean,
                    "low": analyst_low,
                    "current": analyst_current,
                }
                if analyst_targets
                else None
            ),
        }

        return json.dumps(result, default=str)

    except Exception as exc:  # pylint: disable=broad-except
        _maybe_raise_market_data_error(exc)
        print(f"An error occurred while generating trading strategy: {exc}")
        # Return a WAIT strategy on error instead of None
        return json.dumps(
            {
                "ticker": ticker,
                "strategy_type": "WAIT",
                "confidence": "LOW",
                "signals": ["Error generating strategy"],
                "error": str(exc),
            },
            default=str,
        )


if __name__ == "__main__":
    import argparse

    parser = argparse.ArgumentParser(
        description="Run oobir analysis functions on a ticker"
    )
    parser.add_argument("ticker", nargs="?", help="Ticker symbol (e.g. AAPL)")
    parser.add_argument(
        "func",
        nargs="?",
        help="Function to call (default: get_ai_fundamental_analysis)",
        default="get_ai_fundamental_analysis",
    )
    parser.add_argument(
        "--host", help="Override OLLAMA host URL (e.g. http://192.168.1.248:11434)"
    )
    parser.add_argument(
        "--list", action="store_true", help="List available 'get_' functions and exit"
    )
    args = parser.parse_args()

    if args.list:
        current_module = sys.modules[__name__]
        funcs = [
            name
            for name, obj in inspect.getmembers(current_module, inspect.isfunction)
            if name.startswith("get_")
        ]
        for f in sorted(funcs):
            print(f)
        sys.exit(0)

    if not args.ticker:
        print(
            "No ticker provided. Example: python flow.py AAPL get_ai_fundamental_analysis"
        )
        sys.exit(1)

    func_name = args.func
    current_module = sys.modules[__name__]
    if not hasattr(current_module, func_name):
        print(f"Function '{func_name}' not found in module")
        sys.exit(1)

    func = getattr(current_module, func_name)
    # initialize ollama client with optional CLI host override
    ensure_ollama(getattr(args, "host", None))
    try:
        result = func(args.ticker)
        # Print results sensibly
        if isinstance(result, (str, bytes)):
            print(result)
        else:
            try:
                print(json.dumps(result, default=str))
            except Exception:  # pylint: disable=broad-except
                print(repr(result))
    except Exception as exc:  # pylint: disable=broad-except
        print(f"Error running {func_name}: {exc}")
