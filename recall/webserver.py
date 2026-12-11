"""Local web UI: stdlib http.server bound to 127.0.0.1, same study flow as the terminal.

The answer is never sent with a card: /api/session/next returns the prompt only, and the
server refuses to reveal or grade until an attempt and a confidence rating arrive.
"""
from __future__ import annotations

import json
import threading
from urllib.parse import parse_qsl, urlsplit
from collections.abc import Callable
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any

from . import presentation
from .config import Settings
from .engine import Engine, Session
from .export import label_for
from .leech import LeechRepairError, repair_leech
from .llm import LLMClient
from .models import Card
from .scheduler import GRADE_NAMES, format_interval, preview_intervals
from .stats import deck_stats
from .storage import Store

WEB_DIR = Path(__file__).parent / "web"
STATIC = {"/": ("index.html", "text/html; charset=utf-8"), "/app.js": ("app.js", "text/javascript; charset=utf-8"),
          "/style.css": ("style.css", "text/css; charset=utf-8")}
MAX_BODY = 200_000


class ApiError(Exception):
    def __init__(self, message: str, status: int = 400) -> None:
        super().__init__(message)
        self.status = status


class App:
    """Server-side state for one local learner (a single active session)."""

    def __init__(self, store: Store, engine: Engine, settings: Settings,
                 client_factory: Callable[[], LLMClient] | None = None) -> None:
        self.store, self.engine, self.settings = store, engine, settings
        self.client_factory = client_factory
        self.session: Session | None = None
        self.current: Card | None = None
        self.lock = threading.RLock()

    def _card(self, card_id: Any) -> Card:
        card = self.engine.cards.get(card_id)
        if card is None:
            raise ApiError("Unknown card", 404)
        return card

    def deck(self) -> dict:
        e = self.engine
        return {"name": e.deck.name, "grounded": e.deck.grounded, "label": label_for(e.deck),
                "overview": e.deck.overview, "mermaid": e.deck.mermaid,
                "units": [vars(s) for s in e.unit_statuses()], "due": e.due_counts(),
                "pending_intro": e.pending_intro(),
                "concepts": [{"name": c.name, "unit": c.unit, "prerequisites": [e.by_key[p].name for p in c.prerequisites]}
                             for c in e.concepts]}

    def intro(self, unit: int) -> dict:
        data = self.engine.intro(unit)
        return {"unit": unit, "pretests": [presentation.ask(c) for c in data["pretests"]],
                "lessons": [presentation.lesson(c) for c in data["concepts"]]}

    def pretest(self, body: dict) -> dict:
        card = self._card(body.get("card_id"))
        if card.type != "pretest":
            raise ApiError("Not a pretest card")
        self.engine.log_pretest(card.id, str(body.get("answer", "")), body.get("confidence"))
        return presentation.reveal(card, self.engine.deck)

    def start(self, body: dict) -> dict:
        e = self.engine
        try:
            if body.get("mode") == "quiz":
                unit = None if body.get("cumulative") else body.get("unit")
                self.session = e.start_quiz(unit, int(body.get("count", 15)), body.get("minutes"))
            else:
                self.session = e.start_study()
        except ValueError as exc:
            raise ApiError(str(exc)) from exc
        self.current = None
        return {"total": self.session.total, "mode": self.session.mode}

    def next(self) -> dict:
        s = self.session
        if s is None:
            raise ApiError("No active session")
        if self.current is not None and self.current.id in s.attempts:
            return {"done": False, "card": presentation.ask(self.current), "remaining": s.remaining, "revealed": True}
        card = s.next_card(self.engine.clock())
        if card is None:
            self.current = None
            return {"done": True, "summary": self.engine.summary(s)}
        self.current = card
        return {"done": False, "card": presentation.ask(card), "remaining": s.remaining}

    def reveal(self, body: dict) -> dict:
        s = self._require_session()
        card = self._card(body.get("card_id"))
        try:
            self.engine.reveal(s, card, str(body.get("answer", "")), body.get("confidence"))
        except ValueError as exc:
            raise ApiError(str(exc)) from exc
        out = presentation.reveal(card, self.engine.deck)
        if s.mode == "study":
            previews = preview_intervals(self.engine.states[card.id], self.engine.clock(), self.engine.params)
            out["grades"] = [{"grade": g, "name": GRADE_NAMES[g], "interval": format_interval(previews[g])}
                             for g in GRADE_NAMES]
        else:
            out["grades"] = [{"grade": g, "name": n, "interval": ""}
                             for g, n in ((1, "Wrong"), (2, "Partly"), (3, "Right"), (4, "Easy"))]
        return out

    def answer(self, body: dict) -> dict:
        s = self._require_session()
        card = self._card(body.get("card_id"))
        was_leech = card.leech
        try:
            confidence = s.attempts.get(card.id, ("", None))[1]
            self.engine.answer(s, card, int(body.get("grade", 0)), int(body.get("duration_ms", 0)))
        except (ValueError, TypeError) as exc:
            raise ApiError(str(exc)) from exc
        self.current = None
        grade = int(body["grade"])
        return {"misconception": card.misconception if grade <= 2 else "",
                "high_confidence_error": grade == 1 and confidence == 3,
                "new_leech": card.leech and not was_leech}

    def leech(self, body: dict) -> dict:
        card = self._card(body.get("card_id"))
        if self.client_factory is None:
            raise ApiError("No LLM provider is configured for repairs", 503)
        try:
            fresh = repair_leech(self.client_factory(), self.engine, card, str(body.get("mode", "split")),
                                 self.settings.chunk_chars)
        except (LeechRepairError, ValueError) as exc:
            raise ApiError(str(exc)) from exc
        except Exception as exc:  # provider failures carry user-facing messages
            raise ApiError(str(exc), 502) from exc
        return {"replacements": len(fresh)}

    def _require_session(self) -> Session:
        if self.session is None:
            raise ApiError("No active session")
        return self.session

    def routes(self) -> tuple[dict[str, Callable[[dict], dict]], dict[str, Callable[[dict], dict]]]:
        gets = {"/api/deck": lambda q: self.deck(), "/api/stats": lambda q: deck_stats(self.engine),
                "/api/session/next": lambda q: self.next(), "/api/intro": lambda q: self.intro(int(q["unit"]))}
        posts = {"/api/pretest": self.pretest, "/api/session/start": self.start, "/api/session/reveal": self.reveal,
                 "/api/session/answer": self.answer, "/api/leech": self.leech,
                 "/api/intro/done": lambda b: (self.engine.complete_intro(int(b["unit"])), {"ok": True})[1]}
        return gets, posts


