"""Study engine shared by the terminal, quiz and web front ends.

Responsibilities: unit gating (principle 10), session queues (9, 14), applying the scheduler
(5), hypercorrection (11), leech flagging (15), pretest/intro bookkeeping (3) and summaries.
"""
from __future__ import annotations

import random
from collections import defaultdict
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import datetime, timedelta

from .config import Settings
from .mastery import unit_mastery, unlocked_unit_count
from .models import SCHEDULED_TYPES, Card, Concept
from .scheduler import (AGAIN, GOOD, GRADE_NAMES, HARD, LEARNING, NEW, REVIEW, CardState, Outcome, SchedulerParams,
                        current_retrievability, schedule)
from .session import LEARN_AHEAD, PlanInput, interleave, plan_study_queue
from .storage import Store, utcnow

QUIZ_DEFAULT_COUNT = 15


@dataclass
class UnitStatus:
    unit: int
    concepts: list[str]
    cards: int
    mastery: float
    unlocked: bool
    intro_seen: bool


@dataclass
class Answered:
    card_id: int
    concept_key: str
    grade: int
    confidence: int | None


@dataclass
class Session:
    mode: str  # "study" or "quiz"
    queue: list[Card]
    started: datetime
    minutes: float | None
    time_limit: bool = True
    pending: list[tuple[datetime, Card]] = field(default_factory=list)
    answered: list[Answered] = field(default_factory=list)
    attempts: dict[int, tuple[str, int]] = field(default_factory=dict)
    total: int = 0

    def over_time(self, now: datetime) -> bool:
        return bool(self.minutes) and now - self.started >= timedelta(minutes=self.minutes)

    def next_card(self, now: datetime) -> Card | None:
        """Next card: a learning-step card whose delay has passed, else the queue, else a
        learning card inside the learn-ahead window. None ends the session."""
        if self.time_limit and self.over_time(now):
            return None
        ready = sorted((p for p in self.pending if p[0] <= now), key=lambda p: p[0])
        last = self.answered[-1].concept_key if self.answered else None
        if ready and (ready[0][1].concept_key != last or not self.queue):
            self.pending.remove(ready[0])
            return ready[0][1]
        if self.queue:
            return self.queue.pop(0)
        if self.pending:
            soonest = min(self.pending, key=lambda p: p[0])
            if soonest[0] <= now + LEARN_AHEAD:
                self.pending.remove(soonest)
                return soonest[1]
        return None

    @property
    def remaining(self) -> int:
        return len(self.queue) + len(self.pending)


