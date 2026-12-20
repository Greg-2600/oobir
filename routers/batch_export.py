"""Batch data and CSV/JSON export endpoints."""

import json
import logging

from fastapi import APIRouter, HTTPException, Query, Request
from fastapi.responses import JSONResponse, StreamingResponse

import api_errors
import flow_api
from rate_limit import limiter

logger = logging.getLogger(__name__)

router = APIRouter()


@limiter.limit("10/minute")
@router.post("/api/batch/fundamentals")
def get_batch_fundamentals(request: Request, symbols: list[str]):
    """
    Get fundamentals for multiple tickers efficiently.

    Request body: JSON array of ticker symbols, e.g. ["AAPL", "GOOGL", "MSFT"].
    Up to 500 symbols per request; each must match a US ticker pattern.

    Returns:
        Dict mapping each symbol to its fundamentals payload
    """
    return flow_api._batch_fundamentals_response(symbols)


@limiter.limit("10/minute")
@router.get("/api/batch/fundamentals")
def get_batch_fundamentals_query(request: Request, symbols: str = Query(...)):
    """
    Get fundamentals for multiple tickers through the read-only web proxy.

    Query parameter: comma-separated ticker symbols, e.g.
    ``?symbols=AAPL,GOOGL,MSFT``. Up to 500 symbols per request; each must
    match a US ticker pattern. This mirrors the POST route for browser callers,
    because the web proxy forwards only GET and HEAD requests.

    Returns:
        Dict mapping each symbol to its fundamentals payload
    """
    requested = api_errors.parse_symbol_query(request.query_params.getlist("symbols"))
    return flow_api._batch_fundamentals_response(requested)


@limiter.limit("10/minute")
@router.post("/api/batch/price-history")
def get_batch_price_history(request: Request, symbols: list[str]):
    """
    Get price history for multiple tickers efficiently.

    Request body: JSON array of ticker symbols, e.g. ["AAPL", "GOOGL", "MSFT"].
    Up to 500 symbols per request; each must match a US ticker pattern.

    Returns:
        Dict mapping each symbol to its price history payload
    """
    return flow_api._batch_price_history_response(symbols)


@limiter.limit("10/minute")
@router.get("/api/batch/price-history")
def get_batch_price_history_query(request: Request, symbols: str = Query(...)):
    """
    Get price history for multiple tickers through the read-only web proxy.

    Query parameter: comma-separated ticker symbols, e.g.
    ``?symbols=AAPL,MSFT,SPY``. This mirrors the POST route for browser
    callers and keeps a briefing refresh in one normal-zone request instead of
    a burst of per-symbol calls against the heavy rate-limit zone.
    """
    requested = api_errors.parse_symbol_query(request.query_params.getlist("symbols"))
    return flow_api._batch_price_history_response(requested)


@limiter.limit("10/minute")
@router.get("/api/batch/calendar")
def get_batch_calendar_query(request: Request, symbols: str = Query(...)):
    """
    Get earnings calendars for multiple tickers through the web proxy.

    Returns a dict keyed by symbol. One symbol's provider failure is isolated
    to that symbol's entry.
    """
    requested = api_errors.parse_symbol_query(request.query_params.getlist("symbols"))
    return flow_api._batch_calendar_response(requested)


