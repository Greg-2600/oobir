"""Offline tests for the pluggable LLM backend interface."""

import os
import sys
import unittest
from types import SimpleNamespace
from typing import ClassVar
from unittest.mock import MagicMock, patch

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import flow
import llm_backends


class FakeBackend:
    def __init__(self, name="fake", response="backend-response"):
        self.name = name
        self.response = response
        self.calls = []

    def chat(self, **kwargs):
        self.calls.append(kwargs)
        return SimpleNamespace(message=SimpleNamespace(content=self.response))


class TestBackendRegistry(unittest.TestCase):
    def setUp(self):
        self._cleanup_names = []

    def tearDown(self):
        for name in self._cleanup_names:
            llm_backends.unregister_backend(name)

    def _register(self, backend, **kwargs):
        self._cleanup_names.append(backend.name)
        return llm_backends.register_backend(backend, **kwargs)

    def test_register_makes_first_backend_default(self):
        backend = self._register(FakeBackend("registry-default"))

        self.assertIn("registry-default", llm_backends.available_backends())
        self.assertIs(llm_backends.get_backend("registry-default"), backend)

    def test_duplicate_registration_requires_replace(self):
        backend = self._register(FakeBackend("duplicate"))

        with self.assertRaises(ValueError):
            llm_backends.register_backend(backend)

        replacement = FakeBackend("duplicate", "replacement")
        self._register(replacement, replace=True)
        self.assertIs(llm_backends.get_backend("duplicate"), replacement)

    def test_set_default_and_unregister(self):
        first = self._register(FakeBackend("first"))
        second = self._register(FakeBackend("second"))
        llm_backends.set_default_backend("second")

        self.assertIs(llm_backends.get_backend(), second)
        self.assertTrue(llm_backends.unregister_backend("second"))
        self.assertFalse(llm_backends.unregister_backend("second"))
        llm_backends.set_default_backend("first")
        self.assertIs(llm_backends.get_backend(), first)

    def test_unregister_non_default_backend_keeps_default(self):
        first = self._register(FakeBackend("keep-default"))
        self._register(FakeBackend("remove-other"))
        llm_backends.set_default_backend("keep-default")

        self.assertTrue(llm_backends.unregister_backend("remove-other"))

        self.assertIs(llm_backends.get_backend(), first)

    def test_chat_uses_named_or_default_backend(self):
        backend = self._register(FakeBackend("named"), default=True)

        result = llm_backends.chat(model="m", messages=[])

        self.assertEqual(result.message.content, "backend-response")
        self.assertEqual(backend.calls, [{"model": "m", "messages": []}])
        self.assertIs(llm_backends.get_backend(), backend)

    def test_invalid_backends_are_rejected(self):
        with self.assertRaises(ValueError):
            llm_backends.register_backend(SimpleNamespace(name="", chat=lambda: None))

        with self.assertRaises(TypeError):
            llm_backends.register_backend(SimpleNamespace(name="no-chat"))

        with self.assertRaises(ValueError):
            llm_backends.set_default_backend("missing")

    def test_unknown_backend_lookup_returns_none(self):
        self.assertIsNone(llm_backends.get_backend("does-not-exist"))

    def test_missing_backends_and_default_raise(self):
        with (
            patch.object(llm_backends, "_BACKENDS", {}),
            patch.object(llm_backends, "_DEFAULT", None),
        ):
            self.assertIsNone(llm_backends.get_backend())
            with self.assertRaisesRegex(RuntimeError, "no LLM backend"):
                llm_backends.chat(model="m", messages=[])


class TestCallableChatBackend(unittest.TestCase):
    def test_base_backend_chat_is_abstract(self):
        with self.assertRaises(NotImplementedError):
            llm_backends.ChatBackend().chat(model="m", messages=[])

    def test_callable_backend_forwards_kwargs(self):
        calls = []

        def fake_chat(**kwargs):
            calls.append(kwargs)
            return "reply"

        backend = llm_backends.CallableChatBackend("callable", fake_chat)

        self.assertEqual(backend.name, "callable")
        self.assertEqual(backend.chat(model="m", messages=[]), "reply")
        self.assertEqual(calls, [{"model": "m", "messages": []}])

    def test_callable_backend_rejects_invalid_values(self):
        with self.assertRaises(ValueError):
            llm_backends.CallableChatBackend("", lambda **_: None)

        with self.assertRaises(ValueError):
            llm_backends.CallableChatBackend("   ", lambda **_: None)

        with self.assertRaises(TypeError):
            llm_backends.CallableChatBackend("not-callable", "nope")


