"""Edge-case coverage for ``request_metrics.py`` label bounding and counters.

Every test here is offline and deterministic: the clock is patched, no
network or filesystem access happens, and each case builds its own
``RequestMetrics``/``DependencyHealthMetrics`` so the module-level singletons
are never mutated.
"""

from __future__ import annotations

import asyncio
import os
import sys
from types import SimpleNamespace
from unittest.mock import patch

import pytest
from starlette.requests import Request

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import flow_api
from request_metrics import (
    UNMATCHED_ROUTE,
    DependencyHealthMetrics,
    RequestMetrics,
    escape_label,
    method_label,
    status_class,
)

# ---------------------------------------------------------------------------
# Unknown and templated routes
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    "route",
    [
        UNMATCHED_ROUTE,
        "/api/fundamentals/{symbol}",
        "/api/ml/predict/{symbol}/{horizon}",
        "",
    ],
)
def test_record_keeps_the_route_label_exactly_as_given(route):
    """Route labels are stored verbatim so templates stay bounded and stable."""
    metrics = RequestMetrics()
    metrics.record("GET", route, 200, 0.5)
    metrics.record("GET", route, 200, 0.5)
    body = metrics.render()
    assert f'route="{escape_label(route)}",status_class="2xx"}} 2' in body
    assert (
        f'oobir_http_request_duration_seconds_count{{method="GET",route="{escape_label(route)}"}} 2'
        in body
    )


def test_record_does_not_merge_distinct_route_templates():
    """Two templated routes never collapse into one counter series."""
    metrics = RequestMetrics()
    metrics.record("GET", "/api/a/{one}", 200, 0.1)
    metrics.record("GET", "/api/b/{two}", 200, 0.1)
    body = metrics.render()
    assert 'route="/api/a/{one}",status_class="2xx"} 1' in body
    assert 'route="/api/b/{two}",status_class="2xx"} 1' in body


def test_render_escapes_special_characters_in_route_labels():
    """Quotes, backslashes, and newlines in a route label cannot break the text."""
    metrics = RequestMetrics()
    nasty = 'weird\\"route\nlabel'
    metrics.record("GET", nasty, 200, 0.01)
    body = metrics.render()
    assert nasty not in body
    assert f'route="{escape_label(nasty)}",status_class="2xx"}} 1' in body
    assert 'route="weird\\\\\\"route\\nlabel"' in body


def _request(scope: dict) -> Request:
    return Request({"method": "GET", "headers": [], "app": flow_api.app, **scope})


def test_route_template_prefers_the_scope_route_path():
    """A resolved route object in the scope wins over re-matching."""
    request = _request(
        {
            "type": "http",
            "path": "/api/fundamentals/anything",
            "route": SimpleNamespace(path="/api/fundamentals/{symbol}"),
        }
    )
    assert flow_api._route_template(request) == "/api/fundamentals/{symbol}"


def test_route_template_ignores_non_string_route_and_matches_app_routes():
    """A non-string ``route.path`` falls through to matching registered routes."""
    request = _request(
        {"type": "http", "path": "/health", "route": SimpleNamespace(path=123)}
    )
    assert flow_api._route_template(request) == "/health"


def test_route_template_returns_unmatched_for_unknown_paths():
    """Paths that match no registered route collapse to the ``unmatched`` label."""
    request = _request({"type": "http", "path": "/definitely-not-registered/1/2/3"})
    assert flow_api._route_template(request) == UNMATCHED_ROUTE
    deep = _request({"type": "http", "path": "/api/nope/deeper/still"})
    assert flow_api._route_template(deep) == UNMATCHED_ROUTE


# ---------------------------------------------------------------------------
# Error status codes
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("status_code", "requests_error"),
    [
        (200, False),
        (204, False),
        (299, False),
        (301, False),
        (399, False),
        (400, True),
        (404, True),
        (429, True),
        (500, True),
        (503, True),
        (599, True),
        (99, True),
        (600, True),
        (1000, True),
    ],
)
def test_error_counter_only_includes_error_status_classes(status_code, requests_error):
    """4xx, 5xx, and any non-standard class feed the error counter."""
    metrics = RequestMetrics()
    metrics.record("GET", "/health", status_code, 0.1)
    body = metrics.render()
    klass = status_class(status_code)
    if requests_error:
        assert f'route="/health",status_class="{klass}"}} 1' in body
        assert (
            f'oobir_http_request_errors_total{{method="GET",route="/health",'
            f'status_class="{klass}"}} 1' in body
        )
    else:
        assert f'route="/health",status_class="{klass}"}} 1' in body
        assert "oobir_http_request_errors_total{" not in body


