"""Offline edge tests for routers/screener.py via the FastAPI TestClient.

These tests drive the real ``flow_api.app`` with every database, market data,
and network dependency mocked: valid undervalued and money-flow screens,
cache hits and misses, empty and null results, missing and invalid filters,
limit bounds, and the classified error responses (503 with Retry-After,
generic 500s without exception-text leaks). No network access is required.
"""

from __future__ import annotations

import json
import sqlite3
from unittest.mock import patch

import pytest
from fastapi import HTTPException
from fastapi.testclient import TestClient

import api_errors
import flow
import flow_api


@pytest.fixture
def client():
    """Return a TestClient for the assembled app (conftest injects the API key)."""
    return TestClient(flow_api.app)


SCREEN_TICKERS = ["AAPL", "MSFT", "NVDA"]

DAY_ROWS = [
    {"symbol": "AAA", "regularMarketPrice": 10.0, "moneyFlow": 1200.0},
    {"symbol": "BBB", "regularMarketPrice": 20.0, "moneyFlow": 800.0},
]

MONEY_FLOW_ROWS = [
    {"symbol": "CCC", "periodChange": 4.0, "moneyFlow": 500.0},
    {"symbol": "DDD", "periodChange": -2.0, "moneyFlow": 700.0},
]

# Rows for the tests that let the real ``flow.sort_money_flow_rows`` run:
# one big and one small gainer, one big loser, and rows the sorter must drop
# (zero and missing period change).
SORT_ROWS = [
    {"symbol": "GAIN_SMALL", "periodChange": 1.0, "moneyFlow": 300.0},
    {"symbol": "GAIN_BIG", "periodChange": 2.0, "moneyFlow": 900.0},
    {"symbol": "LOSS_BIG", "periodChange": -3.0, "moneyFlow": 800.0},
    {"symbol": "FLAT", "periodChange": 0.0, "moneyFlow": 700.0},
    {"symbol": "UNKNOWN", "periodChange": None, "moneyFlow": 600.0},
]


# ---------------------------------------------------------------------------
# Undervalued screen: valid requests and caching
# ---------------------------------------------------------------------------


def test_undervalued_screen_valid_request_returns_tickers_and_caches_them(client):
    with (
        patch("db.get_cached_data", return_value=None) as cached,
        patch("db.set_cached_data") as store,
        patch("flow.get_screen_undervalued_large_caps", return_value=SCREEN_TICKERS),
    ):
        response = client.get("/api/screen-undervalued")

    assert response.status_code == 200
    assert response.json() == SCREEN_TICKERS
    cached.assert_called_once_with("screen-undervalued", "ALL")
    store.assert_called_once_with("screen-undervalued", SCREEN_TICKERS, "ALL")


def test_undervalued_screen_cached_hit_skips_the_provider(client):
    with (
        patch("db.get_cached_data", return_value=SCREEN_TICKERS) as cached,
        patch("db.set_cached_data") as store,
        patch("flow.get_screen_undervalued_large_caps") as screen,
    ):
        response = client.get("/api/screen-undervalued")

    assert response.status_code == 200
    assert response.json() == SCREEN_TICKERS
    cached.assert_called_once_with("screen-undervalued", "ALL")
    screen.assert_not_called()
    store.assert_not_called()


def test_undervalued_screen_empty_provider_result_is_served_and_cached(client):
    with (
        patch("db.get_cached_data", return_value=None),
        patch("db.set_cached_data") as store,
        patch("flow.get_screen_undervalued_large_caps", return_value=[]),
    ):
        response = client.get("/api/screen-undervalued")

    assert response.status_code == 200
    assert response.json() == []
    store.assert_called_once_with("screen-undervalued", [], "ALL")


def test_undervalued_screen_null_provider_result_is_served_as_null(client):
    # The flow helper returns None when the provider screen fails without
    # being a throttling error; the route serves that as JSON null.
    with (
        patch("db.get_cached_data", return_value=None),
        patch("db.set_cached_data") as store,
        patch("flow.get_screen_undervalued_large_caps", return_value=None),
    ):
        response = client.get("/api/screen-undervalued")

    assert response.status_code == 200
    assert response.json() is None
    store.assert_called_once_with("screen-undervalued", None, "ALL")


# ---------------------------------------------------------------------------
# Undervalued screen: error responses
# ---------------------------------------------------------------------------


