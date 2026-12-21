"""Offline tests for the S&P 500 constituent module.

The Wikipedia fetch is mocked with a small wikitext fixture. No network call is
made, so the parsing and fallback behavior is deterministic.
"""

import os
import sys
import tempfile
import unittest
from unittest.mock import MagicMock, patch

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import sp500_universe as universe

WIKITEXT = """\
{| class="wikitable sortable mw-collapsible" id="constituents"
|-
![[Ticker symbol|Symbol]]
! Security
|-
|| {{NyseSymbol|MMM}}
|| [[3M]]
|-
|| {{NasdaqSymbol|aapl}}
|| [[Apple Inc.]]
|-
|| {{BZX link|CBOE}}
|| [[Cboe Global Markets]]
|-
|| {{NyseSymbol|BRK.B}}
|| [[Berkshire Hathaway]]
|-
|| BF.B
|| [[Brown-Forman]]
|-
|| [[XYZ]]
|| Example link
|-
|| {{NyseSymbol|AAPL}}
|| duplicate symbol
|}
{| class="wikitable" id="other"
|-
|| {{NyseSymbol|NOPE}}
|| not a constituent
|}
"""

SYMBOLS = ["AAPL", "BF-B", "BRK-B", "CBOE", "MMM", "XYZ"]


def many_rows(count):
    """Build wikitext with a chosen number of constituent rows."""
    rows = "\n".join(
        f"|-\n|| {{{{NyseSymbol|T{i:03d}}}}}\n|| Company" for i in range(count)
    )
    return '{| class="wikitable" id="constituents"\n' + rows + "\n|}\n"


class TestParsing(unittest.TestCase):
    def test_parses_constituents_table_only(self):
        self.assertEqual(universe.parse_constituents(WIKITEXT), SYMBOLS)

    def test_missing_table_returns_nothing(self):
        self.assertEqual(universe.parse_constituents("no tables here"), [])

    def test_normalizes_symbols(self):
        self.assertEqual(universe.normalize_symbol("  brk.b "), "BRK-B")
        self.assertEqual(universe.normalize_symbol("bf.b"), "BF-B")
        self.assertEqual(set(SYMBOLS), {"AAPL", "BF-B", "BRK-B", "CBOE", "MMM", "XYZ"})

    def test_deduplicates_and_sorts(self):
        parsed = universe.parse_constituents(WIKITEXT)
        self.assertEqual(parsed, sorted(set(parsed)))
        self.assertEqual(len(parsed), 6)

    def test_symbol_from_plain_cell(self):
        self.assertEqual(universe._symbol_from_cell("  [[brk.b|Berkshire]] "), "BRK-B")
        self.assertEqual(
            universe._symbol_from_cell("{{NyseSymbol|MMM}} <!-- note -->"), "MMM"
        )
        self.assertEqual(universe._symbol_from_cell("not a symbol!"), "")

    def test_symbol_from_comment_only_or_empty_cell(self):
        self.assertEqual(universe._symbol_from_cell("<!-- removed -->"), "")
        self.assertEqual(universe._symbol_from_cell("   "), "")

    def test_first_cell_skips_attributes_and_empty_lines(self):
        row = ' style="text-align:center"\n|\n|| {{NyseSymbol|MMM}}\n|| 3M'
        self.assertEqual(universe._first_cell(row), "{{NyseSymbol|MMM}}")

    def test_first_cell_returns_none_when_no_cell_lines(self):
        self.assertIsNone(universe._first_cell(' style="text-align:center"\n|'))

    def test_unterminated_table_returns_nothing(self):
        wikitext = '{| id="constituents"\n|-\n|| {{NyseSymbol|MMM}}'
        self.assertEqual(universe.parse_constituents(wikitext), [])

    def test_rows_without_a_usable_symbol_are_skipped(self):
        unusable_cells = (
            "not a symbol!",
            "<!-- removed -->",
            "{{NyseSymbol|BAD SYMBOL}}",
            "[[Not A Symbol]]",
            "",
        )
        for cell in unusable_cells:
            with self.subTest(cell=cell):
                wikitext = (
                    '{| class="wikitable" id="constituents"\n'
                    "|-\n|| {{NyseSymbol|MMM}}\n|| 3M\n"
                    f"|-\n|| {cell}\n|| Not a company\n"
                    "|-\n|| {{NasdaqSymbol|AAPL}}\n|| Apple Inc.\n"
                    "|}\n"
                )
                self.assertEqual(universe.parse_constituents(wikitext), ["AAPL", "MMM"])


