"""Offline coverage tests for flow.py data fetchers, AI helpers, and CLI.

All market-data, cache, and model interactions are mocked or use in-process
fakes. No network or model calls are made.
"""

import json
import os
import runpy
import sys
import types
import unittest
from collections import namedtuple
from datetime import date, datetime, timedelta
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

import pandas as pd

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import flow

FLOW_PATH = os.path.join(os.path.dirname(os.path.dirname(__file__)), "flow.py")


class _Calendar:
    """Minimal calendar object with an iterable mapping interface."""

    def __init__(self, values):
        self.values = values

    def to_dict(self):
        raise RuntimeError("no to_dict")

    def keys(self):
        return self.values.keys()

    def __getitem__(self, key):
        return self.values[key]

    def __iter__(self):
        return iter(self.values)


class _BadIsoDate(datetime):
    """Datetime whose ISO conversion always fails."""

    def isoformat(self, *args, **kwargs):
        raise RuntimeError("cannot format")


class _RawOptionChain:
    """Non-iterable option chain used to exercise the raw fallback."""

    def __iter__(self):
        raise TypeError("not iterable")


class _BadDiv:
    """Truthy value that fails on division and float conversion."""

    def __bool__(self):
        return True

    def __truediv__(self, other):
        raise TypeError("cannot divide")

    def __float__(self):
        raise TypeError("cannot float")


class _BadFrame(pd.DataFrame):
    """DataFrame whose copy operation fails."""

    def copy(self, *args, **kwargs):
        raise RuntimeError("cannot copy")


class _BadKeysDict(dict):
    """Dict whose keys() method fails during sorting."""

    def keys(self):
        raise RuntimeError("cannot list keys")


class _NonDictMetricsDict(dict):
    """Dict whose get() returns non-dict metrics."""

    def get(self, key, default=None):
        return [1, 2]


def _price_frame(days=60):
    base = datetime(2024, 1, 1)
    return pd.DataFrame(
        {
            "Date": [base + timedelta(days=i) for i in range(days)],
            "Close": [100 + i for i in range(days)],
            "Volume": [1000 + i for i in range(days)],
        }
    )


def _run_flow_main(argv):
    """Run flow.py's __main__ block in-process and return its exit code."""

    original_stderr = sys.stderr
    try:
        with patch.object(sys, "argv", argv):
            try:
                runpy.run_path(FLOW_PATH, run_name="__main__")
            except SystemExit as exc:
                return exc.code
            return None
    finally:
        sys.stderr = original_stderr


class TestEnsureOllama(unittest.TestCase):
    def test_host_override_and_defaults(self):
        fake_ollama = types.ModuleType("ollama")
        fake_ollama.chat = lambda **kwargs: None
        fake_ollama.ChatResponse = type("ChatResponse", (), {})

        with (
            patch.object(flow, "_CHAT", None),
            patch.object(flow, "_CHAT_RESPONSE", None),
            patch.dict(sys.modules, {"ollama": fake_ollama}),
            patch.dict(os.environ, {"OOBIR_AI_ENABLED": "true"}, clear=True),
        ):
            flow.ensure_ollama("http://example.test:11434")

            self.assertEqual(os.environ["OLLAMA_HOST"], "http://example.test:11434")
            self.assertEqual(os.environ["OLLAMA_URL"], "http://example.test:11434")
            self.assertEqual(os.environ["OLLAMA_BASE_URL"], "http://example.test:11434")
            self.assertIs(flow._CHAT, fake_ollama.chat)
            self.assertIs(flow._CHAT_RESPONSE, fake_ollama.ChatResponse)

    def test_default_host_and_missing_chat_response(self):
        fake_ollama = types.ModuleType("ollama")
        fake_ollama.chat = lambda **kwargs: None

        with (
            patch.object(flow, "_CHAT", None),
            patch.object(flow, "_CHAT_RESPONSE", "sentinel"),
            patch.dict(sys.modules, {"ollama": fake_ollama}),
            patch.dict(os.environ, {"OOBIR_AI_ENABLED": "true"}, clear=True),
        ):
            flow.ensure_ollama()

            self.assertEqual(os.environ["OLLAMA_HOST"], flow._default_ollama)
            self.assertEqual(os.environ["OLLAMA_URL"], flow._default_ollama)
            self.assertEqual(os.environ["OLLAMA_BASE_URL"], flow._default_ollama)
            self.assertIsNone(flow._CHAT_RESPONSE)


