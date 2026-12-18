"""Construct FastAPI apps without the OpenTelemetry request crash.

FastAPI calls ``get_logger(name, version, provider)`` positionally.
OpenTelemetry builds that accept only the name as a positional argument
treat the default provider as configured, so the first request raises
``TypeError``. Disabling native telemetry restores the previous request
path. Older FastAPI builds that have no ``telemetry`` argument, and
OpenTelemetry builds that still accept the positional call, stay unchanged.
"""

from __future__ import annotations

import inspect
from collections.abc import Callable
from typing import Any

from fastapi import FastAPI


def build_fastapi(**kwargs: Any) -> FastAPI:
    """Return a FastAPI app, skipping native telemetry when that call would crash."""
    if "telemetry" not in kwargs and _disable_native_telemetry():
        kwargs["telemetry"] = {"tracing": False, "metrics": False, "logs": False}
    return FastAPI(**kwargs)


def _disable_native_telemetry() -> bool:
    if "telemetry" not in inspect.signature(FastAPI).parameters:
        return False
    get_logger: Callable[..., Any]
    try:
        # ``opentelemetry.logs`` replaced the deprecated ``_logs`` module in
        # OpenTelemetry 1.46; fall back for older releases.
        from opentelemetry.logs import get_logger as logs_get_logger

        get_logger = logs_get_logger
    except ImportError:
        try:
            from opentelemetry._logs import get_logger as legacy_get_logger

            get_logger = legacy_get_logger
        except ImportError:
            return False
    # The positional call is the probe. OpenTelemetry 1.46 types it as keyword-only.
    try:
        _call_positional(get_logger, ("oobir", "0", None))
    except TypeError:
        return True
    return False


def _call_positional(func: Any, args: tuple[object, ...]) -> None:
    func(*args)
