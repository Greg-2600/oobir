"""Offline branches in flow.py for provider failures and AI backend selection.

yfinance and chat backends are mocked. Nothing in this module opens a socket.
"""

import os
import runpy
import sys
import unittest
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

from yfinance.exceptions import YFRateLimitError

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import flow
import llm_backends

FLOW_PATH = os.path.join(os.path.dirname(os.path.dirname(__file__)), "flow.py")


class TestProviderFailurePaths(unittest.TestCase):
    """Holder and recommendation fetches must fail closed offline."""

    def _assert_returns_none(self, func):
        with patch("flow.yf.Ticker", side_effect=RuntimeError("offline")):
            self.assertIsNone(func("AAPL"))

    def _assert_rate_limit_propagates(self, func):
        with (
            flow.raise_market_data_errors(),
            patch("flow.yf.Ticker", side_effect=YFRateLimitError()),
            self.assertRaises(flow.MarketDataError),
        ):
            func("AAPL")

    def test_holder_fetches_return_none_when_yfinance_raises(self):
        for func in (
            flow.get_recommendations,
            flow.get_institutional_holders,
            flow.get_insider_transactions,
            flow.get_analyst_upgrades_downgrades,
        ):
            with self.subTest(func=func.__name__):
                self._assert_returns_none(func)

    def test_holder_fetches_propagate_rate_limits_for_the_api(self):
        for func in (
            flow.get_recommendations,
            flow.get_institutional_holders,
            flow.get_insider_transactions,
            flow.get_analyst_upgrades_downgrades,
        ):
            with self.subTest(func=func.__name__):
                self._assert_rate_limit_propagates(func)


class TestAiBackendSelection(unittest.TestCase):
    """Backend selection should fail with a clear error instead of a traceback."""

    def tearDown(self):
        with llm_backends._LOCK:
            llm_backends._BACKENDS.clear()
            llm_backends._DEFAULT = None

    def test_ensure_ollama_skips_a_non_ollama_backend(self):
        with patch.dict(
            os.environ,
            {"OOBIR_AI_ENABLED": "true", "OOBIR_LLM_BACKEND": "gemini"},
            clear=False,
        ):
            flow.ensure_ollama(host="http://ollama.example")

    def test_ollama_initialization_failure_is_ai_unavailable(self):
        env = os.environ.copy()
        env["OOBIR_AI_ENABLED"] = "true"
        env.pop("OOBIR_LLM_BACKEND", None)
        with (
            patch.dict(os.environ, env, clear=True),
            patch.object(flow, "ensure_ollama", side_effect=RuntimeError("down")),
            self.assertRaises(flow.AIUnavailableError) as ctx,
        ):
            flow.ensure_ai_backend()
        self.assertIn("could not be initialized", str(ctx.exception))

    def test_missing_ollama_backend_after_setup_is_ai_unavailable(self):
        previous = flow._CHAT
        flow._CHAT = None
        env = os.environ.copy()
        env["OOBIR_AI_ENABLED"] = "true"
        env.pop("OOBIR_LLM_BACKEND", None)
        try:
            with (
                patch.dict(os.environ, env, clear=True),
                patch.object(flow, "ensure_ollama"),
                self.assertRaises(flow.AIUnavailableError) as ctx,
            ):
                flow.ensure_ai_backend()
        finally:
            flow._CHAT = previous
        self.assertIn("not available", str(ctx.exception))

    def test_openai_compatible_backend_is_selected_from_the_environment(self):
        with patch.dict(
            os.environ,
            {
                "OOBIR_AI_ENABLED": "true",
                "OOBIR_LLM_BACKEND": "openai_compatible",
                "OOBIR_LLM_BASE_URL": "https://llm.example.test/v1",
                "OOBIR_LLM_MODEL": "hosted-model",
                "OOBIR_LLM_API_KEY": "test-secret-key",
            },
            clear=False,
        ):
            backend = flow.ensure_ai_backend()
        self.assertEqual(backend.name, "openai_compatible")

    def test_unknown_backend_name_is_ai_unavailable(self):
        with (
            patch.dict(
                os.environ,
                {"OOBIR_AI_ENABLED": "true", "OOBIR_LLM_BACKEND": "not-a-backend"},
                clear=False,
            ),
            self.assertRaises(flow.AIUnavailableError) as ctx,
        ):
            flow.ensure_ai_backend()
        self.assertIn("not-a-backend", str(ctx.exception))

    def test_ai_backend_error_reports_disabled_and_missing_config(self):
        with patch.dict(os.environ, {"OOBIR_AI_ENABLED": "false"}, clear=False):
            self.assertEqual(
                flow.ai_backend_error(),
                llm_backends.AI_DISABLED_DETAIL,
            )

        env = os.environ.copy()
        env.update(
            {
                "OOBIR_AI_ENABLED": "true",
                "OOBIR_LLM_BACKEND": "openai_compatible",
            }
        )
        for name in ("OOBIR_LLM_BASE_URL", "OOBIR_LLM_MODEL", "OOBIR_LLM_API_KEY"):
            env.pop(name, None)
        with patch.dict(os.environ, env, clear=True):
            message = flow.ai_backend_error()
        self.assertIn("missing", message)
        self.assertIn("OOBIR_LLM_BASE_URL", message)

    def test_ai_backend_error_is_quiet_when_openai_config_is_complete(self):
        with patch.dict(
            os.environ,
            {
                "OOBIR_AI_ENABLED": "true",
                "OOBIR_LLM_BACKEND": "openai_compatible",
                "OOBIR_LLM_BASE_URL": "https://llm.example.test/v1",
                "OOBIR_LLM_MODEL": "hosted-model",
                "OOBIR_LLM_API_KEY": "test-secret-key",
            },
            clear=False,
        ):
            self.assertIsNone(flow.ai_backend_error())

    def test_ai_backend_error_names_an_unregistered_backend(self):
        with patch.dict(
            os.environ,
            {"OOBIR_AI_ENABLED": "true", "OOBIR_LLM_BACKEND": "custom"},
            clear=False,
        ):
            self.assertIn("custom", flow.ai_backend_error())

    def test_non_ollama_chat_setup_uses_ensure_ai_backend(self):
        with (
            patch.dict(
                os.environ,
                {"OOBIR_AI_ENABLED": "true", "OOBIR_LLM_BACKEND": "gemini"},
                clear=False,
            ),
            self.assertRaises(flow.AIUnavailableError),
        ):
            flow._ensure_chat_backend()

    def test_chat_completion_falls_back_to_the_default_backend(self):
        previous = flow._CHAT
        flow._CHAT = None
        backend = MagicMock()
        backend.chat.return_value = "from-default"
        try:
            with (
                patch.dict(os.environ, {"OOBIR_AI_ENABLED": "false"}, clear=False),
                patch.object(llm_backends, "get_backend", return_value=backend),
            ):
                self.assertEqual(flow._chat_completion(model="m"), "from-default")
        finally:
            flow._CHAT = previous

    def test_chat_completion_raises_when_no_backend_exists(self):
        previous = flow._CHAT
        flow._CHAT = None
        try:
            with (
                patch.dict(os.environ, {"OOBIR_AI_ENABLED": "false"}, clear=False),
                patch.object(llm_backends, "get_backend", return_value=None),
                self.assertRaises(RuntimeError) as ctx,
            ):
                flow._chat_completion(model="m")
        finally:
            flow._CHAT = previous
        self.assertIn("no AI chat backend", str(ctx.exception))


