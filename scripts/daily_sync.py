#!/usr/bin/env python3
"""Daily market data sync job.

Pulls end-of-day price data for all tracked tickers, back-fills any gaps,
refreshes fundamentals, and recomputes technical indicators.

Designed to run once daily after market close (e.g., 6 PM ET via cron).

Usage:
    python scripts/daily_sync.py                     # sync all tracked tickers
    python scripts/daily_sync.py AAPL MSFT           # sync specific tickers only
    python scripts/daily_sync.py --prices-only       # skip fundamentals refresh
    python scripts/daily_sync.py --fundamentals-only # skip price/indicator sync
    python scripts/daily_sync.py --no-sp500-preload  # skip new S&P 500 members

When no tickers are given, the sync also adds S&P 500 members that are not
stored yet, up to a per-run cap. Those new members get about one year of price
history on their first fetch. Explicit command line tickers keep the previous
behavior and full history when empty.

Resource limits (environment):
    OOBIR_SYNC_BATCH_SIZE   Tickers fetched per batch (default: 50).
    OOBIR_SYNC_MAX_TICKERS  Optional per-run cap; 0/unset means all. Applies
                            after preloading, so tracked tickers come first and
                            the cap can leave no room for new members.
    OOBIR_SYNC_BATCH_PAUSE  Seconds to pause between batches (default: 1.0).
    OOBIR_SYNC_LOCK         Sync lock path (default: a file named
                            oobir-daily-sync.lock in the process temporary
                            directory, tempfile.gettempdir(), often /tmp and
                            overridable with TMPDIR).
    OOBIR_HEAVY_JOB_LOCK    Optional shared lock with ML jobs (path, or 1 for
                            oobir-heavy-job.lock in the process temporary
                            directory).
    OOBIR_SP500_PRELOAD     Set to 0 to turn off the S&P 500 preload
                            (default: 1).
    OOBIR_SP500_PRELOAD_MAX_NEW
                            New S&P 500 members added per run (default: 50;
                            0 means none).
    OOBIR_SP500_PRELOAD_PERIOD
                            yfinance period for the first fetch of a new
                            member (default: 1y).
    OOBIR_SP500_SOURCE      auto (default) tries Wikipedia and falls back to
                            sp500_tickers.txt; fallback always uses the file.

If another sync (or a heavy ML job sharing the lock) is running, this exits
with status 75 without starting a fetch.
"""

from __future__ import annotations

import argparse
import math
import os
import sys
import time
from datetime import UTC, datetime, timedelta
from zoneinfo import ZoneInfo

import psycopg2
import yfinance as yf
from psycopg2 import sql
from psycopg2.extras import RealDictCursor, execute_values

_REPO_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if _REPO_ROOT not in sys.path:
    sys.path.insert(0, _REPO_ROOT)

import job_lock
import sp500_universe

DEFAULT_SYNC_BATCH_SIZE = 50
DEFAULT_SYNC_MAX_TICKERS = 0
DEFAULT_SYNC_BATCH_PAUSE = 1.0
DEFAULT_SP500_PRELOAD_MAX_NEW = 50
DEFAULT_SP500_PRELOAD_PERIOD = "1y"

MARKET_TIMEZONE = ZoneInfo("America/New_York")


class _LastDateUnset:
    """Sentinel type for an omitted pre-fetched last date."""


# Distinguishes an omitted pre-fetched last date from an explicit ``None``
# (no stored history) so sync_prices can fall back to a per-ticker query.
_LAST_DATE_UNSET = _LastDateUnset()


def market_now() -> datetime:
    """Return the current time in the US Eastern market timezone."""
    return datetime.now(MARKET_TIMEZONE)


def _market_date(value: datetime):
    """Return ``value``'s calendar date in the US Eastern market timezone.

    Timezone-aware values are converted explicitly so the date does not depend
    on the container's local timezone. Naive values are treated as-is.
    """
    if value.tzinfo is not None:
        value = value.astimezone(MARKET_TIMEZONE)
    return value.date()


def _stored_date(value):
    """Return the calendar date of a stored timestamp without converting it.

    Existing rows may have been stored either at 00:00 UTC or at midnight
    Eastern (05:00 UTC), so the date must be taken exactly as stored. Converting
    to Eastern here would shift the former back by a day.
    """
    date_method = getattr(value, "date", None)
    return date_method() if callable(date_method) else value


def _env_int(name: str, default: int, minimum: int = 0) -> int:
    try:
        value = int(os.environ.get(name, ""))
    except (TypeError, ValueError):
        return default
    return max(minimum, value)


