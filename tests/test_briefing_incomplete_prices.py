"""Regressions for price-history rows with a null Close (Dec 7, 2026).

The live batch fixture has an incomplete final row for several symbols. The
baseline prediction used to turn that null into NaN, which made the whole
/api/batch/predict response fail JSON serialization, and the dashboard used to
call ``toFixed`` on the same null Close.
"""

import json
import math
import os
import shutil
import subprocess
import tempfile
import unittest
from html.parser import HTMLParser
from pathlib import Path
from unittest.mock import patch

import pandas as pd
from fastapi import HTTPException
from fastapi.testclient import TestClient

import flow_api
import ml.dataset
from routers import ml as ml_router

REPO_ROOT = Path(__file__).resolve().parent.parent
FIXTURES = Path(__file__).resolve().parent / "fixtures"
DASHBOARD = REPO_ROOT / "web" / "dashboard.html"
LIVE_FIXTURE = "batch-price-history-live-null-close.json"
NULL_CLOSE_SYMBOLS = ("SPY", "QQQ", "DIA", "IWM", "PLTR", "COIN", "INTC", "ARM")


class _FirstInlineScript(HTMLParser):
    """Collect the contents of the first inline ``<script>`` block."""

    def __init__(self):
        super().__init__(convert_charrefs=False)
        self.script = None
        self._capturing = False
        self._parts = []

    def handle_starttag(self, tag, attrs):
        if self.script is not None or self._capturing or tag != "script":
            return
        if any(name == "src" for name, _value in attrs):
            return
        self._capturing = True
        self._parts = []

    def handle_data(self, data):
        if self._capturing:
            self._parts.append(data)

    def handle_endtag(self, tag):
        if self._capturing and tag == "script":
            self._capturing = False
            self.script = "".join(self._parts)


def first_inline_script(html):
    """Return the body of the first ``<script>`` tag that has no ``src``."""
    parser = _FirstInlineScript()
    parser.feed(html)
    parser.close()
    if parser.script is None:
        raise AssertionError("no inline <script> block found")
    return parser.script


def live_payload():
    return json.loads((FIXTURES / LIVE_FIXTURE).read_text(encoding="utf-8"))


def assert_json_safe(testcase, value, path="payload"):
    """Assert ``value`` contains no NaN/Infinity that strict JSON rejects."""
    if isinstance(value, float):
        testcase.assertTrue(math.isfinite(value), f"{path} is not finite: {value}")
    elif isinstance(value, dict):
        for key, item in value.items():
            assert_json_safe(testcase, item, f"{path}.{key}")
    elif isinstance(value, list):
        for index, item in enumerate(value):
            assert_json_safe(testcase, item, f"{path}[{index}]")


class TestBaselineIgnoresIncompleteRows(unittest.TestCase):
    def test_live_null_last_close_returns_finite_baseline(self):
        payload = live_payload()
        for symbol in NULL_CLOSE_SYMBOLS:
            with self.subTest(symbol=symbol):
                frame = ml.dataset.payload_to_frame(payload[symbol])
                self.assertIsNotNone(frame)
                self.assertFalse(math.isfinite(float(frame["Close"].iloc[-1])))

                result = ml_router._baseline_prediction(symbol, frame, 5)

                self.assertEqual(result["model_version"], "baseline-trend")
                self.assertEqual(result["symbol"], symbol)
                assert_json_safe(self, result)
                # Strict JSON serialization is what the API response needs.
                json.dumps(result, allow_nan=False)
                probabilities = (
                    result["prob_up"],
                    result["prob_flat"],
                    result["prob_down"],
                )
                self.assertAlmostEqual(sum(probabilities), 1.0, places=3)
                for value in probabilities:
                    self.assertGreaterEqual(value, 0.0)
                    self.assertLessEqual(value, 1.0)


