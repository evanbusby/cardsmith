"""Command-line interface: `recall build | study | quiz | serve | export | stats | overview | decks | import`."""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

from . import __version__
from .cache import DiskCache
from .config import Settings, load_settings
from .conceptmap import slugify
from .engine import Engine
from .export import import_json, to_csv, to_json, write_apkg
from .ingest import IngestError, load_source
from .leech import repair_leech
from .llm import LLMClient
from .pipeline import build_deck
from .providers import ProviderError, get_provider
from .storage import Store
from .study_cli import Console, print_stats, run_quiz, run_study, show_overview


def _common() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(add_help=False)
    p.add_argument("--data-dir", help="where the database and cache live (default ./.recall or $RECALL_HOME)")
    p.add_argument("--deck", type=int, help="deck id (default: the most recent deck)")
    p.add_argument("--provider", help="gemini | groq | ollama | replay (default: first one with a key)")
    p.add_argument("--model", help="model name override")
    p.add_argument("--retention", type=float, help="target retention, 0.70-0.99 (default 0.90)")
    p.add_argument("--session-minutes", type=int, help="study session cap in minutes (default 20)")
    p.add_argument("--new-per-day", type=int, help="daily new-card limit (default 15)")
    p.add_argument("--mastery", type=float, help="fraction of a unit's cards to master before the next unit "
                                                 "unlocks (default 0.8)")
    return p


def build_parser() -> argparse.ArgumentParser:
    common = _common()
    parser = argparse.ArgumentParser(prog="recall", description="Turn any text, URL, or topic into a learning program.")
    parser.add_argument("--version", action="version", version=f"recall {__version__}")
    sub = parser.add_subparsers(dest="command", required=True)
    b = sub.add_parser("build", parents=[common], help="build a deck from a file, URL, stdin (-) or --topic")
    b.add_argument("target", nargs="?", help="file path, URL, or - for stdin")
    b.add_argument("--topic", help="subject name; alone it triggers ungrounded topic-only mode")
    b.add_argument("--no-pretests", action="store_true", help="skip pretest questions")
    b.add_argument("-v", "--verbose", action="store_true", help="list every dropped card")
    sub.add_parser("study", parents=[common], help="interactive study session in the terminal")
    q = sub.add_parser("quiz", parents=[common], help="interleaved quiz with a score and weak-concept report")
    q.add_argument("--unit", type=int, help="quiz a single unlocked unit")
    q.add_argument("--cumulative", action="store_true", help="draw from all unlocked units (default)")
    q.add_argument("--count", type=int, default=15, help="number of questions")
    q.add_argument("--timed", type=float, metavar="MINUTES", help="optional time limit")
    s = sub.add_parser("serve", parents=[common], help="local web UI on 127.0.0.1")
    s.add_argument("--port", type=int, default=8765)
    e = sub.add_parser("export", parents=[common], help="export the deck")
    e.add_argument("--format", choices=("anki", "csv", "json"), required=True)
    e.add_argument("-o", "--output", help="output file (default recall-<deck>.<ext>)")
    sub.add_parser("stats", parents=[common], help="retention, due counts and per-concept mastery")
    o = sub.add_parser("overview", parents=[common], help="print the big-picture overview and Mermaid diagram")
    o.add_argument("--no-diagram", action="store_true")
    sub.add_parser("decks", parents=[common], help="list decks")
    i = sub.add_parser("import", parents=[common], help="load a deck from `export --format json` (e.g. the sample)")
    i.add_argument("path")
    return parser


def _settings(args: argparse.Namespace) -> Settings:
    return load_settings({
        "data_dir": args.data_dir, "provider": args.provider, "model": args.model,
        "desired_retention": args.retention, "session_minutes": args.session_minutes,
        "new_cards_per_day": args.new_per_day, "mastery_fraction": args.mastery,
        "pretests": False if getattr(args, "no_pretests", False) else None})


