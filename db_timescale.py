"""TimescaleDB utilities for historical price data, fundamentals, and technical indicators."""

from __future__ import annotations

import logging
import os
from collections.abc import Iterable
from datetime import UTC, datetime, timedelta

import runtime_env
from lazy_import import LazyModule

# The PostgreSQL driver is only needed once a query actually runs. Idle API
# workers serve cached JSON and health checks without a database connection.
psycopg2 = LazyModule("psycopg2")
extras = LazyModule("psycopg2.extras")

logger = logging.getLogger(__name__)


def execute_values(cur, sql, rows, page_size=1000):
    """Insert many rows through psycopg2, importing the driver on first use."""
    return extras.execute_values(cur, sql, rows, page_size=page_size)


PG_ENV_VARS = ("PGHOST", "PGPORT", "PGDATABASE", "PGUSER", "PGPASSWORD")
HEALTH_CHECK_TIMEOUT_SECONDS = 2


def is_configured() -> bool:
    """Return whether any PostgreSQL/TimescaleDB setting is configured."""
    return any(os.environ.get(name) for name in PG_ENV_VARS)


def get_conn(connect_timeout: int | None = None):
    params = {
        "host": os.environ.get("PGHOST", "localhost"),
        "port": int(os.environ.get("PGPORT", "5432")),
        "dbname": os.environ.get("PGDATABASE", "oobir"),
        "user": os.environ.get("PGUSER", "oobir"),
        "password": runtime_env.resolve_pg_password(),
    }
    if connect_timeout is not None:
        params["connect_timeout"] = connect_timeout
    return psycopg2.connect(**params)


def check_health(timeout: int = HEALTH_CHECK_TIMEOUT_SECONDS) -> dict:
    """Probe PostgreSQL/TimescaleDB when it is configured.

    Uses a short connection timeout and never raises. Only a sanitized status
    and error label are returned, so connection details and credentials cannot
    leak through the health endpoint.
    """
    if not is_configured():
        return {"status": "unconfigured"}

    try:
        conn = get_conn(connect_timeout=timeout)
        try:
            with conn.cursor() as cur:
                cur.execute("SELECT 1")
                cur.fetchone()
        finally:
            conn.close()
    except Exception as exc:
        logger.error("TimescaleDB health check failed: %s", type(exc).__name__)
        return {"status": "degraded", "error": "database health check failed"}
    return {"status": "ok"}


def get_ticker_date_range(conn, ticker: str) -> tuple[datetime | None, datetime | None]:
    with conn.cursor() as cur:
        cur.execute(
            "SELECT MIN(date), MAX(date) FROM price_history WHERE ticker = %s",
            (ticker,),
        )
        row = cur.fetchone()
        return (row[0], row[1])


def insert_price_history_rows(conn, rows: Iterable[tuple]) -> int:
    rows = list(rows)
    if not rows:
        return 0
    sql = """
        INSERT INTO price_history
            (ticker, date, open, high, low, close, volume, dividends, stock_splits)
        VALUES %s
        ON CONFLICT (ticker, date) DO NOTHING
    """
    with conn.cursor() as cur:
        execute_values(cur, sql, rows, page_size=1000)
    return len(rows)


def _map_price_history_row(row) -> dict:
    """Map a price_history row to the UI-friendly yfinance JSON shape."""
    return {
        "Date": row["date"].isoformat(),
        "Open": row["open"],
        "High": row["high"],
        "Low": row["low"],
        "Close": row["close"],
        "Volume": row["volume"],
        "Dividends": row["dividends"],
        "Stock Splits": row["stock_splits"],
    }


