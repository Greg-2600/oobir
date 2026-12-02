"""Offline unit tests for tests/scripts/screen_undervalued_recommendations.py.

Every HTTP call and sleep is patched so the suite is deterministic and never
talks to a live API server.
"""

import os
import runpy
import sys
import unittest
from unittest.mock import MagicMock, patch

import requests

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from tests.scripts import screen_undervalued_recommendations as screener


def _response(*, ok=True, json_data=None, text="", json_error=None, http_error=None):
    response = MagicMock()
    response.ok = ok
    response.text = text
    if json_error is not None:
        response.json.side_effect = json_error
    else:
        response.json.return_value = json_data
    if http_error is not None:
        response.raise_for_status.side_effect = http_error
    return response


class TestPickBaseUrl(unittest.TestCase):
    def test_cli_url_is_used_when_reachable(self):
        with patch.object(screener, "is_reachable", return_value=True) as reachable:
            result = screener.pick_base_url("http://cli.example")

        self.assertEqual(result, "http://cli.example")
        reachable.assert_called_once_with("http://cli.example")

    def test_first_reachable_default_is_used(self):
        with patch.object(
            screener, "is_reachable", side_effect=[False, False, True]
        ) as reachable:
            result = screener.pick_base_url("http://cli.example")

        self.assertEqual(result, screener.DEFAULT_URLS[1])
        self.assertEqual(reachable.call_count, 3)

    def test_cli_url_is_returned_when_nothing_is_reachable(self):
        with patch.object(screener, "is_reachable", return_value=False):
            result = screener.pick_base_url("http://cli.example")

        self.assertEqual(result, "http://cli.example")

    def test_first_default_is_returned_without_a_cli_url(self):
        with patch.object(screener, "is_reachable", return_value=False) as reachable:
            result = screener.pick_base_url(None)

        self.assertEqual(result, screener.DEFAULT_URLS[0])
        self.assertEqual(reachable.call_count, len(screener.DEFAULT_URLS))


class TestIsReachable(unittest.TestCase):
    def test_successful_response_is_reachable(self):
        with patch.object(
            screener.requests, "get", return_value=_response(ok=True)
        ) as get:
            self.assertTrue(screener.is_reachable("http://api.example"))

        get.assert_called_once_with("http://api.example/", timeout=3)

    def test_error_response_is_not_reachable(self):
        with patch.object(screener.requests, "get", return_value=_response(ok=False)):
            self.assertFalse(screener.is_reachable("http://api.example"))

    def test_connection_error_is_not_reachable(self):
        with patch.object(
            screener.requests,
            "get",
            side_effect=requests.ConnectionError("offline"),
        ):
            self.assertFalse(screener.is_reachable("http://api.example"))


class TestGetUndervaluedTickers(unittest.TestCase):
    def test_returns_the_json_list(self):
        response = _response(json_data=["AAPL", "MSFT"])
        with patch.object(screener.requests, "get", return_value=response) as get:
            result = screener.get_undervalued_tickers("http://api.example")

        self.assertEqual(result, ["AAPL", "MSFT"])
        get.assert_called_once_with(
            "http://api.example/api/screen-undervalued",
            timeout=screener.TIMEOUT_SECONDS,
        )
        response.raise_for_status.assert_called_once_with()

    def test_non_list_payload_raises_type_error(self):
        response = _response(json_data={"error": "nope"})
        with (
            patch.object(screener.requests, "get", return_value=response),
            self.assertRaisesRegex(TypeError, "Unexpected response"),
        ):
            screener.get_undervalued_tickers("http://api.example")

    def test_http_failure_is_propagated(self):
        response = _response(http_error=requests.HTTPError("503"))
        with (
            patch.object(screener.requests, "get", return_value=response),
            self.assertRaises(requests.HTTPError),
        ):
            screener.get_undervalued_tickers("http://api.example")


class TestGetTechnicalAnalysis(unittest.TestCase):
    def get_analysis(self, response):
        with patch.object(screener.requests, "get", return_value=response):
            return screener.get_technical_analysis("http://api.example", "AAPL")

    def test_json_string_is_stripped(self):
        self.assertEqual(self.get_analysis(_response(json_data=' "BUY" ')), "BUY")

    def test_recommendation_keys_are_recognized(self):
        for key in ("word", "recommendation", "result"):
            with self.subTest(key=key):
                response = _response(json_data={key: ' "HOLD" '})
                self.assertEqual(self.get_analysis(response), "HOLD")

    def test_unknown_json_object_is_coerced_to_text(self):
        payload = {"score": 1}
        self.assertEqual(self.get_analysis(_response(json_data=payload)), str(payload))

    def test_plain_text_response_is_used_when_json_parsing_fails(self):
        response = _response(text=' "SELL" ', json_error=ValueError("not json"))
        self.assertEqual(self.get_analysis(response), "SELL")

    def test_retries_after_a_timeout_then_succeeds(self):
        first = _response()
        calls = [requests.Timeout("slow"), first]

        with (
            patch.object(screener.requests, "get", side_effect=calls) as get,
            patch.object(screener.time, "sleep") as sleep,
            patch.object(screener.sys, "stderr") as stderr,
        ):
            first.json.return_value = "BUY"
            result = screener.get_technical_analysis("http://api.example", "AAPL")

        self.assertEqual(result, "BUY")
        self.assertEqual(get.call_count, 2)
        sleep.assert_called_once_with(screener.RETRY_DELAY)
        stderr_text = "".join(call.args[0] for call in stderr.write.call_args_list)
        self.assertIn("attempt 1/3", stderr_text)

    def test_retries_after_a_connection_error(self):
        success = _response(json_data="HOLD")
        with (
            patch.object(
                screener.requests,
                "get",
                side_effect=[requests.ConnectionError("reset"), success],
            ) as get,
            patch.object(screener.time, "sleep"),
            patch.object(screener.sys, "stderr"),
        ):
            result = screener.get_technical_analysis("http://api.example", "AAPL")

        self.assertEqual(result, "HOLD")
        self.assertEqual(get.call_count, 2)

    def test_exhausted_retries_raise_runtime_error(self):
        with (
            patch.object(
                screener.requests,
                "get",
                side_effect=requests.Timeout("slow"),
            ) as get,
            patch.object(screener.time, "sleep") as sleep,
            patch.object(screener.sys, "stderr"),
            self.assertRaisesRegex(
                RuntimeError, f"Timeout after {screener.MAX_RETRIES} attempts"
            ),
        ):
            screener.get_technical_analysis("http://api.example", "AAPL")

        self.assertEqual(get.call_count, screener.MAX_RETRIES)
        self.assertEqual(sleep.call_count, screener.MAX_RETRIES - 1)

    def test_http_error_is_not_retried(self):
        response = _response(http_error=requests.HTTPError("500"))
        with (
            patch.object(screener.requests, "get", return_value=response) as get,
            patch.object(screener.time, "sleep") as sleep,
            self.assertRaises(requests.HTTPError),
        ):
            screener.get_technical_analysis("http://api.example", "AAPL")

        self.assertEqual(get.call_count, 1)
        sleep.assert_not_called()