class TestFlowBackendIntegration(unittest.TestCase):
    def test_chat_completion_uses_backend_inside_context(self):
        backend = FakeBackend("context")
        llm_backends.register_backend(backend)
        self.addCleanup(llm_backends.unregister_backend, "context")

        with flow.use_llm_backend("context"):
            result = flow._chat_completion(model="m", messages=[])

        self.assertEqual(result.message.content, "backend-response")
        self.assertEqual(backend.calls, [{"model": "m", "messages": []}])

    def test_chat_completion_falls_back_to_chat_outside_context(self):
        with patch.object(flow, "_CHAT", return_value="legacy-response") as mock_chat:
            self.assertEqual(flow._chat_completion(model="m"), "legacy-response")
        mock_chat.assert_called_once_with(model="m")

    def test_unknown_backend_is_rejected(self):
        with self.assertRaises(ValueError), flow.use_llm_backend("missing"):
            pass

    @patch("db.get_cached_data", return_value=[{"content": {"summary": "good"}}])
    @patch.object(flow, "ensure_ollama")
    def test_analysis_helper_uses_registered_backend(self, _mock_ensure, _mock_cache):
        backend = FakeBackend("sentiment", "positive")
        llm_backends.register_backend(backend)
        self.addCleanup(llm_backends.unregister_backend, "sentiment")

        with flow.use_llm_backend("sentiment"):
            result = flow.get_ai_news_sentiment("AAPL")

        self.assertEqual(result, "positive")
        self.assertEqual(len(backend.calls), 1)


class TestOpenAICompatibleValidation(unittest.TestCase):
    """Blank settings and an already-qualified chat URL stay explicit."""

    def test_rejects_blank_connection_settings(self):
        with self.assertRaises(ValueError):
            llm_backends.OpenAICompatibleBackend("  ", "model", "key")
        with self.assertRaises(ValueError):
            llm_backends.OpenAICompatibleBackend("https://llm.example", " ", "key")
        with self.assertRaises(ValueError):
            llm_backends.OpenAICompatibleBackend("https://llm.example", "model", "")

    def test_chat_url_keeps_an_explicit_completions_path(self):
        backend = llm_backends.OpenAICompatibleBackend(
            "https://llm.example/v1/chat/completions/",
            "model",
            "key",
        )
        self.assertEqual(
            backend._chat_url(),
            "https://llm.example/v1/chat/completions",
        )


class _EnvRestoreMixin:
    """Remove LLM env vars for a test and restore the original environment."""

    ENV_KEYS = (
        "OOBIR_AI_ENABLED",
        "OOBIR_LLM_BACKEND",
        "OOBIR_LLM_BASE_URL",
        "OOBIR_LLM_MODEL",
        "OOBIR_LLM_API_KEY",
        "OPENAI_API_KEY",
    )

    def _patch_env(self, **values):
        """Clear the LLM env vars, apply ``values``, and restore afterwards."""
        patcher = patch.dict(os.environ)
        patcher.start()
        self.addCleanup(patcher.stop)
        for key in self.ENV_KEYS:
            os.environ.pop(key, None)
        for key, value in values.items():
            os.environ[key] = value


class TestEnvHelpers(_EnvRestoreMixin, unittest.TestCase):
    """Environment flag parsing and backend selection."""

    def test_ai_enabled_accepts_only_true_values(self):
        for raw, expected in (
            ("1", True),
            ("true", True),
            ("  TRUE  ", True),
            ("0", False),
            ("yes", False),
            ("", False),
        ):
            with self.subTest(value=raw):
                self._patch_env(OOBIR_AI_ENABLED=raw)
                self.assertIs(llm_backends.ai_enabled(), expected)

    def test_ai_enabled_defaults_to_false_when_unset(self):
        self._patch_env()
        self.assertFalse(llm_backends.ai_enabled())

    def test_selected_backend_name_defaults_to_ollama(self):
        self._patch_env()
        self.assertEqual(llm_backends.selected_backend_name(), "ollama")

    def test_selected_backend_name_normalizes_whitespace_and_case(self):
        self._patch_env(OOBIR_LLM_BACKEND="  OpenAI_Compatible  ")
        self.assertEqual(llm_backends.selected_backend_name(), "openai_compatible")

    def test_selected_backend_name_blank_value_uses_default(self):
        self._patch_env(OOBIR_LLM_BACKEND="   ")
        self.assertEqual(llm_backends.selected_backend_name(), "ollama")


