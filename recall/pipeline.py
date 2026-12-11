"""Build pipeline: source -> concept map -> overview -> validated, grounded cards -> deck."""
from __future__ import annotations

import math
from collections.abc import Callable
from dataclasses import dataclass, field

from . import prompts, schemas
from .chunking import Chunk, chunk_text, select_relevant
from .config import Settings
from .conceptmap import assign_units, slugify, to_mermaid, topological_order
from .ingest import Source
from .llm import LLMClient
from .models import Card, Concept, Deck
from .storage import Store, utcnow
from .validation import SourceIndex, check_grounding, validate_card

MAX_MAP_CHUNKS = 12
FULL_CONTEXT_CHARS = 12_000


@dataclass
class BuildReport:
    deck_id: int
    concepts: int = 0
    cards: int = 0
    pretests: int = 0
    dropped: list[str] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)


Progress = Callable[[str], None]


def _normalise_concepts(raw: list[dict], max_concepts: int) -> list[dict]:
    """Dedupe by slug, cap the count, and keep only prerequisites that name a kept concept."""
    seen: dict[str, dict] = {}
    for item in raw:
        seen.setdefault(slugify(item["name"]), item)
    kept = list(seen.items())[:max_concepts]
    keys = {k for k, _ in kept}
    return [{"key": key, "name": item["name"].strip(), "summary": item["summary"].strip(),
             "kind": item.get("kind", "conceptual"),
             "prerequisites": [p for p in dict.fromkeys(slugify(x) for x in item.get("prerequisites", []))
                               if p in keys and p != key]}
            for key, item in kept]


def extract_concepts(client: LLMClient, source: Source | None, topic: str, settings: Settings,
                     chunks: list[Chunk], warnings: list[str]) -> list[dict]:
    """Map-reduce concept extraction (principle 2). Topic-only mode asks for an outline."""
    n = settings.max_concepts
    if source is None:
        reply = client.ask_json(prompts.outline_prompt(topic, n), schemas.CONCEPTS)
        return _normalise_concepts(reply["concepts"], n)
    if len(chunks) > MAX_MAP_CHUNKS:
        step = len(chunks) / MAX_MAP_CHUNKS
        chunks = [chunks[math.floor(i * step)] for i in range(MAX_MAP_CHUNKS)]
        warnings.append(f"Source is very long; concepts were extracted from {MAX_MAP_CHUNKS} evenly spaced sections.")
    partials = [client.ask_json(prompts.concepts_prompt(c.text, topic, n), schemas.CONCEPTS)["concepts"]
                for c in chunks]
    if len(partials) == 1:
        return _normalise_concepts(partials[0], n)
    merged = client.ask_json(prompts.merge_prompt(partials, topic, n), schemas.CONCEPTS)
    return _normalise_concepts(merged["concepts"], n)


def _context_for(concept: dict, source: Source | None, chunks: list[Chunk]) -> str:
    if source is None:
        return concept["summary"]
    if len(source.text) <= FULL_CONTEXT_CHARS:
        return source.text
    picked = select_relevant(chunks, f"{concept['name']} {concept['summary']}", k=3)
    return "\n\n".join(c.text for c in picked)


def vet_cards(raw_cards: list[dict], concept_key: str, index: SourceIndex | None, dropped: list[str],
              card_type_override: str | None = None) -> list[Card]:
    """Apply atomicity and grounding gates, returning only acceptable cards (principles 12, 16)."""
    accepted: list[Card] = []
    fronts: set[str] = set()
    for raw in raw_cards:
        card = Card(card_type_override or raw["type"], raw["front"].strip(), raw["back"].strip(), concept_key,
                    raw.get("explanation", "").strip(), raw.get("misconception", "").strip(),
                    raw.get("excerpt", "").strip(), list(raw.get("key_points", [])), list(raw.get("options", [])),
                    grounded=index is not None)
        label = f"[{concept_key}] {card.front[:60]!r}"
        problems = validate_card(card)
        if index is None:
            card.excerpt = ""
        elif not check_grounding(card.excerpt, index).ok:
            problems.append("excerpt not found in the source" if card.excerpt else "missing source excerpt")
        norm = " ".join(card.front.lower().split())
        if norm in fronts:
            problems.append("duplicate question")
        if problems:
            dropped.append(f"{label}: {'; '.join(problems)}")
            continue
        fronts.add(norm)
        accepted.append(card)
    return accepted


