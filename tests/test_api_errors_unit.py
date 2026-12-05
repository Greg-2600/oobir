"""Offline unit tests for the pure helpers in :mod:`api_errors`.

These exercise classification branches directly, without spinning up the
FastAPI app or contacting any market-data provider.
"""

import json
import sqlite3

import psycopg2
import pytest
import requests
from fastapi import HTTPException

import api_errors
import flow


class TestSymbolHelpers:
    def test_non_string_symbols_are_invalid(self):
        for value in (None, 123, 1.5, b"AAPL", ["AAPL"], {"symbol": "AAPL"}):
            assert api_errors.is_valid_symbol(value) is False

    def test_symbols_are_stripped_and_uppercased(self):
        assert api_errors.is_valid_symbol("  brk.b  ") is True
        assert api_errors.require_symbol("  brk.b  ") == "BRK.B"

    def test_invalid_symbols_raise_400(self):
        with pytest.raises(HTTPException) as info:
            api_errors.require_symbol("BAD_SYMBOL")
        assert info.value.status_code == 400
        assert info.value.detail == api_errors.INVALID_SYMBOL_DETAIL

    def test_symbol_lists_ignore_empty_input_and_blank_tokens(self):
        assert api_errors.require_symbol_list("") is None
        assert api_errors.require_symbol_list("   ") is None
        assert api_errors.require_symbol_list(None) is None
        assert api_errors.require_symbol_list("AAPL, ,MSFT") is None

    def test_symbol_lists_reject_the_first_bad_token(self):
        with pytest.raises(HTTPException) as info:
            api_errors.require_symbol_list("AAPL, BAD_SYMBOL,MSFT")
        assert info.value.status_code == 400
        assert info.value.detail == api_errors.INVALID_SYMBOL_DETAIL


class TestIsUnavailable:
    @pytest.mark.parametrize(
        "exc",
        [
            sqlite3.OperationalError("database is locked"),
            TimeoutError("slow"),
            ConnectionError("reset"),
            requests.exceptions.ConnectionError("no route"),
            requests.exceptions.Timeout("timed out"),
            psycopg2.OperationalError("refused"),
            psycopg2.InterfaceError("closed"),
        ],
    )
    def test_dependency_failures_are_unavailable(self, exc):
        assert api_errors.is_unavailable(exc) is True

    @pytest.mark.parametrize(
        "exc",
        [ValueError("bad value"), RuntimeError("bug"), KeyError("missing")],
    )
    def test_ordinary_errors_are_not_unavailable(self, exc):
        assert api_errors.is_unavailable(exc) is False


class TestClientMessage:
    def test_market_data_errors_keep_their_client_safe_message(self):
        exc = flow.MarketDataError("provider down", retry_after=30)
        assert api_errors.client_message(exc) == "provider down"

    def test_unreadable_json_has_a_stable_message(self):
        exc = json.JSONDecodeError("bad payload", "{not-json", 0)
        assert api_errors.client_message(exc) == api_errors.MARKET_DATA_UNREADABLE

    def test_http_exception_string_details_are_passed_through(self):
        exc = HTTPException(status_code=429, detail="Please slow down")
        assert api_errors.client_message(exc) == "Please slow down"

    def test_http_exception_non_string_details_stay_generic(self):
        exc = HTTPException(status_code=400, detail={"symbol": "AAPL"})
        assert api_errors.client_message(exc) == api_errors.INTERNAL_ERROR

    def test_unavailable_dependencies_hide_the_exception_text(self):
        exc = sqlite3.OperationalError("secret-host is down")
        assert api_errors.client_message(exc) == api_errors.SERVICE_UNAVAILABLE

    def test_unexpected_errors_use_the_generic_message(self):
        assert api_errors.client_message(RuntimeError("secret")) == (
            api_errors.INTERNAL_ERROR
        )


class TestRaiseForUnexpected:
    def test_http_exceptions_are_re_raised_unchanged(self):
        exc = HTTPException(status_code=418, detail="teapot")
        with pytest.raises(HTTPException) as info:
            api_errors.raise_for_unexpected(exc)
        assert info.value is exc

    def test_market_data_errors_are_re_raised_unchanged(self):
        exc = flow.MarketDataError("provider down")
        with pytest.raises(flow.MarketDataError) as info:
            api_errors.raise_for_unexpected(exc)
        assert info.value is exc

    def test_json_errors_become_503(self):
        cause = json.JSONDecodeError("bad payload", "{not-json", 0)
        with pytest.raises(HTTPException) as info:
            api_errors.raise_for_unexpected(cause)
        assert info.value.status_code == 503
        assert info.value.detail == api_errors.MARKET_DATA_UNREADABLE
        assert info.value.__cause__ is cause

    def test_unavailable_dependencies_become_503(self):
        cause = requests.exceptions.ConnectionError("secret-host")
        with pytest.raises(HTTPException) as info:
            api_errors.raise_for_unexpected(cause)
        assert info.value.status_code == 503
        assert info.value.detail == api_errors.SERVICE_UNAVAILABLE
        assert info.value.__cause__ is cause

    def test_unexpected_errors_become_generic_500(self):
        cause = RuntimeError("secret internals")
        with pytest.raises(HTTPException) as info:
            api_errors.raise_for_unexpected(cause)
        assert info.value.status_code == 500
        assert info.value.detail == api_errors.INTERNAL_ERROR
        assert info.value.__cause__ is cause
