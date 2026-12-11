"""Prometheus request-metrics endpoint."""

from fastapi import APIRouter
from fastapi.responses import PlainTextResponse

import flow_api
from request_metrics import PROMETHEUS_CONTENT_TYPE

router = APIRouter()


@router.get("/metrics")
def metrics_endpoint() -> PlainTextResponse:
    """Expose in-process request metrics in Prometheus text format."""
    return PlainTextResponse(
        flow_api.REQUEST_METRICS.render(), media_type=PROMETHEUS_CONTENT_TYPE
    )
