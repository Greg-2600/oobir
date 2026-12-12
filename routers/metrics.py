"""Prometheus request-metrics endpoint."""

from fastapi import APIRouter
from fastapi.responses import PlainTextResponse

import flow_api
import request_metrics

router = APIRouter()

TELEMETRY_COMPONENTS = ("tracing", "metrics", "logs")


def _native_telemetry_metric() -> str:
    """Render the FastAPI native-telemetry guard state as a gauge.

    FastAPI exposes ``app._telemetry`` as a mapping. Older FastAPI builds do
    not, and native telemetry does not exist there, so the gauge is omitted.
    A single gauge is enough because ``fastapi_app`` disables all three
    components together when the positional ``get_logger`` call would raise.
    """
    telemetry = getattr(flow_api.app, "_telemetry", None)
    if not isinstance(telemetry, dict):
        return ""
    enabled = int(any(telemetry.get(name) for name in TELEMETRY_COMPONENTS))
    return (
        "# HELP oobir_fastapi_native_telemetry_enabled Whether FastAPI native "
        "telemetry is enabled for this process.\n"
        "# TYPE oobir_fastapi_native_telemetry_enabled gauge\n"
        f"oobir_fastapi_native_telemetry_enabled {enabled}\n"
    )


@router.get("/metrics")
def metrics_endpoint() -> PlainTextResponse:
    """Expose in-process request and dependency health metrics."""
    body = (
        flow_api.REQUEST_METRICS.render()
        + request_metrics.DEPENDENCY_HEALTH.render()
        + _native_telemetry_metric()
    )
    return PlainTextResponse(body, media_type=request_metrics.PROMETHEUS_CONTENT_TYPE)
