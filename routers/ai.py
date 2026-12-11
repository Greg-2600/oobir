"""AI analysis endpoints backed by the configured LLM provider."""

import logging

from fastapi import APIRouter, HTTPException
from fastapi.responses import JSONResponse

import api_errors
import flow
import flow_api

logger = logging.getLogger(__name__)

# Upper bound on the blocking backend call in /api/ai/news-sentiment. Kept at
# module scope so tests can exercise the timeout without a real LLM.
AI_NEWS_SENTIMENT_TIMEOUT_SECONDS = 30

router = APIRouter()


@router.get("/api/ai/fundamental-analysis/{symbol}")
def get_ai_fundamental_analysis(symbol: str):
    """Get AI analysis of fundamentals for a stock."""
    logger.info("AI fundamental analysis requested for %s", symbol)
    try:
        result = flow_api.with_ai_cache(
            "ai-fundamental-analysis", symbol, flow.get_ai_fundamental_analysis
        )
        logger.info("Successfully generated AI fundamental analysis for %s", symbol)
        return JSONResponse(content=result)
    except HTTPException:
        raise
    except flow.MarketDataError:
        raise
    except Exception as exc:  # pylint: disable=broad-except
        logger.error("Error in AI fundamental analysis for %s: %s", symbol, str(exc))
        api_errors.raise_for_unexpected(exc)


@router.get("/api/ai/balance-sheet-analysis/{symbol}")
def get_ai_balance_sheet_analysis(symbol: str):
    """Get AI analysis of balance sheet for a stock."""
    logger.info("AI balance sheet analysis requested for %s", symbol)
    try:
        result = flow_api.with_ai_cache(
            "ai-balance-sheet-analysis", symbol, flow.get_ai_balance_sheet_analysis
        )
        logger.info("Successfully generated AI balance sheet analysis for %s", symbol)
        return JSONResponse(content=result)
    except HTTPException:
        raise
    except flow.MarketDataError:
        raise
    except Exception as exc:  # pylint: disable=broad-except
        logger.error("Error in AI balance sheet analysis for %s: %s", symbol, str(exc))
        api_errors.raise_for_unexpected(exc)


@router.get("/api/ai/income-stmt-analysis/{symbol}")
def get_ai_quarterly_income_stm_analysis(symbol: str):
    """Get AI analysis of income statement for a stock."""
    logger.info("AI income statement analysis requested for %s", symbol)
    try:
        result = flow_api.with_ai_cache(
            "ai-income-stmt-analysis", symbol, flow.get_ai_quarterly_income_stm_analysis
        )
        logger.info(
            "Successfully generated AI income statement analysis for %s", symbol
        )
        return JSONResponse(content=result)
    except HTTPException:
        raise
    except flow.MarketDataError:
        raise
    except Exception as exc:  # pylint: disable=broad-except
        logger.error(
            "Error in AI income statement analysis for %s: %s", symbol, str(exc)
        )
        api_errors.raise_for_unexpected(exc)


@router.get("/api/ai/technical-analysis/{symbol}")
def get_ai_technical_analysis(symbol: str):
    """Get AI technical analysis for a stock."""
    logger.info("AI technical analysis requested for %s", symbol)
    try:
        result = flow_api.with_ai_cache(
            "ai-technical-analysis", symbol, flow.get_ai_technical_analysis
        )
        logger.info("Successfully generated AI technical analysis for %s", symbol)
        return JSONResponse(content=result)
    except HTTPException:
        raise
    except flow.MarketDataError:
        raise
    except Exception as exc:  # pylint: disable=broad-except
        logger.error("Error in AI technical analysis for %s: %s", symbol, str(exc))
        api_errors.raise_for_unexpected(exc)


@router.get("/api/ai/action-recommendation/{symbol}")
def get_ai_action_recommendation(symbol: str):
    """Get AI action recommendation (buy/sell/hold) for a stock."""
    logger.info("AI action recommendation requested for %s", symbol)
    try:
        result = flow_api.with_ai_cache(
            "ai-action-recommendation", symbol, flow.get_ai_action_recommendation
        )
        logger.info("Successfully generated AI action recommendation for %s", symbol)
        return JSONResponse(content=result)
    except HTTPException:
        raise
    except flow.MarketDataError:
        raise
    except Exception as exc:  # pylint: disable=broad-except
        logger.error("Error in AI action recommendation for %s: %s", symbol, str(exc))
        api_errors.raise_for_unexpected(exc)