class TestPredictEndpointsTolerateIncompleteRows(unittest.TestCase):
    def setUp(self):
        self.client = TestClient(flow_api.app)
        self.payload = live_payload()
        self.frames = {
            symbol: ml.dataset.payload_to_frame(payload)
            for symbol, payload in self.payload.items()
        }

    def _predict_with_baseline(self, symbols, path):
        not_trained = HTTPException(status_code=503, detail="ML model not trained yet.")
        with (
            patch.object(
                flow_api,
                "_ml_price_frame",
                side_effect=lambda symbol: self.frames[symbol],
            ),
            patch.object(flow_api, "_require_predictor", side_effect=not_trained),
        ):
            return self.client.get(path)

    def test_batch_predict_is_200_and_strict_json_for_null_closes(self):
        symbols = list(self.payload)
        response = self._predict_with_baseline(
            symbols,
            f"/api/batch/predict?symbols={','.join(symbols)}&horizon=5",
        )

        self.assertEqual(response.status_code, 200, response.text)
        data = response.json()
        self.assertEqual(set(data), set(symbols))
        for symbol in symbols:
            with self.subTest(symbol=symbol):
                entry = data[symbol]
                self.assertNotIn("error", entry)
                self.assertTrue(entry["baseline"])
                assert_json_safe(self, entry, symbol)

    def test_single_predict_with_null_last_close_is_finite(self):
        response = self._predict_with_baseline(
            ["SPY"],
            "/api/predict/SPY?horizon=5",
        )

        self.assertEqual(response.status_code, 200, response.text)
        payload = response.json()
        self.assertFalse(math.isfinite(float(self.frames["SPY"]["Close"].iloc[-1])))
        self.assertEqual(payload["model_version"], "baseline-trend")
        assert_json_safe(self, payload)

    @patch("routers.ml.predict_payload")
    def test_batch_sanitizes_non_finite_and_isolates_bad_payloads(self, mock_predict):
        def fake_predict(symbol, _horizon):
            if symbol == "TSLA":
                return {
                    "symbol": symbol,
                    "prob_up": float("nan"),
                    "baseline_detail": {"momentum_5d": float("inf")},
                }
            if symbol == "COIN":
                return {"symbol": symbol, "bad": object()}
            return {"symbol": symbol, "prob_up": 0.5}

        mock_predict.side_effect = fake_predict
        response = self.client.get("/api/batch/predict?symbols=AAPL,TSLA,COIN")

        self.assertEqual(response.status_code, 200, response.text)
        data = response.json()
        self.assertEqual(set(data), {"AAPL", "TSLA", "COIN"})
        self.assertIsNone(data["TSLA"]["prob_up"])
        self.assertIsNone(data["TSLA"]["baseline_detail"]["momentum_5d"])
        self.assertIn("error", data["COIN"])
        assert_json_safe(self, data)


class TestDashboardFiltersIncompleteRows(unittest.TestCase):
    def test_dashboard_uses_finite_close_filter_before_tofixed(self):
        html = DASHBOARD.read_text(encoding="utf-8")
        self.assertIn("validCloseRows", html)
        self.assertIn("validClose", html)
        for function_name in ("loadIndices", "loadMovers", "loadSentiment"):
            with self.subTest(function=function_name):
                body = html.split(f"function {function_name}(", 1)[1]
                body = body.split("\n    // ──", 1)[0]
                self.assertIn("validCloseRows", body)

    @unittest.skipUnless(shutil.which("node"), "node is not installed")
    def test_load_movers_and_indices_render_with_live_fixture(self):
        html = DASHBOARD.read_text(encoding="utf-8")
        script = first_inline_script(html)
        # Keep the loaders and their helpers; skip the auto-running footer.
        script = script.split("// ── Master refresh", 1)[0]

        prelude = r"""
const fs = require('fs');
const fixture = JSON.parse(fs.readFileSync(process.env.FIXTURE_PATH, 'utf8'));

function makeEl(id) {
    return {
        id,
        innerHTML: '',
        textContent: '',
        children: [],
        getContext: () => ({
            clearRect() {}, beginPath() {}, arc() {}, stroke() {},
            set strokeStyle(_v) {}, set lineWidth(_v) {}, set lineCap(_v) {},
        }),
    };
}
const elements = {};
const index = makeEl('index-snapshot');
index.children = [0, 1, 2, 3].map(i => makeEl(`snap-${i}`));
elements['index-snapshot'] = index;
['movers-body', 'movers-time', 'fg-vix'].forEach(id => {
    elements[id] = makeEl(id);
});
globalThis.window = {
    location: { origin: 'http://test' },
    innerWidth: 1024,
    matchMedia: () => ({ matches: false }),
};
globalThis.document = {
    getElementById: id => elements[id] || (elements[id] = makeEl(id)),
    documentElement: { setAttribute() {} },
    body: makeEl('body'),
    createElement: () => makeEl('created'),
    addEventListener() {},
};
globalThis.localStorage = { getItem: () => null, setItem() {} };
globalThis.fetch = async () => ({ ok: true, json: async () => fixture });
"""

        runner = r"""
(async () => {
    await loadIndices();
    await loadMovers();
    process.stdout.write(JSON.stringify({
        indices: document.getElementById('index-snapshot').innerHTML,
        movers: document.getElementById('movers-body').innerHTML,
    }));
})().catch(error => {
    console.error(error && error.stack ? error.stack : error);
    process.exit(1);
});
"""

        with tempfile.TemporaryDirectory() as tmp:
            probe = Path(tmp) / "dashboard_probe.js"
            probe.write_text(prelude + script + runner, encoding="utf-8")
            env = dict(os.environ)
            env["FIXTURE_PATH"] = str(FIXTURES / LIVE_FIXTURE)
            result = subprocess.run(
                [shutil.which("node"), str(probe)],
                env=env,
                capture_output=True,
                text=True,
                timeout=30,
                check=False,
            )

        self.assertEqual(result.returncode, 0, result.stderr)
        rendered = json.loads(result.stdout)
        self.assertIn("movers-table", rendered["movers"])
        self.assertGreaterEqual(rendered["movers"].count("<tr>"), 2)
        self.assertIn("$161.39", rendered["movers"])  # ARM's last valid close
        self.assertIn("$728.08", rendered["indices"])  # SPY's last valid close
        self.assertNotIn("NaN", rendered["movers"] + rendered["indices"])
        self.assertNotIn("$null", rendered["movers"] + rendered["indices"])


