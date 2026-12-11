"""Offline DOM accessibility rules for every static page in web/.

The checker uses the standard-library HTML parser and never opens a
browser. Script and style contents are not part of the document, matching
a browser's initial parse. Each page must have:

- a non-empty ``lang`` on ``<html>``
- exactly one ``h1``
- one "Skip to main content" link that is the first focusable control and
  points at a ``<main>`` (or ``role="main"``) with ``tabindex="-1"``
- a ``<label>`` or ``aria-label`` on every ``input``, ``select``, and
  ``textarea`` (``type="hidden"`` and button-like inputs are exempt)
- an ``alt`` attribute on every ``img`` (an empty value is allowed)
- ``scope`` of ``col``, ``row``, ``colgroup``, or ``rowgroup`` on every ``th``
- an accessible name on every ``button`` and button-like ``input``
"""

from html.parser import HTMLParser
from pathlib import Path

import pytest

WEB_DIR = Path(__file__).resolve().parent.parent / "web"
PAGES = sorted(WEB_DIR.glob("*.html"))

_VOID = frozenset(
    {
        "area",
        "base",
        "br",
        "col",
        "embed",
        "hr",
        "img",
        "input",
        "link",
        "meta",
        "param",
        "source",
        "track",
        "wbr",
    }
)
_RAW = frozenset({"script", "style"})
_BUTTON_INPUTS = frozenset({"button", "submit", "reset", "image"})
_SCOPES = frozenset({"col", "row", "colgroup", "rowgroup"})


class _Node:
    def __init__(self, tag, attrs, parent):
        self.tag = tag
        self.attrs = {}
        for key, value in attrs:
            self.attrs[key.lower()] = "" if value is None else value
        self.parent = parent
        self.children = []
        self.text_parts = []


class _DomParser(HTMLParser):
    """Build a small tree and keep script and style bodies as raw text."""

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.root = _Node("#document", [], None)
        self._stack = [self.root]
        self._raw = 0

    def handle_starttag(self, tag, attrs):
        self._start(tag, attrs)

    def handle_startendtag(self, tag, attrs):
        self._start(tag, attrs, void=True)

    def _start(self, tag, attrs, void=False):
        tag = tag.lower()
        if self._raw:
            if tag in _RAW:
                self._raw += 1
            return
        node = _Node(tag, attrs, self._stack[-1])
        self._stack[-1].children.append(node)
        if tag in _RAW:
            self._stack.append(node)
            self._raw = 1
            return
        if not void and tag not in _VOID:
            self._stack.append(node)

    def handle_endtag(self, tag):
        tag = tag.lower()
        if self._raw:
            if tag in _RAW:
                self._raw -= 1
                if self._raw == 0 and self._stack[-1].tag == tag:
                    self._stack.pop()
            return
        for index in range(len(self._stack) - 1, 0, -1):
            if self._stack[index].tag == tag:
                del self._stack[index:]
                return

    def handle_data(self, data):
        if self._raw or not data.strip():
            return
        self._stack[-1].text_parts.append(data)


def _parse(html):
    parser = _DomParser()
    parser.feed(html)
    parser.close()
    return parser.root


def _walk(node):
    for child in node.children:
        if child.tag in _RAW:
            continue
        yield child
        yield from _walk(child)


def _text(node):
    parts = list(node.text_parts)
    for child in node.children:
        if child.tag in _RAW:
            continue
        if child.tag == "img" and child.attrs.get("alt"):
            parts.append(child.attrs["alt"])
        parts.append(_text(child))
    return " ".join(" ".join(parts).split())


def _ids(nodes):
    found = {}
    for node in nodes:
        ident = node.attrs.get("id")
        if ident and ident not in found:
            found[ident] = node
    return found


def _accessible_name(node, ids):
    label = (node.attrs.get("aria-label") or "").strip()
    if label:
        return label
    labelledby = (node.attrs.get("aria-labelledby") or "").strip()
    if labelledby:
        refs = labelledby.split()
        if refs and all(ref in ids and _text(ids[ref]) for ref in refs):
            return " ".join(_text(ids[ref]) for ref in refs)
    if node.tag == "input":
        kind = (node.attrs.get("type") or "").lower()
        if kind == "image" and (node.attrs.get("alt") or "").strip():
            return node.attrs["alt"].strip()
        if kind in _BUTTON_INPUTS and (node.attrs.get("value") or "").strip():
            return node.attrs["value"].strip()
    text = _text(node)
    if text:
        return text
    return (node.attrs.get("title") or "").strip()


def _input_type(node):
    return (node.attrs.get("type") or "").lower()


