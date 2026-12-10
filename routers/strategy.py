"""Trading strategy and decision-engine endpoints."""

import logging

from fastapi import APIRouter
from fastapi.responses import JSONResponse

import api_errors
import flow
import flow_api

logger = logging.getLogger(__name__)

router = APIRouter()


@router.get("/api/trading-strategy/{symbol}")
def get_trading_strategy(symbol: str):
    """Get trading strategy with entry/exit targets, stop loss, and timeframe."""
    logger.info("Trading strategy requested for %s", symbol)
    try:
        result = flow_api.with_cache(
            "trading-strategy", symbol, flow.get_trading_strategy
        )
        logger.info("Successfully generated trading strategy for %s", symbol)
        return JSONResponse(content=result)
    except flow.MarketDataError:
        raise
    except Exception as exc:  # pylint: disable=broad-except
        logger.error("Error generating trading strategy for %s: %s", symbol, str(exc))
        api_errors.raise_for_unexpected(exc)


@router.get("/api/decision-engine/{symbol}")
def get_decision_engine(symbol: str, portfolio: str = ""):
    """Return deterministic decision score with confidence and risk gates."""
    symbol = symbol.upper()
    logger.info("Decision engine requested for %s", symbol)
    try:
        payload = flow_api.get_decision_engine_payload(
            symbol,
            flow_api._parse_portfolio_tickers(portfolio, symbol),
        )
        return JSONResponse(content=payload)
    except flow.MarketDataError:
        raise
    except Exception as exc:  # pylint: disable=broad-except
        logger.error("Decision engine error for %s: %s", symbol, str(exc))
        api_errors.raise_for_unexpected(exc)
