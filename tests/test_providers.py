import io
import json
import os
import unittest
import urllib.error
from unittest import mock

from recall.config import Settings, load_settings
from recall.providers import REGISTRY, ProviderError, get_provider
from recall.providers.base import MissingKeyError, ProviderUnavailable, RateLimitError
from recall.providers.http import post_json


def http_error(code, headers=None):
    return urllib.error.HTTPError("http://x", code, "err", headers or {}, io.BytesIO(b"body"))


class Registry(unittest.TestCase):
    def test_all_providers_are_registered(self):
        self.assertTrue({"gemini", "groq", "ollama", "replay"} <= set(REGISTRY))

    def test_default_models_are_set(self):
        for name in ("gemini", "groq", "ollama"):
            self.assertTrue(REGISTRY[name].default_model)

    def test_model_override(self):
        self.assertEqual(REGISTRY["groq"](Settings(model="custom")).model, "custom")


class Selection(unittest.TestCase):
    def test_no_keys_gives_actionable_message(self):
        with mock.patch.dict(os.environ, {}, clear=True), \
                mock.patch.object(REGISTRY["ollama"], "available", return_value=False):
            with self.assertRaisesRegex(ProviderError, "GEMINI_API_KEY"):
                get_provider(Settings())

    def test_autodetect_prefers_keyed_provider(self):
        with mock.patch.dict(os.environ, {"GROQ_API_KEY": "k"}, clear=True):
            self.assertEqual(get_provider(Settings()).name, "groq")

    def test_key_from_config_file_value(self):
        with mock.patch.dict(os.environ, {}, clear=True):
            self.assertEqual(get_provider(Settings(api_keys={"gemini": "k"})).name, "gemini")

    def test_unknown_provider(self):
        with self.assertRaisesRegex(ProviderError, "Unknown provider"):
            get_provider(Settings(provider="nope"))

    def test_missing_key_errors_when_called_explicitly(self):
        with mock.patch.dict(os.environ, {}, clear=True):
            for name, hint in (("gemini", "aistudio"), ("groq", "console.groq.com")):
                with self.assertRaisesRegex(MissingKeyError, hint):
                    REGISTRY[name](Settings()).complete("s", "p")

    def test_settings_file_and_overrides(self):
        import tempfile
        from pathlib import Path
        tmp = Path(tempfile.mkdtemp())
        (tmp / "config.json").write_text(json.dumps({"session_minutes": 5, "api_keys": {"groq": "k"}}))
        with mock.patch.dict(os.environ, {"RECALL_HOME": str(tmp)}):
            s = load_settings({"new_cards_per_day": 3, "provider": None})
        self.assertEqual((s.session_minutes, s.new_cards_per_day, s.api_keys), (5, 3, {"groq": "k"}))


class Http(unittest.TestCase):
    def test_429_maps_to_rate_limit_with_retry_after(self):
        with mock.patch("urllib.request.urlopen", side_effect=http_error(429, {"Retry-After": "3"})):
            with self.assertRaises(RateLimitError) as ctx:
                post_json("http://x", {})
        self.assertEqual(ctx.exception.retry_after, 3.0)

    def test_auth_failure_and_network_failure_messages(self):
        with mock.patch("urllib.request.urlopen", side_effect=http_error(401)):
            with self.assertRaisesRegex(ProviderError, "rejected the API key"):
                post_json("http://x", {}, service="Gemini")
        with mock.patch("urllib.request.urlopen", side_effect=urllib.error.URLError("no route")):
            with self.assertRaisesRegex(ProviderUnavailable, "Check your network"):
                post_json("http://x", {})

    def test_ollama_not_running_and_missing_model(self):
        provider = REGISTRY["ollama"](Settings())
        with mock.patch("urllib.request.urlopen", side_effect=urllib.error.URLError("refused")):
            with self.assertRaisesRegex(ProviderUnavailable, "ollama serve"):
                provider.complete("s", "p")
        with mock.patch("urllib.request.urlopen", side_effect=http_error(404)):
            with self.assertRaisesRegex(ProviderError, "ollama pull"):
                provider.complete("s", "p")

    def test_gemini_and_groq_parse_responses(self):
        gem = {"candidates": [{"content": {"parts": [{"text": "{}"}]}}]}
        groq = {"choices": [{"message": {"content": "{}"}}]}
        with mock.patch.dict(os.environ, {"GEMINI_API_KEY": "k", "GROQ_API_KEY": "k"}):
            with mock.patch("recall.providers.gemini.post_json", return_value=gem):
                self.assertEqual(REGISTRY["gemini"](Settings()).complete("s", "p"), "{}")
            with mock.patch("recall.providers.groq.post_json", return_value=groq):
                self.assertEqual(REGISTRY["groq"](Settings()).complete("s", "p"), "{}")
            with mock.patch("recall.providers.gemini.post_json", return_value={"candidates": []}):
                with self.assertRaisesRegex(ProviderError, "no text"):
                    REGISTRY["gemini"](Settings()).complete("s", "p")


if __name__ == "__main__":
    unittest.main()