class TestMarketDataErrorRaising(unittest.TestCase):
    def test_market_data_error_is_re_raised_when_enabled(self):
        with flow.raise_market_data_errors(), self.assertRaises(flow.MarketDataError):
            flow._maybe_raise_market_data_error(flow.MarketDataError("boom"))


class TestMarketDataFetchers(unittest.TestCase):
    @patch.object(flow.yf, "Ticker")
    def test_get_fundamentals_error_returns_none(self, mock_ticker):
        mock_ticker.side_effect = RuntimeError("provider down")
        self.assertIsNone(flow.get_fundamentals("AAPL"))

    @patch.object(flow.yf, "Ticker")
    def test_get_price_history_serializes_frame(self, mock_ticker):
        frame = pd.DataFrame({"Close": [1.0, 2.0]})
        mock_ticker.return_value.history.return_value = frame

        result = json.loads(flow.get_price_history("AAPL"))

        self.assertEqual(result["data"][0]["Close"], 1.0)

    @patch.object(flow.yf, "Ticker")
    def test_get_analyst_price_targets_dict_and_fallback(self, mock_ticker):
        mock_ticker.return_value.analyst_price_targets = {"high": 200}
        self.assertEqual(flow.get_analyst_price_targets("AAPL"), {"high": 200})

        raw = object()
        mock_ticker.return_value.analyst_price_targets = raw
        self.assertIs(flow.get_analyst_price_targets("AAPL"), raw)

    @patch.object(flow.yf, "Ticker")
    def test_get_analyst_price_targets_error_returns_none(self, mock_ticker):
        mock_ticker.side_effect = RuntimeError("provider down")
        self.assertIsNone(flow.get_analyst_price_targets("AAPL"))

    @patch.object(flow.yf, "Ticker")
    def test_get_calendar_to_dict_path(self, mock_ticker):
        mock_ticker.return_value.calendar = SimpleNamespace(
            to_dict=lambda: {"Earnings Date": "2024-01-01"}
        )
        self.assertEqual(flow.get_calendar("AAPL"), {"Earnings Date": "2024-01-01"})

    @patch.object(flow.yf, "Ticker")
    def test_get_calendar_converts_dates(self, mock_ticker):
        mock_ticker.return_value.calendar = _Calendar(
            {"Earnings Date": date(2024, 1, 1), "Name": "Example"}
        )
        self.assertEqual(
            flow.get_calendar("AAPL"),
            {"Earnings Date": "2024-01-01", "Name": "Example"},
        )

    @patch.object(flow.yf, "Ticker")
    def test_get_calendar_falls_back_to_raw_dict(self, mock_ticker):
        bad_date = _BadIsoDate(2024, 1, 1)
        mock_ticker.return_value.calendar = _Calendar({"Earnings Date": bad_date})

        result = flow.get_calendar("AAPL")

        self.assertIs(result["Earnings Date"], bad_date)

    @patch.object(flow.yf, "Ticker")
    def test_get_calendar_error_returns_none(self, mock_ticker):
        mock_ticker.side_effect = RuntimeError("provider down")
        self.assertIsNone(flow.get_calendar("AAPL"))

    @patch.object(flow.yf, "Ticker")
    def test_get_quarterly_income_stmt_dict_and_fallback(self, mock_ticker):
        frame = pd.DataFrame({"Total Revenue": [100.0]}, index=["2024-03-31"])
        mock_ticker.return_value.quarterly_income_stmt = frame
        self.assertEqual(
            flow.get_quarterly_income_stmt("AAPL"),
            {"2024-03-31": {"Total Revenue": 100.0}},
        )

        raw = MagicMock()
        raw.index.astype.side_effect = RuntimeError("cannot convert")
        mock_ticker.return_value.quarterly_income_stmt = raw
        self.assertIs(flow.get_quarterly_income_stmt("AAPL"), raw)

    @patch.object(flow.yf, "Ticker")
    def test_get_quarterly_income_stmt_error_returns_none(self, mock_ticker):
        mock_ticker.side_effect = RuntimeError("provider down")
        self.assertIsNone(flow.get_quarterly_income_stmt("AAPL"))

    @patch.object(flow.yf, "Ticker")
    def test_get_option_chain_list_and_raw_fallbacks(self, mock_ticker):
        Contract = namedtuple("Contract", "strike")
        mock_chain = MagicMock()
        mock_chain.calls = [Contract(100), {"strike": 110}]
        mock_ticker.return_value.option_chain.return_value = mock_chain
        mock_ticker.return_value.options = ["2024-01-19"]

        self.assertEqual(
            flow.get_option_chain("AAPL"), [{"strike": 100}, {"strike": 110}]
        )

        raw_chain = _RawOptionChain()
        mock_chain.calls = raw_chain
        self.assertIs(flow.get_option_chain("AAPL"), raw_chain)

    @patch.object(flow.yf, "Ticker")
    def test_get_news_success_and_error(self, mock_ticker):
        mock_ticker.return_value.get_news.return_value = [{"title": "News"}]
        self.assertEqual(flow.get_news("AAPL"), [{"title": "News"}])
        mock_ticker.return_value.get_news.assert_called_once_with(count=5, tab="news")

        mock_ticker.side_effect = RuntimeError("provider down")
        self.assertIsNone(flow.get_news("AAPL"))

    @patch.object(flow.yf, "Ticker")
    def test_get_balance_sheet_dict_and_fallback(self, mock_ticker):
        frame = pd.DataFrame({"Total Assets": [100.0]}, index=["2024-12-31"])
        mock_ticker.return_value.get_balance_sheet.return_value = frame
        self.assertEqual(
            flow.get_balance_sheet("AAPL"),
            {"2024-12-31": {"Total Assets": 100.0}},
        )

        raw = MagicMock()
        raw.index.astype.side_effect = RuntimeError("cannot convert")
        mock_ticker.return_value.get_balance_sheet.return_value = raw
        self.assertIs(flow.get_balance_sheet("AAPL"), raw)

    @patch.object(flow.yf, "Ticker")
    def test_get_balance_sheet_error_returns_none(self, mock_ticker):
        mock_ticker.side_effect = RuntimeError("provider down")
        self.assertIsNone(flow.get_balance_sheet("AAPL"))