def _env_float(name: str, default: float, minimum: float = 0.0) -> float:
    try:
        value = float(os.environ.get(name, ""))
    except (TypeError, ValueError):
        return default
    return max(minimum, value)


def sync_batch_size() -> int:
    """Number of tickers fetched per batch (OOBIR_SYNC_BATCH_SIZE)."""
    return _env_int("OOBIR_SYNC_BATCH_SIZE", DEFAULT_SYNC_BATCH_SIZE, 1)


def sync_max_tickers() -> int:
    """Optional per-run ticker cap; 0 means all (OOBIR_SYNC_MAX_TICKERS)."""
    return _env_int("OOBIR_SYNC_MAX_TICKERS", DEFAULT_SYNC_MAX_TICKERS, 0)


def sync_batch_pause() -> float:
    """Seconds to pause between batches (OOBIR_SYNC_BATCH_PAUSE)."""
    return _env_float("OOBIR_SYNC_BATCH_PAUSE", DEFAULT_SYNC_BATCH_PAUSE, 0.0)


def sp500_preload_enabled() -> bool:
    """Whether new S&P 500 members are added (OOBIR_SP500_PRELOAD)."""
    value = os.environ.get("OOBIR_SP500_PRELOAD", "1").strip().lower()
    return value not in {"0", "false", "no", "off"}


def sp500_preload_max_new() -> int:
    """Maximum new S&P 500 members per run (OOBIR_SP500_PRELOAD_MAX_NEW)."""
    return _env_int("OOBIR_SP500_PRELOAD_MAX_NEW", DEFAULT_SP500_PRELOAD_MAX_NEW, 0)


def sp500_preload_period() -> str:
    """Initial yfinance period for new members (OOBIR_SP500_PRELOAD_PERIOD)."""
    period = os.environ.get(
        "OOBIR_SP500_PRELOAD_PERIOD", DEFAULT_SP500_PRELOAD_PERIOD
    ).strip()
    return period or DEFAULT_SP500_PRELOAD_PERIOD


def sp500_preload_candidates(tracked: list[str]) -> dict:
    """Return S&P 500 members missing from the tracked list, up to the cap."""
    members, source = sp500_universe.get_sp500_tickers()
    member_set = set(members)
    tracked_set = set(tracked)
    missing = sorted(member_set - tracked_set)
    selected = missing[: sp500_preload_max_new()]
    return {
        "source": source,
        "members": members,
        "already_stored": len(member_set & tracked_set),
        "missing": missing,
        "selected": selected,
    }


def _batches(tickers: list[str], batch_size: int, pause: float):
    """Yield ticker batches, sleeping between batches to release memory."""
    for start in range(0, len(tickers), batch_size):
        if start and pause > 0:
            time.sleep(pause)
        yield tickers[start : start + batch_size]


# ── DB connection ───────────────────────────────────────────────────────────


def get_conn():
    return psycopg2.connect(
        host=os.environ.get("PGHOST", "localhost"),
        port=int(os.environ.get("PGPORT", "5432")),
        dbname=os.environ.get("PGDATABASE", "oobir"),
        user=os.environ.get("PGUSER", "oobir"),
        password=os.environ.get("PGPASSWORD", "oobir"),
    )


# ── Tracked tickers ────────────────────────────────────────────────────────


def get_tracked_tickers(conn) -> list[str]:
    """Return all tickers present in either price_history or fundamentals."""
    with conn.cursor() as cur:
        cur.execute("""
            SELECT DISTINCT ticker FROM (
                SELECT DISTINCT ticker FROM price_history
                UNION
                SELECT DISTINCT ticker FROM fundamentals
            ) AS combined
            ORDER BY ticker
        """)
        return [r[0] for r in cur.fetchall()]


# ── Price history sync ──────────────────────────────────────────────────────


def get_last_date(conn, ticker: str) -> datetime | None:
    """Return the most recent price_history date for a ticker."""
    with conn.cursor() as cur:
        cur.execute(
            "SELECT MAX(date) FROM price_history WHERE ticker = %s",
            (ticker,),
        )
        row = cur.fetchone()
        return row[0] if row else None