class TestIncomeStatementPrompt(unittest.TestCase):
    """Income-statement prompts should survive empty and partial statements."""

    def test_empty_statement_does_not_call_the_model(self):
        with patch.object(flow, "get_quarterly_income_stmt", return_value={}):
            text = flow.get_ai_quarterly_income_stm_analysis("AAPL")
        self.assertIn("unavailable", text)

    def test_statement_without_known_metrics_does_not_call_the_model(self):
        statement = {"2024-09-30": {"Unrelated Metric": 1}}
        with (
            patch.object(flow, "get_quarterly_income_stmt", return_value=statement),
            patch.object(
                flow,
                "_ensure_chat_backend",
                side_effect=AssertionError("model must not be called"),
            ),
        ):
            text = flow.get_ai_quarterly_income_stm_analysis("AAPL")
        self.assertIn("unavailable", text)

    def test_rendered_bullets_include_gross_and_operating_margins(self):
        statement = {
            "2024-09-30": {
                "Total Revenue": 1000,
                "Gross Profit": 400,
                "Operating Income": 250,
                "Net Income": 100,
                "Diluted EPS": 1.25,
            }
        }
        reply = SimpleNamespace(message=SimpleNamespace(content="not formatted"))
        with (
            patch.object(flow, "get_quarterly_income_stmt", return_value=statement),
            patch.object(flow, "_ensure_chat_backend"),
            patch.object(flow, "_chat_completion", return_value=reply),
        ):
            text = flow.get_ai_quarterly_income_stm_analysis("AAPL")
        self.assertIn("gross", text)
        self.assertIn("operating", text)


class TestFlowCli(unittest.TestCase):
    """The module entrypoint prints string and non-JSON results offline."""

    def _run(self, argv, ticker):
        old_main = sys.modules.get("__main__")
        try:
            with (
                patch("sys.argv", argv),
                patch("yfinance.Ticker", return_value=ticker),
            ):
                runpy.run_path(FLOW_PATH, run_name="__main__")
        finally:
            if old_main is not None:
                sys.modules["__main__"] = old_main

    def test_cli_prints_a_string_result(self):
        ticker = MagicMock()
        ticker.info = {"symbol": "AAPL"}
        self._run(["flow.py", "AAPL", "get_fundamentals"], ticker)

    def test_cli_prints_repr_when_json_encoding_fails(self):
        frame = MagicMock()
        frame.empty = False
        frame.to_dict.return_value = {1: "holder"}
        ticker = MagicMock()
        ticker.recommendations = frame
        self._run(["flow.py", "AAPL", "get_recommendations"], ticker)

    def test_cli_prints_repr_when_a_json_key_is_not_encodable(self):
        frame = MagicMock()
        frame.empty = False
        # json.dumps() rejects non-scalar mapping keys before it consults
        # default=str, so the CLI must fall back to repr().
        frame.to_dict.return_value = {object(): "holder"}
        ticker = MagicMock()
        ticker.recommendations = frame
        self._run(["flow.py", "AAPL", "get_recommendations"], ticker)


if __name__ == "__main__":
    unittest.main()
