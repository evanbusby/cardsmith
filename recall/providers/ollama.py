"""Ollama (local models, no key). Host: OLLAMA_HOST (default http://127.0.0.1:11434)."""
from __future__ import annotations

import os
import socket
from urllib.parse import urlsplit

from ..config import Settings
from .base import Provider, ProviderError, ProviderUnavailable, register
from .http import post_json


def _host() -> str:
    host = os.environ.get("OLLAMA_HOST", "http://127.0.0.1:11434").rstrip("/")
    return host if host.startswith("http") else f"http://{host}"


@register
class OllamaProvider(Provider):
    name = "ollama"
    default_model = "llama3.1"
    requires_key = False

    @classmethod
    def available(cls, settings: Settings) -> bool:
        """Auto-detect only if something is listening on the Ollama port."""
        parts = urlsplit(_host())
        try:
            with socket.create_connection((parts.hostname or "127.0.0.1", parts.port or 11434), timeout=0.3):
                return True
        except OSError:
            return False

    def complete(self, system: str, prompt: str) -> str:
        host = _host()
        try:
            data = post_json(f"{host}/api/chat", {
                "model": self.model, "stream": False, "format": "json",
                "options": {"temperature": 0.3},
                "messages": [{"role": "system", "content": system}, {"role": "user", "content": prompt}],
            }, timeout=600, service="Ollama")
        except ProviderUnavailable as exc:
            raise ProviderUnavailable(
                f"Ollama is not reachable at {host}. Install it from https://ollama.com, start it "
                f"(`ollama serve`), and pull a model (`ollama pull {self.model}`).") from exc
        except ProviderError as exc:
            if "HTTP 404" in str(exc):
                raise ProviderError(f"Ollama does not have model '{self.model}'. "
                                    f"Run `ollama pull {self.model}` or set RECALL_MODEL.") from exc
            raise
        try:
            return data["message"]["content"]
        except (KeyError, TypeError) as exc:
            raise ProviderError(f"Ollama returned an unexpected response: {str(data)[:200]}") from exc

