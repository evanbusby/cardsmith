"""FSRS-style spaced-repetition scheduler (pure, no I/O).

Principle 5 (spaced repetition). This is an independent implementation written from the
published description of the FSRS memory model (a power-law forgetting curve over
*stability* and *difficulty*), not derived from any GPL implementation.

Model summary
-------------
* Retrievability  R(t, S) = (1 + FACTOR * t / S) ** DECAY, so R(S, S) == 0.9.
* Stability S is the number of days until R falls to 90 %.
* Interval for a target retention r:  I = S / FACTOR * (r ** (1 / DECAY) - 1).
* Difficulty D in [1, 10] drifts with each grade and reverts toward the initial value.

The default weights are the published FSRS-4.5 defaults as the author remembers them. They
are *not* fitted to any learner; the full review history is stored so they can be re-fit.
New and lapsed cards pass through short minute-scale learning steps before day-scale review.
"""
from __future__ import annotations

import math
from dataclasses import dataclass, field, replace
from datetime import datetime, timedelta

AGAIN, HARD, GOOD, EASY = 1, 2, 3, 4
GRADE_NAMES = {AGAIN: "Again", HARD: "Hard", GOOD: "Good", EASY: "Easy"}

DECAY = -0.5
FACTOR = 19 / 81  # chosen so that R(S, S) == 0.9

DEFAULT_WEIGHTS: tuple[float, ...] = (
    0.4872, 1.4003, 3.7145, 13.8206, 5.1618, 1.2298, 0.8975, 0.031, 1.6474,
    0.1367, 1.0461, 2.1072, 0.0793, 0.3246, 1.587, 0.2272, 2.8755,
)

NEW, LEARNING, REVIEW, RELEARNING = "new", "learning", "review", "relearning"

# Design choice (not a published constant): a confident wrong answer is the strongest
# signal that the memory is a misconception, so stability is cut further after it.
HIGH_CONFIDENCE_LAPSE_FACTOR = 0.7


@dataclass(frozen=True)
class SchedulerParams:
    desired_retention: float = 0.9
    weights: tuple[float, ...] = DEFAULT_WEIGHTS
    learning_steps: tuple[int, ...] = (1, 10)  # minutes
    relearning_steps: tuple[int, ...] = (10,)  # minutes
    max_interval_days: int = 36500

    def __post_init__(self) -> None:
        if not 0.7 <= self.desired_retention <= 0.99:
            raise ValueError("desired_retention must be between 0.70 and 0.99")
        if len(self.weights) != len(DEFAULT_WEIGHTS):
            raise ValueError(f"expected {len(DEFAULT_WEIGHTS)} weights")
        if not self.learning_steps or not self.relearning_steps:
            raise ValueError("learning steps must not be empty")


@dataclass(frozen=True)
class CardState:
    state: str = NEW
    step: int = 0
    stability: float = 0.0
    difficulty: float = 0.0
    due: datetime | None = None
    last_review: datetime | None = None
    reps: int = 0
    lapses: int = 0
    hypercorrect: bool = False  # last failure was a high-confidence error


@dataclass(frozen=True)
class Outcome:
    state: CardState
    interval: timedelta
    lapsed: bool


def retrievability(elapsed_days: float, stability: float) -> float:
    """Probability of recall after `elapsed_days` for a memory of given stability."""
    if stability <= 0:
        return 0.0
    return (1 + FACTOR * max(elapsed_days, 0.0) / stability) ** DECAY


def next_interval_days(stability: float, retention: float = 0.9) -> float:
    """Days until predicted retrievability drops to `retention`."""
    return stability / FACTOR * (retention ** (1 / DECAY) - 1)


def current_retrievability(state: CardState, now: datetime) -> float:
    if state.state == NEW or state.last_review is None:
        return 0.0
    return retrievability((now - state.last_review).total_seconds() / 86400, state.stability)


def _clamp_d(d: float) -> float:
    return min(max(d, 1.0), 10.0)


def initial_stability(grade: int, w: tuple[float, ...]) -> float:
    return max(w[grade - 1], 0.1)


def initial_difficulty(grade: int, w: tuple[float, ...]) -> float:
    return _clamp_d(w[4] - (grade - 3) * w[5])


def next_difficulty(d: float, grade: int, w: tuple[float, ...]) -> float:
    shifted = d - w[6] * (grade - 3)
    return _clamp_d(w[7] * w[4] + (1 - w[7]) * shifted)


def stability_after_success(d: float, s: float, r: float, grade: int, w: tuple[float, ...]) -> float:
    penalty = w[15] if grade == HARD else 1.0
    bonus = w[16] if grade == EASY else 1.0
    growth = math.exp(w[8]) * (11 - d) * s ** -w[9] * (math.exp(w[10] * (1 - r)) - 1)
    return s * (1 + growth * penalty * bonus)


