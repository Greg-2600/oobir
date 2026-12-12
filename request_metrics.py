"""In-process HTTP and dependency health metrics in Prometheus text format."""

import math
import threading
import time
from collections import defaultdict

PROMETHEUS_CONTENT_TYPE = "text/plain; version=0.0.4; charset=utf-8"
UNMATCHED_ROUTE = "unmatched"

_KNOWN_METHODS = frozenset(
    {"GET", "POST", "PUT", "PATCH", "DELETE", "HEAD", "OPTIONS", "TRACE", "CONNECT"}
)
_ERROR_CLASSES = frozenset({"4xx", "5xx", "other"})


def status_class(status_code: int) -> str:
    """Map an HTTP status code to a bounded status class label."""
    if 200 <= status_code < 300:
        return "2xx"
    if 300 <= status_code < 400:
        return "3xx"
    if 400 <= status_code < 500:
        return "4xx"
    if 500 <= status_code < 600:
        return "5xx"
    return "other"


def method_label(method: str) -> str:
    """Map an HTTP method to a bounded label."""
    upper = method.upper()
    return upper if upper in _KNOWN_METHODS else "OTHER"


def escape_label(value: str) -> str:
    """Escape a label value for Prometheus text exposition."""
    return value.replace("\\", "\\\\").replace('"', '\\"').replace("\n", "\\n")


