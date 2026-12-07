"""Per-symbol market-data, analyst, ownership, and snapshot endpoints."""

import logging
from typing import Any

from fastapi import APIRouter, HTTPException, Query
from fastapi.responses import JSONResponse

import api_errors
import flow
import flow_api

logger = logging.getLogger(__name__)

router = APIRouter()


@router.get("/api/fundamentals/{symbol}")
def get_fundamentals(symbol: str):
    """Get fundamentals for a given stock symbol."""
    symbol = symbol.upper()
    logger.info("Fetching fundamentals for %s", symbol)
    try:
        result = flow_api.get_fundamentals_payload(symbol)
        return JSONResponse(content=result)
    except flow.MarketDataError:
        raise
    except Exception as exc:  # pylint: disable=broad-except
        logger.error("Error fetching fundamentals for %s: %s", symbol, str(exc))
        api_errors.raise_for_unexpected(exc)


def _price_row_date(row: dict) -> str:
    """Return the YYYY-MM-DD prefix of a price-history row."""
    raw_date = row.get("Date", "")
    if raw_date is None:
        return ""
    return str(raw_date)[:10]


def _filter_price_rows(rows: list, start: str | None, end: str | None) -> list:
    """Keep dict rows whose date falls inside the optional window."""
    filtered = []
    for row in rows:
        if not isinstance(row, dict):
            continue
        row_date = _price_row_date(row)
        if start and row_date < start:
            continue
        if end and row_date > end:
            continue
        filtered.append(row)
    return filtered


def _apply_price_history_window(result, start: str | None, end: str | None):
    """Filter price history without assuming every payload is a dict."""
    if not start and not end:
        return result
    if isinstance(result, dict) and isinstance(result.get("data"), list):
        return {"data": _filter_price_rows(result["data"], start, end)}
    if isinstance(result, list):
        return _filter_price_rows(result, start, end)
    return result


@router.get("/api/price-history/{symbol}")
def get_price_history(symbol: str, start: str | None = None, end: str | None = None):
    """Get historical price data for a given stock symbol."""
    symbol = symbol.upper()
    logger.info("Fetching price history for %s (start=%s, end=%s)", symbol, start, end)
    try:
        result = flow_api.get_price_history_payload(symbol)
        result = _apply_price_history_window(result, start, end)
        return JSONResponse(content=result)
    except flow.MarketDataError:
        raise
    except Exception as exc:  # pylint: disable=broad-except
        logger.error("Error fetching price history for %s: %s", symbol, str(exc))
        api_errors.raise_for_unexpected(exc)


@router.get("/api/analyst-targets/{symbol}")
def get_analyst_targets(symbol: str):
    """Get analyst price targets for a given stock symbol."""
    logger.info("Fetching analyst targets for %s", symbol)
    try:
        result = flow_api.with_cache(
            "analyst-targets", symbol, flow.get_analyst_price_targets
        )
        return JSONResponse(content=result)
    except flow.MarketDataError:
        raise
    except Exception as exc:  # pylint: disable=broad-except
        logger.error("Error fetching analyst targets for %s: %s", symbol, str(exc))
        api_errors.raise_for_unexpected(exc)


@router.get("/api/calendar/{symbol}")
def get_calendar(symbol: str):
    """Get earnings calendar for a given stock symbol."""
    logger.info("Fetching calendar for %s", symbol)
    try:
        result = flow_api.with_cache("calendar", symbol, flow.get_calendar)
        return JSONResponse(content=result)
    except flow.MarketDataError:
        raise
    except Exception as exc:  # pylint: disable=broad-except
        logger.error("Error fetching calendar for %s: %s", symbol, str(exc))
        api_errors.raise_for_unexpected(exc)


@router.get("/api/balance-sheet/{symbol}")
def get_balance_sheet(symbol: str):
    """Get balance sheet data for a given stock symbol."""
    logger.info("Fetching balance sheet for %s", symbol)
    try:
        result = flow_api.with_cache("balance-sheet", symbol, flow.get_balance_sheet)
        return JSONResponse(content=result)
    except flow.MarketDataError:
        raise
    except Exception as exc:  # pylint: disable=broad-except
        logger.error("Error fetching balance sheet for %s: %s", symbol, str(exc))
        api_errors.raise_for_unexpected(exc)


