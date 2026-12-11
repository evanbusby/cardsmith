"""Plain data containers shared across modules."""
from __future__ import annotations

from dataclasses import dataclass, field

UNGROUNDED_LABEL = "Model-generated, not source-grounded: verify important facts."

# Card types. "pretest" cards are shown before instruction and never scheduled.
CARD_TYPES = ("qa", "cloze", "elaborate", "explain", "discriminate", "faded", "problem", "pretest")
SCHEDULED_TYPES = tuple(t for t in CARD_TYPES if t != "pretest")


@dataclass
class Concept:
    key: str
    name: str
    summary: str
    kind: str = "conceptual"  # or "procedural"
    prerequisites: list[str] = field(default_factory=list)
    unit: int = 1
    position: int = 0
    lesson: str = ""
    example: str = ""
    non_example: str = ""
    visual: str = ""
    worked_example: dict = field(default_factory=dict)  # {problem, steps, answer}
    id: int | None = None


@dataclass
class Card:
    type: str
    front: str
    back: str
    concept_key: str = ""
    explanation: str = ""
    misconception: str = ""
    excerpt: str = ""
    key_points: list[str] = field(default_factory=list)
    options: list[str] = field(default_factory=list)
    grounded: bool = True
    suspended: bool = False
    leech: bool = False
    id: int | None = None
    concept_id: int | None = None


@dataclass
class Deck:
    name: str
    grounded: bool
    topic: str = ""
    source_desc: str = ""
    source_text: str = ""
    overview: dict = field(default_factory=dict)
    mermaid: str = ""
    created_at: str = ""
    id: int | None = None
