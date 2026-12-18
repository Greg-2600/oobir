"""Offline tests for API symbol validation and classified error responses.

Network and yfinance calls are mocked. Successful GET payloads keep their
existing shape; only rejected input and dependency failures change status.
"""

import os
import sys
import unittest
from unittest.mock import MagicMock, patch

import psycopg2
from fastapi.testclient import TestClient
from yfinance.exceptions import YFRateLimitError

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import api_errors
import flow
import flow_api
import ml.limits


class TestSymbolValidation(unittest.TestCase):
    """Bad tickers are HTTP 400. Tickers the API already accepted still succeed."""

    def setUp(self):
        self.client = TestClient(flow_api.app)

    def test_invalid_path_symbol_is_400_with_json_detail(self):
        for path in (
            "/api/fundamentals/BAD_SYMBOL",
            "/api/price-history/AAPL;DROP",
            "/api/predict/BAD_SYMBOL",
            "/api/export/fundamentals/has%20space",
        ):
            with self.subTest(path=path):
                response = self.client.get(path)
                self.assertEqual(response.status_code, 400)
                self.assertEqual(
                    response.json(),
                    {"detail": api_errors.INVALID_SYMBOL_DETAIL},
                )

    def test_missing_api_key_is_rejected_before_symbol_validation(self):
        response = self.client.get(
            "/api/fundamentals/BAD_SYMBOL",
            headers={"X-API-Key": ""},
        )
        self.assertEqual(response.status_code, 401)
        self.assertEqual(response.json()["detail"], "Missing X-API-Key header")

    @patch("db.get_cached_data", return_value={"symbol": "BRK.B", "pe_ratio": 8.2})
    def test_dotted_hyphenated_and_index_symbols_stay_successful(self, _mock_cache):
        for symbol in ("brk.b", "BTC-USD", "^GSPC"):
            with self.subTest(symbol=symbol):
                response = self.client.get(f"/api/fundamentals/{symbol}")
                self.assertEqual(response.status_code, 200)
                self.assertEqual(response.json()["symbol"], "BRK.B")

    def test_database_and_cache_routes_reject_bad_symbols(self):
        with patch("db_timescale.get_conn") as get_conn:
            response = self.client.get("/api/fundamentals-db/BAD_SYMBOL")
        self.assertEqual(response.status_code, 400)
        self.assertEqual(response.json()["detail"], api_errors.INVALID_SYMBOL_DETAIL)
        get_conn.assert_not_called()

        with patch("db.clear_symbol_cache") as clear_symbol:
            response = self.client.delete("/api/cache/BAD_SYMBOL")
        self.assertEqual(response.status_code, 400)
        clear_symbol.assert_not_called()

    @patch("db.clear_expired_cache", return_value=3)
    @patch("db.clear_symbol_cache")
    def test_expired_cache_route_is_not_captured_by_the_symbol_route(
        self, clear_symbol, clear_expired
    ):
        response = self.client.delete("/api/cache/expired")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["deleted_entries"], 3)
        clear_expired.assert_called_once()
        clear_symbol.assert_not_called()

    def test_invalid_portfolio_and_exclude_lists_are_400(self):
        response = self.client.get("/api/decision-engine/AAPL?portfolio=MSFT,not valid")
        self.assertEqual(response.status_code, 400)
        self.assertEqual(response.json()["detail"], api_errors.INVALID_SYMBOL_DETAIL)

        response = self.client.get("/api/related-stocks/AAPL?exclude=MSFT,BAD_SYMBOL")
        self.assertEqual(response.status_code, 400)

        response = self.client.post(
            "/api/cache-flush",
            params={"symbol": "BAD_SYMBOL"},
        )
        self.assertEqual(response.status_code, 400)

    def test_batch_helper_rejects_non_string_symbols_with_400(self):
        with self.assertRaises(flow_api.HTTPException) as ctx:
            flow_api._normalize_batch_symbols(["AAPL", 12])
        self.assertEqual(ctx.exception.status_code, 400)
        self.assertIn("string", ctx.exception.detail)

    def test_batch_helper_deduplicates_normalized_symbols_in_order(self):
        self.assertEqual(
            flow_api._normalize_batch_symbols(
                [" msft ", "AAPL", "MSFT", " aapl ", "GOOGL", "googl"]
            ),
            ["MSFT", "AAPL", "GOOGL"],
        )


