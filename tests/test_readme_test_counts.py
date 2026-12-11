"""Lock the README test badge and testing paragraph to the offline suite.

The badge reports how many tests pass when PostgreSQL server binaries are
absent. That run collects every test outside ``tests/ui`` and skips the
PostgreSQL integration module. The paragraph's collected count is the full
collection, so neither number can drift when the suite grows.
"""

import os
import re
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
OFFLINE_IGNORE = "tests/ui"
# The whole module skips when initdb/pg_ctl/postgres are not installed.
# That is the skip set the README reports for the offline suite.
POSTGRES_MODULE = "tests/test_postgres_integration.py"

BADGE_RE = re.compile(r"https://img\.shields\.io/badge/Tests-(\d+)_Passing-brightgreen")
COVERAGE_RE = re.compile(
    r"\*\*Code coverage\*\*: (?P<coverage>\d+(?:\.\d+)?)% overall across "
    r"(?P<passing>[\d,]+) passing tests "
    r"\((?P<collected>[\d,]+) collected, (?P<skipped>[\d,]+) skipped\)"
)


def _offline_suite_counts() -> tuple[int, int, int]:
    """Return ``(collected, skipped, passing)`` for the CI test command.

    Collection is a subprocess so the count does not depend on which tests
    the current pytest session was asked to run.
    """
    env = os.environ.copy()
    for key in list(env):
        if key.startswith(("COVERAGE", "COV_", "PYTEST_")):
            del env[key]

    result = subprocess.run(
        [
            sys.executable,
            "-m",
            "pytest",
            "--collect-only",
            "-q",
            "--ignore",
            OFFLINE_IGNORE,
            "-p",
            "no:cacheprovider",
            "-p",
            "no:cov",
            "--no-header",
        ],
        cwd=ROOT,
        env=env,
        capture_output=True,
        text=True,
        timeout=180,
        check=False,
    )
    output = f"{result.stdout}\n{result.stderr}"
    assert result.returncode == 0, output

    summary = re.search(r"(\d+) tests collected", output)
    assert summary is not None, output
    collected = int(summary.group(1))
    nodeids = [line.strip() for line in result.stdout.splitlines() if "::" in line]
    assert len(nodeids) == collected, output

    skipped = sum(nodeid.startswith(f"{POSTGRES_MODULE}::") for nodeid in nodeids)
    return collected, skipped, collected - skipped


def test_readme_test_counts_match_the_offline_suite():
    """The Tests badge and testing paragraph match pytest collection."""
    readme = (ROOT / "README.md").read_text(encoding="utf-8")
    collected, skipped, passing = _offline_suite_counts()

    badges = BADGE_RE.findall(readme)
    assert badges == [str(passing)], (
        f"Tests badge {badges} != {passing} passing "
        f"({collected} collected, {skipped} skipped)"
    )

    matches = list(COVERAGE_RE.finditer(readme))
    assert len(matches) == 1, "expected one testing-paragraph coverage sentence"
    reported = matches[0].groupdict()
    assert reported["passing"] == f"{passing:,}"
    assert reported["collected"] == f"{collected:,}"
    assert reported["skipped"] == f"{skipped:,}"
