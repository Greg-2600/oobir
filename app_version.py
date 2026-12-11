"""Product version and optional git commit for the running process.

``APP_VERSION`` is the single product version. It matches the newest released
heading in ``CHANGELOG.md`` and the FastAPI ``app.version``. ``OOBIR_GIT_SHA``
is optional: deployment files do not set it, and a missing value is reported
as ``unknown``.
"""

from __future__ import annotations

import os
import re
from collections.abc import Mapping

APP_VERSION = "1.0.0"
GIT_SHA_ENV = "OOBIR_GIT_SHA"
UNKNOWN_COMMIT = "unknown"

# A commit SHA or a short git-describe token. Anything else, including a blank
# variable, stays out of the response so the endpoint cannot echo arbitrary
# environment text.
_COMMIT_RE = re.compile(r"^[A-Za-z0-9._-]{1,64}$")


def git_commit(environ: Mapping[str, str] | None = None) -> str:
    """Return ``OOBIR_GIT_SHA`` when it is a safe token, else ``unknown``."""
    source = os.environ if environ is None else environ
    raw = source.get(GIT_SHA_ENV)
    if raw is None:
        return UNKNOWN_COMMIT
    commit = raw.strip()
    if _COMMIT_RE.fullmatch(commit):
        return commit
    return UNKNOWN_COMMIT


def version_payload(environ: Mapping[str, str] | None = None) -> dict[str, str]:
    """Return the JSON body for ``GET /api/version``."""
    return {"version": APP_VERSION, "commit": git_commit(environ)}