def make_handler(app: App) -> type[BaseHTTPRequestHandler]:
    gets, posts = app.routes()

    class Handler(BaseHTTPRequestHandler):
        server_version = "Recall"

        def log_message(self, *args: Any) -> None:  # keep the terminal quiet
            return

        def _host_ok(self) -> bool:
            """Reject DNS-rebinding: only accept the loopback host names we bind to."""
            host = (self.headers.get("Host") or "").rsplit(":", 1)[0].strip("[]")
            return host in ("127.0.0.1", "localhost")

        def _send(self, status: int, body: bytes, content_type: str) -> None:
            self.send_response(status)
            self.send_header("Content-Type", content_type)
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-store")
            self.send_header("X-Content-Type-Options", "nosniff")
            self.send_header("Content-Security-Policy", "default-src 'self'; style-src 'self'; script-src 'self'")
            self.end_headers()
            self.wfile.write(body)

        def _json(self, status: int, payload: Any) -> None:
            self._send(status, json.dumps(payload).encode("utf-8"), "application/json")

        def do_GET(self) -> None:
            parts = urlsplit(self.path)
            if not self._host_ok():
                return self._json(403, {"error": "bad host"})
            if parts.path == "/favicon.ico":
                self.send_response(204)
                return self.end_headers()
            if parts.path in STATIC:
                name, ctype = STATIC[parts.path]
                return self._send(200, (WEB_DIR / name).read_bytes(), ctype)
            handler = gets.get(parts.path)
            if handler is None:
                return self._json(404, {"error": "not found"})
            query = dict(parse_qsl(parts.query))
            self._run(lambda: handler(query))

        def do_POST(self) -> None:
            if not self._host_ok():
                return self._json(403, {"error": "bad host"})
            handler = posts.get(self.path)
            if handler is None:
                return self._json(404, {"error": "not found"})
            if not (self.headers.get("Content-Type") or "").startswith("application/json"):
                return self._json(415, {"error": "JSON body required"})
            length = int(self.headers.get("Content-Length") or 0)
            if length > MAX_BODY:
                return self._json(413, {"error": "request too large"})
            try:
                body = json.loads(self.rfile.read(length) or b"{}")
            except ValueError:
                return self._json(400, {"error": "invalid JSON"})
            self._run(lambda: handler(body))

        def _run(self, fn: Callable[[], dict]) -> None:
            try:
                with app.lock:
                    result = fn()
            except ApiError as exc:
                return self._json(exc.status, {"error": str(exc)})
            except (KeyError, TypeError, ValueError) as exc:
                return self._json(400, {"error": f"bad request: {exc}"})
            self._json(200, result)

    return Handler


def create_server(app: App, port: int = 8765) -> ThreadingHTTPServer:
    return ThreadingHTTPServer(("127.0.0.1", port), make_handler(app))
