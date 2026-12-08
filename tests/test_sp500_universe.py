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


class TestFetch(unittest.TestCase):
    def test_fetch_uses_wikitext_endpoint_and_user_agent(self):
        response = MagicMock()
        response.__enter__.return_value.read.return_value = WIKITEXT.encode("utf-8")
        with patch.object(
            universe.urllib.request, "urlopen", return_value=response
        ) as urlopen:
            self.assertEqual(universe.fetch_wikipedia(timeout=3), WIKITEXT)
        request = urlopen.call_args.args[0]
        self.assertEqual(request.full_url, universe.WIKIPEDIA_URL)
        self.assertTrue(request.headers["User-agent"])
        self.assertEqual(urlopen.call_args.kwargs["timeout"], 3)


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


if __name__ == "__main__":
    unittest.main()
