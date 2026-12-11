"""Google Gemini (free tier via Google AI Studio). Key: GEMINI_API_KEY."""
from __future__ import annotations

from ..config import Settings
from .base import MissingKeyError, Provider, ProviderError, register
from .http import post_json

_ENV = ("GEMINI_API_KEY", "GOOGLE_API_KEY")


@register
class GeminiProvider(Provider):
    name = "gemini"
    default_model = "gemini-2.5-flash"

    @classmethod
    def available(cls, settings: Settings) -> bool:
        return bool(settings.key_for(_ENV, "gemini"))

    def complete(self, system: str, prompt: str) -> str:
        key = self.settings.key_for(_ENV, "gemini")
        if not key:
            raise MissingKeyError(
                "No Gemini API key. Get a free one at https://aistudio.google.com/apikey and set "
                "GEMINI_API_KEY (or add \"api_keys\": {\"gemini\": \"...\"} to .recall/config.json).")
        url = f"https://generativelanguage.googleapis.com/v1beta/models/{self.model}:generateContent"
        data = post_json(url, {
            "systemInstruction": {"parts": [{"text": system}]},
            "contents": [{"role": "user", "parts": [{"text": prompt}]}],
            "generationConfig": {"responseMimeType": "application/json", "temperature": 0.3},
        }, headers={"x-goog-api-key": key}, service="Gemini")
        try:
            return "".join(p.get("text", "") for p in data["candidates"][0]["content"]["parts"])
        except (KeyError, IndexError, TypeError) as exc:
            raise ProviderError(f"Gemini returned no text (possibly blocked): {str(data)[:200]}") from exc
