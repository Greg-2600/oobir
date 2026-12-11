"""Offline contract tests for the README's public counts."""

import json
import re
import subprocess
import sys
from functools import lru_cache
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
README = (ROOT / "README.md").read_text(encoding="utf-8")
ROUTES = json.loads(
    (ROOT / "tests" / "snapshots" / "flow_api_routes.json").read_text(encoding="utf-8")
)
TESTS_BADGE = re.compile(
    r"!\[Tests\]\(https://img\.shields\.io/badge/Tests-(?P<count>\d+)_[^)]+\)"
)


@lru_cache(maxsize=1)
def _collected_test_count():
    result = subprocess.run(
        [sys.executable, "-m", "pytest", "--ignore=tests/ui", "--collect-only", "-q"],
        cwd=ROOT,
        capture_output=True,
        text=True,
        check=True,
        timeout=120,
    )
    match = re.search(r"(\d+) tests collected", result.stdout)
    assert match, result.stdout + result.stderr
    return int(match.group(1))


def _api_route_count():
    return sum(1 for route in ROUTES if route["path"].startswith("/api/"))


def _api_endpoints_section():
    start = README.index("### API Endpoints\n")
    end = README.index("### Example API Calls\n")
    return README[start:end]


def _documented_endpoint_count(heading):
    section = _api_endpoints_section()
    start = section.index(f"**{heading} (")
    end = section.find("\n**", start + len(heading))
    if end == -1:
        end = len(section)
    block = section[start:end]
    declared = int(
        re.search(rf"\*\*{re.escape(heading)} \((\d+)\):\*\*", block).group(1)
    )
    bullets = [line for line in block.splitlines() if line.startswith("- `")]
    return declared, len(bullets)


def test_readme_endpoint_counts_match_the_route_snapshot():
    count = _api_route_count()

    for snippet in (
        f"{count} production-ready endpoints",
        f"{count} production endpoints",
        f"• {count} Endpoints",
        f"{count} Comprehensive Endpoints",
        f"{count} API endpoints covered",
        f"All {count} API endpoints covered",
    ):
        assert snippet in README


def test_documented_endpoint_category_counts_match_their_bullets():
    for heading in (
        "Data Endpoints",
        "Ownership & Analyst Data Endpoints",
        "AI Analysis Endpoints",
    ):
        declared, bullets = _documented_endpoint_count(heading)
        assert declared == bullets, (
            f"{heading}: heading says {declared}, lists {bullets}"
        )


def test_readme_tests_badge_matches_the_collected_test_count():
    badge = TESTS_BADGE.search(README)
    assert badge, "README Tests badge is missing or uses an unexpected format"
    assert int(badge.group("count")) == _collected_test_count()


def test_readme_has_no_stale_public_counts():
    for stale in (
        "Tests-420_Passing",
        "76% code coverage",
        "flow_api.py (67%)",
        "October 2026",
        "44 production",
        "30 production",
        "40+ Comprehensive",
        "44 Endpoints",
        "47 Endpoints",
    ):
        assert stale not in README
