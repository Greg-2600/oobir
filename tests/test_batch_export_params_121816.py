"""Offline tests for hardened batch and export parameter validation.

Blank, malformed, and repeated symbol/format values return a classified
HTTP 400 from ``api_errors`` before any provider or cache lookup runs.
"""

from __future__ import annotations

from unittest.mock import patch

import pytest
from fastapi.testclient import TestClient

import api_errors
import flow_api


@pytest.fixture
def client():
    """Return a TestClient for the app with the test API key preconfigured."""
    return TestClient(flow_api.app)


BATCH_QUERY_ENDPOINTS = (
    ("/api/batch/fundamentals", "flow_api._batch_fundamentals_response"),
    ("/api/batch/price-history", "flow_api._batch_price_history_response"),
    ("/api/batch/calendar", "flow_api._batch_calendar_response"),
    ("/api/batch/predict", "flow_api._prefetch_ml_price_history"),
)


@pytest.mark.parametrize("endpoint,target", BATCH_QUERY_ENDPOINTS)
@pytest.mark.parametrize(
    "symbols",
    ["", "   ", ",,", "AAPL,,MSFT", "AAPL,", ",AAPL", "AAPL, ,MSFT"],
)
def test_batch_query_rejects_blank_symbol_values(client, endpoint, target, symbols):
    """Empty query values and blank list tokens are rejected with 400."""
    with patch(target) as handler:
        response = client.get(endpoint, params={"symbols": symbols})

    assert response.status_code == 400
    assert response.json() == {"detail": api_errors.INVALID_SYMBOL_DETAIL}
    handler.assert_not_called()


@pytest.mark.parametrize("endpoint,target", BATCH_QUERY_ENDPOINTS)
@pytest.mark.parametrize(
    "symbols",
    ["BAD_SYMBOL", "../etc/passwd", "AA PL", "AAPL;DROP", "AAPL,BAD_SYMBOL"],
)
def test_batch_query_rejects_malformed_symbols(client, endpoint, target, symbols):
    """Malformed query symbols are classified 400s, not ad hoc validation errors."""
    with patch(target) as handler:
        response = client.get(endpoint, params={"symbols": symbols})

    assert response.status_code == 400
    assert response.json() == {"detail": api_errors.INVALID_SYMBOL_DETAIL}
    handler.assert_not_called()


@pytest.mark.parametrize("endpoint,target", BATCH_QUERY_ENDPOINTS)
@pytest.mark.parametrize(
    "params",
    [
        [("symbols", "AAPL"), ("symbols", "MSFT")],
        [("symbols", "AAPL"), ("symbols", "AAPL")],
        [("symbols", "AAPL"), ("symbols", "")],
    ],
)
def test_batch_query_rejects_repeated_symbols(client, endpoint, target, params):
    """Repeated symbols query parameters are rejected instead of taking one."""
    with patch(target) as handler:
        response = client.get(endpoint, params=params)

    assert response.status_code == 400
    assert response.json() == {"detail": api_errors.REPEATED_QUERY_PARAMETER_DETAIL}
    handler.assert_not_called()


def test_batch_query_normalizes_valid_symbols(client):
    """Whitespace-padded lowercase symbols still reach the handler normalized."""
    with patch(
        "flow_api._batch_calendar_response", return_value={"AAPL": {}}
    ) as handler:
        response = client.get(
            "/api/batch/calendar", params={"symbols": " aapl , msft "}
        )

    assert response.status_code == 200
    handler.assert_called_once_with(["AAPL", "MSFT"])


POST_ENDPOINTS = ("/api/batch/fundamentals", "/api/batch/price-history")


