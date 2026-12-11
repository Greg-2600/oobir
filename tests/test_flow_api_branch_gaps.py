"""Offline branch coverage for ``flow_api`` helper and prefetch paths.

The line-level suite is complete, but a few deterministic branches were still
unexercised: non-numeric numpy scalars, route-template fallbacks, empty related
ticker rows, one-sided portfolio prefetches, undefined correlations, and the
yfinance fallback when the ML history query returns no rows. Each test uses
fakes, so nothing here touches the network or a real database.
"""

from __future__ import annotations

import json
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

import numpy as np
import pytest

import flow_api


@pytest.mark.parametrize("value", [np.str_("AAPL"), np.bool_(True)])
def test_serialize_value_returns_non_numeric_numpy_scalars_unchanged(value):
    """Numpy scalars that are not floats or integers fall through unchanged."""
    assert flow_api.serialize_value(value) == value


def test_route_template_skips_candidates_without_a_string_path(monkeypatch):
    """A matched route with a non-string path cannot be used as a template."""
    candidates = [
        SimpleNamespace(
            path=42,
            matches=lambda _scope: (flow_api.Match.FULL, None),
        ),
        SimpleNamespace(
            path="/api/related/{symbol}",
            matches=lambda _scope: (flow_api.Match.FULL, None),
        ),
    ]
    request = SimpleNamespace(scope={}, app=SimpleNamespace(routes=[]))
    monkeypatch.setattr(
        flow_api,
        "_iter_registered_routes",
        lambda _routes: iter(candidates),
    )

    assert flow_api._route_template(request) == "/api/related/{symbol}"


@patch("flow_api.db.set_cached_data")
@patch("flow_api.db.get_cached_data", return_value=None)
@patch("flow_api.db_timescale.fetch_related_fundamentals")
@patch("flow_api.db_timescale.get_conn")
def test_related_stocks_skips_rows_without_a_ticker(
    _mock_conn, mock_related, _mock_get, _mock_set
):
    """Rows without a ticker are ignored instead of becoming empty keys."""
    mock_related.return_value = [
        {"ticker": "", "raw_info": {"symbol": "BROKEN"}},
        {
            "ticker": "OK",
            "raw_info": {
                "symbol": "OK",
                "shortName": "OK Corp",
                "currentPrice": 101.0,
                "previousClose": 100.0,
                "volume": 2000,
            },
        },
    ]

    result = flow_api.get_related_stocks_payload("AAPL", 3, "")

    assert [row["ticker"] for row in result["related"]] == ["OK"]


def test_prefetch_price_history_only_when_fundamentals_are_warm():
    """A cached-fundamentals portfolio only prefetches the missing histories."""
    conn = MagicMock()
    stored = {}

    def get_cached(endpoint, _symbol):
        return {"cached": True} if endpoint == "fundamentals" else None

    def set_cached(endpoint, data, symbol):
        stored[(endpoint, symbol)] = data

    with (
        patch("flow_api.db_timescale.is_configured", return_value=True),
        patch("flow_api.db_timescale.get_conn", return_value=conn),
        patch(
            "flow_api.db_timescale.fetch_latest_fundamentals_bulk"
        ) as bulk_fundamentals,
        patch(
            "flow_api.db_timescale.fetch_price_history_bulk",
            return_value={"MSFT": [{"Close": 200.0}]},
        ) as bulk_prices,
        patch("flow_api.db.get_cached_data", side_effect=get_cached),
        patch("flow_api.db.set_cached_data", side_effect=set_cached),
    ):
        flow_api._prefetch_portfolio_market_data(["MSFT"])

    bulk_fundamentals.assert_not_called()
    bulk_prices.assert_called_once_with(
        conn, ["MSFT"], limit=flow_api.PRICE_HISTORY_WINDOW
    )
    assert ("price-history", "MSFT") in stored
    assert not any(endpoint == "fundamentals" for endpoint, _ in stored)
    conn.close.assert_called_once()


def test_prefetch_fundamentals_only_when_price_history_is_warm():
    """A cached-history portfolio only prefetches missing fundamentals."""
    conn = MagicMock()
    stored = {}

    def get_cached(endpoint, _symbol):
        return None if endpoint == "fundamentals" else {"cached": True}

    def set_cached(endpoint, data, symbol):
        stored[(endpoint, symbol)] = data

    with (
        patch("flow_api.db_timescale.is_configured", return_value=True),
        patch("flow_api.db_timescale.get_conn", return_value=conn),
        patch(
            "flow_api.db_timescale.fetch_latest_fundamentals_bulk",
            return_value={"MSFT": {"ticker": "MSFT", "raw_info": {}}},
        ) as bulk_fundamentals,
        patch("flow_api.db_timescale.fetch_price_history_bulk") as bulk_prices,
        patch("flow_api.db.get_cached_data", side_effect=get_cached),
        patch("flow_api.db.set_cached_data", side_effect=set_cached),
    ):
        flow_api._prefetch_portfolio_market_data(["MSFT"])

    bulk_fundamentals.assert_called_once_with(conn, ["MSFT"])
    bulk_prices.assert_not_called()
    assert ("fundamentals", "MSFT") in stored
    assert not any(endpoint == "price-history" for endpoint, _ in stored)
    conn.close.assert_called_once()


def test_decision_engine_ignores_an_undefined_correlation():
    """A NaN correlation must not create a portfolio penalty."""
    closes = [100.0 + idx for idx in range(60)]

    with (
        patch(
            "flow_api.get_fundamentals_payload",
            return_value={"sector": "Technology", "trailingPE": 20.0},
        ),
        patch(
            "flow_api.get_price_history_payload",
            return_value={"data": [{"Close": value} for value in closes]},
        ),
        patch("flow_api._prefetch_portfolio_market_data"),
        patch("flow_api.db.get_cached_data", return_value=None),
        patch("flow_api.db.set_cached_data"),
        patch("flow_api._pearson_correlation", return_value=float("nan")),
    ):
        result = flow_api.get_decision_engine_payload("AAPL", ["MSFT"])

    assert result["portfolio_adjustments"]["correlation_penalty"] == 0.0


def test_ml_price_history_falls_back_to_yfinance_when_db_has_no_rows():
    """An empty TimescaleDB result still allows the yfinance fallback."""
    table = {"data": [{"Date": "2024-01-02", "Close": 185.0}]}
    history = MagicMock()
    history.to_json.return_value = json.dumps(table)
    ticker = MagicMock()
    ticker.history.return_value = history

    with (
        patch("flow_api.db.get_cached_data", return_value=None),
        patch("flow_api.db_timescale.get_conn", return_value=MagicMock()),
        patch("flow_api.db_timescale.fetch_price_history", return_value=[]),
        patch("yfinance.Ticker", return_value=ticker) as ticker_cls,
        patch("flow_api.db.set_cached_data") as set_cached,
    ):
        payload = flow_api.get_ml_price_history_payload("AAPL")

    assert payload == table
    ticker_cls.assert_called_once_with("AAPL")
    ticker.history.assert_called_once_with(period="5y")
    set_cached.assert_called_once_with("ml-price-history", table, "AAPL")
