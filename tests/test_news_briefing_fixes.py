"""Offline regressions for the Dec 7 news and Market Briefing fixes."""

import json
import unittest
from datetime import UTC, datetime
from pathlib import Path
from unittest.mock import MagicMock, patch

import pandas as pd
from fastapi import HTTPException
from fastapi.testclient import TestClient

import flow_api
from routers import market_data

FIXTURES = Path(__file__).resolve().parent / "fixtures"


def fixture(name):
    return json.loads((FIXTURES / name).read_text(encoding="utf-8"))


class TestNewsNormalization(unittest.TestCase):
    """The /api/news route normalizes both yfinance shapes after caching."""

    def setUp(self):
        self.client = TestClient(flow_api.app)

    def test_nested_fixture_is_normalized_without_losing_original_fields(self):
        payload = fixture("news-AAPL-live-nested.json")
        with patch.object(market_data.flow_api, "with_cache", return_value=payload):
            response = self.client.get("/api/news/AAPL")

        self.assertEqual(response.status_code, 200)
        items = response.json()
        self.assertEqual(len(items), len(payload))
        for item in items:
            with self.subTest(title=item.get("title")):
                self.assertTrue(item["title"].strip())
                self.assertTrue(item["source"])
                self.assertTrue(item["link"].startswith("https://"))
                parsed = datetime.fromisoformat(item["publishedAt"])
                self.assertIsNotNone(parsed.tzinfo)
                self.assertEqual(parsed.year, 2026)
                self.assertIsInstance(item["sentimentScore"], (int, float))
                self.assertGreaterEqual(item["sentimentScore"], -1)
                self.assertLessEqual(item["sentimentScore"], 1)
                self.assertIn(item["sentimentLabel"], {"Bullish", "Bearish", "Neutral"})
                # The original nested shape must survive normalization.
                self.assertIn("content", item)
                self.assertEqual(item["title"], item["content"]["title"])

    def test_flat_legacy_shape_is_normalized(self):
        payload = [
            {
                "uuid": "abc",
                "title": "Apple beats expectations",
                "publisher": "Reuters",
                "link": "https://example.com/apple",
                "providerPublishTime": 1765100000,
            }
        ]
        with patch.object(market_data.flow_api, "with_cache", return_value=payload):
            response = self.client.get("/api/news/AAPL")

        self.assertEqual(response.status_code, 200)
        item = response.json()[0]
        self.assertEqual(item["title"], "Apple beats expectations")
        self.assertEqual(item["source"], "Reuters")
        self.assertEqual(item["link"], "https://example.com/apple")
        self.assertEqual(item["publishedAt"], "2025-12-07T09:33:20Z")
        self.assertEqual(item["sentimentLabel"], "Bullish")

    def test_untitled_items_are_dropped_and_non_lists_pass_through(self):
        payload = [
            {"content": {"title": "Has a title"}},
            {"content": {"summary": "No title at all"}},
            {"title": "   "},
            None,
            "not an item",
        ]
        with patch.object(market_data.flow_api, "with_cache", return_value=payload):
            response = self.client.get("/api/news/AAPL")
        self.assertEqual(response.status_code, 200)
        self.assertEqual([item["title"] for item in response.json()], ["Has a title"])

        for empty in (None, {"error": "provider down"}, "bad payload"):
            with patch.object(market_data.flow_api, "with_cache", return_value=empty):
                response = self.client.get("/api/news/AAPL")
            self.assertEqual(response.status_code, 200)
            self.assertEqual(response.json(), empty)


class TestHeadlineSentiment(unittest.TestCase):
    """A tiny deterministic lexicon keeps sentiment useful without AI."""

    def test_positive_and_negative_examples(self):
        for word in (
            "beat",
            "beats",
            "surge",
            "surges",
            "record",
            "rally",
            "upgrade",
            "raises",
            "growth",
            "wins",
            "jumps",
            "soars",
        ):
            with self.subTest(word=word):
                score, label = market_data.score_news_sentiment(f"Stock {word} today")
                self.assertGreater(score, 0.2)
                self.assertEqual(label, "Bullish")
        for word in (
            "falls",
            "drops",
            "plunge",
            "wipeout",
            "collapse",
            "cuts",
            "downgrade",
            "lawsuit",
            "probe",
            "investigation",
            "miss",
            "slump",
            "erases",
            "called off",
        ):
            with self.subTest(word=word):
                score, label = market_data.score_news_sentiment(f"Stock {word} today")
                self.assertLess(score, -0.2)
                self.assertEqual(label, "Bearish")

    def test_real_headlines_are_varied_and_correct(self):
        payload = fixture("news-TSLA-live-nested.json")
        scores = []
        for item in payload:
            content = item["content"]
            score, label = market_data.score_news_sentiment(
                content["title"], content.get("summary")
            )
            scores.append(score)
            if "wipeout" in content["title"]:
                self.assertEqual(label, "Bearish")
            if "called off" in content["title"]:
                self.assertEqual(label, "Bearish")
        self.assertGreater(max(scores), min(scores))
        self.assertIn(
            "Neutral",
            {
                market_data.score_news_sentiment(item["content"]["title"])[1]
                for item in payload
            },
        )

    def test_negation_flips_polarity_and_no_text_is_neutral(self):
        self.assertNotEqual(
            market_data.score_news_sentiment("Stock falls sharply"),
            market_data.score_news_sentiment("Stock does not fall sharply"),
        )
        bearish, label = market_data.score_news_sentiment("Stock falls sharply")
        self.assertEqual(label, "Bearish")
        bullish, label = market_data.score_news_sentiment("Stock does not fall")
        self.assertEqual(label, "Bullish")
        self.assertGreater(bullish, bearish)
        self.assertEqual(market_data.score_news_sentiment("", None), (0.0, "Neutral"))
        # Curly apostrophes are common in Yahoo headlines.
        self.assertEqual(
            market_data.score_news_sentiment("Don’t sell it")[1], "Bullish"
        )


