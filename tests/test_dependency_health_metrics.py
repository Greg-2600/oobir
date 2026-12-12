"""Offline tests for per-dependency health gauges on /metrics.

Dependency probes are mocked. These tests do not open network connections.
"""

import os
import re
import sys
import tempfile
import time
import unittest
from contextlib import contextmanager
from pathlib import Path
from unittest.mock import MagicMock, patch

import requests
from fastapi.testclient import TestClient

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import flow_api
import ml
import request_metrics
from request_metrics import (
    DEPENDENCY_LAST_CHECK_LATENCY_SECONDS,
    DEPENDENCY_LAST_SUCCESS_TIMESTAMP_SECONDS,
    DEPENDENCY_UP,
    DependencyHealthMetrics,
)

ROOT = Path(__file__).resolve().parent.parent
DEPENDENCY_METRICS = (
    DEPENDENCY_UP,
    DEPENDENCY_LAST_CHECK_LATENCY_SECONDS,
    DEPENDENCY_LAST_SUCCESS_TIMESTAMP_SECONDS,
)


def _gauge(body: str, metric: str, dependency: str) -> float:
    match = re.search(
        rf'^{re.escape(metric)}\{{dependency="{re.escape(dependency)}"\}} (\S+)$',
        body,
        re.MULTILINE,
    )
    if match is None:
        raise AssertionError(f"{metric}{{{dependency}}} missing from metrics body")
    return float(match.group(1))


class _Clock:
    """Fixed unix clock that tests can move between checks."""

    def __init__(self, now: float) -> None:
        self.now = now

    def __call__(self) -> float:
        return self.now


class TestDependencyHealthMetrics(unittest.TestCase):
    """Unit tests for the in-process dependency gauge collector."""

    def test_empty_render_advertises_families_without_samples(self):
        body = DependencyHealthMetrics().render()
        for name in DEPENDENCY_METRICS:
            self.assertIn(f"# HELP {name} ", body)
            self.assertIn(f"# TYPE {name} gauge", body)
        self.assertNotIn("dependency=", body)

    def test_up_and_down_statuses(self):
        cases = (
            ("ollama", "healthy", 1),
            ("ollama", "disabled", 1),
            ("ollama", "unavailable", 0),
            ("ollama", "unhealthy (503)", 0),
            ("cache", "ok", 1),
            ("cache", "degraded", 0),
            ("timescale", "ok", 1),
            ("timescale", "unconfigured", 1),
            ("timescale", "degraded", 0),
            ("yfinance", "healthy", 1),
            ("yfinance", "degraded", 0),
            ("ml_model", "ready", 1),
            ("ml_model", "missing", 0),
        )
        for name, status, expected in cases:
            metrics = DependencyHealthMetrics()
            with patch("request_metrics.time.time", return_value=1_700_000_000.0):
                metrics.record(name, status, 0.01)
            with self.subTest(dependency=name, status=status):
                body = metrics.render()
                self.assertEqual(_gauge(body, DEPENDENCY_UP, name), expected)
                success = _gauge(body, DEPENDENCY_LAST_SUCCESS_TIMESTAMP_SECONDS, name)
                self.assertEqual(success, 1_700_000_000.0 if expected else 0.0)

    def test_samples_are_sorted_and_unknown_names_are_dropped(self):
        metrics = DependencyHealthMetrics()
        with patch("request_metrics.time.time", return_value=1_700_000_000.5):
            metrics.record("yfinance", "healthy", 0.2)
            metrics.record("cache", "ok", 0.1)
            metrics.record("not-a-dependency", "healthy", 9.0)
        body = metrics.render()
        self.assertLess(
            body.index('dependency="cache"'), body.index('dependency="yfinance"')
        )
        self.assertNotIn("not-a-dependency", body)
        self.assertIn(
            f'{DEPENDENCY_LAST_CHECK_LATENCY_SECONDS}{{dependency="yfinance"}} '
            "0.200000",
            body,
        )
        self.assertEqual(
            _gauge(body, DEPENDENCY_LAST_SUCCESS_TIMESTAMP_SECONDS, "yfinance"),
            1_700_000_000.5,
        )

    def test_failure_keeps_the_previous_success_timestamp(self):
        metrics = DependencyHealthMetrics()
        times = iter((100.0, 50.0))
        with patch("request_metrics.time.time", side_effect=lambda: next(times)):
            metrics.record("cache", "ok", 0.01)
            metrics.record("cache", "degraded", 0.02)
        body = metrics.render()
        self.assertEqual(_gauge(body, DEPENDENCY_UP, "cache"), 0.0)
        self.assertEqual(
            _gauge(body, DEPENDENCY_LAST_SUCCESS_TIMESTAMP_SECONDS, "cache"), 100.0
        )
        self.assertIn(
            f'{DEPENDENCY_LAST_CHECK_LATENCY_SECONDS}{{dependency="cache"}} 0.020000',
            body,
        )

    def test_invalid_latency_and_clock_are_clamped(self):
        metrics = DependencyHealthMetrics()
        with patch("request_metrics.time.time", return_value=float("nan")):
            metrics.record("cache", "ok", float("nan"))
            metrics.record("ollama", "healthy", float("-inf"))
        body = metrics.render()
        self.assertIn(
            f'{DEPENDENCY_LAST_CHECK_LATENCY_SECONDS}{{dependency="cache"}} 0.000000',
            body,
        )
        self.assertIn(
            f'{DEPENDENCY_LAST_CHECK_LATENCY_SECONDS}{{dependency="ollama"}} 0.000000',
            body,
        )
        self.assertEqual(
            _gauge(body, DEPENDENCY_LAST_SUCCESS_TIMESTAMP_SECONDS, "cache"), 0.0
        )
        self.assertEqual(_gauge(body, DEPENDENCY_UP, "ollama"), 1.0)


