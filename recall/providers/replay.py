"""Offline provider that replays recorded responses from a JSON fixture (no network, no key).

Used for the bundled demo and for tests. The fixture maps each task to a response:
`concepts`, `overview`, optional `leech`, and `cards` keyed by concept name. Prompts carry
`TASK:` / `CONCEPT:` marker lines (see prompts.py) that select the response.
"""
from __future__ import annotations

import json
import os
import re
from pathlib import Path

from .base import Provider, ProviderError, register

DEFAULT_FIXTURE = Path(__file__).resolve().parents[2] / "examples" / "sample_llm_output.json"


@register
class ReplayProvider(Provider):
    name = "replay"
    default_model = "recorded"
    requires_key = False

    def complete(self, system: str, prompt: str) -> str:
        path = Path(os.environ.get("RECALL_REPLAY_FILE", DEFAULT_FIXTURE))
        try:
            fixture = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError) as exc:
            raise ProviderError(f"Replay fixture {path} is unreadable: {exc}") from exc
        task = re.search(r"^TASK: (\w+)", prompt, re.M)
        if not task:
            raise ProviderError("Replay provider needs a 'TASK:' marker in the prompt")
        kind = task.group(1)
        if kind in ("concepts", "outline", "merge"):
            response = fixture.get("concepts")
        elif kind == "cards":
            concept = re.search(r"^CONCEPT: (.+)$", prompt, re.M)
            response = fixture.get("cards", {}).get(concept.group(1).strip() if concept else "")
        else:
            response = fixture.get(kind)
        if response is None:
            raise ProviderError(f"Replay fixture has no recorded response for task '{kind}'")
        return json.dumps(response)
