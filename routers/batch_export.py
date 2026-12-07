"""Batch data and CSV/JSON export endpoints."""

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
    requested = [symbol for symbol in symbols.split(",") if symbol.strip()]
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
    symbols = flow_api._normalize_batch_symbols(symbols)
    results = {}
    for symbol in symbols:
        try:
            results[symbol] = flow_api.get_price_history_payload(symbol)
        except Exception as exc:  # pylint: disable=broad-except
            logger.error("Batch price history failed for %s: %s", symbol, exc)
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
    symbol = symbol.upper()
    if format not in ("csv", "json"):
        raise HTTPException(status_code=400, detail="Format must be 'csv' or 'json'")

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
    symbol = symbol.upper()
    if format not in ("csv", "json"):
        raise HTTPException(status_code=400, detail="Format must be 'csv' or 'json'")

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