def get_last_dates(conn, tickers: list[str]) -> dict[str, datetime]:
    """Return the most recent price_history date for many tickers in one query.

    ``sync_prices`` needs each ticker's last stored date to compute an
    incremental start. Looking that up per ticker made a full sync issue one
    ``SELECT MAX(date)`` per symbol (hundreds on a mature database); group the
    same lookup into one round trip instead.
    """
    normalized = sorted({ticker for ticker in tickers if ticker})
    if not normalized:
        return {}

    placeholders = ", ".join(["%s"] * len(normalized))
    with conn.cursor() as cur:
        cur.execute(
            "SELECT ticker, MAX(date) FROM price_history "  # nosec
            f"WHERE ticker IN ({placeholders}) GROUP BY ticker",
            tuple(normalized),
        )
        rows = cur.fetchall()
    return {str(row[0]).upper(): row[1] for row in rows if row and row[0]}


def _incremental_window(last_date: datetime) -> tuple[datetime, datetime] | None:
    """Return the inclusive start and exclusive end day for an incremental sync.

    ``end`` is tomorrow (US Eastern) because yfinance treats it as exclusive, so
    the requested range includes today. ``None`` means the ticker is already up
    to date and no provider request is needed.
    """
    last_day = _stored_date(last_date)
    start_day = last_day + timedelta(days=1)
    end_day = _market_date(market_now()) + timedelta(days=1)
    if start_day >= end_day:
        return None
    return start_day, end_day


_PRICE_FIELDS = ("Open", "High", "Low", "Close")


def _finite_float(value) -> float | None:
    """Return ``value`` as a finite float, or ``None`` when it is not one."""
    try:
        number = float(value)
    except (TypeError, ValueError):
        return None
    return number if math.isfinite(number) else None


def _price_rows(ticker: str, history) -> list[tuple]:
    """Convert a yfinance history frame into price_history insert rows.

    A multi-ticker ``yfinance.download`` reindexes every symbol to the union of
    dates. With actions enabled, Dividends and Stock Splits may be 0.0 on dates
    that only belong to another symbol, so ``dropna(how="all")`` cannot remove
    those rows. Skip any row without a finite open, high, low and close instead;
    otherwise the insert would write NaN prices.
    """
    rows = []
    for idx, row in history.iterrows():
        prices = [_finite_float(row.get(field)) for field in _PRICE_FIELDS]
        if any(price is None for price in prices):
            continue
        volume = _finite_float(row.get("Volume"))
        dividends = _finite_float(row.get("Dividends"))
        stock_splits = _finite_float(row.get("Stock Splits"))
        # idx is a Timestamp with tz info
        date = idx.to_pydatetime()
        rows.append(
            (
                ticker,
                date,
                *prices,
                int(volume) if volume is not None else 0,
                dividends if dividends is not None else 0.0,
                stock_splits if stock_splits is not None else 0.0,
            )
        )
    return rows


def _insert_price_rows(conn, rows: list[tuple]) -> int:
    """Insert price rows in one round trip and commit; return the row count."""
    if not rows:
        return 0
    insert_sql = """
        INSERT INTO price_history
            (ticker, date, open, high, low, close, volume, dividends, stock_splits)
        VALUES %s
        ON CONFLICT (ticker, date) DO NOTHING
    """
    with conn.cursor() as cur:
        execute_values(cur, insert_sql, rows, page_size=1000)
    conn.commit()
    return len(rows)


def sync_prices(
    conn,
    ticker: str,
    initial_period: str = "max",
    last_date: datetime | None | _LastDateUnset = _LAST_DATE_UNSET,
) -> int:
    """Fetch missing price data from yfinance and insert into the DB.

    If no data exists yet, fetches ``initial_period`` history (period='max' by
    default). Otherwise, fetches from the day after the last stored date through
    the current US Eastern market day (inclusive). Returns the number of new
    rows inserted.

    ``last_date`` lets the caller supply a value already fetched in bulk. Pass
    ``None`` when the ticker has no stored history; omit it to look the date up
    for a single ticker.
    """
    if isinstance(last_date, _LastDateUnset):
        last_date = get_last_date(conn, ticker)

    if last_date is None:
        # No history at all — fetch the requested initial period
        print(f"  {ticker}: no history found, fetching {initial_period} history...")
        yf_obj = yf.Ticker(ticker)
        history = yf_obj.history(period=initial_period)
    else:
        # Fetch from the day after the last stored date through today. yfinance
        # treats ``end`` as exclusive, so request tomorrow to include today.
        last_day = _stored_date(last_date)
        window = _incremental_window(last_date)
        if window is None:
            print(
                f"  {ticker}: already up to date (last: {last_day.strftime('%Y-%m-%d')})"
            )
            return 0
        start_day, end_day = window
        start = start_day.strftime("%Y-%m-%d")
        end = end_day.strftime("%Y-%m-%d")
        print(f"  {ticker}: fetching {start} to {end}...")
        yf_obj = yf.Ticker(ticker)
        history = yf_obj.history(start=start, end=end)

    if history is None or history.empty:
        print(f"  {ticker}: no new data returned")
        return 0

    rows = _price_rows(ticker, history)
    if not rows:
        return 0

    _insert_price_rows(conn, rows)
    print(f"  {ticker}: inserted {len(rows)} new price rows")
    return len(rows)