class Engine:
    def __init__(self, store: Store, deck_id: int, settings: Settings,
                 clock: Callable[[], datetime] = utcnow, rng: random.Random | None = None) -> None:
        self.store, self.deck_id, self.settings = store, deck_id, settings
        self.clock = clock
        self.rng = rng or random.Random()
        self.params = SchedulerParams(desired_retention=settings.desired_retention)
        self.deck = store.get_deck(deck_id)
        self.concepts: list[Concept] = store.concepts(deck_id)
        self.cards: dict[int, Card] = {c.id: c for c in store.cards(deck_id)}
        self.states: dict[int, CardState] = store.states(deck_id)
        self.by_key = {c.key: c for c in self.concepts}

    # --- units and gating --------------------------------------------------------------------
    def _unit_cards(self, unit: int) -> list[Card]:
        return [c for c in self.cards.values() if c.type in SCHEDULED_TYPES and not c.suspended
                and self.by_key[c.concept_key].unit == unit]

    def unit_statuses(self) -> list[UnitStatus]:
        units = sorted({c.unit for c in self.concepts})
        mastery = [unit_mastery([self.states[c.id] for c in self._unit_cards(u)], self.settings.mastery_min_stability)
                   for u in units]
        unlocked = unlocked_unit_count(mastery, self.settings.mastery_fraction)
        seen = self.store.intro_seen(self.deck_id)
        return [UnitStatus(u, [c.name for c in self.concepts if c.unit == u], len(self._unit_cards(u)), mastery[i],
                           i < unlocked, u in seen) for i, u in enumerate(units)]

    def unlocked_units(self) -> int:
        return sum(s.unlocked for s in self.unit_statuses())

    def pending_intro(self) -> int | None:
        """Lowest unlocked unit whose pretest + lesson the learner has not yet seen."""
        return next((s.unit for s in self.unit_statuses() if s.unlocked and not s.intro_seen), None)

    def intro(self, unit: int) -> dict:
        concepts = [c for c in self.concepts if c.unit == unit]
        pretests = [c for c in self.cards.values() if c.type == "pretest" and self.by_key[c.concept_key].unit == unit]
        return {"unit": unit, "concepts": concepts, "pretests": pretests if self.settings.pretests else []}

    def complete_intro(self, unit: int) -> None:
        self.store.mark_intro_seen(self.deck_id, unit, self.clock())

    def log_pretest(self, card_id: int, answer: str, confidence: int | None) -> None:
        self.store.log_review(card_id, self.clock(), "pretest", None, confidence, answer, 0, None, None, None)

    # --- sessions ----------------------------------------------------------------------------
    @staticmethod
    def local_day_bounds(now: datetime) -> tuple[datetime, datetime]:
        local = now.astimezone()
        start = local.replace(hour=0, minute=0, second=0, microsecond=0)
        return start, start + timedelta(days=1)

    def new_budget(self, now: datetime) -> int:
        start, end = self.local_day_bounds(now)
        used = self.store.new_cards_introduced_on(self.deck_id, start, end)
        return max(self.settings.new_cards_per_day - used, 0)

    def start_study(self, minutes: float | None = None, time_limit: bool = True) -> Session:
        now = self.clock()
        minutes = minutes or self.settings.session_minutes
        plan = PlanInput(list(self.cards.values()), self.states, {c.key: c.unit for c in self.concepts},
                         {c.key: c.position for c in self.concepts}, {c.key: c.prerequisites for c in self.concepts},
                         self.unlocked_units())
        queue = plan_study_queue(plan, now, self.new_budget(now), minutes, self.rng)
        return Session("study", queue, now, minutes, time_limit, total=len(queue))

    def start_quiz(self, unit: int | None = None, count: int = QUIZ_DEFAULT_COUNT,
                   time_limit_minutes: float | None = None) -> Session:
        """Interleaved low-stakes quiz over cards the learner has already met. Quiz answers are
        logged but do not change the schedule, so cramming cannot inflate stability."""
        unlocked = self.unlocked_units()
        if unit is not None and not 1 <= unit <= unlocked:
            raise ValueError(f"Unit {unit} is locked (units 1-{unlocked} are unlocked).")
        pool = [c for c in self.cards.values() if c.type in SCHEDULED_TYPES and not c.suspended
                and self.states[c.id].state != NEW
                and (self.by_key[c.concept_key].unit == unit if unit else self.by_key[c.concept_key].unit <= unlocked)]
        if not pool:
            raise ValueError("Nothing to quiz yet: study some cards first.")
        picked = self.rng.sample(pool, min(count, len(pool)))
        groups: dict[str, list[Card]] = defaultdict(list)
        for card in picked:
            groups[card.concept_key].append(card)
        queue = interleave(groups, self.rng)
        return Session("quiz", queue, self.clock(), time_limit_minutes, total=len(queue))

    # --- answering ---------------------------------------------------------------------------
    def reveal(self, session: Session, card: Card, answer: str, confidence: int) -> None:
        """Retrieval gate: the answer may only be revealed after an attempt and a confidence rating."""
        if not answer.strip():
            raise ValueError("Commit to an answer (or a guess) before revealing.")
        if confidence not in (1, 2, 3):
            raise ValueError("Confidence must be 1, 2 or 3.")
        session.attempts[card.id] = (answer.strip(), confidence)

    def answer(self, session: Session, card: Card, grade: int, duration_ms: int = 0) -> Outcome | None:
        """Grade a revealed card, update the schedule (study mode only) and log the review."""
        if card.id not in session.attempts:
            raise ValueError("Reveal the answer (after attempting it) before grading.")
        if grade not in GRADE_NAMES:
            raise ValueError("Grade must be 1-4.")
        user_answer, confidence = session.attempts.pop(card.id)
        now = self.clock()
        before = self.states[card.id]
        outcome: Outcome | None = None
        after: CardState | None = None
        if session.mode == "study":
            high_confidence = grade == AGAIN and confidence == 3
            outcome = schedule(before, grade, now, self.params, high_confidence)
            after = outcome.state
            self.states[card.id] = after
            self.store.save_state(card.id, after)
            if outcome.lapsed and after.lapses >= self.settings.leech_threshold and not card.leech:
                card.leech = True
                self.store.set_card_flags(card.id, leech=True)
            if after.state != REVIEW and after.due and after.due <= now + LEARN_AHEAD:
                session.pending.append((after.due, card))
        self.store.log_review(card.id, now, session.mode, grade, confidence, user_answer, duration_ms, before, after,
                              outcome.interval.total_seconds() / 86400 if outcome else None)
        session.answered.append(Answered(card.id, card.concept_key, grade, confidence))
        return outcome

    # --- leeches -----------------------------------------------------------------------------
    def replace_leech(self, card: Card, replacements: list[Card]) -> list[int]:
        """Suspend a leech and add its LLM-written replacements as new cards."""
        concept = self.by_key[card.concept_key]
        card.suspended = True
        self.store.set_card_flags(card.id, suspended=True)
        ids = self.store.add_cards(self.deck_id, concept.id, replacements)
        for new_id, new_card in zip(ids, replacements):
            new_card.id, new_card.concept_id = new_id, concept.id
            self.cards[new_id] = new_card
            self.states[new_id] = CardState(NEW)
        return ids

    # --- summaries ---------------------------------------------------------------------------
    def due_counts(self, now: datetime | None = None) -> dict[str, int]:
        now = now or self.clock()
        _, end_today = self.local_day_bounds(now)
        counts = {"due_now": 0, "due_today": 0, "due_tomorrow": 0, "new": 0}
        for card in self.cards.values():
            state = self.states.get(card.id)
            if state is None or card.suspended or card.type == "pretest":
                continue
            if state.state == NEW:
                counts["new"] += 1
            elif state.due:
                counts["due_now"] += state.due <= now
                counts["due_today"] += state.due <= end_today
                counts["due_tomorrow"] += end_today < state.due <= end_today + timedelta(days=1)
        return counts

    def weak_concepts(self, answered: list[Answered], limit: int = 5) -> list[tuple[str, float]]:
        """Concept names ranked by error rate this session (grade Again, or Hard counted as half)."""
        stats: dict[str, list[float]] = defaultdict(list)
        for a in answered:
            stats[a.concept_key].append(1.0 if a.grade == AGAIN else 0.5 if a.grade == HARD else 0.0)
        ranked = sorted(((self.by_key[k].name, sum(v) / len(v)) for k, v in stats.items() if sum(v) > 0),
                        key=lambda t: -t[1])
        return ranked[:limit]

    def summary(self, session: Session) -> dict:
        answered = session.answered
        correct = [a for a in answered if a.grade >= GOOD]
        overconfident = [a for a in answered if a.grade == AGAIN and a.confidence == 3]
        score = (sum(a.grade >= GOOD for a in answered) + 0.5 * sum(a.grade == HARD for a in answered))
        return {
            "mode": session.mode, "answered": len(answered), "correct": len(correct),
            "score": score / len(answered) if answered else 0.0,
            "high_confidence_errors": len(overconfident),
            "weak_concepts": self.weak_concepts(answered),
            "due": self.due_counts(),
            "leeches": [c.id for c in self.cards.values() if c.leech and not c.suspended],
        }

    def mean_retrievability(self, concept_key: str | None = None, now: datetime | None = None) -> float | None:
        now = now or self.clock()
        values = [current_retrievability(self.states[c.id], now) for c in self.cards.values()
                  if c.id in self.states and self.states[c.id].state in (REVIEW, LEARNING) and not c.suspended
                  and (concept_key is None or c.concept_key == concept_key)]
        return sum(values) / len(values) if values else None