def test_undervalued_screen_market_data_failure_is_503_with_retry_after(client):
    with (
        patch("db.get_cached_data", return_value=None),
        patch("db.set_cached_data") as store,
        patch(
            "flow.get_screen_undervalued_large_caps",
            side_effect=flow.MarketDataError("provider down", retry_after=30),
        ),
    ):
        response = client.get("/api/screen-undervalued")

    assert response.status_code == 503
    assert response.json() == {"detail": "provider down"}
    assert response.headers["retry-after"] == "30"
    store.assert_not_called()


def test_undervalued_screen_market_data_failure_without_retry_after(client):
    with (
        patch("db.get_cached_data", return_value=None),
        patch("db.set_cached_data") as store,
        patch(
            "flow.get_screen_undervalued_large_caps",
            side_effect=flow.MarketDataError("provider down"),
        ),
    ):
        response = client.get("/api/screen-undervalued")

    assert response.status_code == 503
    assert response.json() == {"detail": "provider down"}
    assert "retry-after" not in response.headers
    store.assert_not_called()


def test_undervalued_screen_unexpected_error_is_a_generic_500(client):
    with (
        patch("db.get_cached_data", return_value=None),
        patch("db.set_cached_data") as store,
        patch(
            "flow.get_screen_undervalued_large_caps",
            side_effect=RuntimeError("secret internals must not leak"),
        ),
    ):
        response = client.get("/api/screen-undervalued")

    assert response.status_code == 500
    assert response.json() == {"detail": api_errors.INTERNAL_ERROR}
    assert "secret internals" not in response.text
    store.assert_not_called()


def test_undervalued_screen_unavailable_dependency_is_503(client):
    with (
        patch("db.get_cached_data", return_value=None),
        patch("db.set_cached_data") as store,
        patch(
            "flow.get_screen_undervalued_large_caps",
            side_effect=ConnectionError("refused at provider.internal:443"),
        ),
    ):
        response = client.get("/api/screen-undervalued")

    assert response.status_code == 503
    assert response.json() == {"detail": api_errors.SERVICE_UNAVAILABLE}
    assert "provider.internal" not in response.text
    store.assert_not_called()


def test_undervalued_screen_unreadable_payload_is_503(client):
    with (
        patch("db.get_cached_data", return_value=None),
        patch("db.set_cached_data") as store,
        patch(
            "flow.get_screen_undervalued_large_caps",
            side_effect=json.JSONDecodeError("bad screen", "doc", 0),
        ),
    ):
        response = client.get("/api/screen-undervalued")

    assert response.status_code == 503
    assert response.json() == {"detail": api_errors.MARKET_DATA_UNREADABLE}
    store.assert_not_called()


def test_undervalued_screen_http_exception_keeps_its_status_and_detail(client):
    with (
        patch("db.get_cached_data", return_value=None),
        patch("db.set_cached_data") as store,
        patch(
            "flow.get_screen_undervalued_large_caps",
            side_effect=HTTPException(status_code=422, detail="screen unavailable"),
        ),
    ):
        response = client.get("/api/screen-undervalued")

    assert response.status_code == 422
    assert response.json() == {"detail": "screen unavailable"}
    store.assert_not_called()


def test_undervalued_screen_wrong_method_is_405(client):
    with patch("flow.get_screen_undervalued_large_caps") as screen:
        response = client.post("/api/screen-undervalued")

    assert response.status_code == 405
    assert response.json() == {"detail": "Method Not Allowed"}
    screen.assert_not_called()


# ---------------------------------------------------------------------------
# Money flow: valid day requests and cache keys
# ---------------------------------------------------------------------------


def test_money_flow_missing_filters_use_day_in_defaults(client):
    with (
        patch("db.get_cached_data", return_value=None) as cached,
        patch("db.set_cached_data") as store,
        patch("flow.get_money_flow_stocks", return_value=DAY_ROWS) as stocks,
    ):
        response = client.get("/api/screener/money-flow")

    assert response.status_code == 200
    assert response.json() == DAY_ROWS
    cached.assert_called_once_with("money-flow", "day-in-25")
    stocks.assert_called_once_with("day", "in", 25)
    store.assert_called_once_with("money-flow", DAY_ROWS, "day-in-25")