class TestNewsNormalizationHelpers(unittest.TestCase):
    """Provider timestamps come in several shapes and some are unusable."""

    def test_iso_datetime_accepts_seconds_millis_and_datetimes(self):
        self.assertEqual(market_data._iso_datetime(1765100000), "2025-12-07T09:33:20Z")
        self.assertEqual(
            market_data._iso_datetime(1765100000000), "2025-12-07T09:33:20Z"
        )
        self.assertEqual(
            market_data._iso_datetime(datetime(2026, 1, 2, 3, 4, 5)),
            "2026-01-02T03:04:05Z",
        )
        self.assertEqual(
            market_data._iso_datetime(datetime(2026, 1, 2, 3, 4, 5, tzinfo=UTC)),
            "2026-01-02T03:04:05Z",
        )
        self.assertEqual(
            market_data._iso_datetime("2026-01-02T03:04:05"),
            "2026-01-02T03:04:05Z",
        )

    def test_iso_datetime_discards_unusable_values(self):
        for value in ("", "   ", "not-a-date", float("nan"), 1e20):
            with self.subTest(value=value):
                self.assertIsNone(market_data._iso_datetime(value))

    def test_content_provider_publish_time_is_used(self):
        item = {
            "content": {
                "title": "Provider timestamped headline",
                "providerPublishTime": 1765100000,
            }
        }

        normalized = market_data._normalize_news_item(item)

        self.assertEqual(normalized["publishedAt"], "2025-12-07T09:33:20Z")

    def test_price_window_skips_rows_with_no_date(self):
        rows = [
            {"Date": None, "Close": 1.0},
            {"Date": "2024-01-02", "Close": 2.0},
            {"Date": "2023-12-31", "Close": 3.0},
            "not a row",
        ]

        filtered = market_data._filter_price_rows(rows, "2024-01-01", "2024-01-31")

        self.assertEqual(filtered, [{"Date": "2024-01-02", "Close": 2.0}])


class TestBatchCalendarEndpoint(unittest.TestCase):
    def setUp(self):
        self.client = TestClient(flow_api.app)

    def test_batch_calendar_returns_live_dates_and_isolates_failures(self):
        payloads = {
            "AVGO": fixture("cal-AVGO.json"),
            "COST": fixture("cal-COST.json"),
        }

        def fake_with_cache(endpoint, symbol, flow_function):
            self.assertEqual(endpoint, "calendar")
            if symbol == "LULU":
                raise RuntimeError("provider down")
            return payloads[symbol]

        with patch.object(flow_api, "with_cache", side_effect=fake_with_cache):
            response = self.client.get("/api/batch/calendar?symbols=AVGO,COST,LULU")

        self.assertEqual(response.status_code, 200)
        data = response.json()
        self.assertEqual(set(data), {"AVGO", "COST", "LULU"})
        self.assertEqual(data["AVGO"]["Earnings Date"], ["2026-12-09"])
        self.assertEqual(data["COST"]["Earnings Average"], 4.91227)
        self.assertIn("error", data["LULU"])


class TestBatchPriceHistoryEndpoint(unittest.TestCase):
    def setUp(self):
        self.client = TestClient(flow_api.app)

    @patch("flow_api.db.set_cached_data")
    @patch("flow_api.db.get_cached_data")
    def test_get_batch_price_history_serves_union_of_tickers(self, mock_get, _mock_set):
        rows = [
            {
                "Date": "2026-12-07T00:00:00+00:00",
                "Open": 100.0,
                "High": 101.0,
                "Low": 99.0,
                "Close": 100.5,
                "Volume": 1000,
            }
        ]
        mock_get.side_effect = lambda endpoint, symbol: {"data": rows}

        response = self.client.get(
            "/api/batch/price-history?symbols=SPY,QQQ,DIA,IWM,NVDA"
        )

        self.assertEqual(response.status_code, 200)
        data = response.json()
        self.assertEqual(set(data), {"SPY", "QQQ", "DIA", "IWM", "NVDA"})
        for symbol in data:
            self.assertEqual(data[symbol], {"data": rows})

    def test_get_batch_price_history_rejects_invalid_symbols(self):
        response = self.client.get("/api/batch/price-history?symbols=AAPL,%2E%2E%2F")
        self.assertEqual(response.status_code, 400)