class TestBalanceSheetEdgeCases(unittest.TestCase):
    def test_dataframe_copy_failure_returns_none(self):
        self.assertEqual(
            flow._latest_balance_sheet_slice(_BadFrame({"a": [1]})), (None, None)
        )

    def test_unparseable_period_key_is_used_as_is(self):
        metrics, period = flow._latest_balance_sheet_slice(
            {"not-a-date": {"Total Assets": 1}}
        )
        self.assertEqual(period, "not-a-date")
        self.assertEqual(metrics, {"Total Assets": 1})

    def test_non_dict_metrics_returns_none(self):
        balance_sheet = _NonDictMetricsDict({"2024": {"Total Assets": 1}})
        self.assertEqual(flow._latest_balance_sheet_slice(balance_sheet), (None, None))

    def test_round_failure_is_ignored(self):
        metrics, _ = flow._summarize_balance_sheet_for_prompt(
            {"Total Assets": _BadDiv(), "Cash": 5}
        )
        self.assertEqual(metrics, {"cash": 5.0})

    def test_non_numeric_metrics_return_none(self):
        self.assertEqual(
            flow._summarize_balance_sheet_for_prompt({"Total Assets": _BadDiv()}),
            (None, "latest"),
        )


class TestAIHelpers(unittest.TestCase):
    @patch.object(flow, "get_balance_sheet", side_effect=RuntimeError("boom"))
    def test_balance_sheet_analysis_error_returns_none(self, _mock):
        self.assertIsNone(flow.get_ai_balance_sheet_analysis("AAPL"))

    @patch.object(flow, "_CHAT")
    @patch.object(flow, "ensure_ollama")
    @patch.object(flow, "get_fundamentals")
    def test_fundamental_analysis_handles_invalid_json(
        self, mock_fundamentals, _mock_ensure, mock_chat
    ):
        mock_fundamentals.return_value = "not-json"
        mock_chat.return_value = SimpleNamespace(
            message=SimpleNamespace(content="analysis")
        )

        self.assertEqual(flow.get_ai_fundamental_analysis("AAPL"), "analysis")

    @patch.object(flow, "_chat_completion")
    @patch.object(flow, "_ensure_chat_backend")
    @patch.object(flow, "get_fundamentals")
    def test_fundamental_analysis_matches_alternate_key_casing(
        self, mock_fundamentals, _mock_ensure, mock_chat
    ):
        mock_fundamentals.return_value = json.dumps(
            {"Symbol": "AAPL", "MarketCap": 3_000_000_000_000}
        )
        mock_chat.return_value = SimpleNamespace(
            message=SimpleNamespace(content="analysis")
        )

        self.assertEqual(flow.get_ai_fundamental_analysis("AAPL"), "analysis")

        messages = mock_chat.call_args.kwargs["messages"]
        summary = json.loads(messages[1]["content"].split("\n", 1)[1])
        fundamentals_summary = summary["fundamentals_summary"]
        self.assertEqual(fundamentals_summary["symbol"], "AAPL")
        self.assertEqual(fundamentals_summary["marketCap"], 3_000_000_000_000)
        self.assertEqual(fundamentals_summary["marketCapBillions"], 3000.0)