def fetch_price_history(
    conn,
    ticker: str,
    limit: int | None = None,
    since_days: int | None = None,
) -> list[dict]:
    """Fetch price history for a ticker, newest rows first.

    ``since_days`` bounds the query by date, which lets TimescaleDB exclude
    chunks and avoids a very expensive planner pass on hypertables with many
    chunks.
    """
    sql = """
        SELECT date, open, high, low, close, volume, dividends, stock_splits
        FROM price_history
        WHERE ticker = %s
    """
    params: list[str | datetime] = [ticker]
    if since_days is not None:
        cutoff = datetime.now(UTC) - timedelta(days=int(since_days))
        sql += " AND date >= %s"
        params.append(cutoff)
    sql += " ORDER BY date DESC"
    if limit is not None:
        sql += " LIMIT %s"
        params.append(limit)  # type: ignore[arg-type]

    with conn.cursor(cursor_factory=extras.RealDictCursor) as cur:
        cur.execute(sql, params)
        rows = cur.fetchall()

    rows.reverse()
    return [_map_price_history_row(row) for row in rows]


def fetch_price_history_bulk(
    conn,
    tickers: Iterable[str],
    limit: int | None = None,
) -> dict[str, list[dict]]:
    """Fetch price history for many tickers with one query.

    ``limit`` applies per ticker so a batch request keeps the same row window
    as ``fetch_price_history``. Each ticker's rows are returned oldest first.
    """
    normalized = sorted({str(ticker).upper() for ticker in tickers if ticker})
    if not normalized:
        return {}

    params: list = [normalized]
    if limit is None:
        sql = """
            SELECT ticker, date, open, high, low, close, volume,
                   dividends, stock_splits
            FROM price_history
            WHERE ticker = ANY(%s)
            ORDER BY ticker, date DESC
        """
    else:
        sql = """
            SELECT ticker, date, open, high, low, close, volume,
                   dividends, stock_splits
            FROM (
                SELECT ticker, date, open, high, low, close, volume,
                       dividends, stock_splits,
                       ROW_NUMBER() OVER (
                           PARTITION BY ticker ORDER BY date DESC
                       ) AS row_num
                FROM price_history
                WHERE ticker = ANY(%s)
            ) ranked
            WHERE row_num <= %s
            ORDER BY ticker, date DESC
        """
        params.append(int(limit))

    with conn.cursor(cursor_factory=extras.RealDictCursor) as cur:
        cur.execute(sql, params)
        rows = cur.fetchall()

    grouped: dict[str, list[dict]] = {}
    for row in rows:
        ticker = str(row["ticker"]).upper()
        grouped.setdefault(ticker, []).append(_map_price_history_row(row))

    for ticker_rows in grouped.values():
        ticker_rows.reverse()
    return grouped


# ── Fundamentals ────────────────────────────────────────────────────────────


def fetch_latest_fundamentals(conn, ticker: str) -> dict | None:
    """Return the most recent fundamentals snapshot for a ticker."""
    sql = """
        SELECT * FROM fundamentals
        WHERE ticker = %s
        ORDER BY fetched_at DESC
        LIMIT 1
    """
    with conn.cursor(cursor_factory=extras.RealDictCursor) as cur:
        cur.execute(sql, (ticker,))
        row = cur.fetchone()
    if row is None:
        return None
    # Convert to plain dict (RealDictRow → dict)
    result = dict(row)
    # Serialize datetime fields
    for key in ("fetched_at", "ex_dividend_date"):
        if result.get(key) is not None:
            result[key] = result[key].isoformat()
    return result


def fetch_latest_fundamentals_bulk(conn, tickers: Iterable[str]) -> dict[str, dict]:
    """Return the most recent fundamentals snapshot for each ticker."""
    normalized = sorted({str(ticker).upper() for ticker in tickers if ticker})
    if not normalized:
        return {}

    sql = """
        SELECT DISTINCT ON (ticker) *
        FROM fundamentals
        WHERE ticker = ANY(%s)
        ORDER BY ticker, fetched_at DESC
    """

    with conn.cursor(cursor_factory=extras.RealDictCursor) as cur:
        cur.execute(sql, (normalized,))
        rows = cur.fetchall()

    by_ticker: dict[str, dict] = {}
    for row in rows:
        result = dict(row)
        for key in ("fetched_at", "ex_dividend_date"):
            if result.get(key) is not None:
                result[key] = result[key].isoformat()
        ticker = str(result.get("ticker") or "").upper()
        if ticker:
            by_ticker[ticker] = result
    return by_ticker


