"""Static accessibility checks for the shared web UI.

These guard the briefing-page polish: page titles, one heading, labeled
controls, named charts, 44px targets, scrolling tables, and WCAG AA text
colors. They stay static so the existing pytest job can run them.
"""

import re
import unittest
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
WEB_DIR = REPO_ROOT / "web"
PAGES = sorted(path.name for path in WEB_DIR.glob("*.html"))
SOURCES = sorted(WEB_DIR.glob("*.html")) + sorted(WEB_DIR.glob("*.css"))
SOURCES += sorted(WEB_DIR.glob("*.js"))

# Text colors that fail AA on the surface they were used on.
BANNED_TEXT_COLORS = (
    "10b981",
    "22c55e",
    "34a853",
    "34d399",
    "ea4335",
    "ef4444",
    "9ca3af",
    "94a3b8",
    "484f58",
    "b1bac4",
    "999",
    "999999",
)


def _channel(value: float) -> float:
    value = value / 255
    if value <= 0.04045:
        return value / 12.92
    return ((value + 0.055) / 1.055) ** 2.4


def _luminance(hex_color: str) -> float:
    hex_color = hex_color.lstrip("#")
    red = int(hex_color[0:2], 16)
    green = int(hex_color[2:4], 16)
    blue = int(hex_color[4:6], 16)
    return 0.2126 * _channel(red) + 0.7152 * _channel(green) + 0.0722 * _channel(blue)


def _contrast(foreground: str, background: str) -> float:
    lighter = max(_luminance(foreground), _luminance(background))
    darker = min(_luminance(foreground), _luminance(background))
    return (lighter + 0.05) / (darker + 0.05)


def _markup(html: str) -> str:
    """Drop scripts so generated templates are not parsed as page chrome."""
    return re.sub(
        r"<script\b[^>]*>.*?</script>",
        "",
        html,
        flags=re.IGNORECASE | re.DOTALL,
    )


def _visible_text(fragment: str) -> str:
    text = re.sub(r"<[^>]+>", " ", fragment)
    return " ".join(text.split())


class TestPageChrome(unittest.TestCase):
    """Every page keeps a title, one heading, and the shared document setup."""

    def test_every_page_has_a_title(self):
        """Titles follow the briefing page's 'Name — OOBIR' pattern."""
        problems = []
        for name in PAGES:
            html = (WEB_DIR / name).read_text(encoding="utf-8")
            match = re.search(r"<title>(.*?)</title>", html, flags=re.DOTALL)
            title = " ".join(match.group(1).split()) if match else ""
            if not title.endswith("— OOBIR"):
                problems.append(f"{name}: {title!r}")
        self.assertEqual(problems, [])

    def test_every_page_has_one_visible_heading(self):
        """One non-empty h1 matches the briefing page's single page title."""
        problems = []
        for name in PAGES:
            html = _markup((WEB_DIR / name).read_text(encoding="utf-8"))
            headings = [
                _visible_text(text)
                for text in re.findall(r"<h1\b[^>]*>(.*?)</h1>", html, flags=re.DOTALL)
            ]
            filled = [text for text in headings if text]
            if len(filled) != 1:
                problems.append(f"{name}: {filled}")
        self.assertEqual(problems, [])

    def test_images_and_charts_have_names(self):
        """Images need alt text and canvases need an accessible name."""
        problems = []
        for path in SOURCES:
            text = path.read_text(encoding="utf-8")
            for match in re.finditer(r"<img\b[^>]*>", text, flags=re.IGNORECASE):
                if not re.search(r"\balt\s*=", match.group(0), flags=re.IGNORECASE):
                    problems.append(f"{path.name}: img without alt")
            for match in re.finditer(r"<canvas\b[^>]*>", text, flags=re.IGNORECASE):
                tag = match.group(0)
                if "aria-label=" not in tag and "aria-labelledby=" not in tag:
                    problems.append(f"{path.name}: {tag[:80]}")
        self.assertEqual(problems, [])


class TestControls(unittest.TestCase):
    """Form controls and buttons expose an accessible name."""

    def test_fields_have_labels(self):
        """Each input, select, and textarea is labeled or wrapped."""
        problems = []
        for name in PAGES:
            html = (WEB_DIR / name).read_text(encoding="utf-8")
            markup = _markup(html)
            for match in re.finditer(
                r"<(input|select|textarea)\b([^>]*)>",
                markup,
                flags=re.IGNORECASE | re.DOTALL,
            ):
                attrs = match.group(2)
                if re.search(r'\btype\s*=\s*"hidden"', attrs, flags=re.IGNORECASE):
                    continue
                if re.search(r"\baria-label(ledby)?\s*=", attrs, flags=re.IGNORECASE):
                    continue
                window = markup[max(0, match.start() - 800) : match.start()]
                opens = [item.start() for item in re.finditer(r"<label\b", window)]
                closes = [item.start() for item in re.finditer(r"</label>", window)]
                if opens and (not closes or opens[-1] > closes[-1]):
                    continue
                id_match = re.search(r'\bid\s*=\s*"([^"]+)"', attrs)
                control_id = id_match.group(1) if id_match else ""
                if control_id and re.search(
                    rf'<label\b[^>]*\bfor="{re.escape(control_id)}"',
                    markup,
                    flags=re.IGNORECASE,
                ):
                    continue
                problems.append(f"{name}: {match.group(1)} {control_id}".strip())
        self.assertEqual(problems, [])

    def test_buttons_have_accessible_names(self):
        """A button needs text, an aria-label, or a title."""
        problems = []
        for name in PAGES:
            markup = _markup((WEB_DIR / name).read_text(encoding="utf-8"))
            for match in re.finditer(
                r"<button\b([^>]*)>(.*?)</button>",
                markup,
                flags=re.IGNORECASE | re.DOTALL,
            ):
                attrs, inner = match.group(1), match.group(2)
                named = re.search(
                    r'\b(?:aria-label|title)\s*=\s*"[^"]+"',
                    attrs,
                    flags=re.IGNORECASE,
                )
                if not _visible_text(inner) and not named:
                    problems.append(f"{name}: {attrs.strip()[:60]}")
        self.assertEqual(problems, [])


