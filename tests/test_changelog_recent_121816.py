"""Keep recent merged PRs represented accurately in the changelog."""

import re
from pathlib import Path

CHANGELOG = Path(__file__).resolve().parent.parent / "CHANGELOG.md"
PR_LINK = re.compile(
    r"\[#(?P<number>\d+)\]\(https://github\.com/Greg-2600/oobir/pull/(?P<url_number>\d+)\)"
)


def _unreleased_entries():
    text = CHANGELOG.read_text(encoding="utf-8")
    unreleased = text.split("## [Unreleased]", maxsplit=1)[1].split(
        "\n## [", maxsplit=1
    )[0]
    return [
        entry
        for entry in re.split(r"(?m)(?=^- )", unreleased)
        if entry.startswith("- ")
    ]


def _entry_for_pr(entries, number):
    matches = [
        entry
        for entry in entries
        if any(
            match.group("number") == str(number)
            and match.group("url_number") == str(number)
            for match in PR_LINK.finditer(entry)
        )
    ]
    assert len(matches) == 1, f"expected one Unreleased entry for PR #{number}"
    return matches[0]


def test_recent_merged_prs_have_consistent_unreleased_entries():
    entries = _unreleased_entries()
    expected_details = {
        380: (
            "1,819 passing tests",
            "1,829 collected",
            "10 skipped",
            "98.11% coverage",
        ),
        381: ("safeExternalUrl", "http://", "https://", "hostile schemes"),
        382: ("/api/cache-flush", "HTTP 400", "full cache wipe"),
        383: (
            "tests/test_doc_test_paths.py",
            "ROADMAP.md",
            "CHANGELOG.md",
            "AGENTS.md",
        ),
    }

    for number, details in expected_details.items():
        entry = _entry_for_pr(entries, number)
        for detail in details:
            assert detail in entry, (
                f"PR #{number} changelog entry is missing {detail!r}"
            )
