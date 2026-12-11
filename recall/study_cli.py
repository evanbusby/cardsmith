"""Interactive terminal study session and quiz."""
from __future__ import annotations

import time
from collections.abc import Callable

from . import presentation
from .engine import Engine, Session
from .export import label_for
from .models import UNGROUNDED_LABEL, Card
from .scheduler import AGAIN, GOOD, GRADE_NAMES, HARD, format_interval, preview_intervals
from .stats import deck_stats

CONFIDENCE_HELP = "1 = guessing, 2 = unsure, 3 = sure"
RepairFn = Callable[[Card, str], list[Card]]


class QuitSession(Exception):
    pass


class Console:
    """Thin wrapper over input/print so sessions can be scripted in tests."""

    def __init__(self, input_fn: Callable[[str], str] = input, print_fn: Callable[..., None] = print) -> None:
        self._input, self.say = input_fn, print_fn

    def ask(self, prompt: str) -> str:
        try:
            reply = self._input(prompt).strip()
        except (EOFError, KeyboardInterrupt):
            raise QuitSession from None
        if reply.lower() in ("/q", "/quit"):
            raise QuitSession
        return reply

    def choose(self, prompt: str, valid: set[str], default: str | None = None) -> str:
        while True:
            reply = self.ask(prompt) or (default or "")
            if reply in valid:
                return reply
            self.say(f"  Please enter one of: {', '.join(sorted(valid))}")


def show_overview(engine: Engine, console: Console, with_diagram: bool = False) -> None:
    ov, say = engine.deck.overview, console.say
    say(f"\n=== {ov.get('title', engine.deck.name)}: the big picture ===")
    if not engine.deck.grounded:
        say(f"[!] {UNGROUNDED_LABEL}")
    say(f"\nWhat it is: {ov['what_it_is']}\nWhy it matters: {ov['why_it_matters']}\n\nCore ideas:")
    for idea in ov["core_ideas"]:
        say(f"  - {idea['name']}: {idea['one_line']}")
    if ov["relationships"]:
        say("\nHow they relate:")
        for r in ov["relationships"]:
            say(f"  {r['from']} --{r['label']}--> {r['to']}")
    if with_diagram:
        say(f"\nMermaid diagram (paste into any Mermaid renderer):\n```mermaid\n{engine.deck.mermaid}\n```")


def show_intro(engine: Engine, unit: int, console: Console) -> None:
    """Pretest (principle 3), then the lessons with examples, sketch prompts and worked examples."""
    data, say = engine.intro(unit), console.say
    say(f"\n=== Unit {unit}: {', '.join(c.name for c in data['concepts'])} ===")
    if data["pretests"]:
        say("\nPRETEST - expected to be hard. You have not learned this yet; guessing first still helps "
            "you learn it. Leave blank if you have no idea.")
        for card in data["pretests"]:
            say(f"\n  {card.front}")
            attempt = console.ask("  Your guess: ")
            confidence = console.choose(f"  Confidence ({CONFIDENCE_HELP}) [1]: ", {"1", "2", "3"}, "1")
            engine.log_pretest(card.id, attempt, int(confidence))
            say(f"  Answer: {card.back}" + (f"\n  {card.explanation}" if card.explanation else ""))
    for concept in data["concepts"]:
        view = presentation.lesson(concept)
        say(f"\n--- {view['name']} ---\n{view['lesson']}\n  Example: {view['example']}\n  "
            f"Not this: {view['non_example']}")
        if view["sketch"]:
            say(f"  Sketch it: {view['sketch']}")
        worked = view["worked_example"]
        if worked:
            say(f"\n  Worked example: {worked['problem']}")
            for i, step in enumerate(worked["steps"], 1):
                say(f"    {i}. {step}")
            say(f"    Answer: {worked['answer']}")
    console.ask("\nPress Enter to start the cards...")
    engine.complete_intro(unit)


