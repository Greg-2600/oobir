"""Per-symbol market-data, analyst, ownership, and snapshot endpoints."""

import logging
import re
from datetime import UTC, date, datetime
from typing import Any

from fastapi import APIRouter, HTTPException, Query
from fastapi.responses import JSONResponse

import api_errors
import flow
import flow_api

logger = logging.getLogger(__name__)

router = APIRouter()

# A deliberately small, deterministic headline lexicon. This is not a model:
# it keeps news sentiment useful when the AI service is disabled in production.
_POSITIVE_SENTIMENT_WORDS = {
    "beat": 0.65,
    "beats": 0.65,
    "bullish": 0.60,
    "buy": 0.30,
    "gain": 0.45,
    "gains": 0.45,
    "grow": 0.40,
    "growth": 0.50,
    "jump": 0.50,
    "jumps": 0.50,
    "outperform": 0.55,
    "profit": 0.40,
    "profits": 0.40,
    "rally": 0.55,
    "rallies": 0.55,
    "raise": 0.45,
    "raised": 0.45,
    "raises": 0.45,
    "record": 0.35,
    "soar": 0.60,
    "soars": 0.60,
    "strong": 0.35,
    "surge": 0.60,
    "surges": 0.60,
    "upgrade": 0.60,
    "upgrades": 0.60,
    "win": 0.55,
    "wins": 0.55,
}

_NEGATIVE_SENTIMENT_WORDS = {
    "bearish": -0.60,
    "collapse": -0.75,
    "collapsed": -0.75,
    "collapses": -0.75,
    "cut": -0.60,
    "cuts": -0.60,
    "downgrade": -0.65,
    "downgrades": -0.65,
    "drop": -0.55,
    "dropped": -0.55,
    "drops": -0.55,
    "erase": -0.70,
    "erased": -0.70,
    "erases": -0.70,
    "fall": -0.50,
    "falls": -0.50,
    "fell": -0.50,
    "investigation": -0.60,
    "investigations": -0.60,
    "lawsuit": -0.65,
    "loss": -0.50,
    "losses": -0.50,
    "miss": -0.60,
    "missed": -0.60,
    "misses": -0.60,
    "plunge": -0.75,
    "plunges": -0.75,
    "plunging": -0.75,
    "probe": -0.60,
    "sell": -0.30,
    "slump": -0.65,
    "slumps": -0.65,
    "weak": -0.40,
    "weakness": -0.40,
    "wipeout": -0.85,
}

# A phrase gets its own weight so "called off" is negative even though neither
# word is a sentiment term by itself.
_NEGATIVE_SENTIMENT_PHRASES = {
    "called off": -0.75,
    "fell apart": -0.60,
    "off the table": -0.60,
}

_NEGATION_WORDS = {
    "barely",
    "cannot",
    "can't",
    "didn't",
    "doesn't",
    "don't",
    "fail",
    "failed",
    "fails",
    "hardly",
    "isn't",
    "lack",
    "lacked",
    "lacking",
    "lacks",
    "never",
    "no",
    "not",
    "shouldn't",
    "wasn't",
    "weren't",
    "without",
    "won't",
    "wouldn't",
    "aren't",
}

_NEWS_TOKEN_RE = re.compile(r"[a-z]+(?:'[a-z]+)?")


def _sentiment_label(score: float) -> str:
    if score > 0.2:
        return "Bullish"
    if score < -0.2:
        return "Bearish"
    return "Neutral"


def score_news_sentiment(*texts) -> tuple[float, str]:
    """Score headline/summary text with a tiny deterministic lexicon.

    Returns a ``(-1..1, label)`` tuple. Terms preceded by a negation within
    three words flip sign; a few negative phrases are matched directly.
    """
    text = " ".join(str(text) for text in texts if text)
    # Yahoo headlines often use curly apostrophes ("Don’t"); normalize them so
    # negation tokens such as "don't" are recognised.
    lowered = text.lower().replace("\u2019", "'").replace("\u2018", "'")
    tokens = _NEWS_TOKEN_RE.findall(lowered)
    total = 0.0
    matches = 0

    for index, token in enumerate(tokens):
        weight = _POSITIVE_SENTIMENT_WORDS.get(token)
        if weight is None:
            weight = _NEGATIVE_SENTIMENT_WORDS.get(token)
        if weight is None:
            continue
        preceding = tokens[max(0, index - 3) : index]
        if any(word in _NEGATION_WORDS for word in preceding):
            weight = -weight
        total += weight
        matches += 1

    for phrase, weight in _NEGATIVE_SENTIMENT_PHRASES.items():
        if phrase in lowered:
            total += weight
            matches += 1

    score = 0.0 if matches == 0 else max(-1.0, min(1.0, total / matches))
    score = round(score, 4)
    return score, _sentiment_label(score)


def _text_value(value) -> str | None:
    """Return a stripped string or ``None`` for non-text values."""
    if isinstance(value, str):
        stripped = value.strip()
        return stripped or None
    return None


