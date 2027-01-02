"""Deterministic offline tests for rate_limit.py.

These tests exercise the shared slowapi limiter and the 429 handler at and
just past the limit boundary, across window resets, per client key, and for
disabled or misconfigured limiters. A faked clock replaces ``time.time`` so
windows advance without any real sleeping, and no external network access is
needed.

Note: slowapi registers limits on the shared limiter keyed by the view
function's module and name, so every test below uses its own uniquely named
view function to keep limit groups isolated between tests.
"""

import logging
import time
from types import SimpleNamespace

import pytest
from fastapi import FastAPI, Request
from fastapi.testclient import TestClient
from slowapi import Limiter
from slowapi.errors import RateLimitExceeded
from slowapi.util import get_remote_address
from starlette.requests import Request as StarletteRequest

from rate_limit import _retry_after_seconds, limiter, rate_limit_exceeded_handler

BASE_TIME = 1_000_000.0


class FakeClock:
    """A clock that only moves when stepped, so tests never sleep."""

    def __init__(self, start: float = BASE_TIME) -> None:
        self.current = start

    def __call__(self) -> float:
        return self.current

    def advance(self, seconds: float) -> None:
        self.current += seconds


@pytest.fixture(autouse=True)
def reset_shared_limiter():
    """Keep the shared in-memory limiter counters isolated per test."""
    limiter.reset()
    yield
    limiter.reset()


@pytest.fixture()
def clock(monkeypatch):
    """Replace time.time with a steppable fake clock for one test."""
    fake = FakeClock()
    monkeypatch.setattr(time, "time", fake)
    return fake


# One uniquely named view per test: slowapi keys its registered limit groups
# by "<module>.<view name>" on the shared limiter, so reusing a name across
# tests would stack old limits onto new apps.
def _boundary_view(request: Request):  # pragma: no cover - route body
    return {"ok": True}


def _reset_view(request: Request):  # pragma: no cover - route body
    return {"ok": True}


def _countdown_view(request: Request):  # pragma: no cover - route body
    return {"ok": True}


def _per_address_view(request: Request):  # pragma: no cover - route body
    return {"ok": True}


def _client_identity_view(request: Request):  # pragma: no cover - route body
    return {"ok": True}


def _zero_limit_view(request: Request):  # pragma: no cover - route body
    return {"ok": True}


def _shape_view(request: Request):  # pragma: no cover - route body
    return {"ok": True}


def _build_app(
    limiter_instance: Limiter, view_func, limit: str = "3/minute"
) -> FastAPI:
    """Create a minimal app wired to the repository's 429 handler."""
    app = FastAPI()
    app.state.limiter = limiter_instance
    app.add_exception_handler(  # type: ignore[arg-type]
        RateLimitExceeded, rate_limit_exceeded_handler
    )
    app.add_api_route("/ep", limiter_instance.limit(limit)(view_func), methods=["GET"])
    return app


def _bare_request() -> StarletteRequest:
    """Build a Request without any limiter state for handler-level checks."""
    return StarletteRequest(
        {
            "type": "http",
            "method": "GET",
            "path": "/ep",
            "headers": [],
            "query_string": b"",
        }
    )


def test_requests_at_the_limit_succeed_and_one_past_are_rejected(clock):
    """The Nth allowed request passes; request N+1 in the window gets a 429."""
    client = TestClient(_build_app(limiter, _boundary_view, "3/minute"))

    for _ in range(3):
        assert client.get("/ep").status_code == 200

    response = client.get("/ep")
    assert response.status_code == 429
    assert response.json() == {"detail": "Rate limit exceeded: 3 per 1 minute"}
    # The window started at the fake clock's base time and lasts 60 seconds,
    # so the handler reports exactly one more than the remaining seconds.
    assert response.headers["Retry-After"] == "61"


def test_window_reset_with_faked_clock(clock):
    """Requests stay blocked until the clock passes the window, then a fresh
    window starts counting from zero. Just-past-the-edge checks use 59.999s
    (still inside) and 60.5s (outside) so the moving-window entries expire by
    the acquire rule itself, independent of the storage expiry timer thread.
    """
    client = TestClient(_build_app(limiter, _reset_view, "2/minute"))

    assert client.get("/ep").status_code == 200
    assert client.get("/ep").status_code == 200
    assert client.get("/ep").status_code == 429

    clock.advance(30.0)
    blocked = client.get("/ep")
    assert blocked.status_code == 429
    assert blocked.headers["Retry-After"] == "31"

    clock.advance(29.999)
    assert client.get("/ep").status_code == 429

    clock.advance(0.501)
    assert client.get("/ep").status_code == 200

    # The reset window counts afresh: two allowed, third rejected.
    assert client.get("/ep").status_code == 200
    assert client.get("/ep").status_code == 429


def test_retry_after_counts_down_with_the_clock(clock):
    """Retry-After shrinks deterministically as the fake clock advances."""
    client = TestClient(_build_app(limiter, _countdown_view, "5/minute"))

    for _ in range(5):
        assert client.get("/ep").status_code == 200
    blocked = client.get("/ep")
    assert blocked.status_code == 429
    assert blocked.headers["Retry-After"] == "61"

    clock.advance(10.0)
    assert client.get("/ep").headers["Retry-After"] == "51"

    clock.advance(45.0)
    assert client.get("/ep").headers["Retry-After"] == "6"

    clock.advance(4.5)
    # 1 + (60 - 59.5) = 1.5 seconds, truncated to a whole second.
    assert client.get("/ep").headers["Retry-After"] == "1"

    clock.advance(1.0)
    assert client.get("/ep").status_code == 200


