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
TESTING_SENTENCE = re.compile(
    r"(?P<passing>[\d,]+) passing tests \((?P<collected>[\d,]+) collected, "
    r"(?P<skipped>[\d,]+) skipped\)"
)


@lru_cache(maxsize=1)
def _collected_test_count():
    """Collect the suite the same way CI does, without running any test."""
    result = subprocess.run(
        [sys.executable, "-m", "pytest", "--ignore=tests/ui", "--collect-only", "-q"],
        cwd=ROOT,
        capture_output=True,
        text=True,
        check=True,
        timeout=180,
    )
    match = re.search(r"(\d+) tests collected", result.stdout)
    assert match, result.stdout + result.stderr
    return int(match.group(1))


def _readme_test_counts():
    badge = TESTS_BADGE.search(README)
    sentence = TESTING_SENTENCE.search(README)
    assert badge, "README Tests badge is missing or uses an unexpected format"
    assert sentence, "README testing paragraph is missing its test counts"
    return (
        int(badge.group("count")),
        int(sentence.group("passing").replace(",", "")),
        int(sentence.group("collected").replace(",", "")),
        int(sentence.group("skipped").replace(",", "")),
    )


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


def test_readme_tests_badge_matches_the_testing_paragraph():
    badge, passing, collected, skipped = _readme_test_counts()
    assert badge == passing, (
        f"Tests badge says {badge}, testing paragraph says {passing} passing"
    )
    assert passing + skipped == collected, (
        f"{passing} passing + {skipped} skipped does not equal {collected} collected"
    )


def test_readme_test_counts_do_not_overstate_the_collected_suite():
    badge, _, collected, _ = _readme_test_counts()
    actual = _collected_test_count()
    assert collected <= actual, (
        f"README says {collected} collected tests, but the suite collects {actual}"
    )
    assert badge <= actual, (
        f"README Tests badge says {badge}, but the suite collects {actual}"
    )


def test_readme_has_no_stale_public_counts():
    for stale in (
        "Tests-420_Passing",
        "Tests-1353_Passing",
        "1,353 passing tests",
        "1,363 collected",
        "97.76%",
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
