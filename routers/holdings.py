"""Server copies of portfolio, watchlist, and dividend holdings."""

from __future__ import annotations

import json
import logging

from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import JSONResponse

import api_errors
import holdings_store

logger = logging.getLogger(__name__)

router = APIRouter()


def _http_error(exc: holdings_store.HoldingsError) -> HTTPException:
    return HTTPException(status_code=exc.status_code, detail=exc.detail)


@router.get("/api/holdings/{kind}")
def get_holdings(kind: str) -> JSONResponse:
    """Return the saved list for portfolio, watchlist, or dividends."""
    try:
        payload = holdings_store.read_kind(kind)
    except holdings_store.HoldingsError as exc:
        raise _http_error(exc) from exc
    except holdings_store.HoldingsStoreError as exc:
        logger.exception("Holdings file could not be read")
        raise HTTPException(status_code=500, detail=api_errors.INTERNAL_ERROR) from exc
    return JSONResponse(content=payload)


@router.put("/api/holdings/{kind}")
async def put_holdings(kind: str, request: Request) -> JSONResponse:
    """Replace one holdings list. The body is ``{"items": [...]}``."""
    if kind not in holdings_store.KINDS:
        raise HTTPException(status_code=404, detail="Unknown holdings kind.")
    raw = await request.body()
    if len(raw) > holdings_store.MAX_BYTES:
        raise HTTPException(status_code=422, detail="This list is too large to save.")
    try:
        body = json.loads(raw.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise HTTPException(
            status_code=422, detail="This request is not valid JSON."
        ) from exc
    if not isinstance(body, dict) or set(body) != {"items"}:
        raise HTTPException(
            status_code=422, detail="This request must contain only items."
        )
    try:
        payload = holdings_store.replace_kind(kind, body["items"])
    except holdings_store.HoldingsError as exc:
        raise _http_error(exc) from exc
    except holdings_store.HoldingsStoreError as exc:
        logger.exception("Holdings file could not be written")
        raise HTTPException(status_code=500, detail=api_errors.INTERNAL_ERROR) from exc
    return JSONResponse(content=payload)