@router.get("/api/ai/action-recommendation-sentence/{symbol}")
def get_ai_action_recommendation_sentence(symbol: str):
    """Get AI action recommendation with reasoning for a stock."""
    logger.info("AI action recommendation sentence requested for %s", symbol)
    try:
        result = flow_api.with_ai_cache(
            "ai-action-recommendation-sentence",
            symbol,
            flow.get_ai_action_recommendation_sentence,
        )
        logger.info(
            "Successfully generated AI action recommendation sentence for %s", symbol
        )
        return JSONResponse(content=result)
    except HTTPException:
        raise
    except flow.MarketDataError:
        raise
    except Exception as exc:  # pylint: disable=broad-except
        logger.error(
            "Error in AI action recommendation sentence for %s: %s", symbol, str(exc)
        )
        api_errors.raise_for_unexpected(exc)


@router.get("/api/ai/action-recommendation-word/{symbol}")
def get_ai_action_recommendation_single_word(symbol: str):
    """Get AI action recommendation as a single word for a stock."""
    logger.info("AI action recommendation word requested for %s", symbol)
    try:
        result = flow_api.with_ai_cache(
            "ai-action-recommendation-word",
            symbol,
            flow.get_ai_action_recommendation_single_word,
        )
        logger.info(
            "Successfully generated AI action recommendation word for %s", symbol
        )
        return JSONResponse(content=result)
    except HTTPException:
        raise
    except flow.MarketDataError:
        raise
    except Exception as exc:  # pylint: disable=broad-except
        logger.error(
            "Error in AI action recommendation word for %s: %s", symbol, str(exc)
        )
        api_errors.raise_for_unexpected(exc)


@router.get("/api/ai/news-sentiment/{symbol}")
def get_ai_news_sentiment(symbol: str):
    """Get AI analysis of news sentiment for a stock.

    Times out after 30 seconds to prevent hanging.
    """
    import concurrent.futures

    logger.info("AI news sentiment requested for %s", symbol)
    try:
        executor = concurrent.futures.ThreadPoolExecutor(max_workers=1)
        try:
            future = executor.submit(
                flow_api.with_ai_cache,
                "ai-news-sentiment",
                symbol,
                flow.get_ai_news_sentiment,
            )
            try:
                result = future.result(timeout=AI_NEWS_SENTIMENT_TIMEOUT_SECONDS)
            except concurrent.futures.TimeoutError:
                future.cancel()
                logger.warning("News sentiment analysis timed out for %s", symbol)
                raise HTTPException(
                    status_code=504,
                    detail="News sentiment analysis timed out. Please try again.",
                ) from None
        finally:
            # Never wait for a worker that is still blocked in the backend call:
            # the request has already timed out and must return immediately.
            executor.shutdown(wait=False)
        logger.info("Successfully generated AI news sentiment for %s", symbol)
        return JSONResponse(content=result)
    except HTTPException:
        raise
    except flow.MarketDataError:
        raise
    except Exception as exc:  # pylint: disable=broad-except
        logger.error("Error in AI news sentiment for %s: %s", symbol, str(exc))
        api_errors.raise_for_unexpected(exc)


@router.get("/api/ai/full-report/{symbol}")
def get_ai_full_report(symbol: str):
    """Get comprehensive AI report for a stock."""
    logger.info("AI full report requested for %s", symbol)
    try:
        result = flow_api.with_ai_cache(
            "ai-full-report", symbol, flow.get_ai_full_report
        )
        logger.info("Successfully generated AI full report for %s", symbol)
        return JSONResponse(content=result)
    except HTTPException:
        raise
    except flow.MarketDataError:
        raise
    except Exception as exc:  # pylint: disable=broad-except
        logger.error("Error in AI full report for %s: %s", symbol, str(exc))
        api_errors.raise_for_unexpected(exc)
