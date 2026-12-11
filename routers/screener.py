"""Stock screener endpoints for undervalued large caps and money flow."""

import logging

from fastapi import APIRouter, HTTPException, Query
from fastapi.responses import JSONResponse

import api_errors
import db
import flow
import flow_api

logger = logging.getLogger(__name__)

router = APIRouter()

MONEY_FLOW_PERIODS = ("day", "week", "month", "3month", "6month", "year")
MONEY_FLOW_DIRECTIONS = ("in", "out")


@router.get("/api/screen-undervalued")
def get_screen_undervalued_large_caps():
    """Get screen of undervalued large cap stocks."""
    logger.info("Fetching undervalued large caps screen")
    try:
        # Check cache first
        cached_data = db.get_cached_data("screen-undervalued", "ALL")
        if cached_data is not None:
            logger.info("Returning cached data for screen-undervalued")
            return JSONResponse(content=cached_data)

        # Cache miss - fetch fresh data
        logger.info("Cache miss for screen-undervalued, fetching fresh data")
        result = flow_api._call_flow(flow.get_screen_undervalued_large_caps)

        # Cache the result
        db.set_cached_data("screen-undervalued", result, "ALL")

        return JSONResponse(content=result)
    except flow.MarketDataError:
        raise
    except Exception as exc:  # pylint: disable=broad-except
        logger.error("Error fetching undervalued screen: %s", str(exc))
        api_errors.raise_for_unexpected(exc)


@router.get("/api/screener/money-flow")
def get_money_flow_screener(
    period: str = Query(
        default="day",
        description="Time period: 'day', 'week', 'month', '3month', '6month', 'year'",
    ),
    direction: str = Query(
        default="in",
        description="Flow direction: 'in' for money in (gainers), 'out' for money out (losers)",
    ),
    limit: int = Query(
        default=25, ge=1, le=100, description="Number of results to return"
    ),
):
    """Get top stocks by money flow (net dollar volume) for a given period.

    Money flow is calculated as price change * volume, showing where money is
    flowing in (buying) or out (selling) of stocks.

    - period: 'day' (today), 'week' (5d), 'month' (1m), '3month' (3m), '6month' (6m), 'year' (1y)
    - direction: 'in' = top gainers by dollar volume, 'out' = top losers by dollar volume
    """
    period = period.strip().lower()
    direction = direction.strip().lower()
    if period not in MONEY_FLOW_PERIODS:
        raise HTTPException(
            status_code=422,
            detail=("period must be one of: " + ", ".join(MONEY_FLOW_PERIODS)),
        )
    if direction not in MONEY_FLOW_DIRECTIONS:
        raise HTTPException(status_code=422, detail="direction must be 'in' or 'out'")

    logger.info(
        "Money flow screener requested: period=%s, direction=%s, limit=%d",
        period,
        direction,
        limit,
    )

    try:
        if period == "day":
            # The day screens are direction-specific and cost one provider call,
            # so keep the historical response cache keyed by the full request.
            cached_key = f"{period}-{direction}-{limit}"
            cached_data = db.get_cached_data("money-flow", cached_key)
            if cached_data is not None:
                logger.info("Returning cached money-flow data")
                return JSONResponse(content=cached_data)

            result = flow_api._call_flow(
                flow.get_money_flow_stocks, period, direction, limit
            )

            db.set_cached_data("money-flow", result, cached_key)
            return JSONResponse(content=result)

        # Non-day periods share one most-actives snapshot and one history fetch
        # per ticker. Cache those scored rows by period alone, then sort and
        # slice per request so a new limit or direction does not refetch 100
        # ticker histories.
        cached_rows = db.get_cached_data("money-flow", period)
        if cached_rows is None:
            cached_rows = flow_api._call_flow(flow.get_money_flow_rows, period)
            db.set_cached_data("money-flow", cached_rows, period)
        if cached_rows is None:
            return JSONResponse(content=None)

        return JSONResponse(
            content=flow.sort_money_flow_rows(cached_rows, direction, limit)
        )
    except flow.MarketDataError:
        raise
    except Exception as exc:  # pylint: disable=broad-except
        logger.error("Error in money-flow screener: %s", str(exc))
        api_errors.raise_for_unexpected(exc)
