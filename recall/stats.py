"""Retention estimates, due counts and per-concept mastery for `recall stats`."""
from __future__ import annotations

from .engine import Engine
from .mastery import is_mastered
from .models import SCHEDULED_TYPES
from .scheduler import AGAIN, REVIEW, current_retrievability


def deck_stats(engine: Engine) -> dict:
    now = engine.clock()
    cards = [c for c in engine.cards.values() if c.type in SCHEDULED_TYPES and not c.suspended]
    by_state: dict[str, int] = {}
    for c in cards:
        by_state[engine.states[c.id].state] = by_state.get(engine.states[c.id].state, 0) + 1
    concepts = []
    for concept in engine.concepts:
        own = [c for c in cards if c.concept_key == concept.key]
        states = [engine.states[c.id] for c in own]
        concepts.append({
            "name": concept.name, "unit": concept.unit, "cards": len(own),
            "mastered": sum(is_mastered(s, engine.settings.mastery_min_stability) for s in states),
            "retention": engine.mean_retrievability(concept.key, now),
            "lapses": sum(s.lapses for s in states),
        })
    reviews = [r for r in engine.store.reviews(engine.deck_id) if r["mode"] != "pretest"]
    review_state = [engine.states[c.id] for c in cards if engine.states[c.id].state == REVIEW]
    return {
        "deck": engine.deck.name, "grounded": engine.deck.grounded, "cards": len(cards), "by_state": by_state,
        "due": engine.due_counts(now), "target_retention": engine.settings.desired_retention,
        "estimated_retention": (sum(current_retrievability(s, now) for s in review_state) / len(review_state)
                                if review_state else None),
        "reviews": len(reviews),
        "accuracy": (sum(1 for r in reviews if r["grade"] and r["grade"] > AGAIN) / len(reviews) if reviews else None),
        "high_confidence_errors": sum(1 for r in reviews if r["grade"] == AGAIN and r["confidence"] == 3),
        "leeches": sum(1 for c in cards if c.leech),
        "units": [{"unit": u.unit, "mastery": u.mastery, "unlocked": u.unlocked, "concepts": u.concepts}
                  for u in engine.unit_statuses()],
        "concepts": concepts,
    }