def build_deck(client: LLMClient, store: Store, settings: Settings, source: Source | None, topic: str = "",
               progress: Progress = lambda _msg: None) -> BuildReport:
    if source is None and not topic:
        raise ValueError("Topic-only mode needs a topic")
    report = BuildReport(deck_id=0)
    grounded = source is not None
    chunks = chunk_text(source.text, settings.chunk_chars) if source else []
    index = SourceIndex(source.text) if source else None

    progress(f"Extracting concepts ({len(chunks) or 1} section(s))...")
    concepts = extract_concepts(client, source, topic, settings, chunks, report.warnings)
    keys = [c["key"] for c in concepts]
    graph = {c["key"]: c["prerequisites"] for c in concepts}
    ordering = topological_order(keys, graph)
    for pre, dep in ordering.dropped_edges:
        report.warnings.append(f"Prerequisite cycle: dropped '{pre}' -> '{dep}'")
    by_key = {c["key"]: c for c in concepts}
    units = assign_units(ordering.order, settings.unit_size)
    cut = set(ordering.dropped_edges)
    effective = {k: [p for p in graph[k] if (p, k) not in cut] for k in keys}

    progress("Writing the big-picture overview...")
    head = source.text[:3000] if source else ""
    outline = [{"name": by_key[k]["name"], "summary": by_key[k]["summary"],
                "prerequisites": [by_key[p]["name"] for p in effective[k]]} for k in ordering.order]
    overview = client.ask_json(prompts.overview_prompt(outline, topic, head), schemas.OVERVIEW)
    known = {c["name"].lower() for c in concepts}
    overview["relationships"] = [r for r in overview["relationships"]
                                 if r["from"].lower() in known and r["to"].lower() in known]
    mermaid = to_mermaid(ordering.order, {k: by_key[k]["name"] for k in keys}, effective, units)

    deck_concepts: list[Concept] = []
    cards: list[Card] = []
    for position, key in enumerate(ordering.order):
        c = by_key[key]
        progress(f"Writing cards {position + 1}/{len(ordering.order)}: {c['name']}")
        prereq_names = [by_key[p]["name"] for p in effective[key]]
        reply = client.ask_json(prompts.cards_prompt(
            {"name": c["name"], "summary": c["summary"], "prerequisites": prereq_names},
            _context_for(c, source, chunks), grounded, c["kind"]), schemas.CARDS)
        worked = reply.get("worked_example", {}) if c["kind"] == "procedural" else {}
        if c["kind"] == "procedural" and not worked:
            report.warnings.append(f"Procedural concept '{c['name']}' came back without a worked example.")
        deck_concepts.append(Concept(key, c["name"], c["summary"], c["kind"], effective[key], units[key], position,
                                     reply["lesson"], reply["example"], reply["non_example"],
                                     reply.get("visual", ""), worked))
        main = vet_cards(reply["cards"], key, index, report.dropped)
        pre = vet_cards([{"type": "qa", "front": p["question"], "back": p["answer"],
                          "explanation": p.get("explanation", ""), "excerpt": p.get("excerpt", "")}
                         for p in reply["pretests"][:2]] if settings.pretests else [], key, index, report.dropped, "pretest")
        if not main:
            report.warnings.append(f"No valid cards survived for '{c['name']}'.")
        cards += main + pre
        report.pretests += len(pre)

    name = overview["title"] if source else (topic or overview["title"])
    deck = Deck(name, grounded, topic, source.description if source else "", source.text if source else "",
                overview, mermaid, utcnow().isoformat())
    report.deck_id = store.add_deck(deck, deck_concepts, cards)
    report.concepts = len(deck_concepts)
    report.cards = len(cards) - report.pretests
    return report
