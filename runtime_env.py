"""Runtime environment helpers for fail-closed production credentials.

The application defaults to development mode so local runs and unit tests keep
their developer fallbacks. Set ``OOBIR_ENV=production`` (or ``prod``) to require
explicit credentials and refuse to start without them.
"""

from __future__ import annotations

import os
from collections.abc import Mapping

DEVELOPMENT = "development"
PRODUCTION_ENV_NAMES = {"production", "prod"}
DEV_API_KEY_FALLBACK = "dev-api-key-change-in-production"
DEV_PGPASSWORD_FALLBACK = "oobir"


def environment_name(environ: Mapping[str, str] | None = None) -> str:
    """Return the normalized OOBIR_ENV value, defaulting to development."""
    source = os.environ if environ is None else environ
    return source.get("OOBIR_ENV", DEVELOPMENT).strip().lower() or DEVELOPMENT


def is_production(environ: Mapping[str, str] | None = None) -> bool:
    """Return whether OOBIR_ENV selects production mode."""
    return environment_name(environ) in PRODUCTION_ENV_NAMES


def resolve_api_keys(
    raw_keys: str | None = None,
    environ: Mapping[str, str] | None = None,
) -> set[str]:
    """Resolve accepted API keys, failing closed in production mode.

    Keys are comma-separated; whitespace around entries is trimmed and empty
    entries are ignored. In development mode an empty list falls back to the
    documented development key. In production mode an empty list raises a
    RuntimeError so the app refuses to start.
    """
    if raw_keys is None:
        source = os.environ if environ is None else environ
        raw_keys = source.get("OOBIR_API_KEYS", "")

    keys = {key.strip() for key in raw_keys.split(",") if key.strip()}
    if keys:
        return keys

    if is_production(environ):
        raise RuntimeError(
            "OOBIR_API_KEYS must be set to at least one non-empty key in production"
        )
    return {DEV_API_KEY_FALLBACK}


def resolve_pg_password(environ: Mapping[str, str] | None = None) -> str:
    """Resolve the database password, failing closed in production mode.

    Development mode keeps the historical ``oobir`` fallback. Production mode
    requires PGPASSWORD to be set and non-empty.
    """
    source = os.environ if environ is None else environ
    password = source.get("PGPASSWORD", "").strip()
    if password:
        return password

    if is_production(environ):
        raise RuntimeError("PGPASSWORD must be set to a non-empty value in production")
    return DEV_PGPASSWORD_FALLBACK