def make_frame(closes):
    """Build a one-column Close frame from a list that may hold None/NaN."""
    return pd.DataFrame({"Close": closes})


class TestBaselineNullAndNaNPrices(unittest.TestCase):
    """The baseline must survive None/NaN rows and reject frames without prices."""

    def test_none_and_nan_closes_are_ignored(self):
        frame = make_frame([100.0, None, 102.0, float("nan"), 104.0, 103.0, 105.0])

        result = ml_router._baseline_prediction("MIXED", frame, 5)

        self.assertEqual(result["model_version"], "baseline-trend")
        assert_json_safe(self, result)
        json.dumps(result, allow_nan=False)
        for value in (result["prob_up"], result["prob_flat"], result["prob_down"]):
            self.assertGreaterEqual(value, 0.0)
            self.assertLessEqual(value, 1.0)

    def test_payload_with_null_closes_still_builds_a_frame(self):
        payload = {
            "data": [
                {"Date": "2026-12-01", "Close": 10.0},
                {"Date": "2026-12-02", "Close": None},
                {"Date": "2026-12-03", "Close": 12.0},
            ]
        }

        frame = ml.dataset.payload_to_frame(payload)

        self.assertIsNotNone(frame)
        self.assertEqual(len(frame), 3)
        self.assertTrue(math.isnan(float(frame["Close"].iloc[1])))

    def test_all_null_closes_raise_422(self):
        frame = make_frame([None, float("nan")])

        with self.assertRaises(HTTPException) as caught:
            ml_router._baseline_prediction("EMPTYISH", frame, 5)

        self.assertEqual(caught.exception.status_code, 422)
        self.assertIn("No valid close prices", caught.exception.detail)

    def test_frame_without_rows_raises_422(self):
        frame = pd.DataFrame({"Close": []})

        with self.assertRaises(HTTPException) as caught:
            ml_router._baseline_prediction("NOROWS", frame, 5)

        self.assertEqual(caught.exception.status_code, 422)
        self.assertIn("No valid close prices", caught.exception.detail)

    def test_payload_to_frame_rejects_empty_and_missing_close_inputs(self):
        self.assertIsNone(ml.dataset.payload_to_frame(None))
        self.assertIsNone(ml.dataset.payload_to_frame({"data": []}))
        self.assertIsNone(ml.dataset.payload_to_frame({"rows": []}))
        self.assertIsNone(ml.dataset.payload_to_frame([{"Date": "2026-12-01"}]))


class TestBaselineZeroPriorClose(unittest.TestCase):
    """A zero base price must yield zero momentum instead of dividing by zero."""

    def test_zero_close_five_rows_back_is_zero_momentum(self):
        frame = make_frame([100.0, 0.0, 101.0, 102.0, 103.0, 104.0, 105.0])

        result = ml_router._baseline_prediction("ZEROBASE", frame, 5)

        self.assertEqual(result["baseline_detail"]["momentum_5d"], 0.0)
        assert_json_safe(self, result)
        json.dumps(result, allow_nan=False)

    def test_all_zero_closes_do_not_raise(self):
        frame = make_frame([0.0] * 6)

        result = ml_router._baseline_prediction("ZEROS", frame, 5)

        self.assertEqual(result["direction"], "FLAT")
        self.assertEqual(result["baseline_detail"]["momentum_5d"], 0.0)
        self.assertEqual(result["baseline_detail"]["close_vs_sma20"], 0.0)
        assert_json_safe(self, result)
        json.dumps(result, allow_nan=False)


