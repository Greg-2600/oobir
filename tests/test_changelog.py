"""Contract tests for the repository changelog."""

import re
from pathlib import Path

CHANGELOG = Path(__file__).resolve().parent.parent / "CHANGELOG.md"

VERSION_HEADING = re.compile(
    r"^## \[(?P<version>[^\]]+)\](?: - (?P<date>\d{4}-\d{2}-\d{2}))?$",
    re.MULTILINE,
)
LINK_REFERENCE = re.compile(r"^\[(?P<version>[^\]]+)\]: (?P<url>\S+)$", re.MULTILINE)


def _headings(text):
    return list(VERSION_HEADING.finditer(text))


def _link_references(text):
    return {
        match.group("version"): match.group("url")
        for match in LINK_REFERENCE.finditer(text)
    }


def test_changelog_starts_with_keep_a_changelog_header():
    text = CHANGELOG.read_text(encoding="utf-8")

    assert text.startswith("# Changelog\n")
    assert "Keep a Changelog" in text
    assert "Semantic Versioning" in text


def test_changelog_has_unreleased_and_released_versions():
    headings = _headings(CHANGELOG.read_text(encoding="utf-8"))
    versions = [heading.group("version") for heading in headings]

    assert versions
    assert versions[0] == "Unreleased"
    released = [
        heading for heading in headings if heading.group("version") != "Unreleased"
    ]
    assert released
    assert all(heading.group("date") for heading in released)


def test_released_versions_are_newest_first():
    versions = [
        tuple(int(part) for part in heading.group("version").split("."))
        for heading in _headings(CHANGELOG.read_text(encoding="utf-8"))
        if heading.group("version") != "Unreleased"
    ]

    assert versions == sorted(versions, reverse=True)


def test_every_version_heading_has_a_github_link_reference():
    text = CHANGELOG.read_text(encoding="utf-8")
    versions = {heading.group("version") for heading in _headings(text)}
    links = _link_references(text)

    assert versions
    assert set(links) == versions

    for version, url in links.items():
        assert url.startswith("https://github.com/Greg-2600/oobir/")
        if version == "Unreleased":
            assert "/compare/" in url
            assert url.endswith("...HEAD")
        else:
            assert url.endswith(f"/releases/tag/v{version}")
