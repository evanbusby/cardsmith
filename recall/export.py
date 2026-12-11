"""Export (and re-import) decks as JSON, CSV or Anki .apkg."""
from __future__ import annotations

import csv
import hashlib
import html
import io
import json
from pathlib import Path

from .conceptmap import slugify
from .models import UNGROUNDED_LABEL, Card, Concept, Deck
from .storage import Store

GROUNDED_LABEL = "Source-grounded: each card's excerpt was checked against the source text."
FORMAT_ID = "recall-deck"


def label_for(deck: Deck) -> str:
    return GROUNDED_LABEL if deck.grounded else UNGROUNDED_LABEL


def _exportable(cards: list[Card]) -> list[Card]:
    return [c for c in cards if c.type != "pretest" and not c.suspended]


def to_json(deck: Deck, concepts: list[Concept], cards: list[Card]) -> str:
    payload = {
        "format": FORMAT_ID, "version": 1, "label": label_for(deck),
        "deck": {"name": deck.name, "topic": deck.topic, "grounded": deck.grounded, "source_desc": deck.source_desc,
                 "source_text": deck.source_text, "overview": deck.overview, "mermaid": deck.mermaid},
        "concepts": [{k: getattr(c, k) for k in ("key", "name", "summary", "kind", "prerequisites", "unit",
                                                 "position", "lesson", "example", "non_example", "visual",
                                                 "worked_example")} for c in concepts],
        "cards": [{k: getattr(c, k) for k in ("concept_key", "type", "front", "back", "explanation", "misconception",
                                              "excerpt", "key_points", "options", "grounded")}
                  for c in cards if not c.suspended],
    }
    return json.dumps(payload, indent=2, ensure_ascii=False) + "\n"


def to_csv(deck: Deck, concepts: list[Concept], cards: list[Card]) -> str:
    names = {c.key: c for c in concepts}
    out = io.StringIO()
    writer = csv.writer(out, lineterminator="\n")
    writer.writerow(["unit", "concept", "type", "front", "back", "explanation", "misconception", "excerpt",
                     "key_points", "options", "grounded", "label"])
    for c in _exportable(cards):
        writer.writerow([names[c.concept_key].unit, names[c.concept_key].name, c.type, c.front, c.back, c.explanation,
                         c.misconception, c.excerpt, " | ".join(c.key_points), " | ".join(c.options),
                         int(c.grounded), label_for(deck)])
    return out.getvalue()


def _anki_ids(name: str) -> int:
    return int(hashlib.sha1(name.encode("utf-8")).hexdigest()[:7], 16)


def write_apkg(deck: Deck, concepts: list[Concept], cards: list[Card], path: Path) -> int:
    """Write an Anki package; returns the number of notes."""
    try:
        import genanki
    except ImportError as exc:
        raise RuntimeError("Anki export needs genanki: pip install genanki") from exc
    basic = genanki.Model(
        1607392319, "Recall Basic", fields=[{"name": "Front"}, {"name": "Back"}, {"name": "Extra"}],
        templates=[{"name": "Card 1", "qfmt": "{{Front}}",
                    "afmt": "{{FrontSide}}<hr id=answer>{{Back}}<br><br>{{Extra}}"}])
    cloze = genanki.Model(
        1998761234, "Recall Cloze", fields=[{"name": "Text"}, {"name": "Extra"}], model_type=genanki.Model.CLOZE,
        templates=[{"name": "Cloze", "qfmt": "{{cloze:Text}}", "afmt": "{{cloze:Text}}<br><br>{{Extra}}"}])
    package_deck = genanki.Deck(_anki_ids(deck.name), deck.name)
    by_key = {c.key: c for c in concepts}
    esc = html.escape
    for c in _exportable(cards):
        extra = [esc(c.explanation)] if c.explanation else []
        if c.misconception:
            extra.append(f"<i>Common mistake:</i> {esc(c.misconception)}")
        if c.excerpt:
            extra.append(f"<i>Source:</i> &ldquo;{esc(c.excerpt)}&rdquo;")
        if not deck.grounded:
            extra.append(f"<b>{esc(UNGROUNDED_LABEL)}</b>")
        tags = [f"unit-{by_key[c.concept_key].unit}", slugify(by_key[c.concept_key].name)]
        if c.type == "cloze":
            note = genanki.Note(model=cloze, fields=[esc(c.front, quote=False),
                                                     "<br>".join(extra)], tags=tags)
        else:
            front = esc(c.front)
            if c.options:
                front += "<ul>" + "".join(f"<li>{esc(o)}</li>" for o in c.options) + "</ul>"
            back = esc(c.back)
            if c.key_points:
                back += "<br><br>Key points:<ul>" + "".join(f"<li>{esc(k)}</li>" for k in c.key_points) + "</ul>"
            note = genanki.Note(model=basic, fields=[front, back, "<br>".join(extra)], tags=tags)
        package_deck.add_note(note)
    genanki.Package(package_deck).write_to_file(str(path))
    return len(package_deck.notes)


def import_json(store: Store, path: Path) -> int:
    """Load a deck produced by `recall export --format json` (fresh scheduler state)."""
    try:
        data = json.loads(Path(path).read_text(encoding="utf-8"))
        if data.get("format") != FORMAT_ID:
            raise ValueError("not a Recall deck file")
        d = data["deck"]
        deck = Deck(d["name"], bool(d["grounded"]), d.get("topic", ""), d.get("source_desc", ""),
                    d.get("source_text", ""), d.get("overview", {}), d.get("mermaid", ""))
        concepts = [Concept(**c) for c in data["concepts"]]
        cards = [Card(**c) for c in data["cards"]]
    except (OSError, ValueError, KeyError, TypeError) as exc:
        raise ValueError(f"Cannot import {path}: {exc}") from exc
    return store.add_deck(deck, concepts, cards)