def _download_prices(
    tickers: list[str],
    *,
    start: str | None = None,
    end: str | None = None,
    period: str | None = None,
):
    """Fetch many tickers with one yfinance.download call.

    A shared download reuses one HTTP session and lets yfinance group the
    per-symbol history requests, instead of constructing a new Ticker and
    session for every symbol. ``actions`` and ``auto_adjust`` match the defaults
    of ``Ticker.history`` (``auto_adjust=True``) so the stored price basis does
    not change; ``ignore_tz=False`` keeps the exchange-local index so stored
    timestamps match the existing per-ticker path.
    """
    kwargs = {
        "actions": True,
        "auto_adjust": True,
        "progress": False,
        "group_by": "ticker",
        "ignore_tz": False,
        "threads": False,
    }
    if period is not None:
        kwargs["period"] = period
    else:
        kwargs["start"] = start
        kwargs["end"] = end
    return yf.download(tickers, **kwargs)


def _downloaded_frame(data, ticker: str):
    """Return one ticker's frame from a yfinance.download result."""
    if data is None or data.empty:
        return None
    if getattr(data.columns, "nlevels", 1) > 1:
        if ticker not in data.columns.get_level_values(0):
            return None
        return data[ticker]
    return data


def sync_prices_batch(
    conn,
    tickers: list[str],
    last_dates: dict[str, datetime],
    *,
    preload_tickers=(),
    initial_period: str = "max",
) -> tuple[dict[str, int], dict[str, str]]:
    """Sync prices for a batch with one download and one insert where possible.

    Tickers with the same incremental window share a single ``yf.download``
    call, and all fetched rows are written with one ``execute_values`` and one
    commit. Tickers that are already current for today are skipped before any
    provider call. If a grouped download or insert fails, the batch falls back
    to the per-ticker path so one bad symbol cannot lose the rest of the batch.

    Returns ``(inserted_rows_by_ticker, errors_by_ticker)``.
    """
    preload_set = set(preload_tickers)
    windows: dict[tuple[datetime, datetime], list[str]] = {}
    periods: dict[str, list[str]] = {}
    inserted: dict[str, int] = {}
    errors: dict[str, str] = {}

    for ticker in tickers:
        last_date = last_dates.get(ticker)
        if last_date is None:
            period = initial_period if ticker in preload_set else "max"
            periods.setdefault(period, []).append(ticker)
            continue
        window = _incremental_window(last_date)
        if window is None:
            last_day = _stored_date(last_date)
            print(
                f"  {ticker}: already up to date (last: {last_day.strftime('%Y-%m-%d')})"
            )
            inserted[ticker] = 0
            continue
        windows.setdefault(window, []).append(ticker)

    rows_by_ticker: dict[str, list[tuple]] = {}

    def collect(group: list[str], data) -> None:
        for ticker in group:
            history = _downloaded_frame(data, ticker)
            if history is None or history.empty:
                print(f"  {ticker}: no new data returned")
                inserted[ticker] = 0
                continue
            # yfinance reindexes every symbol to the group's union of dates;
            # rows that only belong to another symbol are all NaN. Actions can
            # leave Dividends/Stock Splits at 0.0 on those rows, so _price_rows
            # also skips any row whose OHLC values are not finite.
            history = history.dropna(how="all")
            rows = _price_rows(ticker, history)
            if rows:
                rows_by_ticker[ticker] = rows
                inserted[ticker] = len(rows)
            else:
                print(f"  {ticker}: no new data returned")
                inserted[ticker] = 0

    def run_per_ticker(group: list[str], period: str | None) -> None:
        for ticker in group:
            try:
                if period is not None:
                    rows = sync_prices(
                        conn, ticker, initial_period=period, last_date=None
                    )
                else:
                    rows = sync_prices(conn, ticker, last_date=last_dates.get(ticker))
                inserted[ticker] = rows
            except Exception as exc:  # pylint: disable=broad-except
                errors[ticker] = str(exc)
                inserted[ticker] = 0
                print(f"  {ticker}: ERROR — {exc}")
                conn.rollback()

    for (start_day, end_day), group in windows.items():
        start = start_day.strftime("%Y-%m-%d")
        end = end_day.strftime("%Y-%m-%d")
        for ticker in group:
            print(f"  {ticker}: fetching {start} to {end}...")
        try:
            data = _download_prices(group, start=start, end=end)
        except Exception as exc:  # pylint: disable=broad-except
            print(f"  Batch download failed, falling back per ticker: {exc}")
            run_per_ticker(group, None)
            continue
        collect(group, data)

    for period, group in periods.items():
        for ticker in group:
            print(f"  {ticker}: no history found, fetching {period} history...")
        try:
            data = _download_prices(group, period=period)
        except Exception as exc:  # pylint: disable=broad-except
            print(f"  Batch download failed, falling back per ticker: {exc}")
            run_per_ticker(group, period)
            continue
        collect(group, data)

    pending_rows = [row for rows in rows_by_ticker.values() for row in rows]
    if not pending_rows:
        return inserted, errors

    try:
        _insert_price_rows(conn, pending_rows)
    except Exception as exc:  # pylint: disable=broad-except
        print(f"  Batch insert failed, falling back per ticker: {exc}")
        conn.rollback()
        for ticker, rows in rows_by_ticker.items():
            try:
                _insert_price_rows(conn, rows)
            except Exception as ticker_exc:  # pylint: disable=broad-except
                errors[ticker] = str(ticker_exc)
                inserted[ticker] = 0
                print(f"  {ticker}: ERROR — {ticker_exc}")
                conn.rollback()
    for ticker, rows in rows_by_ticker.items():
        if ticker not in errors:
            print(f"  {ticker}: inserted {len(rows)} new price rows")
    return inserted, errors


