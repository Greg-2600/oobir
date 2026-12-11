"""Tests for technical indicator calculation and AI technical analysis flow."""

import json
import os
import sys
import unittest
from datetime import datetime, timedelta
from unittest.mock import MagicMock, patch

import pandas as pd

# Ensure project root is on path
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import flow


class TestTechnicalIndicators(unittest.TestCase):
    def _sample_price_df(self, days: int = 60) -> pd.DataFrame:
        """Create a simple synthetic OHLCV DataFrame with upward trend and varying volume."""
        base = datetime(2024, 1, 1)
        dates = [base + timedelta(days=i) for i in range(days)]
        close = [100 + i * 0.5 for i in range(days)]  # steady uptrend
        open_ = [c - 0.3 for c in close]
        high = [c + 0.8 for c in close]
        low = [c - 0.8 for c in close]
        volume = [1_000_000 + (i % 10) * 50_000 for i in range(days)]

        df = pd.DataFrame(
            {
                "Date": dates,
                "Open": open_,
                "High": high,
                "Low": low,
                "Close": close,
                "Volume": volume,
            }
        )
        return df

    def _frame(self, closes, volumes=None) -> pd.DataFrame:
        """Build the minimal Close/Volume frame the formatter accepts."""
        if volumes is None:
            volumes = [1_000_000] * len(closes)
        return pd.DataFrame({"Close": closes, "Volume": volumes})

    def test_calculate_technical_indicators_contains_expected_sections(self):
        df = self._sample_price_df(60)
        text = flow._calculate_technical_indicators(df)  # pylint: disable=protected-access
        self.assertIsInstance(text, str)
        self.assertIn("20-day SMA", text)
        self.assertIn("50-day SMA", text)
        self.assertIn("RSI (14)", text)
        self.assertIn("MACD", text)
        self.assertIn("Bollinger Bands", text)
        self.assertIn("Current Volume", text)
        self.assertIn("5-day High", text)

    def test_short_history_skips_unavailable_moving_averages(self):
        """A 50-day SMA needs 50 rows, so 30-row histories omit both averages."""
        text = flow._calculate_technical_indicators(self._sample_price_df(30))

        self.assertNotIn("20-day SMA", text)
        self.assertNotIn("50-day SMA", text)
        self.assertIn("RSI (14)", text)
        self.assertIn("MACD", text)
        self.assertIn("Bollinger Bands", text)

    def test_unavailable_readings_only_report_defined_indicators(self):
        """Flat or missing prices and volumes never render undefined values."""
        nan = float("nan")
        cases = {
            "flat close": (
                self._frame([100.0] * 30),
                ("- MACD: 0.0000", "Price at middle band", "Current Volume"),
                ("RSI (14)", "bullish", "bearish", "nan"),
            ),
            "missing close": (
                self._frame([nan] * 30),
                ("Current Volume",),
                ("RSI (14)", "MACD", "Bollinger Bands", "5-day High", "nan"),
            ),
            "missing volume": (
                self._frame([100 + i * 0.5 for i in range(30)], [nan] * 30),
                ("RSI (14)", "MACD", "Bollinger Bands", "5-day High"),
                ("Current Volume", "20-day Avg Volume"),
            ),
        }

        for name, (frame, present, absent) in cases.items():
            with self.subTest(case=name):
                text = flow._calculate_technical_indicators(frame).lower()
                for fragment in present:
                    self.assertIn(fragment.lower(), text)
                for fragment in absent:
                    self.assertNotIn(fragment.lower(), text)

    @patch("flow._CHAT")
    @patch("flow.ensure_ollama")
    @patch("flow.get_price_history")
    def test_ai_technical_analysis_includes_indicators(
        self, mock_price, mock_ensure, mock_chat
    ):
        # Build price history JSON similar to real endpoint structure
        df = self._sample_price_df(60)
        data_records = df.copy()
        data_records["Date"] = data_records["Date"].dt.strftime("%Y-%m-%d")
        payload = {
            "symbol": "TEST",
            "data": data_records[
                ["Date", "Open", "High", "Low", "Close", "Volume"]
            ].to_dict(orient="records"),
        }
        mock_price.return_value = json.dumps(payload)

        # Mock LLM response
        response = MagicMock()
        response.message.content = "Analysis with indicators."
        mock_chat.return_value = response

        result = flow.get_ai_technical_analysis("TEST")
        self.assertIsInstance(result, str)
        self.assertGreater(len(result), 0)

        # Verify that indicators text was sent to the LLM prompt
        self.assertTrue(mock_chat.called)
        messages = mock_chat.call_args[1]["messages"]
        # Expect a system message and a user message
        roles = [m["role"] for m in messages]
        self.assertIn("system", roles)
        self.assertIn("user", roles)
        user_msg = next(m for m in messages if m["role"] == "user")
        self.assertIn("Analyze TEST technical setup", user_msg["content"])
        # The indicators block should contain SMA/RSI/MACD mentions
        self.assertRegex(
            user_msg["content"], r"20-day SMA|RSI \(14\)|MACD|Bollinger Bands"
        )


if __name__ == "__main__":
    unittest.main()
