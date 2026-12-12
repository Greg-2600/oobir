"""Offline coverage for ``flow_api`` gaps outside the batch endpoints.

The remaining uncovered statements in ``flow_api`` were the numpy/pandas
scalar fallbacks in ``serialize_value``, the request-metrics middleware's
exception path, the catch-all exception handler, and the ML history re-raise
when no stale payload is available. Everything here is driven through fakes,
so no network, model, or database call is made.
"""

from __future__ import annotations

import asyncio
import json
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

import numpy as np
import pytest
from yfinance.exceptions import YFRateLimitError

import api_errors
import flow_api


@pytest.mark.parametrize(
    ("value", "expected"),
    [
        (np.float32("nan"), None),
        (np.float32("inf"), "Infinity"),
        (np.float32("-inf"), "-Infinity"),
        (np.float32(1.5), 1.5),
        (np.int64(7), 7),
    ],
)
def test_serialize_numpy_scalars(value, expected):
    """Numeric numpy scalars are converted without leaking non-JSON values."""
    assert flow_api.serialize_value(value) == expected


def test_serialize_pandas_scalar_without_isoformat_uses_str(monkeypatch):
    """Pandas scalars lacking ``isoformat`` fall back to ``str``."""

    class PandasScalar:
        __module__ = "pandas"

        def __str__(self):
            return "pandas-scalar"

    fake_pd = SimpleNamespace(Timestamp=PandasScalar, Timedelta=PandasScalar)
    monkeypatch.setattr(flow_api, "pd", fake_pd)

    assert flow_api.serialize_value(PandasScalar()) == "pandas-scalar"


def test_record_request_metrics_records_500_when_call_next_raises(monkeypatch):
    """The middleware records a failed request before re-raising."""
    metrics = MagicMock()
    monkeypatch.setattr(flow_api, "REQUEST_METRICS", metrics)
    request = SimpleNamespace(
        method="GET",
        scope={"route": SimpleNamespace(path="/api/fundamentals/{symbol}")},
    )

    async def call_next(_request):
        raise RuntimeError("boom")

    with pytest.raises(RuntimeError, match="boom"):
        asyncio.run(flow_api.record_request_metrics(request, call_next))

    metrics.record.assert_called_once()
    method, route, status, _duration = metrics.record.call_args.args
    assert (method, route, status) == ("GET", "/api/fundamentals/{symbol}", 500)


@pytest.mark.parametrize(
    ("exc", "status", "detail"),
    [
        (
            json.JSONDecodeError("bad", "", 0),
            503,
            api_errors.MARKET_DATA_UNREADABLE,
        ),
        (TimeoutError("slow dependency"), 503, api_errors.SERVICE_UNAVAILABLE),
        (RuntimeError("boom"), 500, api_errors.INTERNAL_ERROR),
    ],
)
def test_unhandled_exception_handler_maps_failures(exc, status, detail, monkeypatch):
    """Unexpected failures keep their classified status without leaking text."""
    monkeypatch.setattr(flow_api.logger, "exception", lambda *args, **kwargs: None)

    response = asyncio.run(flow_api.unhandled_exception_handler(None, exc))

    assert response.status_code == status
    assert json.loads(response.body) == {"detail": detail}


def test_ml_price_history_reraises_market_data_error_without_stale():
    """A provider failure with no stale cache surfaces as MarketDataError."""
    with (
        patch("db.get_cached_data", return_value=None),
        patch("db_timescale.get_conn", side_effect=RuntimeError("db down")),
        patch("yfinance.Ticker", side_effect=YFRateLimitError()),
        patch("db.get_stale_cached_data", return_value=None),
        patch("flow_api.market_data_fallback.fetch_price_history", return_value=None),
        pytest.raises(flow_api.flow.MarketDataError),
    ):
        flow_api.get_ml_price_history_payload("AAPL")


def test_main_entrypoint_honors_host_and_port(monkeypatch):
    """Running the module as a script lets env vars choose the bind address."""
    import runpy
    import sys
    import types

    calls = []
    fake_uvicorn = types.ModuleType("uvicorn")
    fake_uvicorn.run = lambda app, host, port: calls.append((app, host, port))
    monkeypatch.setitem(sys.modules, "uvicorn", fake_uvicorn)
    monkeypatch.setenv("HOST", "0.0.0.0")
    monkeypatch.setenv("PORT", "9123")

    runpy.run_path(str(flow_api.__file__), run_name="__main__")

    assert len(calls) == 1
    app, host, port = calls[0]
    assert (host, port) == ("0.0.0.0", 9123)
    assert app.title == "OOBIR Stock Analysis API"