# ── Fundamentals refresh ───────────────────────────────────────────────────


# Map yfinance .info keys → DB columns
_FIELD_MAP = {
    "shortName": "short_name",
    "longName": "long_name",
    "sector": "sector",
    "industry": "industry",
    "exchange": "exchange",
    "currency": "currency",
    "marketCap": "market_cap",
    "enterpriseValue": "enterprise_value",
    "trailingPE": "trailing_pe",
    "forwardPE": "forward_pe",
    "pegRatio": "peg_ratio",
    "priceToBook": "price_to_book",
    "priceToSalesTrailing12Months": "price_to_sales",
    "enterpriseToEbitda": "enterprise_to_ebitda",
    "trailingEps": "trailing_eps",
    "forwardEps": "forward_eps",
    "profitMargins": "profit_margins",
    "operatingMargins": "operating_margins",
    "grossMargins": "gross_margins",
    "returnOnEquity": "return_on_equity",
    "returnOnAssets": "return_on_assets",
    "totalRevenue": "total_revenue",
    "revenuePerShare": "revenue_per_share",
    "revenueGrowth": "revenue_growth",
    "earningsGrowth": "earnings_growth",
    "ebitda": "ebitda",
    "netIncomeToCommon": "net_income",
    "freeCashflow": "free_cashflow",
    "operatingCashflow": "operating_cashflow",
    "totalCash": "total_cash",
    "totalDebt": "total_debt",
    "totalAssets": "total_assets",
    "bookValue": "book_value",
    "currentRatio": "current_ratio",
    "debtToEquity": "debt_to_equity",
    "dividendYield": "dividend_yield",
    "dividendRate": "dividend_rate",
    "payoutRatio": "payout_ratio",
    "exDividendDate": "ex_dividend_date",
    "currentPrice": "current_price",
    "previousClose": "previous_close",
    "fiftyTwoWeekHigh": "fifty_two_week_high",
    "fiftyTwoWeekLow": "fifty_two_week_low",
    "fiftyDayAverage": "fifty_day_average",
    "twoHundredDayAverage": "two_hundred_day_average",
    "targetHighPrice": "target_high_price",
    "targetLowPrice": "target_low_price",
    "targetMeanPrice": "target_mean_price",
    "targetMedianPrice": "target_median_price",
    "recommendationKey": "recommendation_key",
    "numberOfAnalystOpinions": "number_of_analyst_opinions",
}


def _convert_epoch(val):
    """Convert epoch seconds to datetime if applicable."""
    if isinstance(val, (int, float)) and val > 0:
        try:
            return datetime.fromtimestamp(val, tz=UTC)
        except (OSError, OverflowError, ValueError):
            return None
    return None


