"""Unit tests for api_errors.py covering helpers and edge cases."""

from __future__ import annotations

import json
import sqlite3
import unittest

from fastapi import HTTPException

import api_errors
import flow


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


if __name__ == "__main__":
    unittest.main()