def _client(settings: Settings) -> LLMClient:
    return LLMClient(get_provider(settings), DiskCache(settings.cache_dir))


def _engine(store: Store, args: argparse.Namespace, settings: Settings) -> Engine:
    deck = store.get_deck(args.deck)
    if deck is None:
        raise SystemExit("No deck found. Create one with `recall build ...` or `recall import examples/sample_deck.json`.")
    return Engine(store, deck.id, settings)


def main(argv: list[str] | None = None, console: Console | None = None) -> int:
    args = build_parser().parse_args(argv)
    console = console or Console()
    try:
        return _dispatch(args, console)
    except (ProviderError, IngestError, ValueError, RuntimeError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1


def _dispatch(args: argparse.Namespace, console: Console) -> int:
    settings = _settings(args)
    store = Store(settings.db_path)
    say = console.say
    try:
        if args.command == "build":
            return _build(args, settings, store, console)
        if args.command == "decks":
            for d in store.list_decks():
                say(f"{d.id}\t{d.name}\t{'grounded' if d.grounded else 'UNGROUNDED (model-generated)'}")
            return 0
        if args.command == "import":
            say(f"Imported deck {import_json(store, Path(args.path))}.")
            return 0
        engine = _engine(store, args, settings)
        if args.command == "study":
            run_study(engine, console, lambda card, mode: repair_leech(_client(settings), engine, card, mode,
                                                                       settings.chunk_chars))
        elif args.command == "quiz":
            run_quiz(engine, console, args.unit, args.cumulative, args.count, args.timed)
        elif args.command == "stats":
            print_stats(engine, console)
        elif args.command == "overview":
            show_overview(engine, console, with_diagram=not args.no_diagram)
        elif args.command == "export":
            _export(args, engine, console)
        elif args.command == "serve":
            _serve(args, engine, store, settings, console)
        return 0
    finally:
        store.close()


def _build(args: argparse.Namespace, settings: Settings, store: Store, console: Console) -> int:
    if not args.target and not args.topic:
        raise ValueError("Give a file, URL or '-' to build from, or --topic for topic-only mode.")
    source = load_source(args.target) if args.target else None
    if source is None:
        console.say("Topic-only mode: content is model-generated, not source-grounded. Verify important facts.")
    report = build_deck(_client(settings), store, settings, source, args.topic or "", console.say)
    console.say(f"\nBuilt deck {report.deck_id}: {report.concepts} concepts, {report.cards} cards, "
                f"{report.pretests} pretests; {len(report.dropped)} card(s) rejected by validation.")
    for line in (report.dropped if args.verbose else report.dropped[:3]):
        console.say(f"  dropped {line}")
    if not args.verbose and len(report.dropped) > 3:
        console.say("  (use -v to list all)")
    for warning in report.warnings:
        console.say(f"  warning: {warning}")
    console.say("Next: `recall study` (terminal) or `recall serve` (browser).")
    return 0


def _export(args: argparse.Namespace, engine: Engine, console: Console) -> None:
    cards = list(engine.cards.values())
    ext = {"anki": "apkg", "csv": "csv", "json": "json"}[args.format]
    path = Path(args.output or f"recall-{slugify(engine.deck.name)}.{ext}")
    if args.format == "anki":
        notes = write_apkg(engine.deck, engine.concepts, cards, path)
        console.say(f"Wrote {notes} notes to {path}")
        return
    text = (to_json if args.format == "json" else to_csv)(engine.deck, engine.concepts, cards)
    path.write_text(text, encoding="utf-8", newline="")
    console.say(f"Wrote {path}")


def _serve(args: argparse.Namespace, engine: Engine, store: Store, settings: Settings, console: Console) -> None:
    from .webserver import App, create_server

    def factory() -> LLMClient:
        return _client(settings)

    server = create_server(App(store, engine, settings, factory), args.port)
    console.say(f"Recall is running at http://127.0.0.1:{args.port}  (Ctrl+C to stop)")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        console.say("\nStopped.")
    finally:
        server.server_close()
