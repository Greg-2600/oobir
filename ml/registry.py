"""Versioned registry for persisted ML model artifacts.

The registry is a small JSON index that lives beside the ``.joblib`` artifacts
under ``OOOBIR_ML_MODEL_DIR`` (``models/`` by default). Every call to
``Predictor.save()`` appends or refreshes an entry, so a model can be traced
back to the metadata it was trained with even after newer models are written.

The functions here are deliberately dependency-light and never touch the
network. Reads tolerate a missing or corrupt index and fall back to an empty
registry so a damaged file cannot break inference or training.
"""

from __future__ import annotations

import json
import os
from datetime import UTC, datetime

from . import config

REGISTRY_FILENAME = "registry.json"
SCHEMA_VERSION = 1


def _now() -> str:
    """Return the current UTC timestamp as an ISO 8601 string."""
    return datetime.now(UTC).isoformat()


def registry_path(directory: str | None = None) -> str:
    """Return the path to the registry file for a model directory."""
    return os.path.join(directory or config.MODEL_DIR, REGISTRY_FILENAME)


def _empty_registry() -> dict:
    return {"schema_version": SCHEMA_VERSION, "models": []}


def load_registry(directory: str | None = None) -> dict:
    """Read the registry, returning an empty registry when it is unusable."""
    path = registry_path(directory)
    try:
        with open(path, encoding="utf-8") as fh:
            data = json.load(fh)
    except (OSError, ValueError):
        return _empty_registry()
    if not isinstance(data, dict) or not isinstance(data.get("models"), list):
        return _empty_registry()
    return data


def _write_registry(data: dict, directory: str | None = None) -> None:
    path = registry_path(directory)
    os.makedirs(os.path.dirname(path), exist_ok=True)
    tmp_path = f"{path}.tmp"
    with open(tmp_path, "w", encoding="utf-8") as fh:
        json.dump(data, fh, indent=2, sort_keys=True)
    os.replace(tmp_path, path)


def _entry_for(predictor, artifact_path: str) -> dict:
    meta = dict(getattr(predictor, "meta", {}) or {})
    return {
        "artifact": os.path.basename(artifact_path),
        "version": (
            getattr(predictor, "version", None)
            or meta.get("model_version")
            or config.MODEL_VERSION
        ),
        "model_name": meta.get("model_name"),
        "trained_on": meta.get("trained_on"),
        "horizon_days": meta.get("horizon_days"),
        "margin": meta.get("margin"),
        "rows": meta.get("rows"),
        "classes": list(getattr(predictor, "classes", []) or []),
        "registered_at": _now(),
    }


def register_model(predictor, artifact_path: str, directory: str | None = None) -> dict:
    """Record a saved predictor in the registry and return its entry.

    Re-registering the same artifact filename replaces the previous entry so a
    retrained ``model.joblib`` does not leave stale duplicates behind.
    """
    artifact_path = os.path.abspath(artifact_path)
    if not os.path.exists(artifact_path):
        raise FileNotFoundError(f"No model artifact at {artifact_path}")
    directory = directory or os.path.dirname(artifact_path)
    data = load_registry(directory)
    entry = _entry_for(predictor, artifact_path)
    data["models"] = [
        existing
        for existing in data["models"]
        if isinstance(existing, dict) and existing.get("artifact") != entry["artifact"]
    ]
    data["models"].append(entry)
    data["schema_version"] = SCHEMA_VERSION
    _write_registry(data, directory)
    return entry


def list_models(directory: str | None = None) -> list[dict]:
    """Return registry entries, newest first."""
    models = load_registry(directory)["models"]
    return sorted(
        (m for m in models if isinstance(m, dict)),
        key=lambda m: m.get("registered_at") or "",
        reverse=True,
    )


def latest_model(directory: str | None = None) -> dict | None:
    """Return the most recently registered model, or ``None`` when empty."""
    models = list_models(directory)
    return models[0] if models else None


def find_model(version: str | None = None, directory: str | None = None) -> dict | None:
    """Find the newest entry matching ``version`` (or the latest overall)."""
    models = list_models(directory)
    if version is None:
        return models[0] if models else None
    for entry in models:
        if entry.get("version") == version:
            return entry
    return None


def model_path(entry: dict | None, directory: str | None = None) -> str | None:
    """Resolve a registry entry to the absolute path of its artifact."""
    if not entry or not entry.get("artifact"):
        return None
    return os.path.join(directory or config.MODEL_DIR, entry["artifact"])
