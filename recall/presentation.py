"""Front-end-neutral rendering of cards: what to ask, and what to show after the attempt."""
from __future__ import annotations

from .models import Card, Concept, Deck
from .validation import cloze_answer, cloze_prompt

TYPE_LABELS = {
    "qa": "Question", "cloze": "Fill in the blank", "elaborate": "Why / how", "explain": "Explain in your own words",
    "discriminate": "Tell them apart", "faded": "Complete the worked step", "problem": "Solve it yourself",
    "pretest": "Pretest: expected to be hard",
}


def ask(card: Card) -> dict:
    """What the learner sees before attempting. Never includes the answer."""
    text = cloze_prompt(card.front) if card.type == "cloze" else card.front
    return {"id": card.id, "type": card.type, "label": TYPE_LABELS[card.type], "text": text,
            "options": card.options, "free_recall": card.type in ("explain", "problem")}


def reveal(card: Card, deck: Deck) -> dict:
    """What is shown after the attempt and confidence rating."""
    return {"answer": cloze_answer(card.front) if card.type == "cloze" else card.back,
            "full_text": card.front.replace("{{c1::", "").replace("}}", "") if card.type == "cloze" else "",
            "explanation": card.explanation, "misconception": card.misconception,
            "excerpt": card.excerpt if deck.grounded else "", "key_points": card.key_points,
            "grounded": deck.grounded}


def lesson(concept: Concept) -> dict:
    return {"name": concept.name, "kind": concept.kind, "lesson": concept.lesson, "example": concept.example,
            "non_example": concept.non_example, "sketch": concept.visual, "worked_example": concept.worked_example}