def test_money_flow_day_cache_hit_skips_the_provider(client):
    with (
        patch("db.get_cached_data", return_value=DAY_ROWS) as cached,
        patch("db.set_cached_data") as store,
        patch("flow.get_money_flow_stocks") as stocks,
    ):
        response = client.get(
            "/api/screener/money-flow",
            params={"period": "day", "direction": "in", "limit": 25},
        )

    assert response.status_code == 200
    assert response.json() == DAY_ROWS
    cached.assert_called_once_with("money-flow", "day-in-25")
    stocks.assert_not_called()
    store.assert_not_called()


def test_money_flow_day_empty_result_is_served_and_cached(client):
    with (
        patch("db.get_cached_data", return_value=None),
        patch("db.set_cached_data") as store,
        patch("flow.get_money_flow_stocks", return_value=[]),
    ):
        response = client.get("/api/screener/money-flow", params={"period": "day"})

    assert response.status_code == 200
    assert response.json() == []
    store.assert_called_once_with("money-flow", [], "day-in-25")


def test_money_flow_period_and_direction_are_stripped_and_lowercased(client):
    with (
        patch("db.get_cached_data", return_value=None) as cached,
        patch("db.set_cached_data"),
        patch("flow.get_money_flow_stocks", return_value=DAY_ROWS) as stocks,
    ):
        response = client.get(
            "/api/screener/money-flow",
            params={"period": " DAY ", "direction": " OUT "},
        )

    assert response.status_code == 200
    assert response.json() == DAY_ROWS
    cached.assert_called_once_with("money-flow", "day-out-25")
    stocks.assert_called_once_with("day", "out", 25)


def test_money_flow_day_cache_key_includes_direction_and_limit(client):
    with (
        patch("db.get_cached_data", return_value=None) as cached,
        patch("db.set_cached_data") as store,
        patch("flow.get_money_flow_stocks", return_value=DAY_ROWS) as stocks,
    ):
        response = client.get(
            "/api/screener/money-flow",
            params={"period": "day", "direction": "out", "limit": 50},
        )

    assert response.status_code == 200
    cached.assert_called_once_with("money-flow", "day-out-50")
    stocks.assert_called_once_with("day", "out", 50)
    store.assert_called_once_with("money-flow", DAY_ROWS, "day-out-50")


# ---------------------------------------------------------------------------
# Money flow: non-day periods share one snapshot per period
# ---------------------------------------------------------------------------


def test_money_flow_week_cache_miss_fetches_rows_once_and_sorts(client):
    with (
        patch("db.get_cached_data", return_value=None) as cached,
        patch("db.set_cached_data") as store,
        patch("flow.get_money_flow_rows", return_value=MONEY_FLOW_ROWS) as rows,
        patch("flow.sort_money_flow_rows", return_value=MONEY_FLOW_ROWS[:1]) as sort,
    ):
        response = client.get(
            "/api/screener/money-flow",
            params={"period": "week", "direction": "in", "limit": 1},
        )

    assert response.status_code == 200
    assert response.json() == MONEY_FLOW_ROWS[:1]
    cached.assert_called_once_with("money-flow", "week")
    rows.assert_called_once_with("week")
    store.assert_called_once_with("money-flow", MONEY_FLOW_ROWS, "week")
    sort.assert_called_once_with(MONEY_FLOW_ROWS, "in", 1)


def test_money_flow_non_day_cache_hit_skips_the_fetch(client):
    with (
        patch("db.get_cached_data", return_value=MONEY_FLOW_ROWS) as cached,
        patch("db.set_cached_data") as store,
        patch("flow.get_money_flow_rows") as rows,
        patch("flow.sort_money_flow_rows", return_value=[]) as sort,
    ):
        response = client.get(
            "/api/screener/money-flow",
            params={"period": "month", "direction": "out", "limit": 10},
        )

    assert response.status_code == 200
    cached.assert_called_once_with("money-flow", "month")
    rows.assert_not_called()
    store.assert_not_called()
    sort.assert_called_once_with(MONEY_FLOW_ROWS, "out", 10)


def test_money_flow_non_day_null_rows_are_served_as_null(client):
    with (
        patch("db.get_cached_data", return_value=None),
        patch("db.set_cached_data") as store,
        patch("flow.get_money_flow_rows", return_value=None),
        patch("flow.sort_money_flow_rows") as sort,
    ):
        response = client.get("/api/screener/money-flow", params={"period": "year"})

    assert response.status_code == 200
    assert response.json() is None
    store.assert_called_once_with("money-flow", None, "year")
    sort.assert_not_called()


