"""Study-session planning: interleaving, time caps, daily new-card limits (principles 9 and 14).
Pure functions; the stateful orchestration lives in engine.py."""
from __future__ import annotations

import random
from collections import Counter, deque
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import TypeVar

from .models import Card
from .scheduler import NEW, REVIEW, CardState, current_retrievability

T = TypeVar("T")

LEARN_AHEAD = timedelta(minutes=20)
SECONDS_PER = {"new": 45, "review": 25, "explain": 90}


def interleave(groups: Mapping[str, Sequence[T]], rng: random.Random,
               gates: Mapping[str, set[str]] | None = None) -> list[T]:
    """Mix items from several groups so neighbours rarely share a group.

    Order inside a group is preserved. `gates[g]` lists groups that must have emitted at least
    one item before group `g` may start, which keeps new material in prerequisite order while
    still interleaving it.
    """
    gates = gates or {}
    queues = {k: deque(v) for k, v in groups.items() if v}
    emitted: Counter[str] = Counter()
    out: list[T] = []
    last = None
    while queues:
        open_groups = [k for k in queues if all(emitted[g] > 0 or g not in queues for g in gates.get(k, ()))]
        pool = open_groups or list(queues)
        choices = [k for k in pool if k != last] or pool
        biggest = max(len(queues[k]) for k in choices)
        pick = rng.choice([k for k in choices if len(queues[k]) == biggest])
        out.append(queues[pick].popleft())
        emitted[pick] += 1
        last = pick
        if not queues[pick]:
            del queues[pick]
    return out


def estimate_seconds(card: Card, is_new: bool) -> int:
    if card.type in ("explain", "problem"):
        return SECONDS_PER["explain"]
    return SECONDS_PER["new" if is_new else "review"]


@dataclass(frozen=True)
class PlanInput:
    cards: Sequence[Card]
    states: Mapping[int, CardState]
    unit_of: Mapping[str, int]  # concept key -> unit
    position_of: Mapping[str, int]  # concept key -> order in the concept map
    prerequisites: Mapping[str, Sequence[str]]
    unlocked_units: int


def plan_study_queue(plan: PlanInput, now: datetime, new_budget: int, minutes: float,
                     rng: random.Random) -> list[Card]:
    """Choose which cards to study now, within the daily-new limit and the time cap.

    Order of priority: high-confidence errors, then due reviews (least retrievable first),
    then new cards in prerequisite order. The chosen set is interleaved across concepts.
    """
    eligible = [c for c in plan.cards if c.type != "pretest" and not c.suspended and c.id in plan.states
                and plan.unit_of[c.concept_key] <= plan.unlocked_units]
    due = [c for c in eligible if plan.states[c.id].state != NEW and plan.states[c.id].due
           and plan.states[c.id].due <= now + (LEARN_AHEAD if plan.states[c.id].state != REVIEW else timedelta(0))]
    due.sort(key=lambda c: (not plan.states[c.id].hypercorrect, current_retrievability(plan.states[c.id], now), c.id))
    fresh = sorted((c for c in eligible if plan.states[c.id].state == NEW),
                   key=lambda c: (plan.position_of[c.concept_key], c.id))[:max(new_budget, 0)]
    chosen: list[Card] = []
    spent = 0.0
    for card, is_new in [(c, False) for c in due] + [(c, True) for c in fresh]:
        cost = estimate_seconds(card, is_new)
        if chosen and spent + cost > minutes * 60:
            continue
        chosen.append(card)
        spent += cost
    groups: dict[str, list[Card]] = {}
    for card in chosen:
        groups.setdefault(card.concept_key, []).append(card)
    new_keys = {c.concept_key for c in chosen if plan.states[c.id].state == NEW}
    gates = {k: {p for p in plan.prerequisites.get(k, ()) if p in new_keys} for k in new_keys}
    mixed = interleave(groups, rng, gates)
    urgent = [c for c in mixed if plan.states[c.id].hypercorrect]
    return urgent + [c for c in mixed if not plan.states[c.id].hypercorrect]