class TestMain(unittest.TestCase):
    def test_prints_analysis_for_each_ticker(self):
        with (
            patch.object(screener, "pick_base_url", return_value="http://api.example"),
            patch.object(
                screener, "get_undervalued_tickers", return_value=["AAPL", "MSFT"]
            ),
            patch.object(
                screener,
                "get_technical_analysis",
                side_effect=["BUY", "HOLD"],
            ) as analysis,
            patch.object(screener.time, "sleep") as sleep,
            patch("builtins.print") as output,
        ):
            result = screener.main(["prog"])

        self.assertEqual(result, 0)
        self.assertEqual(analysis.call_count, 2)
        self.assertEqual(sleep.call_count, 2)
        sleep.assert_called_with(0.05)
        printed = [call.args[0] for call in output.call_args_list]
        self.assertIn("Found 2 tickers. Getting technical analysis...\n", printed)
        self.assertIn("\nAAPL:\nBUY", printed)
        self.assertIn("\nMSFT:\nHOLD", printed)

    def test_passes_cli_url_to_pick_base_url(self):
        with (
            patch.object(
                screener, "pick_base_url", return_value="http://cli.example"
            ) as pick,
            patch.object(screener, "get_undervalued_tickers", return_value=[]),
            patch("builtins.print"),
        ):
            self.assertEqual(screener.main(["prog", "http://cli.example"]), 1)

        pick.assert_called_once_with("http://cli.example")

    def test_uses_none_when_no_cli_url_is_supplied(self):
        with (
            patch.object(
                screener, "pick_base_url", return_value="http://api.example"
            ) as pick,
            patch.object(screener, "get_undervalued_tickers", return_value=[]),
            patch("builtins.print"),
        ):
            self.assertEqual(screener.main(["prog"]), 1)

        pick.assert_called_once_with(None)

    def test_ticker_fetch_failure_returns_one(self):
        with (
            patch.object(screener, "pick_base_url", return_value="http://api.example"),
            patch.object(
                screener,
                "get_undervalued_tickers",
                side_effect=RuntimeError("down"),
            ),
            patch("builtins.print") as output,
        ):
            result = screener.main(["prog"])

        self.assertEqual(result, 1)
        self.assertEqual(
            output.call_args.args[0],
            "Error: failed to fetch undervalued tickers: down",
        )

    def test_no_tickers_returns_one(self):
        with (
            patch.object(screener, "pick_base_url", return_value="http://api.example"),
            patch.object(screener, "get_undervalued_tickers", return_value=[]),
            patch("builtins.print") as output,
        ):
            result = screener.main(["prog"])

        self.assertEqual(result, 1)
        self.assertEqual(
            output.call_args.args[0],
            "No tickers returned from screen-undervalued endpoint",
        )

    def test_per_ticker_error_does_not_stop_the_run(self):
        with (
            patch.object(screener, "pick_base_url", return_value="http://api.example"),
            patch.object(
                screener, "get_undervalued_tickers", return_value=["AAPL", "MSFT"]
            ),
            patch.object(
                screener,
                "get_technical_analysis",
                side_effect=[RuntimeError("bad"), "HOLD"],
            ),
            patch.object(screener.time, "sleep") as sleep,
            patch("builtins.print") as output,
        ):
            result = screener.main(["prog"])

        self.assertEqual(result, 0)
        self.assertEqual(sleep.call_count, 2)
        printed = [call.args[0] for call in output.call_args_list]
        self.assertIn("\nAAPL: ERROR: bad", printed)
        self.assertIn("\nMSFT:\nHOLD", printed)

    def test_module_entrypoint_exits_with_main_status(self):
        with (
            patch.object(sys, "argv", ["prog", "http://api.example"]),
            patch.object(
                requests, "get", side_effect=requests.ConnectionError("offline")
            ),
            patch("builtins.print"),
            self.assertRaises(SystemExit) as raised,
        ):
            runpy.run_path(screener.__file__, run_name="__main__")

        self.assertEqual(raised.exception.code, 1)


if __name__ == "__main__":
    unittest.main()
