"""Read-only database browsing endpoints."""

import logging
import math
import numbers
from datetime import datetime

from fastapi import APIRouter, HTTPException, Query
from fastapi.responses import JSONResponse

import api_errors
import db_timescale
import flow

logger = logging.getLogger(__name__)

router = APIRouter()


def _is_nan(value) -> bool:
    """Return True for floating-point NaN without importing numpy or pandas."""
    return (
        isinstance(value, numbers.Real)
        and not isinstance(value, numbers.Integral)
        and math.isnan(value)
    )


@router.get("/api/fundamentals-db")
def list_fundamentals_db(
    sector: str | None = None,
    min_market_cap: float | None = Query(default=None, allow_inf_nan=False),
    max_pe: float | None = Query(default=None, allow_inf_nan=False),
    min_dividend_yield: float | None = Query(default=None, allow_inf_nan=False),
    min_roe: float | None = Query(default=None, allow_inf_nan=False),
    max_debt_to_equity: float | None = Query(default=None, allow_inf_nan=False),
    sort_by: str = "market_cap",
    sort_dir: str = "desc",
    limit: int = Query(default=100, ge=1, le=500),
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
                    elif _is_nan(v):
                        d[k] = None
                results.append(d)

            return JSONResponse(content={"count": len(results), "results": results})
        finally:
            conn.close()
    except Exception as exc:  # pylint: disable=broad-except
        logger.error("Fundamental screener error: %s", str(exc))
        api_errors.raise_for_unexpected(exc)


@router.get("/api/fundamentals-db/sectors")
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
        api_errors.raise_for_unexpected(exc)


@router.get("/api/fundamentals-db/{symbol}")
def get_fundamentals_db(symbol: str):
    """Get stored fundamental data for a specific ticker."""
    symbol = api_errors.require_symbol(symbol)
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
        api_errors.raise_for_unexpected(exc)


@router.get("/api/db/stats")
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
        api_errors.raise_for_unexpected(exc)