class TestOpenAICompatibleChatResponses(unittest.TestCase):
    """Hosted backend chat paths with mocked HTTP responses."""

    def _backend(self, **kwargs):
        defaults = {
            "base_url": "https://llm.example/v1/",
            "model": "hosted-model",
            "api_key": "secret-key",
        }
        defaults.update(kwargs)
        return llm_backends.OpenAICompatibleBackend(**defaults)

    @staticmethod
    def _mock_response(payload=None, json_error=None, status_error=None):
        response = MagicMock()
        if status_error is not None:
            response.raise_for_status.side_effect = status_error
        if json_error is not None:
            response.json.side_effect = json_error
        else:
            response.json.return_value = payload
        return response

    def test_chat_posts_expected_request_and_returns_ollama_shape(self):
        backend = self._backend()
        messages = [{"role": "user", "content": "hello"}]
        response = self._mock_response(
            payload={"choices": [{"message": {"content": "hosted reply"}}]}
        )

        with patch.object(llm_backends, "requests") as mock_requests:
            mock_requests.post.return_value = response
            result = backend.chat(model="ignored", messages=messages)

        self.assertEqual(result.message.content, "hosted reply")
        mock_requests.post.assert_called_once()
        url = mock_requests.post.call_args.args[0]
        kwargs = mock_requests.post.call_args.kwargs
        self.assertEqual(url, "https://llm.example/v1/chat/completions")
        self.assertEqual(
            kwargs["json"], {"model": "hosted-model", "messages": messages}
        )
        self.assertEqual(kwargs["headers"]["Authorization"], "Bearer secret-key")
        self.assertEqual(kwargs["headers"]["Content-Type"], "application/json")
        self.assertEqual(kwargs["timeout"], 60)

    def test_chat_honors_custom_timeout(self):
        backend = self._backend(timeout=7)
        response = self._mock_response(
            payload={"choices": [{"message": {"content": "ok"}}]}
        )

        with patch.object(llm_backends, "requests") as mock_requests:
            mock_requests.post.return_value = response
            backend.chat(messages=[])

        self.assertEqual(mock_requests.post.call_args.kwargs["timeout"], 7)

    def test_chat_error_status_raises_runtime_error_with_cause(self):
        backend = self._backend()
        response = self._mock_response(status_error=Exception("server error"))

        with patch.object(llm_backends, "requests") as mock_requests:
            mock_requests.post.return_value = response
            with self.assertRaisesRegex(RuntimeError, "request failed") as ctx:
                backend.chat(messages=[])

        self.assertIsInstance(ctx.exception.__cause__, Exception)

    def test_chat_timeout_raises_runtime_error_with_cause(self):
        backend = self._backend()

        with patch.object(llm_backends, "requests") as mock_requests:
            mock_requests.post.side_effect = TimeoutError("timed out")
            with self.assertRaisesRegex(RuntimeError, "request failed") as ctx:
                backend.chat(messages=[])

        self.assertIsInstance(ctx.exception.__cause__, TimeoutError)

    def test_chat_missing_response_keys_raise_runtime_error(self):
        backend = self._backend()
        for payload in ({}, {"choices": []}, {"choices": [{"message": {}}]}):
            with self.subTest(payload=payload):
                response = self._mock_response(payload=payload)
                with patch.object(llm_backends, "requests") as mock_requests:
                    mock_requests.post.return_value = response
                    with self.assertRaisesRegex(RuntimeError, "request failed"):
                        backend.chat(messages=[])

    def test_chat_invalid_json_raises_runtime_error(self):
        backend = self._backend()
        response = self._mock_response(json_error=ValueError("not json"))

        with patch.object(llm_backends, "requests") as mock_requests:
            mock_requests.post.return_value = response
            with self.assertRaisesRegex(RuntimeError, "request failed"):
                backend.chat(messages=[])

    def test_chat_empty_content_is_returned_unchanged(self):
        backend = self._backend()
        response = self._mock_response(
            payload={"choices": [{"message": {"content": ""}}]}
        )

        with patch.object(llm_backends, "requests") as mock_requests:
            mock_requests.post.return_value = response
            result = backend.chat(messages=[])

        self.assertEqual(result.message.content, "")