def sync_fundamentals(conn, ticker: str) -> bool:
    """Fetch current fundamentals from yfinance and upsert into the DB.

    Returns True on success.
    """
    from psycopg2.extras import Json

    try:
        yf_obj = yf.Ticker(ticker)
        info = yf_obj.info
        if not info or info.get("regularMarketPrice") is None:
            print(f"  {ticker}: no fundamental data available")
            return False
    except Exception as exc:
        print(f"  {ticker}: yfinance error — {exc}")
        return False

    fetched_at = datetime.now(UTC)
    info["_fetched_at"] = fetched_at.isoformat()

    cols = ["ticker", "fetched_at", "raw_info"]
    vals = [ticker, fetched_at, Json(info)]

    for yf_key, db_col in _FIELD_MAP.items():
        val = info.get(yf_key)
        if val is None:
            continue
        if db_col == "ex_dividend_date":
            val = _convert_epoch(val)
        cols.append(db_col)
        vals.append(val)

    query = sql.SQL(
        "INSERT INTO fundamentals ({}) VALUES ({}) ON CONFLICT (ticker, fetched_at) DO NOTHING"
    ).format(
        sql.SQL(", ").join(sql.Identifier(col) for col in cols),
        sql.SQL(", ").join(sql.Placeholder() for _ in vals),
    )
    with conn.cursor() as cur:
        cur.execute(query, vals)
    conn.commit()

    print(f"  {ticker}: fundamentals refreshed ({len(cols)} fields)")
    return True


# ── Technical indicators ───────────────────────────────────────────────────

try:
    import pandas as pd

    HAS_PANDAS = True
except ImportError:
    HAS_PANDAS = False


def recompute_indicators(conn, ticker: str) -> int:
    """Recompute technical indicators from price_history for a ticker.

    The full price history is read because the moving averages and MACD EMA
    values depend on it, but only rows newer than the last stored indicator are
    upserted. A daily incremental sync appends prices, so rewriting years of
    unchanged indicator history every run is pure database write amplification.

    Returns the number of indicator rows upserted.
    """
    if not HAS_PANDAS:
        print(f"  {ticker}: skipping indicators (pandas not installed)")
        return 0

    with conn.cursor(cursor_factory=RealDictCursor) as cur:
        cur.execute(
            "SELECT date, close, volume FROM price_history WHERE ticker = %s ORDER BY date",
            (ticker,),
        )
        price_rows = cur.fetchall()
        # Existing indicator dates are already correct: appending new price
        # rows does not change any earlier rolling or EMA value.
        cur.execute(
            "SELECT MAX(date) AS last_date FROM technical_indicators WHERE ticker = %s",
            (ticker,),
        )
        last_row = cur.fetchone()

    last_indicator_date = last_row["last_date"] if last_row else None

    if len(price_rows) < 50:
        print(
            f"  {ticker}: not enough price data for indicators ({len(price_rows)} rows)"
        )
        return 0

    df = pd.DataFrame(price_rows)
    df["date"] = pd.to_datetime(df["date"], utc=True)
    df["close"] = pd.to_numeric(df["close"], errors="coerce")
    df["volume"] = pd.to_numeric(df["volume"], errors="coerce")
    df = df.sort_values("date").reset_index(drop=True)

    # SMA
    df["sma_20"] = df["close"].rolling(window=20).mean()
    df["sma_50"] = df["close"].rolling(window=50).mean()

    # RSI (14-period)
    delta = df["close"].diff()
    gain = delta.where(delta > 0, 0).rolling(window=14).mean()
    loss = (-delta.where(delta < 0, 0)).rolling(window=14).mean()
    rs = gain / loss
    df["rsi_14"] = 100 - (100 / (1 + rs))

    # MACD
    ema_12 = df["close"].ewm(span=12).mean()
    ema_26 = df["close"].ewm(span=26).mean()
    df["macd"] = ema_12 - ema_26
    df["macd_signal"] = df["macd"].ewm(span=9).mean()
    df["macd_histogram"] = df["macd"] - df["macd_signal"]

    # Bollinger Bands (20, 2)
    df["bb_middle"] = df["close"].rolling(window=20).mean()
    bb_std = df["close"].rolling(window=20).std()
    df["bb_upper"] = df["bb_middle"] + (bb_std * 2)
    df["bb_lower"] = df["bb_middle"] - (bb_std * 2)

    # Volume
    df["volume_avg_20"] = df["volume"].rolling(window=20).mean()
    df["volume_ratio"] = df["volume"] / df["volume_avg_20"]

    indicator_cols = [
        "sma_20",
        "sma_50",
        "rsi_14",
        "macd",
        "macd_signal",
        "macd_histogram",
        "bb_upper",
        "bb_middle",
        "bb_lower",
        "volume_avg_20",
        "volume_ratio",
    ]

    candidates = df[df["sma_20"].notna()]
    if last_indicator_date is not None:
        candidates = candidates[candidates["date"] > last_indicator_date]

    rows = []
    for _, row in candidates.iterrows():
        vals = [ticker, row["date"]]
        for col in indicator_cols:
            v = row[col]
            vals.append(None if pd.isna(v) else float(v))
        rows.append(tuple(vals))

    if not rows:
        print(f"  {ticker}: indicators already up to date")
        return 0

    col_names = ["ticker", "date", *indicator_cols]
    update_assignments = sql.SQL(", ").join(
        sql.SQL("{} = EXCLUDED.{}").format(sql.Identifier(col), sql.Identifier(col))
        for col in indicator_cols
    )
    query = sql.SQL(
        "INSERT INTO technical_indicators ({}) VALUES %s ON CONFLICT (ticker, date) DO UPDATE SET {}"
    ).format(
        sql.SQL(", ").join(sql.Identifier(col) for col in col_names),
        update_assignments,
    )
    with conn.cursor() as cur:
        execute_values(cur, query.as_string(conn), rows, page_size=1000)
    conn.commit()

    print(f"  {ticker}: {len(rows)} indicator rows upserted")
    return len(rows)


