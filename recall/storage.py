"""SQLite persistence for decks, concepts, cards, scheduler state and the full review log."""
from __future__ import annotations

import json
import sqlite3
import threading
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from .models import Card, Concept, Deck
from .scheduler import NEW, CardState

MIGRATIONS = [
    """
    CREATE TABLE decks (id INTEGER PRIMARY KEY, name TEXT NOT NULL, topic TEXT NOT NULL DEFAULT '',
        grounded INTEGER NOT NULL, source_desc TEXT NOT NULL DEFAULT '', source_text TEXT NOT NULL DEFAULT '',
        overview TEXT NOT NULL DEFAULT '{}', mermaid TEXT NOT NULL DEFAULT '', created_at TEXT NOT NULL);
    CREATE TABLE concepts (id INTEGER PRIMARY KEY, deck_id INTEGER NOT NULL REFERENCES decks(id),
        key TEXT NOT NULL, name TEXT NOT NULL, summary TEXT NOT NULL, kind TEXT NOT NULL,
        prerequisites TEXT NOT NULL, unit INTEGER NOT NULL, position INTEGER NOT NULL,
        lesson TEXT NOT NULL DEFAULT '', example TEXT NOT NULL DEFAULT '', non_example TEXT NOT NULL DEFAULT '',
        visual TEXT NOT NULL DEFAULT '', worked_example TEXT NOT NULL DEFAULT '{}');
    CREATE TABLE cards (id INTEGER PRIMARY KEY, deck_id INTEGER NOT NULL REFERENCES decks(id),
        concept_id INTEGER NOT NULL REFERENCES concepts(id), type TEXT NOT NULL, front TEXT NOT NULL,
        back TEXT NOT NULL, explanation TEXT NOT NULL DEFAULT '', misconception TEXT NOT NULL DEFAULT '',
        excerpt TEXT NOT NULL DEFAULT '', key_points TEXT NOT NULL DEFAULT '[]', options TEXT NOT NULL DEFAULT '[]',
        grounded INTEGER NOT NULL DEFAULT 1, suspended INTEGER NOT NULL DEFAULT 0, leech INTEGER NOT NULL DEFAULT 0);
    CREATE TABLE card_state (card_id INTEGER PRIMARY KEY REFERENCES cards(id), state TEXT NOT NULL,
        step INTEGER NOT NULL, stability REAL NOT NULL, difficulty REAL NOT NULL, due TEXT, last_review TEXT,
        reps INTEGER NOT NULL, lapses INTEGER NOT NULL, hypercorrect INTEGER NOT NULL DEFAULT 0);
    CREATE TABLE reviews (id INTEGER PRIMARY KEY, card_id INTEGER NOT NULL REFERENCES cards(id),
        reviewed_at TEXT NOT NULL, mode TEXT NOT NULL, grade INTEGER, confidence INTEGER, user_answer TEXT,
        duration_ms INTEGER, state_before TEXT, stability_before REAL, difficulty_before REAL,
        stability_after REAL, difficulty_after REAL, scheduled_days REAL);
    CREATE TABLE unit_progress (deck_id INTEGER NOT NULL REFERENCES decks(id), unit INTEGER NOT NULL,
        intro_seen_at TEXT NOT NULL, PRIMARY KEY (deck_id, unit));
    CREATE INDEX idx_cards_deck ON cards(deck_id);
    CREATE INDEX idx_reviews_card ON reviews(card_id);
    """,
]


def iso(dt: datetime | None) -> str | None:
    return dt.isoformat() if dt else None


def parse_dt(value: str | None) -> datetime | None:
    return datetime.fromisoformat(value) if value else None


def utcnow() -> datetime:
    return datetime.now(timezone.utc)


