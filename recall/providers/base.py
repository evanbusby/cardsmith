"""Provider interface, error types and the registry used to look providers up by name."""
from __future__ import annotations

from abc import ABC, abstractmethod

from ..config import Settings


class ProviderError(RuntimeError):
    """Any failure talking to a model; the message is meant to be shown to the user."""


class MissingKeyError(ProviderError):
    """No API key configured for a hosted provider."""


class ProviderUnavailable(ProviderError):
    """Network failure or local server not running."""


class RateLimitError(ProviderError):
    def __init__(self, message: str, retry_after: float | None = None) -> None:
        super().__init__(message)
        self.retry_after = retry_after


class Provider(ABC):
    """Subclass, set `name` and `default_model`, and drop the file in `providers/`."""

    name: str = ""
    default_model: str = ""
    requires_key: bool = True

    def __init__(self, settings: Settings) -> None:
        self.settings = settings
        self.model = settings.model or self.default_model

    @classmethod
    def available(cls, settings: Settings) -> bool:
        """Whether this provider is usable without further setup (used by auto-detect)."""
        return True

    @abstractmethod
    def complete(self, system: str, prompt: str) -> str:
        """Return the model's raw text reply, asked to be a single JSON document."""


REGISTRY: dict[str, type[Provider]] = {}


def register(cls: type[Provider]) -> type[Provider]:
    if not cls.name:
        raise ValueError(f"{cls.__name__} must set `name`")
    REGISTRY[cls.name] = cls
    return cls