@limiter.limit("10/minute")
@router.get("/api/batch/predict")
def get_batch_predict_query(
    request: Request,
    symbols: str = Query(...),
    horizon: int | None = Query(default=None, ge=1, le=60),
):
    """
    Get directional predictions for multiple tickers through the web proxy.

    Returns a dict keyed by symbol. When no trained model artifact exists each
    entry falls back to the transparent trend baseline, and one symbol's
    failure does not fail the whole batch.
    """
    # Imported lazily: routers.ml imports flow_api, which registers this router,
    # so a module-level import would create a circular dependency.
    from routers.ml import predict_payload, sanitize_prediction_payload

    requested = flow_api._normalize_batch_symbols(
        api_errors.parse_symbol_query(request.query_params.getlist("symbols"))
    )
    # Warm the long histories with one query instead of one connection and
    # query per ticker inside the prediction loop.
    flow_api._prefetch_ml_price_history(requested)
    results = {}
    for symbol in requested:
        try:
            payload = sanitize_prediction_payload(predict_payload(symbol, horizon))
            # Fail for this symbol only if the payload is still not strict JSON.
            json.dumps(payload, allow_nan=False)
            results[symbol] = payload
        except HTTPException as exc:
            detail = exc.detail if isinstance(exc.detail, str) else "Unavailable"
            results[symbol] = {"error": detail, "detail": detail}
        except Exception as exc:  # pylint: disable=broad-except
            logger.error("Batch predict failed for %s: %s", symbol, exc)
            message = api_errors.client_message(exc)
            results[symbol] = {"error": message, "detail": message}
    return JSONResponse(content=results)


@limiter.limit("30/minute")
@router.get("/api/export/fundamentals/{symbol}")
def export_fundamentals(request: Request, symbol: str, format: str = "csv"):
    """
    Export fundamentals data as CSV or JSON.

    Query Parameters:
        symbol: Stock ticker symbol
        format: Export format - 'csv' or 'json' (default: csv)
    """
    symbol = api_errors.require_symbol(symbol)
    format = api_errors.parse_format_query(
        request.query_params.getlist("format"), default=format
    )

    try:
        data = flow_api.get_fundamentals_payload(symbol)
    except Exception as exc:  # pylint: disable=broad-except
        logger.error("Error exporting fundamentals for %s: %s", symbol, exc)
        api_errors.raise_for_unexpected(exc)

    if format == "json":
        return JSONResponse(content=data)

    import csv
    import io

    output = io.StringIO()
    if isinstance(data, dict):
        writer = csv.DictWriter(output, fieldnames=data.keys())
        writer.writeheader()
        writer.writerow(data)
    elif isinstance(data, list) and data and isinstance(data[0], dict):
        writer = csv.DictWriter(output, fieldnames=data[0].keys())
        writer.writeheader()
        writer.writerows(data)

    output.seek(0)
    return StreamingResponse(
        io.BytesIO(output.getvalue().encode()),
        media_type="text/csv",
        headers={
            "Content-Disposition": f"attachment; filename={symbol}_fundamentals.csv"
        },
    )


@limiter.limit("30/minute")
@router.get("/api/export/price-history/{symbol}")
def export_price_history(request: Request, symbol: str, format: str = "csv"):
    """
    Export price history data as CSV or JSON.

    Query Parameters:
        symbol: Stock ticker symbol
        format: Export format - 'csv' or 'json' (default: csv)
    """
    symbol = api_errors.require_symbol(symbol)
    format = api_errors.parse_format_query(
        request.query_params.getlist("format"), default=format
    )

    try:
        data = flow_api.get_price_history_payload(symbol)
    except Exception as exc:  # pylint: disable=broad-except
        logger.error("Error exporting price history for %s: %s", symbol, exc)
        api_errors.raise_for_unexpected(exc)

    if format == "json":
        return JSONResponse(content=data)

    import csv
    import io

    output = io.StringIO()
    if isinstance(data, dict) and "data" in data:
        rows = data["data"]
        if rows and isinstance(rows[0], dict):
            writer = csv.DictWriter(output, fieldnames=rows[0].keys())
            writer.writeheader()
            writer.writerows(rows)
    elif isinstance(data, list) and data and isinstance(data[0], dict):
        writer = csv.DictWriter(output, fieldnames=data[0].keys())
        writer.writeheader()
        writer.writerows(data)

    output.seek(0)
    return StreamingResponse(
        io.BytesIO(output.getvalue().encode()),
        media_type="text/csv",
        headers={
            "Content-Disposition": f"attachment; filename={symbol}_price_history.csv"
        },
    )
