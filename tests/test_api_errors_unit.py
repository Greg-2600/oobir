"""Unit tests for api_errors.py covering helpers and edge cases."""

from __future__ import annotations

import asyncio
import http
import json
import sqlite3
import unittest
from unittest.mock import patch

from fastapi import HTTPException
from starlette.exceptions import HTTPException as StarletteHTTPException

import api_errors
import flow
import flow_api


class TestApiErrorsUnit(unittest.TestCase):
    """Test all helper functions and edge cases in api_errors.py directly."""

    def test_is_valid_symbol(self):
        self.assertTrue(api_errors.is_valid_symbol("AAPL"))
        self.assertTrue(api_errors.is_valid_symbol("  msft "))
        self.assertTrue(api_errors.is_valid_symbol("BRK.B"))
        self.assertTrue(api_errors.is_valid_symbol("BTC-USD"))
        self.assertTrue(api_errors.is_valid_symbol("^GSPC"))
        self.assertFalse(api_errors.is_valid_symbol(123))
        self.assertFalse(api_errors.is_valid_symbol(""))
        self.assertFalse(api_errors.is_valid_symbol("INVALID_SYMBOL_TOO_LONG"))
        self.assertFalse(api_errors.is_valid_symbol("AAPL;DROP"))

    def test_require_symbol(self):
        self.assertEqual(api_errors.require_symbol(" aapl "), "AAPL")
        with self.assertRaises(HTTPException) as ctx:
            api_errors.require_symbol("invalid symbol")
        self.assertEqual(ctx.exception.status_code, 400)
        self.assertEqual(ctx.exception.detail, api_errors.INVALID_SYMBOL_DETAIL)

    def test_normalize_endpoint(self):
        self.assertEqual(api_errors.normalize_endpoint("  CACHE-STATS "), "cache-stats")
        with self.assertRaises(HTTPException) as ctx:
            api_errors.normalize_endpoint("invalid/endpoint!")
        self.assertEqual(ctx.exception.status_code, 400)
        self.assertEqual(ctx.exception.detail, api_errors.INVALID_ENDPOINT_DETAIL)

    def test_require_format(self):
        self.assertEqual(api_errors.require_format("csv"), "csv")
        self.assertEqual(api_errors.require_format("json"), "json")
        with self.assertRaises(HTTPException) as ctx:
            api_errors.require_format("xml")
        self.assertEqual(ctx.exception.status_code, 400)
        self.assertEqual(ctx.exception.detail, api_errors.INVALID_FORMAT_DETAIL)

    def test_parse_symbol_query(self):
        self.assertEqual(api_errors.parse_symbol_query(["AAPL,msft"]), ["AAPL", "MSFT"])

        # Repeated parameter
        with self.assertRaises(HTTPException) as ctx:
            api_errors.parse_symbol_query(["AAPL", "MSFT"])
        self.assertEqual(ctx.exception.status_code, 400)
        self.assertEqual(
            ctx.exception.detail, api_errors.REPEATED_QUERY_PARAMETER_DETAIL
        )

        # Missing or blank values
        for bad in ([], [""], ["   "], [","]):
            with self.subTest(bad=bad):
                with self.assertRaises(HTTPException) as ctx:
                    api_errors.parse_symbol_query(bad)
                self.assertEqual(ctx.exception.status_code, 400)
                self.assertEqual(ctx.exception.detail, api_errors.INVALID_SYMBOL_DETAIL)

        # Malformed symbol inside list
        with self.assertRaises(HTTPException) as ctx:
            api_errors.parse_symbol_query(["AAPL,BAD SYMBOL"])
        self.assertEqual(ctx.exception.status_code, 400)
        self.assertEqual(ctx.exception.detail, api_errors.INVALID_SYMBOL_DETAIL)

    def test_parse_format_query(self):
        self.assertEqual(api_errors.parse_format_query([]), "csv")
        self.assertEqual(api_errors.parse_format_query(["json"]), "json")

        # Repeated format query parameter
        with self.assertRaises(HTTPException) as ctx:
            api_errors.parse_format_query(["csv", "json"])
        self.assertEqual(ctx.exception.status_code, 400)
        self.assertEqual(
            ctx.exception.detail, api_errors.REPEATED_QUERY_PARAMETER_DETAIL
        )

    def test_require_symbol_list(self):
        # None/blank/non-string returns quietly
        api_errors.require_symbol_list("")
        api_errors.require_symbol_list("   ")
        api_errors.require_symbol_list(None)  # type: ignore

        # Valid list
        api_errors.require_symbol_list("AAPL, MSFT")

        # Invalid symbol in list
        with self.assertRaises(HTTPException) as ctx:
            api_errors.require_symbol_list("AAPL, bad symbol")
        self.assertEqual(ctx.exception.status_code, 400)
        self.assertEqual(ctx.exception.detail, api_errors.INVALID_SYMBOL_DETAIL)

    def test_is_unavailable(self):
        self.assertTrue(
            api_errors.is_unavailable(sqlite3.OperationalError("db locked"))
        )
        self.assertTrue(api_errors.is_unavailable(TimeoutError("timeout")))
        self.assertTrue(api_errors.is_unavailable(ConnectionError("connection error")))

        # Requests exceptions
        import requests.exceptions

        self.assertTrue(
            api_errors.is_unavailable(requests.exceptions.ConnectionError("refused"))
        )
        self.assertTrue(
            api_errors.is_unavailable(requests.exceptions.Timeout("timed out"))
        )

        # Psycopg2 exceptions if available
        try:
            import psycopg2

            self.assertTrue(
                api_errors.is_unavailable(psycopg2.OperationalError("postgres down"))
            )
            self.assertTrue(
                api_errors.is_unavailable(psycopg2.InterfaceError("interface error"))
            )
        except ImportError:
            pass

        # Other unexpected exceptions
        self.assertFalse(api_errors.is_unavailable(ValueError("unexpected")))

    def test_client_message(self):
        # MarketDataError
        err = flow.MarketDataError("market error detail")
        self.assertEqual(api_errors.client_message(err), "market error detail")

        # JSONDecodeError
        json_err = json.JSONDecodeError("msg", "doc", 0)
        self.assertEqual(
            api_errors.client_message(json_err), api_errors.MARKET_DATA_UNREADABLE
        )

        # HTTPException with string detail
        http_exc = HTTPException(status_code=400, detail="Custom bad request")
        self.assertEqual(api_errors.client_message(http_exc), "Custom bad request")

        # HTTPException with non-string detail (edge case: detail is a dict or list)
        http_exc_complex = HTTPException(
            status_code=422, detail={"loc": ["body"], "msg": "field required"}
        )
        self.assertEqual(
            api_errors.client_message(http_exc_complex), api_errors.INTERNAL_ERROR
        )

        # Unavailable dependency
        self.assertEqual(
            api_errors.client_message(TimeoutError("slow")),
            api_errors.SERVICE_UNAVAILABLE,
        )

        # Generic unexpected exception
        self.assertEqual(
            api_errors.client_message(RuntimeError("secret")), api_errors.INTERNAL_ERROR
        )

    def test_raise_for_unexpected(self):
        # HTTPException passes through
        http_exc = HTTPException(status_code=400, detail="bad")
        with self.assertRaises(HTTPException) as ctx:
            api_errors.raise_for_unexpected(http_exc)
        self.assertEqual(ctx.exception, http_exc)

        # MarketDataError passes through
        market_err = flow.MarketDataError("market down")
        with self.assertRaises(flow.MarketDataError) as market_ctx:
            api_errors.raise_for_unexpected(market_err)
        self.assertEqual(market_ctx.exception, market_err)

        # JSONDecodeError becomes 503 MARKET_DATA_UNREADABLE
        json_err = json.JSONDecodeError("msg", "doc", 0)
        with self.assertRaises(HTTPException) as ctx:
            api_errors.raise_for_unexpected(json_err)
        self.assertEqual(ctx.exception.status_code, 503)
        self.assertEqual(ctx.exception.detail, api_errors.MARKET_DATA_UNREADABLE)

        # Unavailable becomes 503 SERVICE_UNAVAILABLE
        with self.assertRaises(HTTPException) as ctx:
            api_errors.raise_for_unexpected(TimeoutError("timeout"))
        self.assertEqual(ctx.exception.status_code, 503)
        self.assertEqual(ctx.exception.detail, api_errors.SERVICE_UNAVAILABLE)

        # Generic exception becomes 500 INTERNAL_ERROR without leaking text
        with self.assertRaises(HTTPException) as ctx:
            api_errors.raise_for_unexpected(RuntimeError("secret database password"))
        self.assertEqual(ctx.exception.status_code, 500)
        self.assertEqual(ctx.exception.detail, api_errors.INTERNAL_ERROR)
        self.assertNotIn("secret database password", str(ctx.exception))


