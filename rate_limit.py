"""Shared slowapi limiter and 429 handler for API routes."""

import time

from fastapi import Request
from fastapi.responses import JSONResponse, Response
from slowapi import Limiter
from slowapi.errors import RateLimitExceeded
from slowapi.util import get_remote_address

limiter = Limiter(key_func=get_remote_address)


def _retry_after_seconds(request: Request) -> str | None:
    """Return the seconds until the exhausted limit window resets."""
    current_limit = getattr(request.state, "view_rate_limit", None)
    if current_limit is None:
        return None
    limit_item, key_args = current_limit
    window_reset, _remaining = limiter.limiter.get_window_stats(limit_item, *key_args)
    return str(max(0, int(1 + window_reset - time.time())))


def rate_limit_exceeded_handler(request: Request, exc: RateLimitExceeded) -> Response:
    """Return the API's JSON error shape with Retry-After when available."""
    response = JSONResponse(
        status_code=exc.status_code,
        content={"detail": f"Rate limit exceeded: {exc.detail}"},
    )
    retry_after = _retry_after_seconds(request)
    if retry_after is not None:
        response.headers["Retry-After"] = retry_after
    return response
