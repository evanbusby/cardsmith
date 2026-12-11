"""All LLM prompts. Each carries a `TASK:` marker (used by the replay provider) and a
comment naming the learning principle it implements (numbering follows docs/LEARNING_SCIENCE.md)."""
from __future__ import annotations

import json

SYSTEM = (
    "You are an expert instructional designer building study material for an absolute beginner. "
    "Use plain language and define jargon. Reply with ONE valid JSON document and nothing else "
    "(no prose, no markdown fences)."
)

_GROUNDED_RULE = (
    "Use ONLY the SOURCE text below. Do not add outside facts. Every card must include an "
    "'excerpt': a short verbatim quote (5-30 words, copied exactly) from the SOURCE that supports it."
)
_UNGROUNDED_RULE = (
    "There is no source text; write from general knowledge, be conservative, and avoid obscure "
    "claims. Leave every 'excerpt' as an empty string."
)


def _rule(grounded: bool) -> str:
    return _GROUNDED_RULE if grounded else _UNGROUNDED_RULE


_CONCEPT_SHAPE = (
    '{"concepts": [{"name": "short noun phrase", "summary": "one sentence", '
    '"prerequisites": ["names of other concepts needed first"], "kind": "conceptual|procedural"}]}'
)


def concepts_prompt(chunk: str, topic: str, max_concepts: int) -> str:
    # Principle 2 (prerequisite-aware concept map): map step of map-reduce extraction.
    return (
        f"TASK: concepts\nExtract the key concepts a beginner must learn from this part of the SOURCE"
        f"{f' (topic: {topic})' if topic else ''}. Give at most {max_concepts} concepts, each an atomic idea "
        "with a distinct name. List prerequisites using the exact names of other concepts. Mark a concept "
        "'procedural' if it is a calculation or step-by-step skill, else 'conceptual'.\n"
        f"Shape: {_CONCEPT_SHAPE}\n\nSOURCE:\n<<<\n{chunk}\n>>>")


def merge_prompt(partials: list[dict], topic: str, max_concepts: int) -> str:
    # Principle 2: reduce step; dedupe per-chunk concept lists into one prerequisite graph.
    return (
        f"TASK: merge\nMerge these concept lists (from different parts of one source) into at most "
        f"{max_concepts} concepts. Combine duplicates, keep distinct names, and make every prerequisite "
        "an exact name from your output. Prerequisites must not form cycles.\n"
        f"Shape: {_CONCEPT_SHAPE}\n\nLISTS:\n{json.dumps(partials, ensure_ascii=False)}"
        f"{f'{chr(10)}Topic: {topic}' if topic else ''}")


def outline_prompt(topic: str, max_concepts: int) -> str:
    # Principle 2 + 16: topic-only mode (ungrounded); the UI labels all output accordingly.
    return (
        f"TASK: outline\nList the {max_concepts} or fewer most important concepts a complete beginner "
        f"must learn about: {topic}. Order them from foundational to advanced and give prerequisites "
        f"using exact names of other listed concepts.\nShape: {_CONCEPT_SHAPE}")


def overview_prompt(concepts: list[dict], topic: str, source_head: str) -> str:
    # Principle 1 (advance organizer): one-page big picture before any cards.
    shape = ('{"title": "...", "what_it_is": "2-3 sentences", "why_it_matters": "2-3 sentences", '
             '"core_ideas": [{"name": "exact concept name", "one_line": "..."}], '
             '"relationships": [{"from": "concept name", "to": "concept name", "label": "verb phrase"}]}')
    return (
        f"TASK: overview\nWrite a one-page advance organizer for a beginner: what the subject is, why it "
        f"matters, the 5-10 core ideas, and how they relate (as labelled relationships between the listed "
        f"concept names).{f' Topic: {topic}.' if topic else ''}\nShape: {shape}\n\n"
        f"CONCEPTS:\n{json.dumps(concepts, ensure_ascii=False)}"
        f"{f'{chr(10)}{chr(10)}SOURCE (beginning):{chr(10)}<<<{chr(10)}{source_head}{chr(10)}>>>' if source_head else ''}")