class TestFetch(unittest.TestCase):
    def test_fetch_uses_wikitext_endpoint_and_user_agent(self):
        response = MagicMock()
        response.text = WIKITEXT
        with patch.object(universe.requests, "get", return_value=response) as get:
            self.assertEqual(universe.fetch_wikipedia(timeout=3), WIKITEXT)
        get.assert_called_once_with(
            universe.WIKIPEDIA_URL,
            headers={"User-Agent": universe.USER_AGENT},
            timeout=3,
        )
        response.raise_for_status.assert_called_once_with()


class TestFallback(unittest.TestCase):
    def test_load_fallback_ignores_blanks_and_normalizes(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, "tickers.txt")
            with open(path, "w", encoding="utf-8") as handle:
                handle.write(" brk.b \n\nAAA\nAAA\nbf.b\n")
            with patch.object(universe, "FALLBACK_PATH", path):
                self.assertEqual(universe.load_fallback(), ["AAA", "BF-B", "BRK-B"])

    def test_uses_wikipedia_when_count_is_plausible(self):
        with (
            patch.object(universe, "fetch_wikipedia", return_value=many_rows(500)),
            patch.object(universe, "load_fallback", side_effect=AssertionError),
        ):
            tickers, source = universe.get_sp500_tickers()
        self.assertEqual(source, "wikipedia")
        self.assertEqual(len(tickers), 500)

    def test_network_error_falls_back_without_raising(self):
        with (
            patch.object(universe, "fetch_wikipedia", side_effect=OSError("offline")),
            patch.object(universe, "load_fallback", return_value=["AAA"]),
        ):
            self.assertEqual(universe.get_sp500_tickers(), (["AAA"], "fallback"))

    def test_implausible_count_falls_back(self):
        with (
            patch.object(universe, "fetch_wikipedia", return_value=WIKITEXT),
            patch.object(universe, "load_fallback", return_value=["AAA"]),
        ):
            self.assertEqual(universe.get_sp500_tickers(), (["AAA"], "fallback"))

    def test_too_many_symbols_falls_back(self):
        with (
            patch.object(universe, "fetch_wikipedia", return_value=many_rows(530)),
            patch.object(universe, "load_fallback", return_value=["AAA"]),
        ):
            self.assertEqual(universe.get_sp500_tickers(), (["AAA"], "fallback"))

    def test_source_env_can_disable_online_refresh(self):
        with (
            patch.dict(os.environ, {"OOBIR_SP500_SOURCE": "fallback"}),
            patch.object(
                universe,
                "fetch_wikipedia",
                side_effect=AssertionError("should not fetch"),
            ),
            patch.object(universe, "load_fallback", return_value=["AAA"]),
        ):
            self.assertEqual(universe.get_sp500_tickers(), (["AAA"], "fallback"))


class TestAdditionalParsingEdges(unittest.TestCase):
    def test_empty_input_returns_nothing(self):
        for wikitext in ("", " \n\t"):
            with self.subTest(wikitext=repr(wikitext)):
                self.assertEqual(universe.parse_constituents(wikitext), [])

    def test_cell_content_without_row_markers_is_ignored(self):
        wikitext = (
            '{| class="wikitable" id="constituents"\n'
            "|| {{NyseSymbol|MMM}}\n"
            "|| 3M\n"
            "|}\n"
        )
        self.assertEqual(universe.parse_constituents(wikitext), [])

    def test_malformed_and_empty_rows_do_not_hide_valid_constituents(self):
        wikitext = (
            '{| class="wikitable" id="constituents"\n'
            "|-\n"
            ' style="text-align:center"\n'
            "|\n"
            "|-\n"
            "! malformed header row\n"
            "|-\n"
            "|| {{NyseSymbol|MMM}}\n"
            "|| 3M\n"
            "|}\n"
        )
        self.assertEqual(universe.parse_constituents(wikitext), ["MMM"])


if __name__ == "__main__":
    unittest.main()
