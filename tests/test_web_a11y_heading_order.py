"""Pin the heading hierarchy fixes on the Options and Calendar pages.

Both pages used ``h3`` for their top-level cards even though the page title is
an ``h1``. Screen-reader heading navigation therefore reported a skipped
level. The cards are now ``h2`` so the outline runs h1 -> h2 with no gaps.
"""

import unittest
from pathlib import Path

from bs4 import BeautifulSoup

REPO_ROOT = Path(__file__).resolve().parent.parent
WEB_DIR = REPO_ROOT / "web"

FIXED_PAGES = ("calendar.html", "options.html")


def _headings(html: str) -> list[tuple[int, str]]:
    soup = BeautifulSoup(html, "html.parser")
    return [
        (int(tag.name[1]), tag.get_text(" ", strip=True))
        for tag in soup.find_all(["h1", "h2", "h3", "h4", "h5", "h6"])
    ]


class TestHeadingOrder(unittest.TestCase):
    """Fixed pages keep one h1 and never skip a heading level."""

    def test_pages_keep_exactly_one_h1(self):
        for name in FIXED_PAGES:
            with self.subTest(page=name):
                html = (WEB_DIR / name).read_text(encoding="utf-8")
                levels = [level for level, _ in _headings(html)]
                self.assertEqual(levels.count(1), 1, f"{name}: expected one h1")

    def test_heading_levels_do_not_skip(self):
        for name in FIXED_PAGES:
            html = (WEB_DIR / name).read_text(encoding="utf-8")
            previous = 0
            for level, text in _headings(html):
                with self.subTest(page=name, heading=text[:40]):
                    expected = 1 if previous == 0 else previous + 1
                    self.assertLessEqual(
                        level,
                        expected,
                        f"{name}: h{previous} followed by h{level}",
                    )
                previous = level

    def test_dynamic_templates_do_not_reintroduce_h3(self):
        """Calendar builds empty states in JS; keep those templates at h2 too."""
        for name in FIXED_PAGES:
            with self.subTest(page=name):
                html = (WEB_DIR / name).read_text(encoding="utf-8")
                self.assertNotIn("<h3", html)


if __name__ == "__main__":
    unittest.main()
