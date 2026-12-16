"""Offline contract for the shared navigation links in ``web/nav.js``.

Every ``href`` in ``NAV_LINKS`` must point to an existing top-level HTML page
under ``web/``. Renamed or removed pages then fail in the default suite
without opening a browser.
"""

import re
from pathlib import Path
from urllib.parse import unquote, urlsplit

import pytest

WEB_DIR = Path(__file__).resolve().parent.parent / "web"
NAV_JS = WEB_DIR / "nav.js"

_NAV_LINKS_BLOCK = re.compile(r"\bvar\s+NAV_LINKS\s*=\s*\[(?P<body>.*?)\];", re.DOTALL)
_HREF_ENTRY = re.compile(r"href:\s*(['\"])(?P<href>[^'\"]+)\1")


def _nav_link_hrefs(source):
    """Extract the navigation targets from the ``NAV_LINKS`` array."""
    block = _NAV_LINKS_BLOCK.search(source)
    if not block:
        raise ValueError("NAV_LINKS array was not found in nav.js")
    return [match.group("href") for match in _HREF_ENTRY.finditer(block.group("body"))]


def _broken_nav_links(hrefs, web_dir):
    """Return a reason for each navigation target that is not a valid page."""
    root = web_dir.resolve()
    problems = []
    for raw in hrefs:
        href = raw.strip()
        parsed = urlsplit(href)
        if parsed.scheme or parsed.netloc:
            problems.append(f"{raw!r}: external URL is not a local web page")
            continue
        path = unquote(parsed.path)
        if not path:
            problems.append(f"{raw!r}: empty navigation target")
            continue
        if ".." in Path(path).parts:
            problems.append(f"{raw!r}: target escapes web/")
            continue
        if not path.endswith(".html"):
            problems.append(f"{raw!r}: target is not an HTML page")
            continue
        candidate = (root / path.lstrip("/")).resolve()
        if candidate.parent != root:
            problems.append(f"{raw!r}: target is not a top-level page under web/")
            continue
        if not candidate.is_file():
            problems.append(f"{raw!r}: target does not exist under web/")
    return problems


def test_every_nav_link_resolves_to_an_existing_web_page():
    source = NAV_JS.read_text(encoding="utf-8")
    hrefs = _nav_link_hrefs(source)

    assert hrefs, "NAV_LINKS should contain at least one link"
    assert "index.html" in hrefs
    assert "dashboard.html" in hrefs
    assert _broken_nav_links(hrefs, WEB_DIR) == []


def test_nav_links_are_unique():
    hrefs = _nav_link_hrefs(NAV_JS.read_text(encoding="utf-8"))
    assert len(hrefs) == len(set(hrefs))


def test_nav_link_parser_rejects_missing_nav_links_array():
    with pytest.raises(ValueError, match="NAV_LINKS"):
        _nav_link_hrefs("var OTHER_LINKS = [];")


def test_nav_link_parser_reads_single_and_double_quoted_hrefs():
    source = (
        "var NAV_LINKS = [\n  { href: 'a.html', label: 'A' },\n"
        "  { href: \"b.html\", label: 'B' }\n];"
    )
    assert _nav_link_hrefs(source) == ["a.html", "b.html"]


def test_nav_link_check_reports_missing_page(tmp_path):
    web = tmp_path / "web"
    web.mkdir()
    (web / "index.html").write_text("", encoding="utf-8")

    problems = _broken_nav_links(["index.html", "missing.html"], web)

    assert len(problems) == 1
    assert "missing.html" in problems[0]


@pytest.mark.parametrize(
    ("href", "reason"),
    [
        ("", "empty navigation target"),
        ("https://example.com/index.html", "external URL"),
        ("//example.com/index.html", "external URL"),
        ("app.js", "not an HTML page"),
        ("../secret.html", "escapes web/"),
        ("assets/index.html", "top-level page"),
        ("missing.html", "does not exist"),
    ],
)
def test_nav_link_check_rejects_invalid_targets(tmp_path, href, reason):
    web = tmp_path / "web"
    web.mkdir()
    (web / "index.html").write_text("", encoding="utf-8")
    (web / "assets").mkdir()
    (web / "assets" / "index.html").write_text("", encoding="utf-8")
    (web / "app.js").write_text("", encoding="utf-8")

    problems = _broken_nav_links(["index.html", href], web)

    assert len(problems) == 1
    assert reason in problems[0]
