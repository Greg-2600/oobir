"""Offline contract for the shared navigation links in ``web/nav.js``.

Every ``href`` in ``NAV_LINKS`` must point to an existing top-level HTML page
under ``web/``. Every top-level ``web/*.html`` page must be reachable through
``NAV_LINKS`` or ``ALIASES``, and each alias must name a real page that maps to
a ``NAV_LINKS`` target. Renamed or removed pages then fail in the default suite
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
_ALIASES_BLOCK = re.compile(r"\bvar\s+ALIASES\s*=\s*\{(?P<body>.*?)\};", re.DOTALL)
_ALIAS_ENTRY = re.compile(
    r"(['\"])(?P<key>[^'\"]+)\1\s*:\s*(['\"])(?P<target>[^'\"]+)\3"
)


def _nav_link_hrefs(source):
    """Extract the navigation targets from the ``NAV_LINKS`` array."""
    block = _NAV_LINKS_BLOCK.search(source)
    if not block:
        raise ValueError("NAV_LINKS array was not found in nav.js")
    return [match.group("href") for match in _HREF_ENTRY.finditer(block.group("body"))]


def _nav_alias_entries(source):
    """Extract the ``key: target`` pairs from the ``ALIASES`` object."""
    block = _ALIASES_BLOCK.search(source)
    if not block:
        raise ValueError("ALIASES object was not found in nav.js")
    return [
        (match.group("key"), match.group("target"))
        for match in _ALIAS_ENTRY.finditer(block.group("body"))
    ]


def _page_name_problem(raw, web_dir):
    """Return why ``raw`` is not an existing top-level page, or ``None``."""
    root = web_dir.resolve()
    href = raw.strip()
    parsed = urlsplit(href)
    if parsed.scheme or parsed.netloc:
        return "external URL is not a local web page"
    path = unquote(parsed.path)
    if not path:
        return "empty page target"
    if ".." in Path(path).parts:
        return "target escapes web/"
    if not path.endswith(".html"):
        return "target is not an HTML page"
    candidate = (root / path.lstrip("/")).resolve()
    if candidate.parent != root:
        return "target is not a top-level page under web/"
    if not candidate.is_file():
        return "target does not exist under web/"
    return None


def _alias_problems(entries, hrefs, web_dir):
    """Return a reason for each alias key or target that is not valid."""
    nav_hrefs = set(hrefs)
    seen = set()
    problems = []
    for key, target in entries:
        if key in seen:
            problems.append(f"{key!r}: duplicate alias key")
        seen.add(key)
        key_problem = _page_name_problem(key, web_dir)
        if key_problem:
            problems.append(f"{key!r}: alias key {key_problem}")
        if target not in nav_hrefs:
            problems.append(
                f"{key!r}: alias target {target!r} is not a NAV_LINKS target"
            )
        target_problem = _page_name_problem(target, web_dir)
        if target_problem:
            problems.append(f"{key!r}: alias target {target_problem}")
    return problems


def _unreachable_pages(hrefs, aliases, web_dir):
    """Return each top-level ``web/*.html`` page missing from nav or aliases."""
    reachable = {href.strip() for href in hrefs}
    reachable.update(key.strip() for key, _target in aliases)
    pages = sorted(path.name for path in web_dir.glob("*.html") if path.is_file())
    return [
        f"{name}: page is not reachable from NAV_LINKS or ALIASES"
        for name in pages
        if name not in reachable
    ]


def _broken_nav_links(hrefs, web_dir):
    """Return a reason for each navigation target that is not a valid page."""
    problems = []
    for raw in hrefs:
        problem = _page_name_problem(raw, web_dir)
        if problem:
            if problem == "empty page target":
                problem = "empty navigation target"
            problems.append(f"{raw!r}: {problem}")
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


def test_every_top_level_web_page_is_reachable():
    source = NAV_JS.read_text(encoding="utf-8")
    hrefs = _nav_link_hrefs(source)
    aliases = _nav_alias_entries(source)

    assert aliases, "ALIASES should still map the alias pages"
    assert _unreachable_pages(hrefs, aliases, WEB_DIR) == []


def test_aliases_name_real_pages_and_nav_links():
    source = NAV_JS.read_text(encoding="utf-8")
    hrefs = _nav_link_hrefs(source)
    aliases = _nav_alias_entries(source)

    assert _alias_problems(aliases, hrefs, WEB_DIR) == []


def test_nav_alias_parser_rejects_missing_aliases_object():
    with pytest.raises(ValueError, match="ALIASES"):
        _nav_alias_entries("var NAV_LINKS = [];")


def test_nav_alias_parser_reads_single_and_double_quoted_entries():
    source = (
        "var ALIASES = {\n  'a.html': 'index.html',\n"
        '  "b.html": "dashboard.html"\n};'
    )
    assert _nav_alias_entries(source) == [
        ("a.html", "index.html"),
        ("b.html", "dashboard.html"),
    ]


def test_nav_alias_check_reports_missing_key_and_target(tmp_path):
    web = tmp_path / "web"
    web.mkdir()
    (web / "index.html").write_text("", encoding="utf-8")

    problems = _alias_problems(
        [("missing.html", "index.html"), ("index.html", "gone.html")],
        ["index.html"],
        web,
    )

    assert len(problems) == 3
    assert "missing.html" in problems[0]
    assert "does not exist" in problems[0]
    assert "not a NAV_LINKS target" in problems[1]
    assert "gone.html" in problems[1]
    assert "does not exist" in problems[2]


@pytest.mark.parametrize(
    ("key", "target", "reason"),
    [
        ("", "index.html", "empty page target"),
        ("../secret.html", "index.html", "escapes web/"),
        ("app.js", "index.html", "not an HTML page"),
        ("assets/index.html", "index.html", "top-level page"),
        ("alias.html", "https://example.com/index.html", "external URL"),
    ],
)
def test_nav_alias_check_rejects_invalid_keys_and_targets(
    tmp_path, key, target, reason
):
    web = tmp_path / "web"
    web.mkdir()
    (web / "index.html").write_text("", encoding="utf-8")
    (web / "alias.html").write_text("", encoding="utf-8")
    (web / "assets").mkdir()
    (web / "assets" / "index.html").write_text("", encoding="utf-8")
    (web / "app.js").write_text("", encoding="utf-8")

    problems = _alias_problems([(key, target)], ["index.html"], web)

    assert any(reason in problem for problem in problems)


def test_nav_alias_check_reports_duplicate_keys(tmp_path):
    web = tmp_path / "web"
    web.mkdir()
    (web / "index.html").write_text("", encoding="utf-8")
    (web / "old.html").write_text("", encoding="utf-8")

    problems = _alias_problems(
        [("old.html", "index.html"), ("old.html", "index.html")],
        ["index.html"],
        web,
    )

    assert len(problems) == 1
    assert "duplicate alias key" in problems[0]


def test_unreachable_page_check_reports_extra_top_level_page(tmp_path):
    web = tmp_path / "web"
    web.mkdir()
    for name in ("index.html", "dashboard.html", "old.html", "orphan.html"):
        (web / name).write_text("", encoding="utf-8")
    (web / "assets").mkdir()
    (web / "assets" / "nested.html").write_text("", encoding="utf-8")
    (web / "notes.txt").write_text("", encoding="utf-8")

    problems = _unreachable_pages(
        ["index.html", "dashboard.html"],
        [("old.html", "dashboard.html")],
        web,
    )

    assert len(problems) == 1
    assert "orphan.html" in problems[0]
    assert "not reachable" in problems[0]
