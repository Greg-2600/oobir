"""Offline tests for the pluggable LLM backend interface."""

import os
import sys
import unittest
from types import SimpleNamespace
from unittest.mock import patch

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


if __name__ == "__main__":
    unittest.main()