class Store:
    def __init__(self, path: Path | str) -> None:
        if str(path) != ":memory:":
            Path(path).parent.mkdir(parents=True, exist_ok=True)
        self.lock = threading.RLock()
        self.db = sqlite3.connect(str(path), check_same_thread=False)
        self.db.row_factory = sqlite3.Row
        self.db.execute("PRAGMA foreign_keys = ON")
        self._migrate()

    def _migrate(self) -> None:
        self.db.execute("CREATE TABLE IF NOT EXISTS schema_version (version INTEGER NOT NULL)")
        row = self.db.execute("SELECT MAX(version) AS v FROM schema_version").fetchone()
        current = row["v"] or 0
        for version, script in enumerate(MIGRATIONS[current:], start=current + 1):
            self.db.executescript(script)
            self.db.execute("INSERT INTO schema_version (version) VALUES (?)", (version,))
        self.db.commit()

    def close(self) -> None:
        self.db.close()

    # --- decks -------------------------------------------------------------------------------
    def add_deck(self, deck: Deck, concepts: list[Concept], cards: list[Card]) -> int:
        """Insert a whole deck atomically; every scheduled card starts in the NEW state."""
        with self.lock, self.db:
            cur = self.db.execute(
                "INSERT INTO decks (name, topic, grounded, source_desc, source_text, overview, mermaid, created_at) "
                "VALUES (?,?,?,?,?,?,?,?)",
                (deck.name, deck.topic, int(deck.grounded), deck.source_desc, deck.source_text,
                 json.dumps(deck.overview), deck.mermaid, deck.created_at or utcnow().isoformat()))
            deck_id = cur.lastrowid
            ids: dict[str, int] = {}
            for c in concepts:
                ids[c.key] = self.db.execute(
                    "INSERT INTO concepts (deck_id, key, name, summary, kind, prerequisites, unit, position, lesson, "
                    "example, non_example, visual, worked_example) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)",
                    (deck_id, c.key, c.name, c.summary, c.kind, json.dumps(c.prerequisites), c.unit, c.position,
                     c.lesson, c.example, c.non_example, c.visual, json.dumps(c.worked_example))).lastrowid
            for card in cards:
                self._insert_card(deck_id, ids[card.concept_key], card)
        return deck_id

    def _insert_card(self, deck_id: int, concept_id: int, card: Card) -> int:
        card_id = self.db.execute(
            "INSERT INTO cards (deck_id, concept_id, type, front, back, explanation, misconception, excerpt, "
            "key_points, options, grounded, suspended, leech) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)",
            (deck_id, concept_id, card.type, card.front, card.back, card.explanation, card.misconception,
             card.excerpt, json.dumps(card.key_points), json.dumps(card.options), int(card.grounded),
             int(card.suspended), int(card.leech))).lastrowid
        if card.type != "pretest":
            self.save_state(card_id, CardState(NEW), commit=False)
        return card_id

    def add_cards(self, deck_id: int, concept_id: int, cards: list[Card]) -> list[int]:
        with self.lock, self.db:
            return [self._insert_card(deck_id, concept_id, c) for c in cards]

    def list_decks(self) -> list[Deck]:
        with self.lock:
            rows = self.db.execute("SELECT * FROM decks ORDER BY id DESC").fetchall()
        return [self._deck(r) for r in rows]

    def get_deck(self, deck_id: int | None = None) -> Deck | None:
        with self.lock:
            row = (self.db.execute("SELECT * FROM decks WHERE id = ?", (deck_id,)).fetchone() if deck_id
                   else self.db.execute("SELECT * FROM decks ORDER BY id DESC LIMIT 1").fetchone())
        return self._deck(row) if row else None

    @staticmethod
    def _deck(r: sqlite3.Row) -> Deck:
        return Deck(r["name"], bool(r["grounded"]), r["topic"], r["source_desc"], r["source_text"],
                    json.loads(r["overview"]), r["mermaid"], r["created_at"], r["id"])

    def concepts(self, deck_id: int) -> list[Concept]:
        with self.lock:
            rows = self.db.execute("SELECT * FROM concepts WHERE deck_id = ? ORDER BY position", (deck_id,)).fetchall()
        return [Concept(r["key"], r["name"], r["summary"], r["kind"], json.loads(r["prerequisites"]), r["unit"],
                        r["position"], r["lesson"], r["example"], r["non_example"], r["visual"],
                        json.loads(r["worked_example"]), r["id"]) for r in rows]

    def cards(self, deck_id: int) -> list[Card]:
        with self.lock:
            rows = self.db.execute(
                "SELECT cards.*, concepts.key AS ckey FROM cards JOIN concepts ON concepts.id = cards.concept_id "
                "WHERE cards.deck_id = ? ORDER BY cards.id", (deck_id,)).fetchall()
        return [Card(r["type"], r["front"], r["back"], r["ckey"], r["explanation"], r["misconception"], r["excerpt"],
                     json.loads(r["key_points"]), json.loads(r["options"]), bool(r["grounded"]),
                     bool(r["suspended"]), bool(r["leech"]), r["id"], r["concept_id"]) for r in rows]

    def set_card_flags(self, card_id: int, *, suspended: bool | None = None, leech: bool | None = None) -> None:
        with self.lock, self.db:
            if suspended is not None:
                self.db.execute("UPDATE cards SET suspended = ? WHERE id = ?", (int(suspended), card_id))
            if leech is not None:
                self.db.execute("UPDATE cards SET leech = ? WHERE id = ?", (int(leech), card_id))

    # --- scheduler state and reviews ---------------------------------------------------------
    def save_state(self, card_id: int, s: CardState, commit: bool = True) -> None:
        with self.lock:
            self.db.execute(
                "INSERT OR REPLACE INTO card_state (card_id, state, step, stability, difficulty, due, last_review, "
                "reps, lapses, hypercorrect) VALUES (?,?,?,?,?,?,?,?,?,?)",
                (card_id, s.state, s.step, s.stability, s.difficulty, iso(s.due), iso(s.last_review), s.reps,
                 s.lapses, int(s.hypercorrect)))
            if commit:
                self.db.commit()

    def states(self, deck_id: int) -> dict[int, CardState]:
        with self.lock:
            rows = self.db.execute(
                "SELECT card_state.* FROM card_state JOIN cards ON cards.id = card_state.card_id "
                "WHERE cards.deck_id = ?", (deck_id,)).fetchall()
        return {r["card_id"]: CardState(r["state"], r["step"], r["stability"], r["difficulty"], parse_dt(r["due"]),
                                        parse_dt(r["last_review"]), r["reps"], r["lapses"], bool(r["hypercorrect"]))
                for r in rows}

    def log_review(self, card_id: int, when: datetime, mode: str, grade: int | None, confidence: int | None,
                   user_answer: str, duration_ms: int, before: CardState | None, after: CardState | None,
                   scheduled_days: float | None) -> None:
        with self.lock, self.db:
            self.db.execute(
                "INSERT INTO reviews (card_id, reviewed_at, mode, grade, confidence, user_answer, duration_ms, "
                "state_before, stability_before, difficulty_before, stability_after, difficulty_after, scheduled_days) "
                "VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)",
                (card_id, iso(when), mode, grade, confidence, user_answer, duration_ms,
                 before.state if before else None, before.stability if before else None,
                 before.difficulty if before else None, after.stability if after else None,
                 after.difficulty if after else None, scheduled_days))

    def reviews(self, deck_id: int, mode: str | None = None) -> list[sqlite3.Row]:
        sql = ("SELECT reviews.*, cards.concept_id FROM reviews JOIN cards ON cards.id = reviews.card_id "
               "WHERE cards.deck_id = ?")
        args: list[Any] = [deck_id]
        if mode:
            sql += " AND reviews.mode = ?"
            args.append(mode)
        with self.lock:
            return self.db.execute(sql + " ORDER BY reviews.id", args).fetchall()

    def new_cards_introduced_on(self, deck_id: int, day_start: datetime, day_end: datetime) -> int:
        with self.lock:
            row = self.db.execute(
                "SELECT COUNT(DISTINCT reviews.card_id) AS n FROM reviews JOIN cards ON cards.id = reviews.card_id "
                "WHERE cards.deck_id = ? AND reviews.mode = 'study' AND reviews.state_before = 'new' "
                "AND reviews.reviewed_at >= ? AND reviews.reviewed_at < ?",
                (deck_id, iso(day_start), iso(day_end))).fetchone()
        return row["n"]

    # --- unit intros -------------------------------------------------------------------------
    def intro_seen(self, deck_id: int) -> set[int]:
        with self.lock:
            rows = self.db.execute("SELECT unit FROM unit_progress WHERE deck_id = ?", (deck_id,)).fetchall()
        return {r["unit"] for r in rows}

    def mark_intro_seen(self, deck_id: int, unit: int, when: datetime) -> None:
        with self.lock, self.db:
            self.db.execute("INSERT OR IGNORE INTO unit_progress (deck_id, unit, intro_seen_at) VALUES (?,?,?)",
                            (deck_id, unit, iso(when)))
