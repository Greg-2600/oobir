"""Regression tests for closing yfinance's thread-local SQLite caches."""

import sys
from unittest.mock import patch

import pytest

import flow
import flow_api


@pytest.fixture
def open_cookie_cache(tmp_path):
    """Open yfinance's cookie database and yield the peewee database object."""
    from yfinance import cache as yf_cache

    managers = ("_CookieDBManager", "_CookieCacheManager")
    if not all(hasattr(yf_cache, name) for name in managers):
        pytest.skip("yfinance cache internals changed")

    old_location = yf_cache._CookieDBManager.get_location()
    yf_cache._CookieDBManager.set_location(str(tmp_path))
    yf_cache._CookieCacheManager._Cookie_cache = None
    try:
        # Reading a missing strategy opens the SQLite connection on this thread.
        yf_cache.get_cookie_cache().lookup("missing")
        database = yf_cache._CookieDBManager._db
        assert database is not None
        yield database
    finally:
        yf_cache._CookieDBManager.close_db()
        yf_cache._CookieDBManager.set_location(old_location)
        yf_cache._CookieCacheManager._Cookie_cache = None


def test_close_yfinance_sqlite_caches_without_imported_cache_module():
    """No cache module means there is nothing to close."""
    with patch.dict(sys.modules, {"yfinance.cache": None}):
        assert flow.close_yfinance_sqlite_caches() is None


def test_call_flow_closes_yfinance_sqlite_cache(open_cookie_cache):
    """A successful provider call must not leave yfinance's cache open."""
    database = open_cookie_cache
    assert not database.is_closed()

    with patch("flow.get_screen_undervalued_large_caps", return_value=["AAPL"]):
        result = flow_api._call_flow(flow.get_screen_undervalued_large_caps)

    assert result == ["AAPL"]
    assert database.is_closed()


def test_call_flow_closes_yfinance_sqlite_cache_on_error(open_cookie_cache):
    """A failed provider call must still close yfinance's cache connection."""
    database = open_cookie_cache
    assert not database.is_closed()

    with (
        patch(
            "flow.get_screen_undervalued_large_caps",
            side_effect=RuntimeError("provider failed"),
        ),
        pytest.raises(RuntimeError, match="provider failed"),
    ):
        flow_api._call_flow(flow.get_screen_undervalued_large_caps)

    assert database.is_closed()
