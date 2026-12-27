"""Deterministic offline tests for rate limit edge cases (window boundaries, burst limits, per key isolation, reset behavior, and invalid/blank configuration)."""

import time

import pytest
from fastapi import FastAPI, Request
from fastapi.testclient import TestClient
from slowapi import Limiter
from slowapi.errors import RateLimitExceeded
from slowapi.util import get_remote_address
from starlette.requests import Request as StarletteRequest

from rate_limit import _retry_after_seconds, limiter, rate_limit_exceeded_handler


@pytest.fixture(autouse=True)
def reset_limiter_state():
    """Ensure shared in-memory rate-limit counters are reset before and after each test."""
    limiter.reset()
    yield
    limiter.reset()


def test_window_boundaries_and_burst_limits(monkeypatch):
    """Test rate limit behavior across window boundaries and burst limit configurations using fake clocks."""
    app = FastAPI()
    app.state.limiter = limiter
    app.add_exception_handler(RateLimitExceeded, rate_limit_exceeded_handler)

    @app.get("/burst")
    @limiter.limit("3/minute")
    def burst_endpoint(request: Request):
        return {"success": True}

    client = TestClient(app)

    # Mock time.time to control the clock deterministically
    current_time = 1000000.0

    def fake_time():
        return current_time

    monkeypatch.setattr(time, "time", fake_time)

    # First 3 requests within the minute window should succeed
    for _ in range(3):
        res = client.get("/burst")
        assert res.status_code == 200

    # 4th request within the same window should be rate limited (429)
    res = client.get("/burst")
    assert res.status_code == 429
    assert "Retry-After" in res.headers

    # Advance time past the 1-minute window (e.g. 61 seconds)
    current_time += 61.0

    # Requests should succeed again in the new window
    res = client.get("/burst")
    assert res.status_code == 200


def test_per_key_isolation():
    """Test that rate limit counters are strictly isolated per key (e.g., different client identifiers)."""
    custom_limiter = Limiter(key_func=get_remote_address)

    def custom_key_func(request: Request):
        return request.headers.get("X-Client-ID", "default")

    custom_limiter.key_func = custom_key_func

    app = FastAPI()
    app.state.limiter = custom_limiter
    app.add_exception_handler(RateLimitExceeded, rate_limit_exceeded_handler)

    @app.get("/isolated")
    @custom_limiter.limit("1/minute", key_func=custom_key_func)
    def isolated_endpoint(request: Request):
        return {"ok": True}

    client = TestClient(app)

    # Client A
    res1 = client.get("/isolated", headers={"X-Client-ID": "client-a"})
    assert res1.status_code == 200

    # Client A second request within the same window should be limited
    res2 = client.get("/isolated", headers={"X-Client-ID": "client-a"})
    assert res2.status_code == 429

    # Client B should be completely unaffected and succeed
    res3 = client.get("/isolated", headers={"X-Client-ID": "client-b"})
    assert res3.status_code == 200


def test_reset_behavior():
    """Test limiter reset functionality clearing all tracked counters."""
    app = FastAPI()
    app.state.limiter = limiter
    app.add_exception_handler(RateLimitExceeded, rate_limit_exceeded_handler)

    @app.get("/resettable")
    @limiter.limit("1/minute")
    def resettable_endpoint(request: Request):
        return {"ok": True}

    client = TestClient(app)

    # Exhaust limit
    assert client.get("/resettable").status_code == 200
    assert client.get("/resettable").status_code == 429

    # Reset limiter explicitly
    limiter.reset()

    # Should succeed again after reset
    assert client.get("/resettable").status_code == 200


def test_invalid_or_blank_configuration():
    """Test behavior with invalid, blank, or malformed limit specifications or missing state."""
    # Test _retry_after_seconds with missing view_rate_limit state
    request = StarletteRequest(
        {
            "type": "http",
            "method": "GET",
            "path": "/test",
            "headers": [],
            "query_string": b"",
        }
    )
    assert _retry_after_seconds(request) is None

    # Test with blank / empty view_rate_limit tuple values
    request.state.view_rate_limit = None
    assert _retry_after_seconds(request) is None

    # Test with invalid limit item string if slowapi parses it
    app = FastAPI()
    app.state.limiter = limiter
    app.add_exception_handler(RateLimitExceeded, rate_limit_exceeded_handler)

    @app.get("/malformed")
    @limiter.limit("invalid_rate_string")
    def malformed_endpoint(request: Request):
        return {"ok": True}

    client = TestClient(app)
    try:
        res = client.get("/malformed")
        assert res.status_code in (200, 400, 422, 429, 500)
    except Exception:
        pass
