"""Mastery gating (principle 10). Pure functions over scheduler states."""
from __future__ import annotations

from collections.abc import Sequence

from .scheduler import REVIEW, CardState


def is_mastered(state: CardState, min_stability: float) -> bool:
    return state.state == REVIEW and state.stability >= min_stability


def unit_mastery(states: Sequence[CardState], min_stability: float) -> float:
    """Fraction of a unit's cards that have graduated with stability >= `min_stability` days."""
    if not states:
        return 1.0
    return sum(is_mastered(s, min_stability) for s in states) / len(states)


def unlocked_unit_count(unit_mastery_by_order: Sequence[float], threshold: float) -> int:
    """Number of unlocked units: unit 1 is always open; each next one needs the previous
    unit (itself unlocked) to reach `threshold`."""
    if not unit_mastery_by_order:
        return 0
    unlocked = 1
    for fraction in unit_mastery_by_order[:-1]:
        if fraction + 1e-9 < threshold:
            break
        unlocked += 1
    return unlocked