def _attempt(card: Card, console: Console) -> tuple[str, int]:
    """Retrieval gate (principle 4) plus confidence rating (principle 11)."""
    view = presentation.ask(card)
    console.say(f"\n[{view['label']}]\n{view['text']}")
    for i, option in enumerate(view["options"], 1):
        console.say(f"  {chr(96 + i)}) {option}")
    while True:
        attempt = console.ask("Your answer (or type g once you have made a guess in your head): ")
        if attempt:
            break
        console.say("  Commit to an attempt first; the answer stays hidden until you do.")
    confidence = console.choose(f"Confidence ({CONFIDENCE_HELP}): ", {"1", "2", "3"})
    return attempt, int(confidence)


def _grade(card: Card, engine: Engine, session: Session, console: Console) -> int:
    revealed = presentation.reveal(card, engine.deck)
    say = console.say
    say(f"\nAnswer: {revealed['answer']}")
    if revealed["full_text"]:
        say(f"  {revealed['full_text']}")
    if revealed["explanation"]:
        say(f"Why: {revealed['explanation']}")
    if revealed["excerpt"]:
        say(f"Source: \"{revealed['excerpt']}\"")
    suggested = None
    if revealed["key_points"]:
        say("Check your answer against these key points:")
        hits = sum(console.choose(f"  Did you cover: {kp}? [y/n]: ", {"y", "n"}) == "y" for kp in revealed["key_points"])
        ratio = hits / len(revealed["key_points"])
        suggested = GOOD if ratio >= 0.99 else HARD if ratio >= 0.5 else AGAIN
    if session.mode == "study":
        previews = preview_intervals(engine.states[card.id], engine.clock(), engine.params)
        menu = "  ".join(f"{g}={GRADE_NAMES[g]}({format_interval(previews[g])})" for g in GRADE_NAMES)
    else:
        menu = "1=Wrong  2=Partly  3=Right  4=Easy"
    default = str(suggested) if suggested else None
    prompt = f"How did you do? {menu}" + (f" [Enter={suggested}]" if suggested else "") + ": "
    return int(console.choose(prompt, {"1", "2", "3", "4"}, default))


def _after_feedback(card: Card, grade: int, confidence: int, console: Console) -> None:
    if grade <= HARD and card.misconception:
        console.say(f"Likely misconception: {card.misconception}")
    if grade == AGAIN and confidence == 3:
        console.say("You were sure, but wrong: confident errors are the most valuable to fix. This card "
                    "will come back soon.")


def _offer_leech(card: Card, console: Console, repair: RepairFn | None) -> None:
    console.say(f"\nThis card is a leech (failed repeatedly). {card.front[:80]}")
    if repair is None:
        return
    choice = console.choose("Have the model [s]plit it, add a [m]nemonic, or [k]eep it? ", {"s", "m", "k"}, "k")
    if choice == "k":
        return
    try:
        fresh = repair(card, "split" if choice == "s" else "mnemonic")
    except Exception as exc:  # surface any provider/validation failure without ending the session
        console.say(f"Could not repair the card: {exc}")
        return
    console.say(f"Replaced with {len(fresh)} new card(s); the original is suspended.")


def run_session(engine: Engine, session: Session, console: Console, repair: RepairFn | None = None) -> dict:
    say = console.say
    if not engine.deck.grounded:
        say(f"[!] {UNGROUNDED_LABEL}")
    say(f"{session.total} card(s) queued. Type /q at any prompt to stop.")
    try:
        while (card := session.next_card(engine.clock())) is not None:
            started = time.monotonic()
            attempt, confidence = _attempt(card, console)
            engine.reveal(session, card, attempt, confidence)
            grade = _grade(card, engine, session, console)
            was_leech = card.leech
            engine.answer(session, card, grade, int((time.monotonic() - started) * 1000))
            _after_feedback(card, grade, confidence, console)
            if card.leech and not was_leech:
                _offer_leech(card, console, repair)
    except QuitSession:
        say("\nStopping early; progress is saved.")
    summary = engine.summary(session)
    print_summary(summary, console)
    return summary