def fetch_related_fundamentals(conn) -> list[dict]:
    """Return latest fundamentals rows with only related-stock fields.

    Related stocks scans every stored ticker for a name, price, volume, and
    dividend profile. Selecting the full ``raw_info`` document for hundreds of
    tickers makes the API deserialize megabytes on each snapshot, so project
    just the JSON keys the scoring path reads while keeping the existing row
    shape (``raw_info`` plus the flat fallback columns).
    """
    sql = """
        SELECT DISTINCT ON (ticker)
            ticker, short_name, long_name, current_price, previous_close,
            dividend_yield,
            CASE
                WHEN raw_info IS NULL THEN NULL
                ELSE jsonb_build_object(
                    'shortName', raw_info->'shortName',
                    'longName', raw_info->'longName',
                    'currentPrice', raw_info->'currentPrice',
                    'regularMarketPrice', raw_info->'regularMarketPrice',
                    'previousClose', raw_info->'previousClose',
                    'regularMarketPreviousClose',
                        raw_info->'regularMarketPreviousClose',
                    'averageVolume', raw_info->'averageVolume',
                    'averageDailyVolume10Day',
                        raw_info->'averageDailyVolume10Day',
                    'volume', raw_info->'volume',
                    'dividendYield', raw_info->'dividendYield',
                    'trailingAnnualDividendYield',
                        raw_info->'trailingAnnualDividendYield'
                )
            END AS raw_info
        FROM fundamentals
        WHERE ticker IS NOT NULL
        ORDER BY ticker, fetched_at DESC
    """
    with conn.cursor(cursor_factory=extras.RealDictCursor) as cur:
        cur.execute(sql)
        rows = cur.fetchall()
    return [dict(row) for row in rows]


def list_fundamental_tickers(conn) -> list[str]:
    """Return all tickers that have fundamental data."""
    with conn.cursor() as cur:
        cur.execute("SELECT DISTINCT ticker FROM fundamentals ORDER BY ticker")
        return [r[0] for r in cur.fetchall()]


# ── Technical Indicators ────────────────────────────────────────────────────


def fetch_technical_indicators(
    conn,
    ticker: str,
    limit: int | None = None,
) -> list[dict]:
    """Return technical indicators for a ticker, most recent first then reversed."""
    sql = """
        SELECT date, sma_20, sma_50, rsi_14,
               macd, macd_signal, macd_histogram,
               bb_upper, bb_middle, bb_lower,
               volume_avg_20, volume_ratio
        FROM technical_indicators
        WHERE ticker = %s
        ORDER BY date DESC
    """
    params: list = [ticker]
    if limit is not None:
        sql += " LIMIT %s"
        params.append(limit)

    with conn.cursor(cursor_factory=extras.RealDictCursor) as cur:
        cur.execute(sql, params)
        rows = cur.fetchall()

    rows.reverse()
    return [
        {
            "date": row["date"].isoformat(),
            "sma_20": row["sma_20"],
            "sma_50": row["sma_50"],
            "rsi_14": row["rsi_14"],
            "macd": row["macd"],
            "macd_signal": row["macd_signal"],
            "macd_histogram": row["macd_histogram"],
            "bb_upper": row["bb_upper"],
            "bb_middle": row["bb_middle"],
            "bb_lower": row["bb_lower"],
            "volume_avg_20": row["volume_avg_20"],
            "volume_ratio": row["volume_ratio"],
        }
        for row in rows
    ]


def fetch_latest_technical_indicators(conn, ticker: str) -> dict | None:
    """Return just the most recent technical indicator row."""
    rows = fetch_technical_indicators(conn, ticker, limit=1)
    return rows[0] if rows else None