def test_status_class_boundaries_are_exclusive():
    """Each class boundary belongs to the upper class only."""
    assert status_class(199) == "other"
    assert status_class(200) == "2xx"
    assert status_class(299) == "2xx"
    assert status_class(300) == "3xx"
    assert status_class(399) == "3xx"
    assert status_class(400) == "4xx"
    assert status_class(499) == "4xx"
    assert status_class(500) == "5xx"
    assert status_class(599) == "5xx"
    assert status_class(600) == "other"


def test_4xx_and_5xx_on_the_same_route_accumulate_separately():
    """Error classes never merge into the success counter or each other."""
    metrics = RequestMetrics()
    metrics.record("GET", "/api/data", 200, 0.1)
    metrics.record("GET", "/api/data", 404, 0.1)
    metrics.record("GET", "/api/data", 500, 0.1)
    metrics.record("GET", "/api/data", 500, 0.1)
    body = metrics.render()
    assert 'route="/api/data",status_class="2xx"} 1' in body
    assert 'route="/api/data",status_class="4xx"} 1' in body
    assert 'route="/api/data",status_class="5xx"} 2' in body
    assert (
        'oobir_http_request_errors_total{method="GET",route="/api/data",'
        'status_class="4xx"} 1' in body
    )
    assert (
        'oobir_http_request_errors_total{method="GET",route="/api/data",'
        'status_class="5xx"} 2' in body
    )


# ---------------------------------------------------------------------------
# Exception paths through the recording middleware
# ---------------------------------------------------------------------------


def _middleware_request() -> Request:
    return _request(
        {
            "type": "http",
            "path": "/api/fundamentals/AAPL",
            "route": SimpleNamespace(path="/api/fundamentals/{symbol}"),
        }
    )


def test_middleware_records_5xx_and_reraises_with_real_metrics(monkeypatch):
    """A raised handler exception still produces a bounded 5xx sample."""
    metrics = RequestMetrics()
    monkeypatch.setattr(flow_api, "REQUEST_METRICS", metrics)
    clock = iter([10.0, 10.25])
    monkeypatch.setattr(flow_api.time, "perf_counter", lambda: next(clock))

    async def call_next(_request):
        raise RuntimeError("boom")

    with pytest.raises(RuntimeError, match="boom"):
        asyncio.run(flow_api.record_request_metrics(_middleware_request(), call_next))

    body = metrics.render()
    assert (
        'oobir_http_requests_total{method="GET",'
        'route="/api/fundamentals/{symbol}",status_class="5xx"} 1' in body
    )
    assert (
        'oobir_http_request_errors_total{method="GET",'
        'route="/api/fundamentals/{symbol}",status_class="5xx"} 1' in body
    )
    assert (
        'oobir_http_request_duration_seconds_count{method="GET",'
        'route="/api/fundamentals/{symbol}"} 1' in body
    )
    assert (
        'oobir_http_request_duration_seconds_sum{method="GET",'
        'route="/api/fundamentals/{symbol}"} 0.250000' in body
    )


def test_middleware_exception_with_reversed_clock_clamps_duration(monkeypatch):
    """A backwards clock makes the middleware duration negative; it clamps to 0."""
    metrics = RequestMetrics()
    monkeypatch.setattr(flow_api, "REQUEST_METRICS", metrics)
    clock = iter([5.0, 4.0])
    monkeypatch.setattr(flow_api.time, "perf_counter", lambda: next(clock))

    async def call_next(_request):
        raise ValueError("boom")

    with pytest.raises(ValueError, match="boom"):
        asyncio.run(flow_api.record_request_metrics(_middleware_request(), call_next))

    body = metrics.render()
    assert (
        'oobir_http_request_duration_seconds_sum{method="GET",'
        'route="/api/fundamentals/{symbol}"} 0.000000' in body
    )


def test_middleware_records_unknown_routes_as_unmatched_on_exception(monkeypatch):
    """An exception on an unregistered path is still counted under ``unmatched``."""
    metrics = RequestMetrics()
    monkeypatch.setattr(flow_api, "REQUEST_METRICS", metrics)
    clock = iter([1.0, 1.5])
    monkeypatch.setattr(flow_api.time, "perf_counter", lambda: next(clock))

    request = _request({"type": "http", "path": "/no-such/route"})

    async def call_next(_request):
        raise RuntimeError("boom")

    with pytest.raises(RuntimeError, match="boom"):
        asyncio.run(flow_api.record_request_metrics(request, call_next))

    assert (
        'oobir_http_requests_total{method="GET",route="unmatched",'
        'status_class="5xx"} 1' in metrics.render()
    )


