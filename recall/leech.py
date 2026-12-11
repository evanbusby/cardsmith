"""Leech repair (principle 15): ask the LLM to split or rewrite a repeatedly failed card."""
from __future__ import annotations

from . import prompts, schemas
from .chunking import chunk_text
from .engine import Engine
from .ingest import Source
from .llm import LLMClient
from .models import Card
from .pipeline import _context_for, vet_cards
from .validation import SourceIndex

MODES = ("split", "mnemonic")


class LeechRepairError(RuntimeError):
    pass


def repair_leech(client: LLMClient, engine: Engine, card: Card, mode: str, chunk_chars: int = 6000) -> list[Card]:
    """Replace `card` with validated simpler cards; the original is suspended, not deleted."""
    if mode not in MODES:
        raise ValueError(f"mode must be one of {MODES}")
    deck = engine.deck
    concept = engine.by_key[card.concept_key]
    source = Source(deck.source_text, deck.source_desc) if deck.grounded else None
    chunks = chunk_text(source.text, chunk_chars) if source else []
    index = SourceIndex(source.text) if source else None
    original = {"type": card.type, "front": card.front, "back": card.back, "explanation": card.explanation}
    context = _context_for({"name": concept.name, "summary": concept.summary}, source, chunks)
    reply = client.ask_json(prompts.leech_prompt(original, mode, context, deck.grounded), schemas.LEECH)
    dropped: list[str] = []
    fresh = vet_cards(reply["cards"], card.concept_key, index, dropped)
    if not fresh:
        raise LeechRepairError("The model's replacement cards all failed validation: " + "; ".join(dropped))
    engine.replace_leech(card, fresh)
    return fresh