def stability_after_lapse(d: float, s: float, r: float, w: tuple[float, ...]) -> float:
    new = w[11] * d ** -w[12] * ((s + 1) ** w[13] - 1) * math.exp(w[14] * (1 - r))
    return max(min(new, s), 0.1)


def _review_days(stability: float, p: SchedulerParams) -> float:
    return min(max(next_interval_days(stability, p.desired_retention), 1.0), p.max_interval_days)


def _graduate(state: CardState, now: datetime, p: SchedulerParams, days: float | None = None) -> Outcome:
    days = max(1, round(_review_days(state.stability, p))) if days is None else days
    interval = timedelta(days=days)
    return Outcome(replace(state, state=REVIEW, step=0, due=now + interval), interval, False)


def _step_outcome(state: CardState, now: datetime, steps: tuple[int, ...], step: int, lapsed: bool) -> Outcome:
    interval = timedelta(minutes=steps[step])
    return Outcome(replace(state, step=step, due=now + interval), interval, lapsed)


def _advance_steps(state: CardState, grade: int, now: datetime, steps: tuple[int, ...],
                   p: SchedulerParams) -> Outcome:
    """Shared learning/relearning step logic for grades on a card inside its steps."""
    if grade == AGAIN:
        return _step_outcome(state, now, steps, 0, False)
    if grade == HARD:
        return _step_outcome(state, now, steps, state.step, False)
    if grade == EASY or state.step + 1 >= len(steps):
        return _graduate(state, now, p)
    return _step_outcome(state, now, steps, state.step + 1, False)


def schedule(state: CardState, grade: int, now: datetime, params: SchedulerParams | None = None,
             high_confidence: bool = False) -> Outcome:
    """Apply one review and return the new state plus the delay until the next one."""
    if grade not in GRADE_NAMES:
        raise ValueError("grade must be 1 (Again) .. 4 (Easy)")
    p = params or SchedulerParams()
    w = p.weights
    base = replace(state, reps=state.reps + 1, last_review=now, hypercorrect=False)

    if state.state == NEW:
        base = replace(base, stability=initial_stability(grade, w),
                       difficulty=initial_difficulty(grade, w), state=LEARNING, step=0)
        if grade == EASY:
            return _graduate(base, now, p)
        steps = p.learning_steps
        if grade == GOOD and len(steps) == 1:
            return _graduate(base, now, p)
        first = 1 if grade == GOOD else 0
        return _step_outcome(base, now, steps, first, False)

    if state.state in (LEARNING, RELEARNING):
        steps = p.learning_steps if state.state == LEARNING else p.relearning_steps
        if state.state == LEARNING and grade == EASY:
            base = replace(base, stability=max(base.stability, initial_stability(EASY, w)))
        return _advance_steps(base, grade, now, steps, p)

    elapsed = (now - state.last_review).total_seconds() / 86400 if state.last_review else 0.0
    r = retrievability(elapsed, state.stability)
    d = next_difficulty(state.difficulty, grade, w)
    if grade == AGAIN:
        s = stability_after_lapse(state.difficulty, state.stability, r, w)
        if high_confidence:
            s = max(s * HIGH_CONFIDENCE_LAPSE_FACTOR, 0.1)
        lapsed = replace(base, state=RELEARNING, stability=s, difficulty=d, lapses=state.lapses + 1,
                         hypercorrect=high_confidence)
        return _step_outcome(lapsed, now, p.relearning_steps, 0, True)

    stabilities = {g: stability_after_success(state.difficulty, state.stability, r, g, w)
                   for g in (HARD, GOOD, EASY)}
    days = {g: _review_days(s, p) for g, s in stabilities.items()}
    # Keep Hard < Good < Easy even when rounding to whole days.
    hard = min(round(days[HARD]), round(days[GOOD]))
    good = max(round(days[GOOD]), hard + 1)
    easy = max(round(days[EASY]), good + 1)
    chosen = {HARD: hard, GOOD: good, EASY: easy}[grade]
    chosen = min(max(chosen, 1), p.max_interval_days)
    reviewed = replace(base, stability=stabilities[grade], difficulty=d)
    return _graduate(reviewed, now, p, days=chosen)


def preview_intervals(state: CardState, now: datetime, params: SchedulerParams | None = None
                      ) -> dict[int, timedelta]:
    """Delay each grade would produce, for showing on the grade buttons."""
    return {g: schedule(state, g, now, params).interval for g in GRADE_NAMES}


def format_interval(delta: timedelta) -> str:
    seconds = delta.total_seconds()
    if seconds < 3600:
        return f"{max(1, round(seconds / 60))}m"
    if seconds < 86400:
        return f"{round(seconds / 3600)}h"
    days = seconds / 86400
    return f"{round(days)}d" if days < 60 else f"{days / 30.4:.1f}mo"


@dataclass(frozen=True)
class ReviewRecord:
    """One logged review; enough to replay history through a re-fitted scheduler."""
    grade: int
    reviewed_at: datetime
    confidence: int | None = None
    extra: dict = field(default_factory=dict)
