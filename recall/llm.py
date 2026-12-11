"""Structured-JSON LLM client: caching, fence stripping, schema validation, repair retries,
and rate-limit backoff. All network access lives in `providers/`."""
from __future__ import annotations

import json
import re
import time
from collections.abc import Callable
from typing import Any

from . import prompts, schemas
from .cache import DiskCache, make_key
from .providers.base import Provider, ProviderError, RateLimitError

MAX_REPAIRS = 2
MAX_RATE_LIMIT_RETRIES = 5
_FENCE = re.compile(r"^\s*```(?:json)?\s*(.*?)\s*```\s*$", re.S | re.I)


class LLMOutputError(ProviderError):
    """The model never produced valid output, even after repair attempts."""


def extract_json(text: str) -> Any:
    """Parse JSON from a reply, tolerating code fences and surrounding prose."""
    stripped = text.strip()
    match = _FENCE.match(stripped)
    if match:
        stripped = match.group(1)
    try:
        return json.loads(stripped)
    except ValueError:
        start, end = stripped.find("{"), stripped.rfind("}")
        if start == -1 or end <= start:
            raise
        return json.loads(stripped[start:end + 1])


class LLMClient:
    def __init__(self, provider: Provider, cache: DiskCache | None = None,
                 sleep: Callable[[float], None] = time.sleep) -> None:
        self.provider = provider
        self.cache = cache
        self.sleep = sleep
        self.calls = 0  # real provider calls (cache hits excluded)

    def _complete(self, system: str, prompt: str) -> str:
        delay = 2.0
        for attempt in range(MAX_RATE_LIMIT_RETRIES + 1):
            try:
                self.calls += 1
                return self.provider.complete(system, prompt)
            except RateLimitError as exc:
                if attempt == MAX_RATE_LIMIT_RETRIES:
                    raise ProviderError(f"{exc}. Wait a minute and re-run (cached results are kept).") from exc
                self.sleep(exc.retry_after or delay)
                delay = min(delay * 2, 60)
        raise AssertionError("unreachable")

    def ask_json(self, prompt: str, schema: schemas.Validator, system: str = prompts.SYSTEM) -> Any:
        key = make_key(self.provider.name, self.provider.model, system, prompt)
        if self.cache:
            hit = self.cache.get(key)
            if hit is not None:
                try:
                    return schemas.validate(schema, hit)
                except schemas.SchemaError:
                    pass  # stale or hand-edited cache entry: fall through and re-ask
        current = prompt
        last_error = ""
        for attempt in range(MAX_REPAIRS + 1):
            raw = self._complete(system, current)
            try:
                value = schemas.validate(schema, extract_json(raw))
            except (ValueError, schemas.SchemaError) as exc:
                last_error = f"not valid JSON ({exc})" if not isinstance(exc, schemas.SchemaError) else str(exc)
                current = prompts.repair_prompt(prompt, raw, last_error)
                continue
            if self.cache:
                self.cache.set(key, value)
            return value
        raise LLMOutputError(
            f"The model's output was still invalid after {MAX_REPAIRS} repair attempts: {last_error}. "
            "Try a stronger model (RECALL_MODEL) or a smaller input.")
