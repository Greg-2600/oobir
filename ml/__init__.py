"""Machine-learning price-direction prediction module for OOBIR.

Pure scikit-learn models -- no LLM/Ollama calls at request time. Exposed to the
REST API via flow_api.py and consumed by the interactive AI Predictions lab
(web/predictions.html).

Submodules are imported lazily. Importing this package does not pull in
scikit-learn (via :mod:`ml.model`) or pandas (via the data modules); those load
only when a caller first touches the relevant submodule. The API imports
``ml`` at startup but only serves ML routes on demand, so this keeps the idle
service footprint smaller on small hosts.
"""

from __future__ import annotations

import importlib
from typing import TYPE_CHECKING

_SUBMODULES = (
    "backtest",
    "config",
    "dataset",
    "explore",
    "features",
    "labels",
    "limits",
    "model",
    "registry",
)

__all__ = list(_SUBMODULES)

if TYPE_CHECKING:  # pragma: no cover - type checkers only
    from . import (  # noqa: F401
        backtest,
        config,
        dataset,
        explore,
        features,
        labels,
        limits,
        model,
        registry,
    )


def __getattr__(name: str):
    """Import a submodule on first attribute access and cache it."""
    if name in _SUBMODULES:
        module = importlib.import_module(f"{__name__}.{name}")
        globals()[name] = module
        return module
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")


def __dir__() -> list[str]:
    """List public submodules without importing them."""
    return sorted(set(globals()) | set(_SUBMODULES))