def _first_text(*values) -> str | None:
    for value in values:
        text = _text_value(value)
        if text:
            return text
    return None


def _url_value(value) -> str | None:
    if isinstance(value, dict):
        return _text_value(value.get("url"))
    return _text_value(value)


def _source_value(value) -> str | None:
    if isinstance(value, dict):
        return _text_value(value.get("displayName"))
    return _text_value(value)


def _iso_datetime(value) -> str | None:
    """Convert unix seconds or an ISO-ish timestamp to a UTC ISO string."""
    if value is None or value == "":
        return None
    if isinstance(value, (int, float)):
        try:
            timestamp = float(value)
            if abs(timestamp) > 1_000_000_000_000:
                timestamp /= 1000
            parsed = datetime.fromtimestamp(timestamp, tz=UTC)
        except (OverflowError, OSError, ValueError):
            return None
    elif isinstance(value, datetime):
        parsed = value
    else:
        text = str(value).strip()
        if not text:
            return None
        try:
            parsed = datetime.fromisoformat(text)
        except ValueError:
            return None
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=UTC)
    return parsed.astimezone(UTC).isoformat().replace("+00:00", "Z")


def _normalize_news_item(item):
    """Add normalized fields to one yfinance news item, or drop it."""
    if not isinstance(item, dict):
        return None
    content = item.get("content")
    if not isinstance(content, dict):
        content = {}

    title = _first_text(
        content.get("title"),
        item.get("title"),
        content.get("headline"),
        item.get("headline"),
    )
    if not title:
        return None

    source = _first_text(
        _source_value(content.get("provider")),
        content.get("publisher"),
        item.get("source"),
        item.get("publisher"),
        item.get("provider"),
    )
    link = _first_text(
        _url_value(content.get("canonicalUrl")),
        _url_value(content.get("clickThroughUrl")),
        _url_value(content.get("link")),
        _url_value(item.get("link")),
        _url_value(item.get("canonicalUrl")),
        _url_value(item.get("clickThroughUrl")),
        _url_value(item.get("url")),
    )
    summary = _first_text(
        content.get("summary"),
        content.get("description"),
        item.get("summary"),
        item.get("description"),
    )
    raw_date = _first_text(
        content.get("pubDate"),
        content.get("displayTime"),
        content.get("publish_time"),
        item.get("publishedAt"),
        item.get("pubDate"),
        item.get("published"),
        item.get("publish_time"),
    )
    if raw_date is None and isinstance(item.get("providerPublishTime"), (int, float)):
        raw_date = item["providerPublishTime"]
    if raw_date is None and isinstance(
        content.get("providerPublishTime"), (int, float)
    ):
        raw_date = content["providerPublishTime"]

    sentiment_score, sentiment_label = score_news_sentiment(title, summary)
    normalized = dict(item)
    normalized.update(
        {
            "title": title,
            "source": source,
            "publishedAt": _iso_datetime(raw_date),
            "link": link,
            "summary": summary,
            "sentimentScore": sentiment_score,
            "sentimentLabel": sentiment_label,
        }
    )
    return normalized


def _normalize_news_payload(payload):
    """Normalize a news list while leaving non-list provider responses alone."""
    if not isinstance(payload, list):
        return payload
    normalized = []
    for item in payload:
        normalized_item = _normalize_news_item(item)
        if normalized_item is not None:
            normalized.append(normalized_item)
    return normalized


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


_PRICE_DATE_RE = re.compile(r"[0-9]{4}-[0-9]{2}-[0-9]{2}")


def _parse_price_history_date(name: str, value: str | None) -> date | None:
    """Parse an optional YYYY-MM-DD query bound or raise HTTP 422."""
    if value is None:
        return None
    if not _PRICE_DATE_RE.fullmatch(value):
        raise HTTPException(
            status_code=422,
            detail=f"{name} must be a valid YYYY-MM-DD date",
        )
    try:
        return date.fromisoformat(value)
    except ValueError:
        raise HTTPException(
            status_code=422,
            detail=f"{name} must be a valid YYYY-MM-DD date",
        ) from None


def _validate_price_history_window(
    start: str | None, end: str | None
) -> tuple[str | None, str | None]:
    """Validate optional date bounds and reject reversed windows."""
    start_date = _parse_price_history_date("start", start)
    end_date = _parse_price_history_date("end", end)
    if start_date is not None and end_date is not None and start_date > end_date:
        raise HTTPException(status_code=422, detail="start must be on or before end")
    return start, end


def _apply_price_history_window(result, start: str | None, end: str | None):
    """Validate and filter price history without assuming a dict payload."""
    start, end = _validate_price_history_window(start, end)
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
    start, end = _validate_price_history_window(start, end)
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
        # Normalize both the new nested yfinance shape and the older flat one.
        # This happens after the cache lookup so cached rows benefit too,
        # without rewriting the cache or database.
        result = _normalize_news_payload(result)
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
            snapshot["section_errors"][section] = api_errors.client_message(exc)

    return JSONResponse(content=snapshot)