def _is_form_control(node):
    if node.tag in {"select", "textarea"}:
        return True
    return node.tag == "input" and _input_type(node) not in _BUTTON_INPUTS | {"hidden"}


def _has_label(node, nodes):
    if (node.attrs.get("aria-label") or "").strip():
        return True
    labelledby = (node.attrs.get("aria-labelledby") or "").strip()
    if labelledby:
        refs = labelledby.split()
        known = _ids(nodes)
        if refs and all(ref in known and _text(known[ref]) for ref in refs):
            return True
    parent = node.parent
    while parent is not None:
        if parent.tag == "label":
            return True
        parent = parent.parent
    control_id = node.attrs.get("id")
    if not control_id:
        return False
    return any(
        other.tag == "label" and other.attrs.get("for") == control_id for other in nodes
    )


def _is_button(node):
    return node.tag == "button" or (
        node.tag == "input" and _input_type(node) in _BUTTON_INPUTS
    )


def _tabindex(node):
    raw = node.attrs.get("tabindex")
    if raw is None:
        return None
    try:
        return int(raw, 10)
    except ValueError:
        return None


def _is_focusable(node):
    if "disabled" in node.attrs or "hidden" in node.attrs:
        return False
    tabindex = _tabindex(node)
    if tabindex is not None:
        return tabindex >= 0
    if node.tag == "a" and node.attrs.get("href"):
        return True
    if node.tag == "button":
        return True
    if node.tag == "input" and _input_type(node) != "hidden":
        return True
    return node.tag in {"select", "textarea"}


def _is_main(node):
    role = (node.attrs.get("role") or "").lower().split()
    return node.tag == "main" or "main" in role


def _is_skip_link(node, ids):
    href = node.attrs.get("href") or ""
    if node.tag != "a" or not href.startswith("#") or href == "#":
        return False
    name = _accessible_name(node, ids).casefold()
    return "skip" in name and "main" in name


def _describe(node):
    ident = node.attrs.get("id")
    if ident:
        return f"{node.tag}#{ident}"
    return node.tag


def _skip_problems(nodes, ids):
    links = [node for node in nodes if _is_skip_link(node, ids)]
    if len(links) != 1:
        return [f"skip-link: expected 1, found {len(links)}"]
    link = links[0]
    target_id = (link.attrs.get("href") or "")[1:]
    target = ids.get(target_id)
    problems = []
    if target is None:
        problems.append(f"skip-link: no element with id {target_id!r}")
    elif not _is_main(target):
        problems.append(f"skip-link: #{target_id} is not main content")
    elif target.attrs.get("tabindex") != "-1":
        problems.append(f'skip-link: #{target_id} needs tabindex="-1"')
    focusable = [node for node in nodes if _is_focusable(node)]
    if not focusable or focusable[0] is not link:
        problems.append("skip-link: not the first focusable control")
    return problems


def dom_accessibility_problems(html):
    """Return human-readable rule violations for one HTML document."""
    nodes = list(_walk(_parse(html)))
    ids = _ids(nodes)
    problems = []

    html_nodes = [node for node in nodes if node.tag == "html"]
    if not html_nodes or not (html_nodes[0].attrs.get("lang") or "").strip():
        problems.append("html: missing lang")

    headings = [node for node in nodes if node.tag == "h1"]
    if len(headings) != 1:
        problems.append(f"h1: expected 1, found {len(headings)}")

    problems.extend(_skip_problems(nodes, ids))

    for node in nodes:
        if node.tag == "img" and "alt" not in node.attrs:
            problems.append(f"img: missing alt ({_describe(node)})")
        if node.tag == "th":
            scope = (node.attrs.get("scope") or "").strip().lower()
            if scope not in _SCOPES:
                label = _text(node) or _describe(node)
                problems.append(f"th: missing scope ({label})")
        if _is_form_control(node) and not _has_label(node, nodes):
            problems.append(f"{_describe(node)}: missing label")
        if _is_button(node) and not _accessible_name(node, ids):
            problems.append(f"{_describe(node)}: missing accessible name")
    return problems