class TestOpenAICompatibleEnvRegistration(_EnvRestoreMixin, unittest.TestCase):
    """Env-driven hosted backend configuration and registration."""

    COMPLETE_ENV: ClassVar[dict[str, str]] = {
        "OOBIR_LLM_BASE_URL": "  https://llm.example/v1  ",
        "OOBIR_LLM_MODEL": "  hosted-model  ",
        "OOBIR_LLM_API_KEY": "  secret-key  ",
    }

    def test_config_reports_each_missing_key(self):
        self._patch_env()
        base_url, model, api_key, missing = (
            llm_backends.openai_compatible_config_from_env()
        )

        self.assertEqual((base_url, model, api_key), ("", "", ""))
        self.assertEqual(
            missing,
            [
                "OOBIR_LLM_BASE_URL",
                "OOBIR_LLM_MODEL",
                "OOBIR_LLM_API_KEY or OPENAI_API_KEY",
            ],
        )

    def test_config_uses_openai_api_key_fallback(self):
        self._patch_env(
            OOBIR_LLM_BASE_URL="https://llm.example",
            OOBIR_LLM_MODEL="hosted-model",
            OPENAI_API_KEY="fallback-key",
        )

        base_url, model, api_key, missing = (
            llm_backends.openai_compatible_config_from_env()
        )

        self.assertEqual(
            (base_url, model, api_key),
            ("https://llm.example", "hosted-model", "fallback-key"),
        )
        self.assertEqual(missing, [])

    def test_config_strips_surrounding_whitespace(self):
        self._patch_env(**self.COMPLETE_ENV)

        base_url, model, api_key, missing = (
            llm_backends.openai_compatible_config_from_env()
        )

        self.assertEqual(
            (base_url, model, api_key),
            ("https://llm.example/v1", "hosted-model", "secret-key"),
        )
        self.assertEqual(missing, [])

    def test_register_from_env_without_keys_raises(self):
        self._patch_env()

        with self.assertRaisesRegex(ValueError, "missing OOBIR_LLM_BASE_URL"):
            llm_backends.register_openai_compatible_backend_from_env()

        self.assertNotIn("openai_compatible", llm_backends.available_backends())

    def test_register_from_env_registers_default_backend(self):
        self._patch_env(**self.COMPLETE_ENV)

        backend = llm_backends.register_openai_compatible_backend_from_env()
        self.addCleanup(llm_backends.unregister_backend, backend.name)

        self.assertEqual(backend.name, "openai_compatible")
        self.assertIs(llm_backends.get_backend(), backend)
        self.assertEqual(backend._chat_url(), "https://llm.example/v1/chat/completions")

    def test_register_from_env_requires_replace_for_duplicates(self):
        self._patch_env(**self.COMPLETE_ENV)

        first = llm_backends.register_openai_compatible_backend_from_env()
        self.addCleanup(llm_backends.unregister_backend, first.name)

        with self.assertRaisesRegex(ValueError, "backend already registered"):
            llm_backends.register_openai_compatible_backend_from_env(replace=False)

        second = llm_backends.register_openai_compatible_backend_from_env()
        self.assertIsNot(first, second)
        self.assertIs(llm_backends.get_backend("openai_compatible"), second)


class TestChatUnknownBackendName(unittest.TestCase):
    """chat() must fail clearly when a named backend is not registered."""

    def test_unknown_name_raises_even_when_other_backends_exist(self):
        backend = FakeBackend("known")
        llm_backends.register_backend(backend)
        self.addCleanup(llm_backends.unregister_backend, "known")

        with self.assertRaisesRegex(RuntimeError, "no LLM backend"):
            llm_backends.chat(name="unknown", model="m", messages=[])

        self.assertEqual(backend.calls, [])


if __name__ == "__main__":
    unittest.main()
