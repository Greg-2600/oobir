"""Offline contract: relative Markdown links in the docs resolve to files.

Every relative link or image target in ``README.md`` and ``docs/*.md`` must
point to an existing file in the repository. External URLs, protocol-relative
URLs, and in-page anchors are ignored. Moved or renamed documentation then
fails in the default suite without opening a browser.
"""

import re
from pathlib import Path
from urllib.parse import unquote, urlsplit

import pytest

ROOT = Path(__file__).resolve().parent.parent
MARKDOWN_FILES = [ROOT / "README.md", *sorted((ROOT / "docs").glob("*.md"))]

_INLINE_LINK = re.compile(
    r"!?\[(?:[^\]\\]|\\.)*\]\(\s*(?:<(?P<angle>[^>]+)>|(?P<bare>[^\s)]+))[^)]*\)"
)
_REFERENCE_DEFINITION = re.compile(
    r"^[ \t]{0,3}\[[^\]\n]+\]:[ \t]*(?:<(?P<angle>[^>\n]+)>|(?P<bare>\S+))",
    re.MULTILINE,
)
_INLINE_CODE = re.compile(r"`+[^`]*`+")


def _strip_fenced_code(text):
    """Return the Markdown text with fenced code block lines removed."""
    lines = []
    fence = None
    for line in text.splitlines():
        stripped = line.lstrip()
        if fence is None:
            if stripped.startswith(("```", "~~~")):
                fence = stripped[:3]
                continue
            lines.append(line)
        elif stripped.startswith(fence):
            fence = None
    return "\n".join(lines)


def _markdown_link_targets(text):
    """Extract link and image targets from Markdown, ignoring code blocks."""
    text = _INLINE_CODE.sub("", _strip_fenced_code(text))
    targets = []
    for pattern in (_INLINE_LINK, _REFERENCE_DEFINITION):
        for match in pattern.finditer(text):
            targets.append(match.group("angle") or match.group("bare"))
    return targets


def _local_link_problems(targets, markdown_file, root):
    """Return a reason for each relative target that is not a repo file."""
    root = root.resolve()
    problems = []
    for raw in targets:
        target = raw.strip()
        if not target:
            problems.append(f"{raw!r}: empty link target")
            continue
        parsed = urlsplit(target)
        if parsed.scheme or parsed.netloc:
            continue
        if target.startswith("//"):
            continue
        path = unquote(parsed.path)
        if not path:
            continue
        if path.startswith("/"):
            problems.append(f"{raw!r}: root-relative link is not a repository path")
            continue
        candidate = (markdown_file.parent / path).resolve()
        if candidate != root and root not in candidate.parents:
            problems.append(f"{raw!r}: target escapes the repository")
            continue
        if not candidate.is_file():
            problems.append(f"{raw!r}: target does not exist")
    return problems


def _all_broken_links(root):
    problems = []
    for markdown_file in MARKDOWN_FILES:
        relative_file = markdown_file.relative_to(ROOT)
        text = markdown_file.read_text(encoding="utf-8")
        for problem in _local_link_problems(
            _markdown_link_targets(text), markdown_file, root
        ):
            problems.append(f"{relative_file}: {problem}")
    return problems


def test_markdown_files_are_present():
    assert MARKDOWN_FILES[0].name == "README.md"
    assert any(path.name == "OPERATIONS.md" for path in MARKDOWN_FILES)


def test_every_relative_markdown_link_resolves_to_an_existing_file():
    assert _all_broken_links(ROOT) == []


def test_link_extractor_reads_inline_images_and_reference_definitions():
    text = (
        "[Guide](docs/GUIDE.md#setup)\n"
        '![Shot](<docs/screenshots/shot.png> "title")\n'
        "[Guide]: docs/GUIDE.md?v=1\n"
    )
    assert _markdown_link_targets(text) == [
        "docs/GUIDE.md#setup",
        "docs/screenshots/shot.png",
        "docs/GUIDE.md?v=1",
    ]


def test_link_extractor_ignores_fenced_and_inline_code():
    text = (
        "```markdown\n"
        "[Broken](missing.md)\n"
        "```\n"
        "Inline `[Broken](also-missing.md)` example.\n"
        "[Real](real.md)\n"
    )
    assert _markdown_link_targets(text) == ["real.md"]


def test_link_check_ignores_external_and_anchor_links(tmp_path):
    md = tmp_path / "README.md"
    md.write_text(
        "[External](https://example.com/page)\n"
        "[Mail](mailto:user@example.com)\n"
        "[Protocol](//example.com/page)\n"
        "[Anchor](#section)\n"
        "[Local](docs/GUIDE.md#part)\n",
        encoding="utf-8",
    )
    (tmp_path / "docs").mkdir()
    (tmp_path / "docs" / "GUIDE.md").write_text("# Guide\n", encoding="utf-8")

    targets = _markdown_link_targets(md.read_text(encoding="utf-8"))
    assert _local_link_problems(targets, md, tmp_path) == []


def test_link_check_reports_missing_escape_and_root_relative_targets(tmp_path):
    md = tmp_path / "docs" / "GUIDE.md"
    md.parent.mkdir()
    md.write_text("", encoding="utf-8")
    (tmp_path / "README.md").write_text("# Root\n", encoding="utf-8")

    problems = _local_link_problems(
        [
            "../README.md",
            "missing.md",
            "../../outside.md",
            "/docs/GUIDE.md",
            "",
        ],
        md,
        tmp_path,
    )

    assert len(problems) == 4
    assert any(
        "missing.md" in problem and "does not exist" in problem for problem in problems
    )
    assert any("outside.md" in problem and "escapes" in problem for problem in problems)
    assert any(
        "/docs/GUIDE.md" in problem and "root-relative" in problem
        for problem in problems
    )
    assert any("empty link target" in problem for problem in problems)


@pytest.mark.parametrize(
    ("text", "reason"),
    [
        ("[Gone](gone.md)\n", "does not exist"),
        ("![Shot](screenshots/gone.png)\n", "does not exist"),
        ("[Escape](../../outside.md)\n", "escapes the repository"),
    ],
)
def test_all_broken_links_reports_failures(tmp_path, text, reason):
    docs = tmp_path / "docs"
    docs.mkdir()
    (tmp_path / "README.md").write_text(text, encoding="utf-8")
    (docs / "GUIDE.md").write_text("# Guide\n", encoding="utf-8")

    problems = _local_link_problems(
        _markdown_link_targets(text), tmp_path / "README.md", tmp_path
    )

    assert len(problems) == 1
    assert reason in problems[0]