_CARD_RULES = """\
Card rules (strict):
- Each card tests exactly ONE fact or idea. No compound questions, no "list all", no yes/no questions.
- The question must not contain its own answer and must make sense without the source ("the text").
- Use 'cloze' for facts: front has exactly one deletion written {{c1::answer}} (answer <= 5 words).
- Use 'qa' for ideas (back <= 25 words); 'elaborate' for a why/how question (elaborative interrogation).
- Include one 'explain' card ("Explain ... in your own words") with a 'back' model answer and
  'key_points' (2-4 checklist items) for self-grading.
- Include one 'discriminate' card: front "Which of these is an example of X, and why?" with 'options'
  (3-4 items incl. a non-example or common confusion); back names the right option and why.
- For every card add 'explanation' (one sentence on why the answer is right) and 'misconception'
  (the likely wrong idea behind a wrong answer).
- Write 5-8 cards covering different types; no duplicates."""


def cards_prompt(concept: dict, context: str, grounded: bool, kind: str) -> str:
    # Principles 3,4,6,7,8,12,13: pretests, atomic retrieval cards, elaboration/self-explanation,
    # worked-example fading, examples vs non-examples + discrimination, and a dual-coding sketch.
    procedural = (
        "\nThis is a PROCEDURAL concept: add 'worked_example' {problem, steps[], answer} (fully solved), "
        "plus one 'faded' card (a similar problem with one step left blank as ___, back = the completed "
        "step) and one 'problem' card (a fresh, fully blank problem; back = full solution)."
        if kind == "procedural" else "")
    shape = ('{"lesson": "2-4 plain sentences teaching the concept", "example": "one concrete example", '
             '"non_example": "a non-example or common misconception, and why it is wrong", '
             '"visual": "short description of a diagram/mnemonic image to sketch", '
             '"pretests": [{"question": "easy-to-fail question about what is coming", "answer": "...", '
             '"explanation": "...", "excerpt": "..."}], '
             '"cards": [{"type": "qa|cloze|elaborate|explain|discriminate|faded|problem", "front": "...", '
             '"back": "...", "explanation": "...", "misconception": "...", "excerpt": "...", '
             '"key_points": [], "options": []}]}')
    return (
        f"TASK: cards\nCONCEPT: {concept['name']}\nSummary: {concept.get('summary', '')}\n"
        f"Prerequisites already learned: {', '.join(concept.get('prerequisites', [])) or 'none'}\n"
        f"{_rule(grounded)}\nWrite 1-2 pretest questions (beginners are expected to fail them; they "
        f"prime attention for the lesson).{procedural}\n{_CARD_RULES}\nShape: {shape}\n\n"
        f"{'SOURCE:' if grounded else 'CONTEXT:'}\n<<<\n{context}\n>>>")


def leech_prompt(card: dict, mode: str, context: str, grounded: bool) -> str:
    # Principle 15 (leech handling): split a repeatedly failed card or rewrite it with a mnemonic.
    task = ("Split it into 2-4 simpler atomic cards, each testing one smaller piece."
            if mode == "split" else
            "Rewrite it as 1-2 cards that add a vivid mnemonic or a better concrete example "
            "(put the mnemonic in 'explanation').")
    shape = '{"cards": [{"type": "qa|cloze|elaborate", "front": "...", "back": "...", "explanation": "...", "excerpt": "..."}]}'
    return (
        f"TASK: leech\nThe learner keeps failing this card:\n{json.dumps(card, ensure_ascii=False)}\n{task}\n"
        f"{_rule(grounded)} Follow the atomic-card rules: one idea, no yes/no, no answer in the question.\n"
        f"Shape: {shape}\n\n{'SOURCE:' if grounded else 'CONTEXT:'}\n<<<\n{context}\n>>>")


def repair_prompt(original: str, bad_output: str, error: str) -> str:
    # Robustness: ask the model to fix its own invalid JSON (max two retries).
    return (f"{original}\n\nYour previous reply was invalid.\nProblem: {error}\n"
            f"Previous reply:\n{bad_output[:3000]}\n\nReturn the corrected JSON document only.")
