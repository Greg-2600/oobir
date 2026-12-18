"""Pin the heading hierarchy across the non-holdings web pages.

The Calendar, Options, and remaining top-level card pages used ``h3`` for
their top-level cards even though the page title is an ``h1``. Screen-reader
heading navigation therefore reported a skipped level. The cards are now
``h2`` so the outline runs h1 -> h2 with no gaps.

The three holdings pages touched by PR #262 are excluded until that branch
merges or closes.
"""

import unittest
from pathlib import Path

from bs4 import BeautifulSoup

REPO_ROOT = Path(__file__).resolve().parent.parent
WEB_DIR = REPO_ROOT / "web"

HOLDINGS_PAGES = frozenset({"portfolio.html", "watchlist.html", "dividends.html"})
PAGES = tuple(
    sorted(
        path.name for path in WEB_DIR.glob("*.html") if path.name not in HOLDINGS_PAGES
    )
)
# Pages whose top-level card headings were promoted from h3 to h2. Pages such
# as index.html and sectors.html nest h3 headings under an h2, which is valid.
PROMOTED_PAGES = (
    "backtest.html",
    "calendar.html",
    "compare-sectors.html",
    "correlation-matrix.html",
    "correlations.html",
    "news-timeline.html",
    "optimizer.html",
    "options.html",
    "sector-rotation.html",
)


def _headings(html: str) -> list[tuple[int, str]]:
    soup = BeautifulSoup(html, "html.parser")
    return [
        (int(tag.name[1]), tag.get_text(" ", strip=True))
        for tag in soup.find_all(["h1", "h2", "h3", "h4", "h5", "h6"])
    ]


class TestHeadingOrder(unittest.TestCase):
    """Every non-holdings page keeps one h1 and never skips a heading level."""

    def test_every_non_holdings_page_is_checked(self):
        """All web pages except the three PR #262 holdings pages are covered."""
        self.assertTrue(PAGES)
        self.assertTrue(HOLDINGS_PAGES.isdisjoint(PAGES))
        for name in PROMOTED_PAGES:
            with self.subTest(page=name):
                self.assertIn(name, PAGES)

    def test_pages_keep_exactly_one_h1(self):
        for name in PAGES:
            with self.subTest(page=name):
                html = (WEB_DIR / name).read_text(encoding="utf-8")
                levels = [level for level, _ in _headings(html)]
                self.assertEqual(levels.count(1), 1, f"{name}: expected one h1")

    def test_heading_levels_do_not_skip(self):
        for name in PAGES:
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
        """Calendar and News Timeline build empty states in JS; keep them at h2."""
        for name in PROMOTED_PAGES:
            with self.subTest(page=name):
                html = (WEB_DIR / name).read_text(encoding="utf-8")
                self.assertNotIn("<h3", html)


if __name__ == "__main__":
    unittest.main()