_GOOD_PAGE = """<!DOCTYPE html>
<html lang="en">
<body>
<!-- <h1>comment</h1> <img src="comment.png"> -->
<a href="#main-content">Skip to main content</a>
<main id="main-content" tabindex="-1">
<h1>Title</h1>
<label for="query">Query</label>
<input id="query" type="text">
<label>Wrapped <input id="wrapped" type="text"></label>
<input type="search" aria-label="Search">
<span id="symbol-label">Symbol</span>
<input id="symbol" aria-labelledby="symbol-label">
<input type="hidden" name="token" value="1">
<label for="choice">Choice</label>
<select id="choice"><option>A</option></select>
<label for="notes">Notes</label>
<textarea id="notes"></textarea>
<img alt="" src="decorative.png">
<img alt="Sparkline" src="spark.png">
<table>
<tr><th scope="col">Name</th><th scope="colgroup">Group</th></tr>
<tr><th scope="row">Apple</th><td>1</td></tr>
<tr><th scope="rowgroup">Total</th><td>1</td></tr>
</table>
<button type="button">Save</button>
<button type="button" aria-label="Close"></button>
<button type="button" title="Details"></button>
<button type="button"><img alt="Add" src="add.png"></button>
<input type="submit" value="Go" aria-label="Go">
<input type="image" alt="Find" src="find.png" aria-label="Find">
</main>
<script>
<h1>Ignored</h1>
<img src="ignored.png">
<button></button>
<th>Ignored</th>
<input id="ignored">
</script>
<style>h1 { color: red; } img { }</style>
</body>
</html>
"""


def test_web_html_pages_exist():
    """The checker has at least one static page to read."""
    assert PAGES


def test_minimal_page_passes_every_rule():
    """A small hand-built document that follows the rules reports nothing."""
    assert dom_accessibility_problems(_GOOD_PAGE) == []


def test_each_rule_reports_a_violation():
    """Each rule fails on its own when the minimal page is broken."""
    cases = {
        "html: missing lang": _GOOD_PAGE.replace(' lang="en"', "", 1),
        "h1: expected 1, found 2": _GOOD_PAGE.replace(
            "<h1>Title</h1>", "<h1>Title</h1><h1>Other</h1>", 1
        ),
        "h1: expected 1, found 0": _GOOD_PAGE.replace("<h1>Title</h1>", "", 1),
        "skip-link: expected 1, found 0": _GOOD_PAGE.replace(
            '<a href="#main-content">Skip to main content</a>', "", 1
        ),
        "skip-link: no element with id 'missing'": _GOOD_PAGE.replace(
            'href="#main-content"', 'href="#missing"', 1
        ),
        "skip-link: #main-content is not main content": _GOOD_PAGE.replace(
            "<main ", "<div ", 1
        ).replace("</main>", "</div>", 1),
        'skip-link: #main-content needs tabindex="-1"': _GOOD_PAGE.replace(
            ' tabindex="-1"', "", 1
        ),
        "skip-link: not the first focusable control": _GOOD_PAGE.replace(
            '<a href="#main-content">',
            '<button type="button">Earlier</button><a href="#main-content">',
            1,
        ),
        "img: missing alt (img)": _GOOD_PAGE.replace(
            '<img alt="" src="decorative.png">', '<img src="decorative.png">', 1
        ),
        "th: missing scope (Name)": _GOOD_PAGE.replace(
            '<th scope="col">Name</th>', "<th>Name</th>", 1
        ),
        "input#bare: missing label": _GOOD_PAGE.replace(
            "<h1>Title</h1>", '<h1>Title</h1><input id="bare" type="text">', 1
        ),
        "select#choice: missing label": _GOOD_PAGE.replace(
            '<label for="choice">Choice</label>', "", 1
        ),
        "textarea#notes: missing label": _GOOD_PAGE.replace(
            '<label for="notes">Notes</label>', "", 1
        ),
        "button: missing accessible name": _GOOD_PAGE.replace(
            '<button type="button">Save</button>', "<button></button>", 1
        ),
    }
    for expected, html in cases.items():
        problems = dom_accessibility_problems(html)
        assert expected in problems, problems


def test_invalid_header_scope_and_empty_names_fail():
    """scope must be one of the four header values, and blank names do not count."""
    scoped = _GOOD_PAGE.replace(
        '<th scope="col">Name</th>', '<th scope="auto">Name</th>', 1
    )
    assert any(
        item.startswith("th: missing scope")
        for item in dom_accessibility_problems(scoped)
    )

    blank = _GOOD_PAGE.replace('aria-label="Search"', 'aria-label="   "', 1)
    assert "input: missing label" in dom_accessibility_problems(blank)

    untitled = _GOOD_PAGE.replace(
        '<button type="button" title="Details"></button>',
        '<button type="button" title="  "></button>',
        1,
    )
    assert "button: missing accessible name" in dom_accessibility_problems(untitled)


@pytest.mark.parametrize("page", PAGES, ids=[page.name for page in PAGES])
def test_static_page_meets_dom_accessibility_rules(page):
    """Every web/*.html page passes the offline DOM rules."""
    problems = dom_accessibility_problems(page.read_text(encoding="utf-8"))
    assert problems == []
