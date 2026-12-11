"""Settings: defaults < `<data dir>/config.json` (gitignored) < environment < CLI flags.

API keys are never stored in the repository; they come from environment variables
(GEMINI_API_KEY, GROQ_API_KEY) or from keys in the gitignored config file.
"""
from __future__ import annotations

import json
import os
from dataclasses import dataclass, field, fields
from pathlib import Path
from typing import Any


@dataclass
class Settings:
    data_dir: Path = field(default_factory=lambda: Path(os.environ.get("RECALL_HOME", ".recall")))
    provider: str = ""  # empty = auto-detect
    model: str = ""  # empty = provider default
    desired_retention: float = 0.9
    session_minutes: int = 20
    new_cards_per_day: int = 15
    unit_size: int = 3
    mastery_fraction: float = 0.8
    mastery_min_stability: float = 3.0
    leech_threshold: int = 4
    max_concepts: int = 16
    chunk_chars: int = 6000
    pretests: bool = True
    api_keys: dict[str, str] = field(default_factory=dict)

    @property
    def db_path(self) -> Path:
        return self.data_dir / "recall.db"

    @property
    def cache_dir(self) -> Path:
        return self.data_dir / "cache"

    def key_for(self, env_names: tuple[str, ...], config_name: str) -> str:
        for name in env_names:
            if os.environ.get(name):
                return os.environ[name]
        return self.api_keys.get(config_name, "")


_ENV = {"provider": "RECALL_PROVIDER", "model": "RECALL_MODEL"}


def load_settings(overrides: dict[str, Any] | None = None) -> Settings:
    settings = Settings()
    config_file = settings.data_dir / "config.json"
    values: dict[str, Any] = {}
    if config_file.is_file():
        try:
            values = json.loads(config_file.read_text(encoding="utf-8"))
        except ValueError as exc:
            raise SystemExit(f"Could not parse {config_file}: {exc}") from exc
    for attr, env in _ENV.items():
        if os.environ.get(env):
            values[attr] = os.environ[env]
    values.update({k: v for k, v in (overrides or {}).items() if v is not None})
    known = {f.name for f in fields(Settings)}
    unknown = set(values) - known
    if unknown:
        raise SystemExit(f"Unknown setting(s) {sorted(unknown)} (valid: {sorted(known)})")
    for name, value in values.items():
        setattr(settings, name, Path(value) if name == "data_dir" else value)
    return settings