@router.get("/api/income-stmt/{symbol}")
def get_income_stmt(symbol: str):
    """Get quarterly income statement for a given stock symbol."""
    logger.info("Fetching income statement for %s", symbol)
    try:
        result = flow_api.with_cache(
            "income-stmt", symbol, flow.get_quarterly_income_stmt
        )
        return JSONResponse(content=result)
    except flow.MarketDataError:
        raise
    except Exception as exc:  # pylint: disable=broad-except
        logger.error("Error fetching income statement for %s: %s", symbol, str(exc))
        api_errors.raise_for_unexpected(exc)


@router.get("/api/news/{symbol}")
def get_news(symbol: str):
    """Get news for a given stock symbol."""
    logger.info("Fetching news for %s", symbol)
    try:
        result = flow_api.with_cache("news", symbol, flow.get_news)
        return JSONResponse(content=result)
    except flow.MarketDataError:
        raise
    except Exception as exc:  # pylint: disable=broad-except
        logger.error("Error fetching news for %s: %s", symbol, str(exc))
        api_errors.raise_for_unexpected(exc)


@router.get("/api/option-chain/{symbol}")
def get_option_chain(symbol: str):
    """Get option chain for a stock."""
    logger.info("Fetching option chain for %s", symbol)
    try:
        result = flow_api.with_cache("option-chain", symbol, flow.get_option_chain)
        result = flow_api.serialize_value(result)
        return JSONResponse(content=result)
    except flow.MarketDataError:
        raise
    except Exception as exc:  # pylint: disable=broad-except
        logger.error("Error fetching option chain for %s: %s", symbol, str(exc))
        api_errors.raise_for_unexpected(exc)


@router.get("/api/recommendations/{symbol}")
def get_recommendations(symbol: str):
    """Get analyst recommendations summary (strong buy/buy/hold/sell/strong sell by period)."""
    symbol = symbol.upper()
    logger.info("Fetching recommendations for %s", symbol)
    try:
        result = flow_api.with_cache(
            "recommendations", symbol, flow.get_recommendations
        )
        if result is None:
            raise HTTPException(status_code=404, detail="Recommendations not found")
        return JSONResponse(content=flow_api.serialize_value(result))
    except HTTPException:
        raise
    except flow.MarketDataError:
        raise
    except Exception as exc:  # pylint: disable=broad-except
        logger.error("Error fetching recommendations for %s: %s", symbol, str(exc))
        api_errors.raise_for_unexpected(exc)


@router.get("/api/institutional-holders/{symbol}")
def get_institutional_holders(symbol: str):
    """Get top institutional shareholders for a stock."""
    symbol = symbol.upper()
    logger.info("Fetching institutional holders for %s", symbol)
    try:
        result = flow_api.with_cache(
            "institutional-holders", symbol, flow.get_institutional_holders
        )
        if result is None:
            raise HTTPException(
                status_code=404, detail="Institutional holders not found"
            )
        return JSONResponse(content=flow_api.serialize_value(result))
    except HTTPException:
        raise
    except flow.MarketDataError:
        raise
    except Exception as exc:  # pylint: disable=broad-except
        logger.error(
            "Error fetching institutional holders for %s: %s", symbol, str(exc)
        )
        api_errors.raise_for_unexpected(exc)


@router.get("/api/insider-transactions/{symbol}")
def get_insider_transactions(symbol: str):
    """Get recent insider transactions for a stock."""
    symbol = symbol.upper()
    logger.info("Fetching insider transactions for %s", symbol)
    try:
        result = flow_api.with_cache(
            "insider-transactions", symbol, flow.get_insider_transactions
        )
        if result is None:
            raise HTTPException(
                status_code=404, detail="Insider transactions not found"
            )
        return JSONResponse(content=flow_api.serialize_value(result))
    except HTTPException:
        raise
    except flow.MarketDataError:
        raise
    except Exception as exc:  # pylint: disable=broad-except
        logger.error("Error fetching insider transactions for %s: %s", symbol, str(exc))
        api_errors.raise_for_unexpected(exc)


