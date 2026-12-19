"""Snapshot the FastAPI route table so router extraction stays behaviour-free."""

import json
from pathlib import Path

import flow_api

SNAPSHOT_PATH = Path(__file__).parent / "snapshots" / "flow_api_routes.json"


def _iter_registered_routes(routes):
    for route in routes:
        original_router = getattr(route, "original_router", None)
        if original_router is not None:
            yield from _iter_registered_routes(original_router.routes)
        else:
            yield route


def _route_table():
    return [
        {
            "path": getattr(route, "path", None),
            "methods": sorted(getattr(route, "methods", None) or []),
            "name": getattr(route, "name", None),
        }
        for route in _iter_registered_routes(flow_api.app.routes)
    ]


def test_route_table_matches_snapshot():
    expected = json.loads(SNAPSHOT_PATH.read_text(encoding="utf-8"))
    assert _route_table() == expected


def test_websocket_placeholder_is_not_registered():
    """The unused /ws/prices demo had no producer, consumer, or proxy route."""
    paths = {
        getattr(route, "path", None)
        for route in _iter_registered_routes(flow_api.app.routes)
    }
    assert "/ws/prices/{symbol}" not in paths


def test_cache_routes_are_served_from_the_cache_router():
    cache_routes = [
        route
        for route in _iter_registered_routes(flow_api.app.routes)
        if getattr(route, "path", "").startswith("/api/cache/")
    ]
    assert [route.path for route in cache_routes] == [
        "/api/cache/stats",
        "/api/cache/expired",
        "/api/cache/{symbol}",
    ]
    assert {route.endpoint.__module__ for route in cache_routes} == {"routers.cache"}


def test_database_routes_are_served_from_the_database_router():
    database_routes = [
        route
        for route in _iter_registered_routes(flow_api.app.routes)
        if getattr(route, "path", "").startswith(("/api/fundamentals-db", "/api/db/"))
    ]
    assert [route.path for route in database_routes] == [
        "/api/fundamentals-db",
        "/api/fundamentals-db/sectors",
        "/api/fundamentals-db/{symbol}",
        "/api/db/stats",
    ]
    assert {route.endpoint.__module__ for route in database_routes} == {
        "routers.database"
    }


def test_system_routes_are_served_from_the_system_router():
    system_paths = {
        "/api/health",
        "/api/version",
        "/api/cache-info",
        "/api/cache-flush",
        "/",
        "/health",
        "/health/ollama",
        "/health/deps",
    }
    system_routes = [
        route
        for route in _iter_registered_routes(flow_api.app.routes)
        if getattr(route, "path", None) in system_paths
    ]
    assert [route.path for route in system_routes] == [
        "/api/health",
        "/api/version",
        "/api/cache-info",
        "/api/cache-flush",
        "/",
        "/health",
        "/health/ollama",
        "/health/deps",
    ]
    assert {route.endpoint.__module__ for route in system_routes} == {"routers.system"}


def test_ai_routes_are_served_from_the_ai_router():
    ai_routes = [
        route
        for route in _iter_registered_routes(flow_api.app.routes)
        if getattr(route, "path", "").startswith("/api/ai/")
    ]
    assert [route.path for route in ai_routes] == [
        "/api/ai/fundamental-analysis/{symbol}",
        "/api/ai/balance-sheet-analysis/{symbol}",
        "/api/ai/income-stmt-analysis/{symbol}",
        "/api/ai/technical-analysis/{symbol}",
        "/api/ai/action-recommendation/{symbol}",
        "/api/ai/action-recommendation-sentence/{symbol}",
        "/api/ai/action-recommendation-word/{symbol}",
        "/api/ai/news-sentiment/{symbol}",
        "/api/ai/full-report/{symbol}",
    ]
    assert {route.endpoint.__module__ for route in ai_routes} == {"routers.ai"}


def test_market_data_routes_are_served_from_the_market_data_router():
    market_data_paths = {
        "/api/fundamentals/{symbol}",
        "/api/price-history/{symbol}",
        "/api/analyst-targets/{symbol}",
        "/api/calendar/{symbol}",
        "/api/balance-sheet/{symbol}",
        "/api/income-stmt/{symbol}",
        "/api/news/{symbol}",
        "/api/option-chain/{symbol}",
        "/api/recommendations/{symbol}",
        "/api/institutional-holders/{symbol}",
        "/api/insider-transactions/{symbol}",
        "/api/analyst-upgrades/{symbol}",
        "/api/related-stocks/{symbol}",
        "/api/stock-snapshot/{symbol}",
    }
    market_data_routes = [
        route
        for route in _iter_registered_routes(flow_api.app.routes)
        if getattr(route, "path", None) in market_data_paths
    ]
    assert [route.path for route in market_data_routes] == [
        "/api/fundamentals/{symbol}",
        "/api/price-history/{symbol}",
        "/api/analyst-targets/{symbol}",
        "/api/calendar/{symbol}",
        "/api/balance-sheet/{symbol}",
        "/api/income-stmt/{symbol}",
        "/api/news/{symbol}",
        "/api/option-chain/{symbol}",
        "/api/recommendations/{symbol}",
        "/api/institutional-holders/{symbol}",
        "/api/insider-transactions/{symbol}",
        "/api/analyst-upgrades/{symbol}",
        "/api/related-stocks/{symbol}",
        "/api/stock-snapshot/{symbol}",
    ]
    assert {route.endpoint.__module__ for route in market_data_routes} == {
        "routers.market_data"
    }