# ---------------------------------------------------------------------------
# Label cardinality limits
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("method", "expected"),
    [
        ("GET", "GET"),
        ("get", "GET"),
        ("PoSt", "POST"),
        ("", "OTHER"),
        ("BREW", "OTHER"),
        ("GET POST", "OTHER"),
        ("gét", "OTHER"),
    ],
)
def test_method_label_is_bounded(method, expected):
    """Unknown or malformed verbs all collapse to the single ``OTHER`` label."""
    assert method_label(method) == expected


def test_many_custom_methods_collapse_to_one_cardinality():
    """Recording dozens of custom verbs cannot grow the method label set."""
    metrics = RequestMetrics()
    for index in range(25):
        metrics.record(f"CUSTOM-{index}", "/health", 200, 0.01)
    body = metrics.render()
    assert 'method="OTHER",route="/health",status_class="2xx"} 25' in body
    assert "CUSTOM-" not in body


def test_unknown_dependency_names_add_no_cardinality():
    """Dependency gauges only ever export the five known names."""
    health = DependencyHealthMetrics()
    with patch("request_metrics.time.time", return_value=1_700_000_000.0):
        for name in ("redis", "kafka", "unknown-dep", "", "cache;drop"):
            health.record(name, "healthy", 0.5)
        health.record("cache", "ok", 0.1)

    assert health._up == {"cache": 1}
    assert health._latency == {"cache": 0.1}
    body = health.render()
    for junk in ("redis", "kafka", "unknown-dep", "cache;drop"):
        assert junk not in body
    assert body.count("dependency=") == 3


def test_status_class_never_exposes_raw_status_codes():
    """The rendered series only carry the bounded class, never the raw code."""
    metrics = RequestMetrics()
    metrics.record("GET", "/health", 418, 0.1)
    body = metrics.render()
    assert "418" not in body
    assert 'status_class="4xx"' in body


# ---------------------------------------------------------------------------
# Counter reset behavior
# ---------------------------------------------------------------------------


def test_fresh_instances_start_with_empty_counters():
    """A new collector never inherits samples from a previously used one."""
    first = RequestMetrics()
    first.record("GET", "/health", 500, 1.0)
    second = RequestMetrics()
    body = second.render()
    assert "oobir_http_requests_total{" not in body
    assert "oobir_http_request_errors_total{" not in body
    assert "oobir_http_request_duration_seconds_count{" not in body

    dependency_first = DependencyHealthMetrics()
    with patch("request_metrics.time.time", return_value=1_700_000_000.0):
        dependency_first.record("cache", "degraded", 2.0)
    dependency_second = DependencyHealthMetrics()
    assert "dependency=" not in dependency_second.render()


def test_snapshot_copies_do_not_reset_or_mutate_live_counters():
    """Mutating a snapshot leaves the live counters intact for later renders."""
    metrics = RequestMetrics()
    metrics.record("GET", "/health", 200, 0.5)
    requests, errors, counts, sums = metrics._snapshot()

    requests.clear()
    errors.clear()
    counts.clear()
    sums.clear()

    metrics.record("GET", "/health", 200, 0.5)
    body = metrics.render()
    assert 'route="/health",status_class="2xx"} 2' in body
    assert (
        'oobir_http_request_duration_seconds_sum{method="GET",route="/health"} 1.000000'
        in body
    )


def test_snapshot_is_consistent_across_repeated_renders():
    """Rendering twice without recording yields byte-identical output."""
    metrics = RequestMetrics()
    metrics.record("GET", "/health", 200, 0.25)
    metrics.record("POST", "/api/analyze", 503, 0.75)
    first = metrics.render()
    second = metrics.render()
    assert first == second
    assert first.endswith("\n")


def test_record_after_snapshot_keeps_accumulating_from_previous_total():
    """A stale snapshot never rolls the counter back to zero."""
    metrics = RequestMetrics()
    metrics.record("GET", "/health", 200, 0.1)
    stale, _, _, _ = metrics._snapshot()
    assert stale[("GET", "/health", "2xx")] == 1

    metrics.record("GET", "/health", 200, 0.1)
    fresh, _, _, _ = metrics._snapshot()
    assert fresh[("GET", "/health", "2xx")] == 2
    assert stale[("GET", "/health", "2xx")] == 1