class TestBaselineSingleDayHistory(unittest.TestCase):
    """One row of history must produce a flat, finite baseline prediction."""

    def test_single_day_history_is_flat_and_finite(self):
        frame = make_frame([123.45])

        result = ml_router._baseline_prediction("ONEDAY", frame, 5)

        self.assertEqual(result["direction"], "FLAT")
        self.assertEqual(result["baseline_detail"]["momentum_5d"], 0.0)
        self.assertEqual(result["baseline_detail"]["momentum_20d"], 0.0)
        self.assertEqual(result["baseline_detail"]["close_vs_sma20"], 0.0)
        self.assertAlmostEqual(
            result["prob_up"] + result["prob_flat"] + result["prob_down"],
            1.0,
            places=3,
        )
        assert_json_safe(self, result)
        json.dumps(result, allow_nan=False)

    def test_single_day_null_close_raises_422(self):
        frame = make_frame([None])

        with self.assertRaises(HTTPException) as caught:
            ml_router._baseline_prediction("ONEDAYNAN", frame, 5)

        self.assertEqual(caught.exception.status_code, 422)


class TestBaselineEdgeFramesThroughEndpoints(unittest.TestCase):
    """Briefing batch/single predict endpoints tolerate the edge frames above."""

    def setUp(self):
        self.client = TestClient(flow_api.app)
        self.frames = {
            "MIXED": make_frame([100.0, None, 102.0, float("nan"), 104.0]),
            "ZEROBASE": make_frame([100.0, 0.0, 101.0, 102.0, 103.0, 104.0]),
            "ONEDAY": make_frame([123.45]),
        }

    def _predict_with_baseline(self, symbols, path):
        not_trained = HTTPException(status_code=503, detail="ML model not trained yet.")
        with (
            patch.object(
                flow_api,
                "_ml_price_frame",
                side_effect=lambda symbol: self.frames[symbol],
            ),
            patch.object(flow_api, "_require_predictor", side_effect=not_trained),
        ):
            return self.client.get(path)

    def test_batch_predict_is_finite_for_edge_frames(self):
        symbols = list(self.frames)
        response = self._predict_with_baseline(
            symbols,
            f"/api/batch/predict?symbols={','.join(symbols)}&horizon=5",
        )

        self.assertEqual(response.status_code, 200, response.text)
        data = response.json()
        self.assertEqual(set(data), set(symbols))
        for symbol in symbols:
            with self.subTest(symbol=symbol):
                entry = data[symbol]
                self.assertNotIn("error", entry)
                self.assertTrue(entry["baseline"])
                assert_json_safe(self, entry, symbol)
        json.dumps(data, allow_nan=False)

    def test_single_predict_with_single_day_history_is_baseline(self):
        response = self._predict_with_baseline(
            ["ONEDAY"], "/api/predict/ONEDAY?horizon=5"
        )

        self.assertEqual(response.status_code, 200, response.text)
        payload = response.json()
        self.assertEqual(payload["model_version"], "baseline-trend")
        self.assertEqual(payload["direction"], "FLAT")
        assert_json_safe(self, payload)


class TestEmptyPortfolioInputs(unittest.TestCase):
    """Empty portfolio strings and ticker lists must parse without side effects."""

    def test_empty_portfolio_string_parses_to_no_tickers(self):
        self.assertEqual(flow_api._parse_portfolio_tickers("", "AAPL"), [])
        self.assertEqual(flow_api._parse_portfolio_tickers(None, "AAPL"), [])
        self.assertEqual(flow_api._parse_portfolio_tickers(" , , ", "AAPL"), [])

    def test_portfolio_of_only_the_current_symbol_is_empty(self):
        self.assertEqual(flow_api._parse_portfolio_tickers("AAPL,aapl", "AAPL"), [])

    def test_prefetch_of_empty_portfolio_never_opens_a_connection(self):
        with (
            patch.object(flow_api.db_timescale, "is_configured", return_value=True),
            patch.object(
                flow_api.db_timescale,
                "get_conn",
                side_effect=AssertionError("empty portfolio must not connect"),
            ),
        ):
            flow_api._prefetch_portfolio_market_data([])

    def test_empty_price_payload_yields_no_close_series(self):
        self.assertEqual(flow_api._extract_close_series({"data": []}), [])
        self.assertEqual(flow_api._extract_close_series(None), [])


if __name__ == "__main__":
    unittest.main()