class TestClassifiedFailures(unittest.TestCase):
    """Dependency failures are 503 JSON. Unexpected bugs stay generic 500s."""

    def setUp(self):
        self.client = TestClient(flow_api.app)

    def test_unreadable_market_payload_is_503(self):
        with (
            patch("db.get_cached_data", return_value=None),
            patch("db.set_cached_data"),
            patch("flow.get_calendar", return_value="not-json"),
        ):
            response = self.client.get("/api/calendar/AAPL")
        self.assertEqual(response.status_code, 503)
        self.assertEqual(
            response.json(),
            {"detail": api_errors.MARKET_DATA_UNREADABLE},
        )
        self.assertNotIn("not-json", response.text)

    def test_explore_market_data_error_is_503_not_500(self):
        with patch(
            "flow_api.get_ml_price_history_payload",
            side_effect=flow.MarketDataError("provider down", retry_after=30),
        ):
            response = self.client.get("/api/predict/AAPL/explore")
        self.assertEqual(response.status_code, 503)
        self.assertEqual(response.json()["detail"], "provider down")
        self.assertEqual(response.headers["retry-after"], "30")

    def test_predict_routes_propagate_market_data_errors(self):
        for path in (
            "/api/predict/AAPL",
            "/api/predict/AAPL/backtest",
            "/api/predict/AAPL/features",
        ):
            with self.subTest(path=path):
                with patch(
                    "flow_api._ml_price_frame",
                    side_effect=flow.MarketDataError("provider down"),
                ):
                    response = self.client.get(path)
                self.assertEqual(response.status_code, 503)
                self.assertEqual(response.json()["detail"], "provider down")

    def test_predict_routes_propagate_http_exceptions(self):
        """HTTPExceptions from the ML data helper keep their status and detail."""
        for path in (
            "/api/predict/AAPL",
            "/api/predict/AAPL/backtest",
            "/api/predict/AAPL/features",
        ):
            with self.subTest(path=path):
                with (
                    patch("db.get_cached_data", return_value=None),
                    patch(
                        "flow_api._ml_price_frame",
                        side_effect=flow_api.HTTPException(
                            status_code=422,
                            detail="Insufficient history for AAPL",
                        ),
                    ),
                ):
                    response = self.client.get(path)
                self.assertEqual(response.status_code, 422)
                self.assertEqual(
                    response.json(),
                    {"detail": "Insufficient history for AAPL"},
                )

    def test_explore_busy_job_is_429(self):
        frame = MagicMock()
        with (
            patch("flow_api.get_ml_price_history_payload", return_value={"data": []}),
            patch("ml.dataset.payload_to_frame", return_value=frame),
            patch("ml.explore.explore", side_effect=ml.limits.HeavyJobBusy("busy")),
        ):
            frame.__len__.return_value = 500
            response = self.client.get("/api/predict/AAPL/explore")
        self.assertEqual(response.status_code, 429)
        self.assertIn("busy", response.json()["detail"])

    def test_export_unexpected_error_hides_the_exception_text(self):
        with patch(
            "flow_api.get_fundamentals_payload",
            side_effect=RuntimeError("secret export failure"),
        ):
            response = self.client.get("/api/export/fundamentals/AAPL?format=json")
        self.assertEqual(response.status_code, 500)
        self.assertEqual(response.json(), {"detail": "Internal server error"})
        self.assertNotIn("secret export failure", response.text)

    def test_export_market_data_error_is_503(self):
        with patch(
            "flow_api.get_price_history_payload",
            side_effect=flow.MarketDataError("provider down"),
        ):
            response = self.client.get("/api/export/price-history/AAPL?format=json")
        self.assertEqual(response.status_code, 503)
        self.assertEqual(response.json()["detail"], "provider down")

    def test_batch_errors_use_a_stable_detail_and_hide_internals(self):
        with patch(
            "flow_api.get_fundamentals_payload",
            side_effect=[{"symbol": "AAPL"}, RuntimeError("secret batch failure")],
        ):
            response = self.client.post(
                "/api/batch/fundamentals",
                json=["AAPL", "MSFT"],
            )
        self.assertEqual(response.status_code, 200)
        body = response.json()
        self.assertEqual(body["AAPL"]["symbol"], "AAPL")
        self.assertEqual(
            body["MSFT"],
            {"error": "Internal server error", "detail": "Internal server error"},
        )
        self.assertNotIn("secret batch failure", response.text)

    def test_database_outage_is_503(self):
        with patch(
            "db_timescale.get_conn",
            side_effect=psycopg2.OperationalError("connection refused to secret-host"),
        ):
            response = self.client.get("/api/fundamentals-db/sectors")
        self.assertEqual(response.status_code, 503)
        self.assertEqual(
            response.json(),
            {"detail": api_errors.SERVICE_UNAVAILABLE},
        )
        self.assertNotIn("secret-host", response.text)

    def test_database_market_data_error_propagates(self):
        conn = MagicMock()
        with (
            patch("db_timescale.get_conn", return_value=conn),
            patch(
                "db_timescale.fetch_latest_fundamentals",
                side_effect=flow.MarketDataError("provider down"),
            ),
        ):
            response = self.client.get("/api/fundamentals-db/AAPL")
        self.assertEqual(response.status_code, 503)
        self.assertEqual(response.json()["detail"], "provider down")
        conn.close.assert_called_once()

    def test_cache_database_outage_is_503(self):
        with patch(
            "db.get_cache_stats",
            side_effect=psycopg2.OperationalError("cache disk"),
        ):
            response = self.client.get("/api/cache/stats")
        # SQLite outages use sqlite3.OperationalError; a PostgreSQL error raised
        # by the cache layer is still a dependency failure.
        self.assertEqual(response.status_code, 503)
        self.assertEqual(response.json()["detail"], api_errors.SERVICE_UNAVAILABLE)

    def test_related_stocks_database_outage_is_503(self):
        with patch(
            "db_timescale.get_conn",
            side_effect=psycopg2.OperationalError("db down"),
        ):
            response = self.client.get("/api/related-stocks/AAPL")
        self.assertEqual(response.status_code, 503)
        self.assertNotIn("db down", response.text)

    def test_snapshot_section_errors_do_not_leak_exception_text(self):
        with (
            patch(
                "flow_api.get_fundamentals_payload",
                side_effect=RuntimeError("secret fundamentals"),
            ),
            patch("flow_api.get_price_history_payload", return_value={"data": []}),
            patch("flow_api.with_cache", return_value={}),
            patch(
                "flow_api.get_related_stocks_payload",
                return_value={"symbol": "AAPL", "related": []},
            ),
            patch(
                "flow_api.get_decision_engine_payload",
                return_value={"symbol": "AAPL"},
            ),
        ):
            response = self.client.get("/api/stock-snapshot/AAPL")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(
            response.json()["section_errors"]["fundamentals"],
            "Internal server error",
        )
        self.assertNotIn("secret fundamentals", response.text)