class TestPredictBaseline(unittest.TestCase):
    """Missing model artifacts yield a transparent trend baseline, not a 503."""

    def setUp(self):
        self.client = TestClient(flow_api.app)
        closes = pd.Series([100.0 + index for index in range(60)])
        self.frame = pd.DataFrame({"Close": closes})

    def test_missing_model_returns_baseline(self):
        with (
            patch.object(flow_api, "_ml_price_frame", return_value=self.frame),
            patch.object(
                flow_api,
                "_require_predictor",
                side_effect=HTTPException(status_code=503, detail="not trained"),
            ),
        ):
            response = self.client.get("/api/predict/AAPL?horizon=5")

        self.assertEqual(response.status_code, 200)
        payload = response.json()
        self.assertTrue(payload["baseline"])
        self.assertEqual(payload["model_version"], "baseline-trend")
        self.assertEqual(payload["direction"], "UP")
        self.assertEqual(payload["horizon_days"], 5)
        self.assertAlmostEqual(
            payload["prob_up"] + payload["prob_flat"] + payload["prob_down"], 1.0
        )
        for key in ("momentum_5d", "momentum_20d", "close_vs_sma20"):
            self.assertIn(key, payload["baseline_detail"])

    def test_trained_model_path_is_unchanged(self):
        predictor = MagicMock()
        predictor.version = "hist_gbm"
        predictor.trained_on = "2026-12-01"
        predictor.predict_proba.return_value = {"UP": 0.6, "FLAT": 0.1, "DOWN": 0.3}
        predictor.predict_direction.return_value = "UP"
        predictor.confidence.return_value = "high"
        vector = MagicMock()
        with (
            patch.object(flow_api, "_ml_price_frame", return_value=self.frame),
            patch.object(flow_api, "_require_predictor", return_value=predictor),
            patch(
                "routers.ml.ml.features.make_feature_vector",
                return_value=(vector, None),
            ),
        ):
            response = self.client.get("/api/predict/AAPL?horizon=5")

        self.assertEqual(response.status_code, 200)
        payload = response.json()
        self.assertEqual(payload["model_version"], "hist_gbm")
        self.assertEqual(payload["trained_on"], "2026-12-01")
        self.assertEqual(payload["prob_up"], 0.6)
        self.assertNotIn("baseline", payload)


class TestBatchPredictEndpoint(unittest.TestCase):
    def setUp(self):
        self.client = TestClient(flow_api.app)

    @patch("routers.ml.predict_payload")
    def test_batch_predict_uses_baseline_and_isolates_failures(self, mock_predict):
        def fake_predict(symbol, horizon):
            self.assertEqual(horizon, 5)
            if symbol == "TSLA":
                raise RuntimeError("provider down")
            return {
                "symbol": symbol,
                "direction": "UP",
                "prob_up": 0.62,
                "baseline": True,
                "model_version": "baseline-trend",
            }

        mock_predict.side_effect = fake_predict
        response = self.client.get("/api/batch/predict?symbols=AAPL,TSLA&horizon=5")

        self.assertEqual(response.status_code, 200)
        data = response.json()
        self.assertEqual(set(data), {"AAPL", "TSLA"})
        self.assertTrue(data["AAPL"]["baseline"])
        self.assertEqual(data["AAPL"]["prob_up"], 0.62)
        self.assertIn("error", data["TSLA"])


class TestWebPageContracts(unittest.TestCase):
    """Static checks for the two browser pages changed in this fix."""

    def test_news_timeline_reads_normalized_fields_without_random_sentiment(self):
        html = (FIXTURES.parent.parent / "web" / "news-timeline.html").read_text(
            encoding="utf-8"
        )
        self.assertNotIn("Math.random", html)
        self.assertNotIn("MOCK_NEWS", html)
        self.assertNotIn("No title", html)
        self.assertNotIn("Source unknown", html)
        for needle in (
            "item.title",
            "content.title",
            "item.source",
            "content.provider",
            "publishedAt",
            "content.pubDate",
            "item.link",
            "canonicalUrl",
            "sentimentScore",
            "sentimentLabel",
        ):
            self.assertIn(needle, html, f"news timeline must handle {needle}")

    def test_dashboard_uses_batch_endpoints_and_live_earnings(self):
        html = (FIXTURES.parent.parent / "web" / "dashboard.html").read_text(
            encoding="utf-8"
        )
        for needle in (
            "/api/batch/price-history",
            "/api/batch/calendar",
            "/api/batch/predict",
            "prob_up",
            "up_probability",
            "baseline",
            "Earnings Date",
            "Earnings Average",
            "localDateFromISO",
            "Data unavailable, retrying",
        ):
            self.assertIn(needle, html, f"dashboard must use {needle}")
        self.assertNotIn("UPCOMING_EARNINGS", html)
        self.assertNotIn("2026-10-", html)
        self.assertNotIn("api(`/api/price-history/${t}?days=2`)", html)
        self.assertNotIn("api(`/api/predict/${t}?horizon=5`)", html)


if __name__ == "__main__":
    unittest.main()