class TestResponsiveAndContrast(unittest.TestCase):
    """Shared CSS keeps touch targets, scrolling tables, and AA colors."""

    def test_shared_css_sets_tap_targets_and_scrolling_tables(self):
        """Mobile tables scroll and controls keep a 44px minimum."""
        css = (WEB_DIR / "styles.css").read_text(encoding="utf-8")
        self.assertIn("min-height: 44px", css)
        self.assertIn("min-width: 44px", css)
        self.assertIn("overflow-x: auto !important", css)
        self.assertIn("h1.page-title", css)
        self.assertRegex(
            css,
            r"@media \(max-width: 768px\)[\s\S]*?\.app-nav a \{[\s\S]*?min-height: 44px",
        )

    def test_known_pairs_meet_aa(self):
        """The shared text and button colors clear a 4.5:1 ratio."""
        pairs = [
            ("#848d97", "#0d1117"),
            ("#848d97", "#161b22"),
            ("#c9d1d9", "#161b22"),
            ("#848d97", "#1c2128"),
            ("#4b5563", "#ffffff"),
            ("#4b5563", "#f8fafc"),
            ("#4b5563", "#f9fafb"),
            ("#9aa0a6", "#0d1117"),
            ("#9aa0a6", "#1f1f1f"),
            ("#9aa0a6", "#121212"),
            ("#ffffff", "#137333"),
            ("#ffffff", "#047857"),
            ("#ffffff", "#1557b0"),
            ("#ffffff", "#1d4ed8"),
            ("#ffffff", "#b91c1c"),
            ("#ffffff", "#166534"),
            ("#ffffff", "#15803d"),
            ("#0d1117", "#bbf7d0"),
            ("#0d1117", "#fecaca"),
            ("#137333", "#ffffff"),
            ("#b91c1c", "#ffffff"),
            ("#047857", "#ffffff"),
            ("#202124", "#ffffff"),
            ("#5f6368", "#ffffff"),
            ("#1f2937", "#ffffff"),
            ("#3c4043", "#f8f9fa"),
            ("#3c4043", "#ffffff"),
            ("#f8fafc", "#292a2d"),
            ("#cbd5e1", "#292a2d"),
            ("#f8fafc", "#1e293b"),
            ("#1a73e8", "#ffffff"),
            ("#ffffff", "#1557b0"),
        ]
        failures = [
            f"{fg} on {bg} = {_contrast(fg, bg):.2f}"
            for fg, bg in pairs
            if _contrast(fg, bg) < 4.5
        ]
        self.assertEqual(failures, [])

    def test_results_search_and_summary_stay_readable_in_dark_theme(self):
        """Dark theme must not paint light text on the white results summary.

        Compact search inputs also need an explicit fill color. The user agent
        sets input text to fieldtext, which stays near-black on the dark pill.
        """
        css = (WEB_DIR / "styles.css").read_text(encoding="utf-8")
        self.assertIn("-webkit-text-fill-color: #f8fafc", css)
        self.assertIn("-webkit-text-fill-color: #202124", css)
        self.assertIn('[data-theme="dark"] .stock-header h1', css)
        self.assertIn('[data-theme="dark"] .stock-header .stock-price', css)
        self.assertIn(".header-right", css)
        self.assertIn(".results-header .theme-toggle", css)
        self.assertNotIn(
            '[data-theme="dark"] .stock-header .stock-price {\n    color: #e8eaed;',
            css,
        )

    def test_low_contrast_text_colors_are_gone(self):
        """Muted grays and bright status colors are not used as text."""
        pattern = re.compile(
            r"(?i)(?<![\w-])color\s*:\s*['\"]?#("
            + "|".join(BANNED_TEXT_COLORS)
            + r")\b"
        )
        problems = []
        for path in SOURCES:
            for match in pattern.finditer(path.read_text(encoding="utf-8")):
                line = path.read_text(encoding="utf-8")[: match.start()].count("\n") + 1
                problems.append(f"{path.name}:{line}: {match.group(0)}")
        self.assertEqual(problems, [])


if __name__ == "__main__":
    unittest.main()