class TestMlFeaturesTopNValidation(unittest.TestCase):
    """ML features top_n is bounded before data or model work runs."""

    def setUp(self):
        self.client = TestClient(flow_api.app)

    def test_invalid_top_n_is_422_before_ml_work(self):
        with (
            patch("flow_api._ml_price_frame") as frame,
            patch("flow_api._require_predictor") as predictor,
            patch("ml.model.Predictor.feature_importance") as importance,
            patch("db.get_cached_data") as cached,
        ):
            for value in ("0", "-1", "51", "abc"):
                with self.subTest(value=value):
                    response = self.client.get(
                        f"/api/predict/AAPL/features?top_n={value}"
                    )
                    self.assertEqual(response.status_code, 422)
        frame.assert_not_called()
        predictor.assert_not_called()
        importance.assert_not_called()
        cached.assert_not_called()

    def test_omitted_top_n_keeps_default_five(self):
        predictor = MagicMock(version="test-model")
        with (
            patch("flow_api._ml_price_frame"),
            patch("flow_api._require_predictor", return_value=predictor),
            patch(
                "ml.model.Predictor.feature_importance",
                return_value=[{"feature": "ret_1", "importance": 0.5}],
            ) as importance,
        ):
            response = self.client.get("/api/predict/AAPL/features")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["model_version"], "test-model")
        importance.assert_called_once_with(predictor, 5)