def test_money_flow_non_day_empty_rows_return_empty_list(client):
    with (
        patch("db.get_cached_data", return_value=None),
        patch("db.set_cached_data"),
        patch("flow.get_money_flow_rows", return_value=[]),
    ):
        response = client.get("/api/screener/money-flow", params={"period": "6month"})

    assert response.status_code == 200
    assert response.json() == []


def test_money_flow_real_sort_ranks_gainers_by_dollar_flow(client):
    # The real sort_money_flow_rows runs offline: gainers only, ranked by
    # absolute dollar flow, sliced by limit, flat/unknown rows dropped.
    with (
        patch("db.get_cached_data", return_value=None),
        patch("db.set_cached_data"),
        patch("flow.get_money_flow_rows", return_value=SORT_ROWS),
    ):
        response = client.get(
            "/api/screener/money-flow",
            params={"period": "week", "direction": "in", "limit": 2},
        )

    assert response.status_code == 200
    assert [row["symbol"] for row in response.json()] == ["GAIN_BIG", "GAIN_SMALL"]


def test_money_flow_real_sort_out_direction_excludes_gainers(client):
    with (
        patch("db.get_cached_data", return_value=None),
        patch("db.set_cached_data"),
        patch("flow.get_money_flow_rows", return_value=SORT_ROWS),
    ):
        response = client.get(
            "/api/screener/money-flow",
            params={"period": "week", "direction": "out", "limit": 25},
        )

    assert response.status_code == 200
    assert [row["symbol"] for row in response.json()] == ["LOSS_BIG"]


# ---------------------------------------------------------------------------
# Money flow: missing and invalid filters
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("period", ["decade", "days", "4mo", "", " "])
def test_money_flow_invalid_period_is_422_before_cache_or_provider(client, period):
    with (
        patch("db.get_cached_data") as cached,
        patch("flow_api._call_flow") as call_flow,
    ):
        response = client.get("/api/screener/money-flow", params={"period": period})

    assert response.status_code == 422
    assert response.json()["detail"] == (
        "period must be one of: day, week, month, 3month, 6month, year"
    )
    cached.assert_not_called()
    call_flow.assert_not_called()


@pytest.mark.parametrize("direction", ["sideways", "both", "", " "])
def test_money_flow_invalid_direction_is_422_before_cache_or_provider(
    client, direction
):
    with (
        patch("db.get_cached_data") as cached,
        patch("flow_api._call_flow") as call_flow,
    ):
        response = client.get(
            "/api/screener/money-flow",
            params={"period": "day", "direction": direction},
        )

    assert response.status_code == 422
    assert response.json()["detail"] == "direction must be 'in' or 'out'"
    cached.assert_not_called()
    call_flow.assert_not_called()


@pytest.mark.parametrize("limit", ["0", "-1", "101", "1000000", "abc", "1.5", ""])
def test_money_flow_invalid_limits_are_422_before_cache_or_provider(client, limit):
    with (
        patch("db.get_cached_data") as cached,
        patch("flow_api._call_flow") as call_flow,
    ):
        response = client.get(
            "/api/screener/money-flow",
            params={"period": "day", "direction": "in", "limit": limit},
        )

    assert response.status_code == 422
    assert response.json()["detail"][0]["loc"][-1] == "limit"
    cached.assert_not_called()
    call_flow.assert_not_called()


@pytest.mark.parametrize("limit", [1, 100])
def test_money_flow_boundary_limits_are_accepted_and_propagated(client, limit):
    with (
        patch("db.get_cached_data", return_value=None) as cached,
        patch("db.set_cached_data") as store,
        patch("flow.get_money_flow_stocks", return_value=DAY_ROWS) as stocks,
    ):
        response = client.get(
            "/api/screener/money-flow",
            params={"period": "day", "direction": "in", "limit": limit},
        )

    assert response.status_code == 200
    assert response.json() == DAY_ROWS
    cached.assert_called_once_with("money-flow", f"day-in-{limit}")
    stocks.assert_called_once_with("day", "in", limit)
    store.assert_called_once_with("money-flow", DAY_ROWS, f"day-in-{limit}")


# ---------------------------------------------------------------------------
# Money flow: error responses
# ---------------------------------------------------------------------------


