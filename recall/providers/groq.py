"""Groq (free tier, OpenAI-compatible API). Key: GROQ_API_KEY."""
from __future__ import annotations

from ..config import Settings
from .base import MissingKeyError, Provider, ProviderError, register
from .http import post_json

_ENV = ("GROQ_API_KEY",)


@register
class GroqProvider(Provider):
    name = "groq"
    default_model = "llama-3.3-70b-versatile"

    @classmethod
    def available(cls, settings: Settings) -> bool:
        return bool(settings.key_for(_ENV, "groq"))

    def complete(self, system: str, prompt: str) -> str:
        key = self.settings.key_for(_ENV, "groq")
        if not key:
            raise MissingKeyError(
                "No Groq API key. Get a free one at https://console.groq.com/keys and set "
                "GROQ_API_KEY (or add \"api_keys\": {\"groq\": \"...\"} to .recall/config.json).")
        data = post_json("https://api.groq.com/openai/v1/chat/completions", {
            "model": self.model, "temperature": 0.3,
            "response_format": {"type": "json_object"},
            "messages": [{"role": "system", "content": system}, {"role": "user", "content": prompt}],
        }, headers={"Authorization": f"Bearer {key}"}, service="Groq")
        try:
            return data["choices"][0]["message"]["content"]
        except (KeyError, IndexError, TypeError) as exc:
            raise ProviderError(f"Groq returned an unexpected response: {str(data)[:200]}") from exc