class TestMlHorizonValidation(unittest.TestCase):
    """ML horizon query is bounded before any ML work runs."""

    def setUp(self):
        self.client = TestClient(flow_api.app)

    @staticmethod
    def _paths(value):
        return (
            f"/api/predict/AAPL?horizon={value}",
            f"/api/predict/AAPL/backtest?horizon={value}",
            f"/api/batch/predict?symbols=AAPL&horizon={value}",
        )

    def test_invalid_horizon_is_422_before_ml_work(self):
        with (
            patch("flow_api._ml_price_frame") as frame,
            patch("flow_api._prefetch_ml_price_history") as prefetch,
            patch("routers.ml.predict_payload") as predict,
            patch("db.get_cached_data") as cached,
        ):
            for value in ("0", "61", "abc"):
                for path in self._paths(value):
                    with self.subTest(path=path):
                        response = self.client.get(path)
                        self.assertEqual(response.status_code, 422)
        frame.assert_not_called()
        prefetch.assert_not_called()
        predict.assert_not_called()
        cached.assert_not_called()

    def test_horizon_boundaries_are_accepted(self):
        with (
            patch("flow_api._prefetch_ml_price_history"),
            patch("routers.ml.predict_payload") as predict,
            patch("db.get_cached_data", return_value=None),
            patch("db.set_cached_data"),
            patch("flow_api._ml_price_frame", return_value=MagicMock()),
            patch("ml.labels.build_labelled_frame", return_value=MagicMock()),
            patch("ml.backtest.run_backtest", return_value={"accuracy": 0.5}) as run,
        ):
            predict.side_effect = lambda symbol, horizon: {
                "symbol": symbol,
                "horizon_days": horizon,
            }
            for horizon in (1, 60):
                with self.subTest(horizon=horizon):
                    single = self.client.get(f"/api/predict/AAPL?horizon={horizon}")
                    self.assertEqual(single.status_code, 200, single.text)
                    self.assertEqual(single.json()["horizon_days"], horizon)
                    batch = self.client.get(
                        f"/api/batch/predict?symbols=AAPL&horizon={horizon}"
                    )
                    self.assertEqual(batch.status_code, 200, batch.text)
                    self.assertEqual(batch.json()["AAPL"]["horizon_days"], horizon)
                    backtest = self.client.get(
                        f"/api/predict/AAPL/backtest?horizon={horizon}"
                    )
                    self.assertEqual(backtest.status_code, 200, backtest.text)
                    self.assertEqual(
                        run.call_args.kwargs["horizon"],
                        horizon,
                    )

    def test_omitted_horizon_keeps_default_behavior(self):
        with (
            patch("flow_api._prefetch_ml_price_history"),
            patch("routers.ml.predict_payload") as predict,
        ):
            predict.return_value = {"symbol": "AAPL", "horizon_days": 5}
            single = self.client.get("/api/predict/AAPL")
            self.assertEqual(single.status_code, 200)
            predict.assert_called_with("AAPL", None)
            batch = self.client.get("/api/batch/predict?symbols=AAPL")
            self.assertEqual(batch.status_code, 200)
            predict.assert_called_with("AAPL", None)


class TestPriceHistoryWindow(unittest.TestCase):
    """Date filters accept list payloads and empty windows."""

    def setUp(self):
        self.client = TestClient(flow_api.app)

    @patch("flow_api.get_price_history_payload")
    def test_list_payload_is_filtered_instead_of_failing(self, mock_payload):
        mock_payload.return_value = [
            {"Date": "2024-01-01", "Close": 1},
            "not-a-row",
            {"Date": "2024-03-01", "Close": 3},
        ]
        response = self.client.get("/api/price-history/AAPL?start=2024-02-01")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json(), [{"Date": "2024-03-01", "Close": 3}])

    @patch("flow_api.get_price_history_payload")
    def test_empty_data_window_stays_a_data_list(self, mock_payload):
        mock_payload.return_value = {"data": [], "symbol": "AAPL"}
        response = self.client.get("/api/price-history/AAPL?end=2024-01-01")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json(), {"data": []})


class TestMlAndHealthBranches(unittest.TestCase):
    """Cover stale ML history, startup warnings, and the Ollama probe."""

    def test_stale_ml_history_is_served_after_a_rate_limit(self):
        stale = {"data": [{"Close": 10}]}
        with (
            patch("db.get_cached_data", return_value=None),
            patch("db_timescale.get_conn", side_effect=RuntimeError("db")),
            patch("yfinance.Ticker", side_effect=YFRateLimitError()),
            patch("db.get_stale_cached_data", return_value=stale),
        ):
            result = flow_api.get_ml_price_history_payload("AAPL")
        self.assertEqual(result, stale)

    def test_lifespan_continues_when_the_ai_backend_is_not_ready(self):
        with (
            patch.dict(os.environ, {"OOBIR_AI_ENABLED": "true"}, clear=False),
            patch("flow.ensure_ai_backend", side_effect=RuntimeError("not ready")),
            TestClient(flow_api.app) as client,
        ):
            response = client.get("/api/health")
        self.assertEqual(response.status_code, 200)

    def test_ollama_probe_reports_a_non_200_status(self):
        with (
            patch.dict(os.environ, {"OOBIR_AI_ENABLED": "true"}, clear=False),
            patch("requests.get", return_value=MagicMock(status_code=503)),
        ):
            payload = flow_api._ai_health_payload()
        self.assertEqual(payload["ollama_status"], "unhealthy (503)")

    def test_ollama_health_errors_include_detail(self):
        client = TestClient(flow_api.app)
        with patch("requests.get", return_value=MagicMock(status_code=500)):
            response = client.get("/health/ollama")
        body = response.json()
        self.assertEqual(response.status_code, 503)
        self.assertEqual(body["detail"], body["error"])
        self.assertIn("unexpected status", body["detail"])


if __name__ == "__main__":
    unittest.main()