def test_each_remote_client_address_has_its_own_quota(clock):
    """Counters are keyed per client: exhausting one address leaves others
    untouched, and each address is still limited independently."""
    app = _build_app(limiter, _per_address_view, "1/minute")
    client_a = TestClient(app, client=("10.0.0.1", 5555))
    client_b = TestClient(app, client=("10.0.0.2", 5555))

    assert client_a.get("/ep").status_code == 200
    assert client_a.get("/ep").status_code == 429
    # A different remote address gets its own untouched counter.
    assert client_b.get("/ep").status_code == 200
    # Address A stays blocked while B exhausts its own quota.
    assert client_a.get("/ep").status_code == 429
    assert client_b.get("/ep").status_code == 429


def test_missing_and_malformed_client_identities_have_deterministic_keys(clock):
    """Missing addresses use the documented fallback; non-IP hosts remain isolated keys."""
    app = _build_app(limiter, _client_identity_view, "1/minute")
    missing_identity = TestClient(app, client=None)
    malformed_identity = TestClient(app, client=("not-an-ip", 5555))

    # SlowAPI falls back to localhost when the ASGI client address is missing.
    assert get_remote_address(_bare_request()) == "127.0.0.1"
    assert missing_identity.get("/ep").status_code == 200
    assert missing_identity.get("/ep").status_code == 429

    # A malformed (non-IP) host is still a stable distinct key, rather than
    # sharing the missing-address fallback or causing request handling to fail.
    assert malformed_identity.get("/ep").status_code == 200
    assert malformed_identity.get("/ep").status_code == 429


def test_disabled_limiter_allows_unlimited_requests():
    """A limiter created with enabled=False never rejects requests."""
    disabled = Limiter(key_func=get_remote_address, enabled=False)
    client = TestClient(_build_app(disabled, _boundary_view, "1/minute"))

    for _ in range(5):
        assert client.get("/ep").status_code == 200


def test_zero_limit_rejects_every_request(clock):
    """A zero allowance rejects even the first request with a 429."""
    client = TestClient(_build_app(limiter, _zero_limit_view, "0/minute"))

    response = client.get("/ep")
    assert response.status_code == 429
    assert response.json() == {"detail": "Rate limit exceeded: 0 per 1 minute"}
    assert response.headers["Retry-After"].isdigit()


def test_malformed_limit_strings_are_logged_and_leave_endpoint_open(caplog):
    """Unparseable limit strings are reported to the slowapi logger and the
    endpoint stays open instead of crashing or blocking traffic."""
    caplog.set_level(logging.ERROR, logger="slowapi")
    misconfigured = Limiter(key_func=get_remote_address)

    app = FastAPI()
    app.state.limiter = misconfigured
    app.add_exception_handler(  # type: ignore[arg-type]
        RateLimitExceeded, rate_limit_exceeded_handler
    )

    @app.get("/empty")
    @misconfigured.limit("")
    def empty_limit(request: Request):  # pragma: no cover - route body
        return {"ok": True}

    @app.get("/bad-granularity")
    @misconfigured.limit("1/fortnight")
    def bad_granularity(request: Request):  # pragma: no cover - route body
        return {"ok": True}

    client = TestClient(app)
    assert "Failed to configure throttling" in caplog.text

    for _ in range(3):
        assert client.get("/empty").status_code == 200
        assert client.get("/bad-granularity").status_code == 200


def test_rejection_response_shape(clock):
    """The 429 uses the API's JSON detail body with a Retry-After header, and
    a rejection without limiter state omits Retry-After."""
    client = TestClient(_build_app(limiter, _shape_view, "4/minute"))
    for _ in range(4):
        assert client.get("/ep").status_code == 200
    response = client.get("/ep")

    assert response.status_code == 429
    assert response.headers["content-type"].startswith("application/json")
    assert response.json() == {"detail": "Rate limit exceeded: 4 per 1 minute"}
    assert response.headers["Retry-After"] == "61"

    # Handler-level check: no view_rate_limit state means no Retry-After.
    exc = SimpleNamespace(status_code=429, detail="4 per 1 minute")
    bare = rate_limit_exceeded_handler(_bare_request(), exc)  # type: ignore[arg-type]
    assert bare.status_code == 429
    assert b'"detail"' in bare.body
    assert "Retry-After" not in bare.headers


def test_retry_after_seconds_edge_values(monkeypatch, clock):
    """_retry_after_seconds handles missing state, past resets, and fractional
    windows deterministically."""
    missing_state = _bare_request()
    assert _retry_after_seconds(missing_state) is None

    request = _bare_request()
    request.state.view_rate_limit = None
    assert _retry_after_seconds(request) is None

    request.state.view_rate_limit = ("3 per 1 minute", ("10.0.0.1",))

    monkeypatch.setattr(
        limiter,
        "_limiter",
        SimpleNamespace(get_window_stats=lambda item, *keys: (clock.current + 10, 0)),
    )
    assert _retry_after_seconds(request) == "11"

    monkeypatch.setattr(
        limiter,
        "_limiter",
        SimpleNamespace(get_window_stats=lambda item, *keys: (clock.current - 10, 0)),
    )
    # A past reset clamps to zero instead of going negative.
    assert _retry_after_seconds(request) == "0"

    monkeypatch.setattr(
        limiter,
        "_limiter",
        SimpleNamespace(get_window_stats=lambda item, *keys: (clock.current + 0.4, 0)),
    )
    assert _retry_after_seconds(request) == "1"