# ── Main ────────────────────────────────────────────────────────────────────


def _run_sync(args) -> int:
    conn = get_conn()
    try:
        preload = None
        if args.tickers:
            tickers = [t.upper() for t in args.tickers]
        else:
            tickers = get_tracked_tickers(conn)
            if not getattr(args, "no_sp500_preload", False) and sp500_preload_enabled():
                preload = sp500_preload_candidates(tickers)
                tickers = tickers + preload["selected"]

        if not tickers:
            print("No tracked tickers found in the database.")
            return 0

        max_tickers = sync_max_tickers()
        if max_tickers and len(tickers) > max_tickers:
            print(
                f"Limiting this run to {max_tickers} of {len(tickers)} tickers "
                "(OOBIR_SYNC_MAX_TICKERS)."
            )
            tickers = tickers[:max_tickers]

        preload_added = []
        if preload is not None:
            included = set(tickers)
            preload_added = [t for t in preload["selected"] if t in included]
            dropped = len(preload["selected"]) - len(preload_added)
            if dropped:
                if not preload_added:
                    print(
                        "OOBIR_SYNC_MAX_TICKERS left no room for new S&P 500 "
                        "members this run."
                    )
                else:
                    print(
                        f"OOBIR_SYNC_MAX_TICKERS excluded {dropped} of "
                        f"{len(preload['selected'])} new S&P 500 members this run."
                    )
            pending = len(preload["missing"]) - len(preload_added)
            print(
                f"S&P 500 preload: source={preload['source']}, "
                f"members={len(preload['members'])}, "
                f"already stored={preload['already_stored']}, "
                f"added this run={len(preload_added)}, "
                f"still pending={pending}"
            )
        preload_set = set(preload_added)

        batch_size = sync_batch_size()
        pause = sync_batch_pause()
        if len(tickers) > batch_size:
            print(
                f"Processing {len(tickers)} tickers in batches of {batch_size} "
                f"with a {pause:g}s pause between batches."
            )

        print(
            f"Daily sync starting for {len(tickers)} tickers at {datetime.now(UTC).isoformat()}"
        )
        print(f"Tickers: {', '.join(tickers)}")
        print()

        # ── Phase 1: Price history ──────────────────────────────────────
        price_stats = {"synced": 0, "new_rows": 0, "errors": 0}
        if not args.fundamentals_only:
            print("=== Phase 1: Price History Sync ===")
            new_member_period = sp500_preload_period()
            # One grouped lookup replaces a SELECT MAX(date) per ticker. If it
            # fails, sync_prices keeps its per-ticker fallback.
            last_dates = None
            try:
                last_dates = get_last_dates(conn, tickers)
            except Exception as exc:  # pylint: disable=broad-except
                print(f"Last-date prefetch failed, falling back per ticker: {exc}")
            for batch in _batches(tickers, batch_size, pause):
                if last_dates is not None:
                    try:
                        inserted, errors = sync_prices_batch(
                            conn,
                            batch,
                            last_dates,
                            preload_tickers=preload_set,
                            initial_period=new_member_period,
                        )
                    except Exception as exc:  # pylint: disable=broad-except
                        price_stats["errors"] += len(batch)
                        print(f"  Price batch ERROR — {exc}")
                        conn.rollback()
                        continue
                    for rows in inserted.values():
                        if rows > 0:
                            price_stats["synced"] += 1
                            price_stats["new_rows"] += rows
                    price_stats["errors"] += len(errors)
                    continue

                for ticker in batch:
                    try:
                        if ticker in preload_set:
                            rows = sync_prices(
                                conn, ticker, initial_period=new_member_period
                            )
                        else:
                            rows = sync_prices(conn, ticker)
                        if rows > 0:
                            price_stats["synced"] += 1
                            price_stats["new_rows"] += rows
                    except Exception as exc:
                        price_stats["errors"] += 1
                        print(f"  {ticker}: ERROR — {exc}")
                        conn.rollback()
            print(
                f"\nPrices: {price_stats['synced']} tickers updated, "
                f"{price_stats['new_rows']} new rows, "
                f"{price_stats['errors']} errors\n"
            )

        # ── Phase 2: Fundamentals ───────────────────────────────────────
        fund_stats = {"refreshed": 0, "errors": 0}
        if not args.prices_only:
            print("=== Phase 2: Fundamentals Refresh ===")
            for batch in _batches(tickers, batch_size, pause):
                for ticker in batch:
                    try:
                        if sync_fundamentals(conn, ticker):
                            fund_stats["refreshed"] += 1
                    except Exception as exc:
                        fund_stats["errors"] += 1
                        print(f"  {ticker}: ERROR — {exc}")
                        conn.rollback()
            print(
                f"\nFundamentals: {fund_stats['refreshed']} refreshed, "
                f"{fund_stats['errors']} errors\n"
            )

        # ── Phase 3: Technical indicators ───────────────────────────────
        ind_stats = {"computed": 0, "total_rows": 0, "errors": 0}
        if not args.fundamentals_only:
            print("=== Phase 3: Technical Indicators ===")
            for batch in _batches(tickers, batch_size, pause):
                for ticker in batch:
                    try:
                        n = recompute_indicators(conn, ticker)
                        if n > 0:
                            ind_stats["computed"] += 1
                            ind_stats["total_rows"] += n
                    except Exception as exc:
                        ind_stats["errors"] += 1
                        print(f"  {ticker}: ERROR — {exc}")
                        conn.rollback()
            print(
                f"\nIndicators: {ind_stats['computed']} tickers computed, "
                f"{ind_stats['total_rows']} rows, "
                f"{ind_stats['errors']} errors\n"
            )

        # ── Summary ─────────────────────────────────────────────────────
        total_errors = (
            price_stats["errors"] + fund_stats["errors"] + ind_stats["errors"]
        )
        print("=" * 50)
        print(f"Daily sync completed at {datetime.now(UTC).isoformat()}")
        print(f"  Tickers: {len(tickers)}")
        if not args.fundamentals_only:
            print(f"  New price rows: {price_stats['new_rows']}")
        if not args.prices_only:
            print(f"  Fundamentals refreshed: {fund_stats['refreshed']}")
        if not args.fundamentals_only:
            print(f"  Indicator tickers: {ind_stats['computed']}")
        if total_errors:
            print(f"  Errors: {total_errors}")
        print("=" * 50)

        return 1 if total_errors else 0

    finally:
        conn.close()


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Daily market data sync — prices, fundamentals, and indicators."
    )
    parser.add_argument(
        "tickers", nargs="*", help="Specific tickers (default: all tracked)"
    )
    parser.add_argument(
        "--prices-only", action="store_true", help="Only sync price data"
    )
    parser.add_argument(
        "--fundamentals-only", action="store_true", help="Only refresh fundamentals"
    )
    parser.add_argument(
        "--no-sp500-preload",
        action="store_true",
        help="Do not add S&P 500 members that are not stored yet",
    )
    args = parser.parse_args()

    try:
        with job_lock.file_lock(job_lock.sync_lock_path()):
            heavy_lock = job_lock.heavy_lock_path()
            if heavy_lock:
                with job_lock.file_lock(heavy_lock):
                    return _run_sync(args)
            return _run_sync(args)
    except job_lock.LockBusy as exc:
        print(
            "Daily sync skipped: another sync or heavy job is already running "
            f"(lock: {exc.path}).",
            flush=True,
        )
        return 75


if __name__ == "__main__":
    raise SystemExit(main())