class RequestMetrics:
    """Thread-safe request counts, error counts, and latency totals."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._requests: dict[tuple[str, str, str], int] = defaultdict(int)
        self._errors: dict[tuple[str, str, str], int] = defaultdict(int)
        self._duration_count: dict[tuple[str, str], int] = defaultdict(int)
        self._duration_sum: dict[tuple[str, str], float] = defaultdict(float)

    def record(
        self, method: str, route: str, status_code: int, duration_seconds: float
    ) -> None:
        """Record one completed request."""
        if not math.isfinite(duration_seconds) or duration_seconds < 0:
            duration_seconds = 0.0
        klass = status_class(status_code)
        key = (method_label(method), route, klass)
        duration_key = (key[0], key[1])
        with self._lock:
            self._requests[key] += 1
            if klass in _ERROR_CLASSES:
                self._errors[key] += 1
            self._duration_count[duration_key] += 1
            self._duration_sum[duration_key] += duration_seconds

    def _snapshot(
        self,
    ) -> tuple[
        dict[tuple[str, str, str], int],
        dict[tuple[str, str, str], int],
        dict[tuple[str, str], int],
        dict[tuple[str, str], float],
    ]:
        with self._lock:
            return (
                dict(self._requests),
                dict(self._errors),
                dict(self._duration_count),
                dict(self._duration_sum),
            )

    def render(self) -> str:
        """Render a consistent Prometheus text exposition snapshot."""
        requests, errors, counts, sums = self._snapshot()
        lines = [
            "# HELP oobir_http_requests_total Total HTTP requests handled.",
            "# TYPE oobir_http_requests_total counter",
        ]
        for (method, route, klass), value in sorted(requests.items()):
            lines.append(
                f'oobir_http_requests_total{{method="{escape_label(method)}",'
                f'route="{escape_label(route)}",status_class="{klass}"}} {value}'
            )

        lines.extend(
            [
                "# HELP oobir_http_request_errors_total Total HTTP requests with an error status class.",
                "# TYPE oobir_http_request_errors_total counter",
            ]
        )
        for (method, route, klass), value in sorted(errors.items()):
            lines.append(
                f'oobir_http_request_errors_total{{method="{escape_label(method)}",'
                f'route="{escape_label(route)}",status_class="{klass}"}} {value}'
            )

        lines.extend(
            [
                "# HELP oobir_http_request_duration_seconds Request latency in seconds.",
                "# TYPE oobir_http_request_duration_seconds summary",
            ]
        )
        for method, route in sorted(counts):
            labels = f'method="{escape_label(method)}",route="{escape_label(route)}"'
            lines.append(
                f"oobir_http_request_duration_seconds_count{{{labels}}}"
                f" {counts[(method, route)]}"
            )
            lines.append(
                f"oobir_http_request_duration_seconds_sum{{{labels}}}"
                f" {sums[(method, route)]:.6f}"
            )

        return "\n".join(lines) + "\n"


REQUEST_METRICS = RequestMetrics()

# Statuses that count as up for ``oobir_dependency_up``. They follow the
# /health/deps payload: disabled Ollama and an unconfigured database are up
# because those checks are not failing. A missing ML model is down on the
# gauge; /health/deps still returns 200 and predictions use the trend baseline.
DEPENDENCY_UP_STATUSES: dict[str, frozenset[str]] = {
    "ollama": frozenset({"healthy", "disabled"}),
    "cache": frozenset({"ok"}),
    "timescale": frozenset({"ok", "unconfigured"}),
    "yfinance": frozenset({"healthy"}),
    "ml_model": frozenset({"ready"}),
}

DEPENDENCY_UP = "oobir_dependency_up"
DEPENDENCY_LAST_CHECK_LATENCY_SECONDS = "oobir_dependency_last_check_latency_seconds"
DEPENDENCY_LAST_SUCCESS_TIMESTAMP_SECONDS = (
    "oobir_dependency_last_success_timestamp_seconds"
)


class DependencyHealthMetrics:
    """Last health-check result for each dependency, as Prometheus gauges."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._up: dict[str, int] = {}
        self._latency: dict[str, float] = {}
        self._last_success: dict[str, float] = {}

    def record(self, dependency: str, status: str, latency_seconds: float) -> None:
        """Record one completed dependency check.

        Unknown dependency names are ignored so label cardinality stays bounded.
        A down result keeps the previous success timestamp, or ``0`` when the
        dependency has not been up since this process started.
        """
        allowed = DEPENDENCY_UP_STATUSES.get(dependency)
        if allowed is None:
            return
        if not math.isfinite(latency_seconds) or latency_seconds < 0:
            latency_seconds = 0.0
        observed_at = time.time()
        if not math.isfinite(observed_at) or observed_at < 0:
            observed_at = 0.0
        up = 1 if status in allowed else 0
        with self._lock:
            self._up[dependency] = up
            self._latency[dependency] = latency_seconds
            if up:
                self._last_success[dependency] = observed_at
            else:
                self._last_success.setdefault(dependency, 0.0)

    def _snapshot(
        self,
    ) -> tuple[dict[str, int], dict[str, float], dict[str, float]]:
        with self._lock:
            return dict(self._up), dict(self._latency), dict(self._last_success)

    def render(self) -> str:
        """Render dependency gauges in Prometheus text format."""
        up, latency, last_success = self._snapshot()
        names = sorted(up)
        lines = [
            (
                f"# HELP {DEPENDENCY_UP} Whether the dependency's last health "
                "check was up (1) or down (0)."
            ),
            f"# TYPE {DEPENDENCY_UP} gauge",
        ]
        for name in names:
            label = escape_label(name)
            lines.append(f'{DEPENDENCY_UP}{{dependency="{label}"}} {up[name]}')

        lines.extend(
            [
                (
                    f"# HELP {DEPENDENCY_LAST_CHECK_LATENCY_SECONDS} Latency of the "
                    "last health check for a dependency, in seconds."
                ),
                f"# TYPE {DEPENDENCY_LAST_CHECK_LATENCY_SECONDS} gauge",
            ]
        )
        for name in names:
            label = escape_label(name)
            lines.append(
                f'{DEPENDENCY_LAST_CHECK_LATENCY_SECONDS}{{dependency="{label}"}} '
                f"{latency[name]:.6f}"
            )

        lines.extend(
            [
                (
                    f"# HELP {DEPENDENCY_LAST_SUCCESS_TIMESTAMP_SECONDS} Unix "
                    "timestamp of the last successful health check for a dependency."
                ),
                f"# TYPE {DEPENDENCY_LAST_SUCCESS_TIMESTAMP_SECONDS} gauge",
            ]
        )
        for name in names:
            label = escape_label(name)
            lines.append(
                f"{DEPENDENCY_LAST_SUCCESS_TIMESTAMP_SECONDS}"
                f'{{dependency="{label}"}} {last_success[name]:.3f}'
            )
        return "\n".join(lines) + "\n"


DEPENDENCY_HEALTH = DependencyHealthMetrics()