def test_ml_routes_are_served_from_the_ml_router():
    ml_paths = {
        "/api/ml/options",
        "/api/predict/{symbol}",
        "/api/predict/{symbol}/backtest",
        "/api/predict/{symbol}/explore",
        "/api/predict/{symbol}/features",
    }
    ml_routes = [
        route
        for route in _iter_registered_routes(flow_api.app.routes)
        if getattr(route, "path", None) in ml_paths
    ]
    assert [route.path for route in ml_routes] == [
        "/api/ml/options",
        "/api/predict/{symbol}",
        "/api/predict/{symbol}/backtest",
        "/api/predict/{symbol}/explore",
        "/api/predict/{symbol}/features",
    ]
    assert {route.endpoint.__module__ for route in ml_routes} == {"routers.ml"}


def test_screener_routes_are_served_from_the_screener_router():
    screener_paths = {
        "/api/screen-undervalued",
        "/api/screener/money-flow",
    }
    screener_routes = [
        route
        for route in _iter_registered_routes(flow_api.app.routes)
        if getattr(route, "path", None) in screener_paths
    ]
    assert [route.path for route in screener_routes] == [
        "/api/screen-undervalued",
        "/api/screener/money-flow",
    ]
    assert {route.endpoint.__module__ for route in screener_routes} == {
        "routers.screener"
    }


def test_batch_and_export_routes_are_served_from_the_batch_export_router():
    batch_export_paths = {
        "/api/batch/fundamentals",
        "/api/batch/price-history",
        "/api/batch/calendar",
        "/api/batch/predict",
        "/api/export/fundamentals/{symbol}",
        "/api/export/price-history/{symbol}",
    }
    batch_export_routes = [
        route
        for route in _iter_registered_routes(flow_api.app.routes)
        if getattr(route, "path", None) in batch_export_paths
    ]
    assert [route.path for route in batch_export_routes] == [
        "/api/batch/fundamentals",
        "/api/batch/fundamentals",
        "/api/batch/price-history",
        "/api/batch/price-history",
        "/api/batch/calendar",
        "/api/batch/predict",
        "/api/export/fundamentals/{symbol}",
        "/api/export/price-history/{symbol}",
    ]
    assert {route.endpoint.__module__ for route in batch_export_routes} == {
        "routers.batch_export"
    }


def test_trading_and_decision_routes_are_served_from_the_strategy_router():
    strategy_paths = {
        "/api/trading-strategy/{symbol}",
        "/api/decision-engine/{symbol}",
    }
    strategy_routes = [
        route
        for route in _iter_registered_routes(flow_api.app.routes)
        if getattr(route, "path", None) in strategy_paths
    ]
    assert [route.path for route in strategy_routes] == [
        "/api/trading-strategy/{symbol}",
        "/api/decision-engine/{symbol}",
    ]
    assert {route.endpoint.__module__ for route in strategy_routes} == {
        "routers.strategy"
    }


def test_metrics_route_is_served_from_the_metrics_router():
    metrics_routes = [
        route
        for route in _iter_registered_routes(flow_api.app.routes)
        if getattr(route, "path", None) == "/metrics"
    ]
    assert [route.path for route in metrics_routes] == ["/metrics"]
    assert {route.endpoint.__module__ for route in metrics_routes} == {
        "routers.metrics"
    }


def test_holdings_routes_are_served_from_the_holdings_router():
    holdings_routes = [
        route
        for route in _iter_registered_routes(flow_api.app.routes)
        if getattr(route, "path", "") == "/api/holdings/{kind}"
    ]
    assert [(route.path, sorted(route.methods or [])) for route in holdings_routes] == [
        ("/api/holdings/{kind}", ["GET"]),
        ("/api/holdings/{kind}", ["PUT"]),
    ]
    assert {route.endpoint.__module__ for route in holdings_routes} == {
        "routers.holdings"
    }