class TestIncomeStatementAnalysis(unittest.TestCase):
    def _call(self, statement, content="Revenue & Profitability: ok"):
        response = SimpleNamespace(message=SimpleNamespace(content=content))
        with (
            patch.object(flow, "get_quarterly_income_stmt", return_value=statement),
            patch.object(flow, "ensure_ollama"),
            patch.object(flow, "_CHAT", return_value=response),
        ):
            return flow.get_ai_quarterly_income_stm_analysis("AAPL")

    def test_dataframe_input_and_valid_response(self):
        frame = pd.DataFrame(
            {
                "Total Revenue": [1000.0],
                "Gross Profit": [500.0],
                "Operating Income": [200.0],
                "Net Income": [100.0],
                "Diluted EPS": [1.5],
            },
            index=["2024-03-31"],
        )
        raw = (
            "Revenue & Profitability: revenue $1,000, net $100\n"
            "Margins: gross 50%, operating 20%, net 10%\n"
            "Earnings: EPS 1.50\n"
            "Verdict: INCONCLUSIVE"
        )

        self.assertEqual(self._call(frame, raw), raw)

    def test_dataframe_copy_failure_returns_unavailable(self):
        self.assertEqual(
            self._call(_BadFrame({"Total Revenue": [1.0]})),
            "Income statement data unavailable for analysis.",
        )

    def test_non_dict_and_non_dict_metrics_return_unavailable(self):
        self.assertEqual(
            self._call("not-a-statement"),
            "Income statement data unavailable for analysis.",
        )
        self.assertEqual(
            self._call({"2024": [1, 2]}),
            "Income statement data unavailable for analysis.",
        )

    def test_sort_failure_uses_flat_metrics(self):
        statement = _BadKeysDict({"Total Revenue": 1000, "Net Income": 100})
        result = self._call(statement, "short")

        self.assertIn("Revenue & Profitability:", result)
        self.assertIn("Verdict:", result)

    def test_empty_summary_returns_unavailable(self):
        self.assertEqual(
            self._call({"Unrecognized": 1}),
            "Income statement data unavailable for analysis.",
        )

    def test_bad_numeric_values_are_ignored(self):
        statement = {
            "2024-03-31": {
                "Total Revenue": 1000,
                "Gross Profit": _BadDiv(),
                "Operating Income": _BadDiv(),
                "Net Income": _BadDiv(),
                "Diluted EPS": _BadDiv(),
            }
        }

        result = self._call(statement, "short")

        self.assertIn("revenue $1,000", result)
        self.assertIn("Verdict: INCONCLUSIVE", result)

    def test_invalid_raw_responses_are_rendered(self):
        statement = {"2024-03-31": {"Total Revenue": 1000, "Net Income": 200}}

        for content in (
            None,
            "Revenue & Profitability: only two lines",
            "Alpha: one\nBeta: two\nGamma: three\nDelta: four",
        ):
            result = self._call(statement, content)
            self.assertIn("Revenue & Profitability:", result)
            self.assertIn("Verdict:", result)

    def test_unexpected_error_returns_none(self):
        with patch.object(
            flow, "get_quarterly_income_stmt", side_effect=RuntimeError("boom")
        ):
            self.assertIsNone(flow.get_ai_quarterly_income_stm_analysis("AAPL"))