def print_summary(summary: dict, console: Console) -> None:
    say = console.say
    say(f"\n=== {'Quiz' if summary['mode'] == 'quiz' else 'Session'} summary ===")
    if not summary["answered"]:
        say("No cards answered.")
        return
    say(f"Answered {summary['answered']}, score {summary['score']:.0%}, "
        f"{summary['high_confidence_errors']} high-confidence error(s).")
    if summary["weak_concepts"]:
        say("Weak concepts: " + ", ".join(f"{name} ({rate:.0%} missed)" for name, rate in summary["weak_concepts"]))
    due = summary["due"]
    if summary["mode"] == "study":
        say(f"Due later today: {max(due['due_today'] - due['due_now'], 0)} | due now: {due['due_now']} | "
            f"due tomorrow: {due['due_tomorrow']} | new cards waiting: {due['new']}")


def run_study(engine: Engine, console: Console, repair: RepairFn | None = None) -> dict | None:
    if not engine.store.intro_seen(engine.deck_id):
        show_overview(engine, console)
    while (unit := engine.pending_intro()) is not None:
        try:
            show_intro(engine, unit, console)
        except QuitSession:
            console.say("\nStopping early; progress is saved.")
            return None
    session = engine.start_study()
    if not session.queue:
        due = engine.due_counts()
        console.say(f"Nothing to study right now. Due tomorrow: {due['due_tomorrow']}. "
                    "If you have reached today's new-card limit or a unit is gated, come back later.")
        _print_locks(engine, console)
        return None
    summary = run_session(engine, session, console, repair)
    _print_locks(engine, console)
    return summary


def _print_locks(engine: Engine, console: Console) -> None:
    statuses = engine.unit_statuses()
    locked = next((i for i, s in enumerate(statuses) if not s.unlocked), None)
    if locked is not None:
        prev = statuses[locked - 1]
        console.say(f"Unit {statuses[locked].unit} unlocks when {engine.settings.mastery_fraction:.0%} of unit "
                    f"{prev.unit}'s cards are mastered (now {prev.mastery:.0%}).")


def run_quiz(engine: Engine, console: Console, unit: int | None, cumulative: bool, count: int,
             timed_minutes: float | None) -> dict:
    session = engine.start_quiz(None if cumulative else unit, count, timed_minutes)
    console.say(f"Quiz: {session.total} interleaved question(s)"
                + (f", {timed_minutes:g} minute limit" if timed_minutes else "") + ".")
    return run_session(engine, session, console)


def print_stats(engine: Engine, console: Console) -> None:
    s, say = deck_stats(engine), console.say
    say(f"Deck: {s['deck']}  ({label_for(engine.deck)})")
    est = f"{s['estimated_retention']:.0%}" if s["estimated_retention"] is not None else "n/a"
    acc = f"{s['accuracy']:.0%}" if s["accuracy"] is not None else "n/a"
    say(f"Cards: {s['cards']}  states: {s['by_state']}")
    say(f"Due now: {s['due']['due_now']}  today: {s['due']['due_today']}  tomorrow: {s['due']['due_tomorrow']}  "
        f"new: {s['due']['new']}")
    say(f"Estimated retention now: {est} (target {s['target_retention']:.0%})  reviews: {s['reviews']}  "
        f"accuracy: {acc}  high-confidence errors: {s['high_confidence_errors']}  leeches: {s['leeches']}")
    say("\nUnits:")
    for u in s["units"]:
        say(f"  Unit {u['unit']} {'open  ' if u['unlocked'] else 'locked'} mastery {u['mastery']:.0%}  "
            f"({', '.join(u['concepts'])})")
    say("\nConcept mastery:")
    for c in s["concepts"]:
        ret = f"{c['retention']:.0%}" if c["retention"] is not None else "n/a"
        say(f"  {c['name'][:36]:36} mastered {c['mastered']}/{c['cards']}  retention {ret}  lapses {c['lapses']}")