class TestErrorFormattingEdgeCases(unittest.TestCase):
    """Error-formatting edge cases: empty or whitespace details, nested
    validation payloads, unexpected-exception fallbacks, and status-code
    preservation. Everything here is offline; no server or network is used.
    """

    # --- api_errors.client_message ---

    def test_client_message_empty_and_whitespace_details_pass_through(self):
        """String details are returned verbatim, even when empty or blank."""
        self.assertEqual(
            api_errors.client_message(HTTPException(status_code=400, detail="")), ""
        )
        self.assertEqual(
            api_errors.client_message(HTTPException(status_code=400, detail="   ")),
            "   ",
        )
        self.assertEqual(api_errors.client_message(flow.MarketDataError("")), "")

    def test_client_message_nested_validation_payload_is_internal_error(self):
        """Non-string validation details never reach the client verbatim."""
        nested = [
            {"loc": ["body", "symbols"], "msg": "Field required", "type": "missing"},
            {
                "loc": ["query", "format"],
                "msg": "Input should be 'csv' or 'json'",
                "type": "literal_error",
                "input": "xml",
            },
        ]
        details = (
            nested,
            {"error": {"cause": {"detail": {"message": "secret internals"}}}},
        )
        for detail in details:
            with self.subTest(detail_type=type(detail).__name__):
                exc = HTTPException(status_code=422, detail=detail)
                self.assertEqual(
                    api_errors.client_message(exc), api_errors.INTERNAL_ERROR
                )

    def test_client_message_missing_detail_falls_back_to_status_phrase(self):
        """A detail-less HTTPException carries the standard status phrase."""
        exc = HTTPException(status_code=422)
        self.assertEqual(exc.detail, http.HTTPStatus(422).phrase)
        self.assertEqual(api_errors.client_message(exc), http.HTTPStatus(422).phrase)

    def test_client_message_unexpected_exceptions_do_not_leak_text(self):
        """Unexpected exception types fall back to the generic message."""
        for exc in (
            ValueError("secret value"),
            KeyError("secret key"),
            OSError("secret io failure"),
        ):
            with self.subTest(exc=type(exc).__name__):
                message = api_errors.client_message(exc)
                self.assertEqual(message, api_errors.INTERNAL_ERROR)
                self.assertNotIn("secret", message)

    # --- api_errors.raise_for_unexpected ---

    def test_raise_for_unexpected_preserves_status_and_nested_detail(self):
        """HTTPExceptions keep their status, headers, and structured detail."""
        nested = [{"loc": ["body"], "msg": "field required", "type": "missing"}]
        exc = HTTPException(
            status_code=422, detail=nested, headers={"X-Request-Id": "req-1"}
        )
        with self.assertRaises(HTTPException) as ctx:
            api_errors.raise_for_unexpected(exc)
        self.assertIs(ctx.exception, exc)
        self.assertEqual(ctx.exception.status_code, 422)
        self.assertEqual(ctx.exception.detail, nested)
        self.assertEqual(ctx.exception.headers, {"X-Request-Id": "req-1"})

    def test_raise_for_unexpected_fallback_hides_text_and_chains_cause(self):
        """Unexpected failures become a generic 500 with the cause chained."""
        with self.assertRaises(HTTPException) as ctx:
            api_errors.raise_for_unexpected(ValueError("secret internals"))
        self.assertEqual(ctx.exception.status_code, 500)
        self.assertEqual(ctx.exception.detail, api_errors.INTERNAL_ERROR)
        self.assertNotIn("secret internals", str(ctx.exception))
        self.assertIsInstance(ctx.exception.__cause__, ValueError)

    # --- flow_api.http_exception_handler ---

    def test_http_exception_handler_keeps_empty_and_whitespace_details(self):
        """4xx details are passed through unchanged, including blank ones."""
        for detail in ("", "   "):
            with self.subTest(detail=detail):
                exc = StarletteHTTPException(status_code=400, detail=detail)
                response = asyncio.run(flow_api.http_exception_handler(None, exc))
                self.assertEqual(response.status_code, 400)
                self.assertEqual(json.loads(response.body), {"detail": detail})

    def test_http_exception_handler_preserves_nested_validation_payload(self):
        """Structured validation error lists are returned intact on 422."""
        nested = [
            {"loc": ["body", "symbols"], "msg": "Field required", "type": "missing"},
        ]
        exc = StarletteHTTPException(status_code=422, detail=nested)
        response = asyncio.run(flow_api.http_exception_handler(None, exc))
        self.assertEqual(response.status_code, 422)
        self.assertEqual(json.loads(response.body), {"detail": nested})

    def test_http_exception_handler_preserves_status_and_headers(self):
        """Non-500 statuses and any exception headers survive formatting."""
        cases = (
            (401, {"WWW-Authenticate": "Bearer"}),
            (429, {"Retry-After": "30"}),
            (404, None),
        )
        for status, headers in cases:
            with self.subTest(status=status):
                exc = StarletteHTTPException(
                    status_code=status, detail="nope", headers=headers
                )
                response = asyncio.run(flow_api.http_exception_handler(None, exc))
                self.assertEqual(response.status_code, status)
                self.assertEqual(json.loads(response.body), {"detail": "nope"})
                if headers:
                    for name, value in headers.items():
                        self.assertEqual(response.headers[name], value)

    def test_http_exception_handler_replaces_any_500_detail(self):
        """A bare 500 never carries exception text, even for blank details."""
        for detail in ("secret database password", "", "   "):
            with self.subTest(detail=detail):
                exc = StarletteHTTPException(status_code=500, detail=detail)
                with patch.object(flow_api.logger, "error"):
                    response = asyncio.run(flow_api.http_exception_handler(None, exc))
                self.assertEqual(response.status_code, 500)
                self.assertEqual(
                    json.loads(response.body), {"detail": "Internal server error"}
                )


if __name__ == "__main__":
    unittest.main()