class TestTechnicalIndicatorsCoverage(unittest.TestCase):
    def test_compute_indicators_swallows_bad_data(self):
        frame = pd.DataFrame({"Close": ["x"] * 60, "Volume": [1] * 60})

        indicators = flow._compute_technical_indicators(frame)

        self.assertTrue(all(value is None for value in indicators.values()))

    def test_calculate_handles_none_short_and_missing_columns(self):
        self.assertEqual(flow._calculate_technical_indicators(None), "")
        self.assertEqual(flow._calculate_technical_indicators(_price_frame(10)), "")
        self.assertEqual(
            flow._calculate_technical_indicators(pd.DataFrame({"Close": [1.0] * 60})),
            "",
        )

    def test_calculate_bearish_oversold_and_low_volume(self):
        closes = [100 - i for i in range(60)]
        volumes = [1000] * 59 + [1]
        text = flow._calculate_technical_indicators(
            pd.DataFrame({"Close": closes, "Volume": volumes})
        )

        self.assertIn("Price is BELOW 20-day SMA", text)
        self.assertIn("20-day SMA < 50-day SMA (bearish)", text)
        self.assertIn("Oversold (RSI < 30)", text)
        self.assertIn("MACD < Signal (bearish)", text)
        self.assertIn("Volume 0.0x average (LOW)", text)

    def test_calculate_neutral_rsi(self):
        closes = [100 + (1 if i % 2 else -1) for i in range(60)]
        text = flow._calculate_technical_indicators(
            pd.DataFrame({"Close": closes, "Volume": [1000] * 60})
        )

        self.assertIn("Neutral", text)

    def test_calculate_above_upper_band_and_high_volume(self):
        closes = [100] * 59 + [120]
        volumes = [1000] * 59 + [100000]
        text = flow._calculate_technical_indicators(
            pd.DataFrame({"Close": closes, "Volume": volumes})
        )

        self.assertIn("Price above upper band", text)
        self.assertIn("average (HIGH)", text)

    def test_calculate_below_lower_band(self):
        closes = [100] * 59 + [80]
        text = flow._calculate_technical_indicators(
            pd.DataFrame({"Close": closes, "Volume": [1000] * 60})
        )

        self.assertIn("Price below lower band", text)

    def test_calculate_swallows_calculation_error(self):
        frame = pd.DataFrame({"Close": ["x"] * 60, "Volume": [1] * 60})

        self.assertEqual(flow._calculate_technical_indicators(frame), "")


