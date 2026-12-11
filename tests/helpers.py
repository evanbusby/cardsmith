"""Shared test fixtures. No test here talks to a real LLM."""
from __future__ import annotations

import json
import tempfile
from datetime import datetime, timedelta, timezone
from pathlib import Path

from recall.config import Settings
from recall.engine import Engine
from recall.ingest import load_source
from recall.llm import LLMClient
from recall.pipeline import build_deck
from recall.providers.base import Provider
from recall.providers.replay import ReplayProvider
from recall.storage import Store

ROOT = Path(__file__).resolve().parents[1]
SAMPLE_SOURCE = ROOT / "examples" / "sample_source.txt"
T0 = datetime(2026, 1, 5, 12, 0, tzinfo=timezone.utc)


class Clock:
    def __init__(self, start: datetime = T0) -> None:
        self.now = start

    def __call__(self) -> datetime:
        return self.now

    def advance(self, **kwargs: float) -> None:
        self.now += timedelta(**kwargs)


class ScriptedProvider(Provider):
    """Returns queued replies (strings) or raises queued exceptions, recording every prompt."""

    name = "scripted"
    default_model = "fake"

    def __init__(self, replies: list) -> None:  # noqa: D107 - bypasses Settings on purpose
        self.model = "fake"
        self.replies = list(replies)
        self.prompts: list[str] = []

    def complete(self, system: str, prompt: str) -> str:
        self.prompts.append(prompt)
        reply = self.replies.pop(0)
        if isinstance(reply, Exception):
            raise reply
        return reply if isinstance(reply, str) else json.dumps(reply)


def temp_settings(**overrides) -> Settings:
    tmp = tempfile.mkdtemp(prefix="recall-test-")
    return Settings(data_dir=Path(tmp), **overrides)


def build_sample(settings: Settings | None = None, store: Store | None = None):
    """Build the bundled sample deck through the replay provider; returns (store, deck_id, settings, report)."""
    settings = settings or temp_settings()
    store = store or Store(":memory:")
    client = LLMClient(ReplayProvider(settings))
    report = build_deck(client, store, settings, load_source(str(SAMPLE_SOURCE)))
    return store, report.deck_id, settings, report


def sample_engine(clock: Clock | None = None, **overrides) -> Engine:
    settings = temp_settings(**overrides)
    store, deck_id, settings, _ = build_sample(settings)
    return Engine(store, deck_id, settings, clock or Clock())