class TestDependencyHealthOnMetricsEndpoint(unittest.TestCase):
    """Healthy, failing, and timing-out dependency checks as /metrics gauges."""

    def setUp(self):
        self.health = DependencyHealthMetrics()
        patcher = patch.object(request_metrics, "DEPENDENCY_HEALTH", self.health)
        patcher.start()
        self.addCleanup(patcher.stop)
        self.client = TestClient(flow_api.app)
        self.clock = _Clock(1_700_000_000.0)

    @contextmanager
    def _healthy_dependencies(self, *, yfinance_probe, model_dir: str):
        """Mock every dependency probe so the check cannot leave the process."""
        with (
            patch("request_metrics.time.time", side_effect=self.clock),
            patch.dict(os.environ, {"OOBIR_AI_ENABLED": "true"}),
            patch("requests.get", return_value=MagicMock(status_code=200)),
            patch("db.check_cache_health", return_value={"status": "ok", "stats": {}}),
            patch("db_timescale.check_health", return_value={"status": "ok"}),
            patch("routers.system._probe_yfinance_once", yfinance_probe),
            patch.object(ml.config, "MODEL_DIR", model_dir),
            patch("ml.registry.latest_model", return_value={"version": "1.2.3"}),
        ):
            yield

    def test_metrics_advertises_families_without_probing_dependencies(self):
        with (
            patch("routers.system._probe_yfinance") as yfinance_probe,
            patch("flow_api._ollama_probe_status") as ollama_probe,
            patch("db.check_cache_health") as cache_probe,
            patch("db_timescale.check_health") as timescale_probe,
            patch("routers.system._ml_model_status") as model_probe,
        ):
            response = self.client.get("/metrics")

        self.assertEqual(response.status_code, 200)
        for probe in (
            yfinance_probe,
            ollama_probe,
            cache_probe,
            timescale_probe,
            model_probe,
        ):
            probe.assert_not_called()
        for name in DEPENDENCY_METRICS:
            self.assertIn(f"# TYPE {name} gauge", response.text)
        self.assertNotIn(f"{DEPENDENCY_UP}{{", response.text)

    def test_healthy_dependencies_export_up_gauges(self):
        with tempfile.TemporaryDirectory() as model_dir:
            Path(model_dir, "model.joblib").write_bytes(b"artifact")
            with self._healthy_dependencies(
                yfinance_probe=lambda: None,
                model_dir=model_dir,
            ):
                health = self.client.get("/health/deps")
                body = self.client.get("/metrics").text

        self.assertEqual(health.status_code, 200)
        self.assertEqual(health.json()["status"], "healthy")
        for name in ("ollama", "cache", "timescale", "yfinance", "ml_model"):
            self.assertEqual(_gauge(body, DEPENDENCY_UP, name), 1.0, name)
            latency = _gauge(body, DEPENDENCY_LAST_CHECK_LATENCY_SECONDS, name)
            self.assertGreaterEqual(latency, 0.0, name)
            self.assertLess(latency, 1.0, name)
            self.assertEqual(
                _gauge(body, DEPENDENCY_LAST_SUCCESS_TIMESTAMP_SECONDS, name),
                1_700_000_000.0,
                name,
            )
        self.assertNotIn("OLLAMA_HOST", body)
        self.assertNotIn(model_dir, body)

    def test_failing_dependencies_export_down_gauges(self):
        with (
            tempfile.TemporaryDirectory() as model_dir,
            patch("request_metrics.time.time", side_effect=self.clock),
            patch.dict(os.environ, {"OOBIR_AI_ENABLED": "true"}),
            patch(
                "requests.get",
                side_effect=requests.exceptions.Timeout("timed out"),
            ),
            patch(
                "db.check_cache_health",
                return_value={"status": "degraded", "error": "cache down"},
            ),
            patch(
                "db_timescale.check_health",
                return_value={"status": "degraded", "error": "database down"},
            ),
            patch(
                "routers.system._probe_yfinance_once",
                side_effect=RuntimeError("yahoo down"),
            ),
            patch.object(ml.config, "MODEL_DIR", model_dir),
        ):
            health = self.client.get("/health/deps")
            body = self.client.get("/metrics").text

        self.assertEqual(health.status_code, 503)
        self.assertEqual(
            health.json()["dependencies"]["ollama"]["status"], "unavailable"
        )
        self.assertEqual(health.json()["ml_model"]["status"], "missing")
        for name in ("ollama", "cache", "timescale", "yfinance", "ml_model"):
            self.assertEqual(_gauge(body, DEPENDENCY_UP, name), 0.0, name)
            self.assertGreaterEqual(
                _gauge(body, DEPENDENCY_LAST_CHECK_LATENCY_SECONDS, name), 0.0, name
            )
            self.assertEqual(
                _gauge(body, DEPENDENCY_LAST_SUCCESS_TIMESTAMP_SECONDS, name),
                0.0,
                name,
            )
        self.assertNotIn("yahoo down", body)
        self.assertNotIn("cache down", body)
        self.assertNotIn("database down", body)

    def test_timing_out_dependency_stays_down_and_keeps_last_success(self):
        def slow_probe():
            time.sleep(0.5)

        probe = {"fn": lambda: None}

        def run_probe():
            return probe["fn"]()

        with tempfile.TemporaryDirectory() as model_dir:
            Path(model_dir, "model.joblib").write_bytes(b"artifact")
            with (
                self._healthy_dependencies(
                    yfinance_probe=run_probe,
                    model_dir=model_dir,
                ),
                patch("routers.system.YFINANCE_HEALTH_TIMEOUT_SECONDS", 0.1),
            ):
                first = self.client.get("/health/deps")
                self.assertEqual(first.status_code, 200)
                self.assertEqual(
                    _gauge(
                        self.client.get("/metrics").text,
                        DEPENDENCY_LAST_SUCCESS_TIMESTAMP_SECONDS,
                        "yfinance",
                    ),
                    1_700_000_000.0,
                )

                self.clock.now = 1_700_000_100.0
                probe["fn"] = slow_probe
                started = time.monotonic()
                second = self.client.get("/health/deps")
                elapsed = time.monotonic() - started
                body = self.client.get("/metrics").text

        self.assertEqual(second.status_code, 200)
        self.assertEqual(
            second.json()["dependencies"]["yfinance"]["status"], "degraded"
        )
        self.assertLess(elapsed, 0.4)
        self.assertEqual(_gauge(body, DEPENDENCY_UP, "yfinance"), 0.0)
        latency = _gauge(body, DEPENDENCY_LAST_CHECK_LATENCY_SECONDS, "yfinance")
        self.assertGreaterEqual(latency, 0.05)
        self.assertLess(latency, 0.4)
        self.assertEqual(
            _gauge(body, DEPENDENCY_LAST_SUCCESS_TIMESTAMP_SECONDS, "yfinance"),
            1_700_000_000.0,
        )
        self.assertEqual(_gauge(body, DEPENDENCY_UP, "cache"), 1.0)
        self.assertEqual(
            _gauge(body, DEPENDENCY_LAST_SUCCESS_TIMESTAMP_SECONDS, "cache"),
            1_700_000_100.0,
        )

    def test_non_string_status_is_recorded_as_down(self):
        from routers.system import _record_dependency_check

        _record_dependency_check("cache", None, time.perf_counter())
        body = self.health.render()
        self.assertEqual(_gauge(body, DEPENDENCY_UP, "cache"), 0.0)
        self.assertEqual(
            _gauge(body, DEPENDENCY_LAST_SUCCESS_TIMESTAMP_SECONDS, "cache"), 0.0
        )


class TestDependencyMetricDocs(unittest.TestCase):
    """The new gauge names are listed for operators."""

    def test_readme_and_operations_list_the_metric_names(self):
        readme = (ROOT / "README.md").read_text(encoding="utf-8")
        operations = (ROOT / "docs" / "OPERATIONS.md").read_text(encoding="utf-8")
        rendered = DependencyHealthMetrics().render()
        for name in DEPENDENCY_METRICS:
            self.assertIn(f"# TYPE {name} gauge", rendered)
            self.assertIn(name, readme)
            self.assertIn(name, operations)


if __name__ == "__main__":
    unittest.main()