def test_money_flow_market_data_failure_is_503_with_retry_after(client):
    with (
        patch("db.get_cached_data", return_value=None),
        patch("db.set_cached_data") as store,
        patch(
            "flow.get_money_flow_stocks",
            side_effect=flow.MarketDataError("provider throttled", retry_after=60),
        ),
    ):
        response = client.get("/api/screener/money-flow", params={"period": "day"})

    assert response.status_code == 503
    assert response.json() == {"detail": "provider throttled"}
    assert response.headers["retry-after"] == "60"
    store.assert_not_called()


def test_money_flow_non_day_market_data_failure_is_503(client):
    with (
        patch("db.get_cached_data", return_value=None),
        patch("db.set_cached_data") as store,
        patch(
            "flow.get_money_flow_rows",
            side_effect=flow.MarketDataError("provider down"),
        ),
    ):
        response = client.get("/api/screener/money-flow", params={"period": "week"})

    assert response.status_code == 503
    assert response.json() == {"detail": "provider down"}
    assert "retry-after" not in response.headers
    store.assert_not_called()


def test_money_flow_unexpected_error_is_a_generic_500(client):
    with (
        patch("db.get_cached_data", return_value=None),
        patch("db.set_cached_data") as store,
        patch(
            "flow.get_money_flow_stocks",
            side_effect=RuntimeError("secret internals must not leak"),
        ),
    ):
        response = client.get("/api/screener/money-flow", params={"period": "day"})

    assert response.status_code == 500
    assert response.json() == {"detail": api_errors.INTERNAL_ERROR}
    assert "secret internals" not in response.text
    store.assert_not_called()


def test_money_flow_unavailable_dependency_is_503(client):
    with (
        patch("db.get_cached_data", return_value=None),
        patch("db.set_cached_data") as store,
        patch(
            "flow.get_money_flow_stocks",
            side_effect=ConnectionError("refused at provider.internal:443"),
        ),
    ):
        response = client.get("/api/screener/money-flow", params={"period": "day"})

    assert response.status_code == 503
    assert response.json() == {"detail": api_errors.SERVICE_UNAVAILABLE}
    assert "provider.internal" not in response.text
    store.assert_not_called()


def test_money_flow_unreadable_payload_is_503(client):
    with (
        patch("db.get_cached_data", return_value=None),
        patch("db.set_cached_data") as store,
        patch(
            "flow.get_money_flow_stocks",
            side_effect=json.JSONDecodeError("bad flow", "doc", 0),
        ),
    ):
        response = client.get("/api/screener/money-flow", params={"period": "day"})

    assert response.status_code == 503
    assert response.json() == {"detail": api_errors.MARKET_DATA_UNREADABLE}
    store.assert_not_called()


def test_money_flow_cache_read_failure_is_503(client):
    with (
        patch(
            "db.get_cached_data",
            side_effect=sqlite3.OperationalError("disk I/O at cache.db"),
        ),
        patch("db.set_cached_data") as store,
        patch("flow.get_money_flow_stocks") as stocks,
    ):
        response = client.get("/api/screener/money-flow", params={"period": "day"})

    assert response.status_code == 503
    assert response.json() == {"detail": api_errors.SERVICE_UNAVAILABLE}
    assert "cache.db" not in response.text
    store.assert_not_called()
    stocks.assert_not_called()


def test_money_flow_cache_write_failure_is_503(client):
    with (
        patch("db.get_cached_data", return_value=None),
        patch(
            "db.set_cached_data",
            side_effect=sqlite3.OperationalError("disk I/O at cache.db"),
        ),
        patch("flow.get_money_flow_stocks", return_value=DAY_ROWS),
    ):
        response = client.get("/api/screener/money-flow", params={"period": "day"})

    assert response.status_code == 503
    assert response.json() == {"detail": api_errors.SERVICE_UNAVAILABLE}
    assert "cache.db" not in response.text


def test_money_flow_http_exception_keeps_its_status_and_detail(client):
    with (
        patch("db.get_cached_data", return_value=None),
        patch("db.set_cached_data") as store,
        patch(
            "flow.get_money_flow_stocks",
            side_effect=HTTPException(status_code=429, detail="provider busy"),
        ),
    ):
        response = client.get("/api/screener/money-flow", params={"period": "day"})

    assert response.status_code == 429
    assert response.json() == {"detail": "provider busy"}
    store.assert_not_called()


def test_money_flow_wrong_method_is_405(client):
    with patch("flow_api._call_flow") as call_flow:
        response = client.post("/api/screener/money-flow")

    assert response.status_code == 405
    assert response.json() == {"detail": "Method Not Allowed"}
    call_flow.assert_not_called()