@pytest.mark.parametrize("endpoint", POST_ENDPOINTS)
@pytest.mark.parametrize(
    "symbols",
    [
        ["AAPL", ""],
        ["AAPL", "   "],
        ["AAPL", "BAD_SYMBOL"],
        ["../etc/passwd"],
    ],
)
def test_batch_post_rejects_blank_or_malformed_symbols(client, endpoint, symbols):
    """Body symbol lists reject blank and malformed entries with classified 400."""
    with patch("flow_api.db.get_cached_data") as get_cached:
        response = client.post(endpoint, json=symbols)

    assert response.status_code == 400
    assert response.json() == {"detail": api_errors.INVALID_SYMBOL_DETAIL}
    get_cached.assert_not_called()


EXPORT_CASES = (
    ("/api/export/fundamentals/AAPL", "flow_api.get_fundamentals_payload"),
    ("/api/export/price-history/AAPL", "flow_api.get_price_history_payload"),
)


@pytest.mark.parametrize("path,target", EXPORT_CASES)
@pytest.mark.parametrize("format_value", ["", "   ", "xml", "csv,json", "CSV"])
def test_export_rejects_blank_or_malformed_format(client, path, target, format_value):
    """Blank and malformed export formats return the classified 400."""
    with patch(target) as loader:
        response = client.get(path, params={"format": format_value})

    assert response.status_code == 400
    assert response.json() == {"detail": api_errors.INVALID_FORMAT_DETAIL}
    loader.assert_not_called()


@pytest.mark.parametrize("path,target", EXPORT_CASES)
@pytest.mark.parametrize(
    "params",
    [
        [("format", "csv"), ("format", "json")],
        [("format", "csv"), ("format", "csv")],
        [("format", "json"), ("format", "")],
    ],
)
def test_export_rejects_repeated_format(client, path, target, params):
    """Repeated format query parameters are rejected instead of taking one."""
    with patch(target) as loader:
        response = client.get(path, params=params)

    assert response.status_code == 400
    assert response.json() == {"detail": api_errors.REPEATED_QUERY_PARAMETER_DETAIL}
    loader.assert_not_called()


@pytest.mark.parametrize("path,target", EXPORT_CASES)
@pytest.mark.parametrize("suffix", ["BAD_SYMBOL", "%20", "AA%20PL"])
def test_export_rejects_malformed_or_blank_symbol(client, path, target, suffix):
    """Blank and malformed path symbols return the classified symbol 400."""
    malformed_path = path.rsplit("/", 1)[0] + "/" + suffix
    with patch(target) as loader:
        response = client.get(malformed_path)

    assert response.status_code == 400
    assert response.json() == {"detail": api_errors.INVALID_SYMBOL_DETAIL}
    loader.assert_not_called()


@pytest.mark.parametrize(
    "path,target,payload",
    [
        (
            "/api/export/fundamentals/%20aapl%20",
            "flow_api.get_fundamentals_payload",
            {"symbol": "AAPL"},
        ),
        (
            "/api/export/price-history/%20aapl%20",
            "flow_api.get_price_history_payload",
            {"data": [{"Date": "2026-01-01", "Close": 1.0}]},
        ),
    ],
)
def test_export_normalizes_padded_symbol(client, path, target, payload):
    """Whitespace-padded export symbols are normalized before provider lookup."""
    with patch(target, return_value=payload) as loader:
        response = client.get(path, params={"format": "json"})

    assert response.status_code == 200
    loader.assert_called_once_with("AAPL")


def test_query_parser_helpers_reject_missing_values():
    """Missing symbols and blank formats are 400; omitted format defaults."""
    with pytest.raises(api_errors.HTTPException) as symbol_info:
        api_errors.parse_symbol_query([])
    assert symbol_info.value.status_code == 400
    assert symbol_info.value.detail == api_errors.INVALID_SYMBOL_DETAIL

    assert api_errors.parse_format_query([]) == "csv"
    with pytest.raises(api_errors.HTTPException) as format_info:
        api_errors.require_format("")
    assert format_info.value.status_code == 400
    assert format_info.value.detail == api_errors.INVALID_FORMAT_DETAIL