@router.get("/api/analyst-upgrades/{symbol}")
def get_analyst_upgrades(symbol: str):
    """Get recent analyst upgrades, downgrades, and price target changes."""
    symbol = symbol.upper()
    logger.info("Fetching analyst upgrades/downgrades for %s", symbol)
    try:
        result = flow_api.with_cache(
            "analyst-upgrades", symbol, flow.get_analyst_upgrades_downgrades
        )
        if result is None:
            raise HTTPException(status_code=404, detail="Analyst upgrades not found")
        return JSONResponse(content=flow_api.serialize_value(result))
    except HTTPException:
        raise
    except flow.MarketDataError:
        raise
    except Exception as exc:  # pylint: disable=broad-except
        logger.error("Error fetching analyst upgrades for %s: %s", symbol, str(exc))
        api_errors.raise_for_unexpected(exc)


@router.get("/api/related-stocks/{symbol}")
def get_related_stocks(
    symbol: str,
    limit: int = Query(default=3, ge=1, le=10),
    exclude: str = "",
):
    """Get a small set of related stocks for exploration without loops.

    Relatedness is based on price level, recent % move, volume profile,
    and dividend profile similarity.
    """
    symbol = symbol.upper()
    api_errors.require_symbol_list(exclude)
    logger.info("Fetching related stocks for %s", symbol)
    try:
        result = flow_api.get_related_stocks_payload(symbol, limit, exclude)
        return JSONResponse(content=result)
    except flow.MarketDataError:
        raise
    except Exception as exc:  # pylint: disable=broad-except
        logger.error("Error fetching related stocks for %s: %s", symbol, str(exc))
        api_errors.raise_for_unexpected(exc)


@router.get("/api/stock-snapshot/{symbol}")
def get_stock_snapshot(
    symbol: str,
    related_limit: int = Query(default=3, ge=1, le=10),
    exclude: str = "",
    portfolio: str = "",
):
    """Return a single payload for initial stock page rendering."""
    symbol = symbol.upper()
    api_errors.require_symbol_list(exclude)
    logger.info("Fetching stock snapshot for %s", symbol)
    portfolio_tickers = flow_api._parse_portfolio_tickers(portfolio, symbol)

    snapshot: dict[str, Any] = {
        "symbol": symbol,
        "fundamentals": None,
        "price_history": None,
        "news": None,
        "analyst_targets": None,
        "calendar": None,
        "option_chain": None,
        "related_stocks": None,
        "decision_engine": None,
        "section_errors": {},
    }

    section_getters = {
        "fundamentals": lambda: flow_api.get_fundamentals_payload(symbol),
        "price_history": lambda: flow_api.get_price_history_payload(symbol),
        "news": lambda: flow_api.with_cache("news", symbol, flow.get_news),
        "analyst_targets": lambda: flow_api.with_cache(
            "analyst-targets", symbol, flow.get_analyst_price_targets
        ),
        "calendar": lambda: flow_api.with_cache("calendar", symbol, flow.get_calendar),
        "option_chain": lambda: flow_api.serialize_value(
            flow_api.with_cache("option-chain", symbol, flow.get_option_chain)
        ),
        "related_stocks": lambda: flow_api.get_related_stocks_payload(
            symbol,
            related_limit,
            exclude,
        ),
        "decision_engine": lambda: flow_api.get_decision_engine_payload(
            symbol, portfolio_tickers
        ),
    }

    for section, getter in section_getters.items():
        try:
            snapshot[section] = getter()
        except flow.MarketDataError:
            raise
        except Exception as exc:  # pylint: disable=broad-except
            logger.warning(
                "Snapshot section failed for %s/%s: %s",
                symbol,
                section,
                str(exc),
            )
            snapshot["section_errors"][section] = api_errors.client_message(exc)  # type: ignore[index]

    return JSONResponse(content=snapshot)
