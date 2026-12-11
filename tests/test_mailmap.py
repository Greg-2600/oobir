"""Offline contract test for the repository author mailmap."""

import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
CANONICAL = "Gregory Baker <gregbakerstl@gmail.com>"
LEGACY_IDENTITIES = [
    "Greg Baker <gregbakerstl@gmail.com>",
    "greg <gregbakerstl@gmail.com>",
    "g <gregbakerstl@gmail.com>",
    "Greg <greg@example.com>",
    "greg <greg@localhost>",
    "greg <greg@new-air.local>",
    "greg <greg@ucs>",
    "Greg <greg@oobir.com>",
]
BOT_IDENTITY = "dependabot[bot] <49699333+dependabot[bot]@users.noreply.github.com>"


def _check_mailmap(identity):
    """Return the identity git would use for shortlog and blame."""
    result = subprocess.run(
        ["git", "check-mailmap", identity],
        cwd=ROOT,
        check=True,
        capture_output=True,
        text=True,
        timeout=30,
    )
    return result.stdout.strip()


@pytest.mark.parametrize("identity", LEGACY_IDENTITIES)
def test_known_author_variants_map_to_canonical_identity(identity):
    assert _check_mailmap(identity) == CANONICAL


def test_mailmap_leaves_the_dependabot_identity_alone():
    """Only human aliases are folded; bot attribution stays visible."""
    assert _check_mailmap(BOT_IDENTITY) == BOT_IDENTITY
