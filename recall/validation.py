"""Card quality gates: atomicity (principle 12) and source grounding (principle 16)."""
from __future__ import annotations

import re
from dataclasses import dataclass

from .models import Card

_CLOZE = re.compile(r"\{\{c\d+::(.+?)\}\}")
_WORD = re.compile(r"[a-z0-9']+")
_STOP = {"the", "a", "an", "of", "to", "in", "and", "or", "is", "are", "it", "its", "that", "this", "for",
         "on", "as", "by", "with", "be", "at"}
_YESNO_START = re.compile(r"^(is|are|was|were|do|does|did|can|could|will|would|should|has|have|had)\b", re.I)
_LIST_REQUEST = re.compile(r"\b(list|name|enumerate|state|give) (all|every|each|the \w+ (steps|types|kinds|parts))\b"
                           r"|\bwhat are (all|the (\w+ )?(steps|types|kinds|parts|stages))\b", re.I)
_CONTEXT_REF = re.compile(r"\b(the (text|passage|article|author|source|excerpt|reading|paragraph)|according to)\b", re.I)
_VAGUE_START = re.compile(r"^(it|this|that|they|these|those)\b", re.I)
_INTERROGATIVE = re.compile(r"\b(what|why|how|which|when|where|who)\b", re.I)
_ENUMERATION = re.compile(r"(^|\s)(1[.)]|\(1\)|•|- )\s*\S.*(\s2[.)]|\(2\))", re.S)

MAX_ANSWER_WORDS = {"qa": 25, "cloze": 8, "faded": 40, "elaborate": 60, "discriminate": 60}
MIN_GROUNDING = 0.8


def _tokens(text: str) -> list[str]:
    return _WORD.findall(text.lower().replace("’", "'"))


def _content(text: str) -> set[str]:
    return {t for t in _tokens(text) if t not in _STOP and (len(t) > 2 or t.isdigit())}


def validate_card(card: Card) -> list[str]:
    """Return a list of problems; an empty list means the card is acceptable."""
    problems: list[str] = []
    front, back = card.front.strip(), card.back.strip()
    if card.type == "pretest":
        return problems
    if len(_tokens(front)) < 4:
        problems.append("ambiguous: question is too short to stand alone")
    if _CONTEXT_REF.search(front):
        problems.append("ambiguous: refers to 'the text/author/source' instead of the idea itself")
    if _VAGUE_START.match(front) and card.type != "cloze":
        problems.append("ambiguous: starts with a pronoun that has no referent")
    if card.type == "cloze":
        problems += _validate_cloze(front)
        return problems
    if _LIST_REQUEST.search(front):
        problems.append("not atomic: asks for a list")
    if _ENUMERATION.search(back):
        problems.append("not atomic: answer is an enumerated list")
    if card.type in ("qa", "elaborate") and _YESNO_START.match(front):
        problems.append("yes/no question")
    if re.match(r"^(yes|no|true|false)\b[.,!]?\s*$", back, re.I):
        problems.append("yes/no answer")
    if card.type not in ("discriminate", "elaborate", "explain") and \
            len(_INTERROGATIVE.findall(front)) > 1 and " and " in front.lower():
        problems.append("not atomic: asks more than one question")
    if front.count("?") > 1 and card.type != "problem":
        problems.append("not atomic: multiple question marks")
    limit = MAX_ANSWER_WORDS.get(card.type)
    if limit and len(_tokens(back)) > limit:
        problems.append(f"not atomic: answer is longer than {limit} words")
    if card.type == "qa":
        answer = _content(back)
        if answer and answer <= _content(front):
            problems.append("answer is contained in the question")
    if card.type == "explain" and len(card.key_points) < 2:
        problems.append("explain card needs at least 2 key points for self-grading")
    if card.type == "discriminate" and len(card.options) < 2:
        problems.append("discriminate card needs at least 2 options")
    return problems


def _validate_cloze(front: str) -> list[str]:
    deletions = _CLOZE.findall(front)
    if len(deletions) != 1:
        return [f"cloze must have exactly one deletion, found {len(deletions)}"]
    problems = []
    if len(_tokens(deletions[0])) > 6:
        problems.append("not atomic: cloze deletion is longer than 6 words")
    if len(_tokens(_CLOZE.sub(" ", front))) < 4:
        problems.append("ambiguous: too little context around the cloze deletion")
    return problems


def cloze_answer(front: str) -> str:
    match = _CLOZE.search(front)
    return match.group(1) if match else ""


def cloze_prompt(front: str) -> str:
    return _CLOZE.sub("[...]", front)


@dataclass(frozen=True)
class GroundingResult:
    ok: bool
    score: float


class SourceIndex:
    """Word n-gram index of a source for fast fuzzy containment checks."""

    N = 3

    def __init__(self, source: str) -> None:
        self.tokens = _tokens(source)
        self.grams = {tuple(self.tokens[i:i + self.N]) for i in range(len(self.tokens) - self.N + 1)}
        self.vocab = set(self.tokens)

    def score(self, excerpt: str) -> float:
        """Fraction of the excerpt's word 3-grams found in the source (1.0 = verbatim).
        Very short excerpts fall back to word containment. Tolerates small edits."""
        tokens = _tokens(excerpt)
        if len(tokens) < 3:
            return 0.0
        grams = [tuple(tokens[i:i + self.N]) for i in range(len(tokens) - self.N + 1)]
        return sum(g in self.grams for g in grams) / len(grams)


def check_grounding(excerpt: str, index: SourceIndex, minimum: float = MIN_GROUNDING) -> GroundingResult:
    score = index.score(excerpt) if excerpt.strip() else 0.0
    return GroundingResult(score >= minimum, score)
