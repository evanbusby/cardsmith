"""Provider registry. Every module in this package that registers a Provider is discovered
automatically, so adding a provider means adding one file."""
from __future__ import annotations

import importlib
import pkgutil

from ..config import Settings
from .base import REGISTRY, Provider, ProviderError

for _module in pkgutil.iter_modules(__path__):
    importlib.import_module(f"{__name__}.{_module.name}")

AUTO_ORDER = ("gemini", "groq", "ollama")


def get_provider(settings: Settings) -> Provider:
    """Instantiate the configured provider, auto-detecting one with a key if unset."""
    name = settings.provider
    if not name:
        name = next((n for n in AUTO_ORDER if n in REGISTRY and REGISTRY[n].available(settings)), "")
        if not name:
            raise ProviderError(
                "No LLM provider configured. Either set GEMINI_API_KEY or GROQ_API_KEY (both have free "
                "tiers), start Ollama locally (`ollama serve`), or try the offline demo with "
                "--provider replay.")
    if name not in REGISTRY:
        raise ProviderError(f"Unknown provider '{name}'. Available: {', '.join(sorted(REGISTRY))}")
    return REGISTRY[name](settings)


__all__ = ["REGISTRY", "Provider", "ProviderError", "get_provider"]