class TestAIErrorPaths(unittest.TestCase):
    @patch.object(flow, "get_price_history", side_effect=RuntimeError("boom"))
    def test_technical_analysis_error_returns_none(self, _mock):
        self.assertIsNone(flow.get_ai_technical_analysis("AAPL"))

    @patch.object(
        flow, "get_ai_action_recommendation", side_effect=RuntimeError("boom")
    )
    def test_sentence_recommendation_error_returns_none(self, _mock):
        self.assertIsNone(flow.get_ai_action_recommendation_sentence("AAPL"))

    @patch.object(
        flow, "get_ai_action_recommendation", side_effect=RuntimeError("boom")
    )
    def test_single_word_recommendation_error_returns_none(self, _mock):
        self.assertIsNone(flow.get_ai_action_recommendation_single_word("AAPL"))

    @patch("db.get_cached_data")
    @patch.object(flow, "_CHAT")
    @patch.object(flow, "ensure_ollama")
    def test_news_sentiment_uses_cached_news(self, _mock_ensure, mock_chat, mock_cache):
        mock_cache.return_value = [{"content": {"summary": "Cached summary"}}]
        mock_chat.return_value = SimpleNamespace(
            message=SimpleNamespace(content="positive")
        )

        self.assertEqual(flow.get_ai_news_sentiment("AAPL"), "positive")


class TestTradingStrategyCoverage(unittest.TestCase):
    @patch.object(flow, "get_analyst_price_targets", return_value=None)
    @patch.object(flow, "get_price_history")
    def test_rsi_approaching_overbought_branch(self, mock_price, _mock_targets):
        rows = [
            {
                "Date": (datetime(2024, 1, 1) + timedelta(days=i)).isoformat(),
                "Close": 100.0,
            }
            for i in range(25)
        ]
        mock_price.return_value = json.dumps({"data": rows})
        indicators = {
            "sma_20": 100.0,
            "sma_50": 100.0,
            "rsi": 65.0,
            "macd": 0.5,
            "macd_signal": 1.0,
            "bb_upper": 120.0,
            "bb_lower": 80.0,
        }

        with patch.object(
            flow, "_compute_technical_indicators", return_value=indicators
        ):
            result = json.loads(flow.get_trading_strategy("AAPL"))

        self.assertIn("RSI approaching overbought", result["signals"])


class TestFlowMain(unittest.TestCase):
    def test_list_flag_lists_functions(self):
        self.assertEqual(_run_flow_main(["flow.py", "--list"]), 0)

    def test_missing_ticker_exits_with_error(self):
        self.assertEqual(_run_flow_main(["flow.py"]), 1)

    def test_unknown_function_exits_with_error(self):
        self.assertEqual(_run_flow_main(["flow.py", "AAPL", "not_a_function"]), 1)

    def test_runs_pure_function_and_prints_result(self):
        fake_ollama = types.ModuleType("ollama")
        fake_ollama.chat = lambda **kwargs: None
        fake_ollama.ChatResponse = type("ChatResponse", (), {})

        with patch.dict(sys.modules, {"ollama": fake_ollama}):
            self.assertIsNone(_run_flow_main(["flow.py", "1000", "_safe_float"]))

    def test_function_error_is_reported(self):
        fake_ollama = types.ModuleType("ollama")
        fake_ollama.chat = lambda **kwargs: None
        fake_ollama.ChatResponse = type("ChatResponse", (), {})

        with patch.dict(sys.modules, {"ollama": fake_ollama}):
            self.assertIsNone(
                _run_flow_main(["flow.py", "not-a-number", "_format_ratio"])
            )


if __name__ == "__main__":
    unittest.main()
