# Recall

Turn any text, URL, or topic into a structured learning program for a total beginner, built on retrieval practice, spaced repetition, and other techniques learning-science research supports.

![Demo](docs/demo.gif)

> **Demo GIF placeholder.** Record `docs/demo.gif` yourself: run `make demo`, then `python -m recall serve`, and capture a short Overview, Study, reveal, grade flow with a screen recorder such as [ScreenToGif](https://www.screentogif.com/) (Windows), [Peek](https://github.com/phw/peek) (Linux), or `ffmpeg` + `gifski`. Keep it under ~10 MB.

## Features

- **Big picture first**: a one-page advance organizer plus a Mermaid prerequisite diagram.
- **Prerequisite-ordered units** (topological sort with cycle handling) and **mastery gating**: the next unit unlocks only when enough of the previous unit's cards are solid.
- **Pretests** before each unit (clearly marked "expected to be hard"), then a short lesson with an example, a non-example, a sketch prompt, and (for procedures) a worked example that fades into a blank problem.
- **Retrieval first**: the answer is never shown until you type an answer or commit to a guess *and* rate your confidence (1-3). High-confidence errors resurface sooner.
- **FSRS-style spaced repetition** (own implementation; minute-scale learning steps, then days; target retention default 90 %).
- **Atomic cards**, validated: compound, list, yes/no, ambiguous, and answer-in-question cards are rejected. Cloze for facts, Q&A for ideas, plus why/how, explain-it-yourself with a self-grading checklist, and "which of these is X?" discrimination items.
- **Grounded**: with a source, every card carries a verified excerpt; cards whose excerpt is not found in the source are dropped. Topic-only mode is labelled model-generated everywhere.
- **Interleaved** reviews and quizzes, short capped sessions, daily new-card limit, end-of-session weak-concept summary, leech detection with LLM split/mnemonic repair.
- Terminal UI and a local light/dark web UI (no remote assets). Export to Anki `.apkg`, CSV, JSON.
- Free to run: Gemini and Groq free tiers, or local Ollama. LLM responses are cached on disk.

## Install

Python 3.10+.

```bash
git clone <this repo> && cd <this repo>
python -m venv .venv && source .venv/bin/activate     # Windows: .venv\Scripts\activate
pip install -r requirements.txt                        # trafilatura (URLs) and genanki (Anki)
```

Run as `python -m recall ...` (or `make`-style shortcuts below). The core needs only the standard library; `trafilatura` is used only for URLs/HTML and `genanki` only for Anki export.

## Quickstart (offline, no API key)

```bash
python -m recall import examples/sample_deck.json      # a pre-generated deck
python -m recall study                                  # terminal session
python -m recall serve                                  # or the browser UI at http://127.0.0.1:8765
python -m recall quiz --cumulative
python -m recall stats
python -m recall export --format anki
```

To rebuild that deck from the sample text through the offline `replay` provider (it replays recorded model output from `examples/sample_llm_output.json`, so grounding and validation still run for real):

```bash
python -m recall build examples/sample_source.txt --provider replay
```

## Free API key setup

Keys are read from environment variables or from a **gitignored** `.recall/config.json`; never commit them.

| Provider | Free tier | Setup |
|----------|-----------|-------|
| Gemini | Google AI Studio | Create a key at <https://aistudio.google.com/apikey>, then `export GEMINI_API_KEY=...` |
| Groq | Groq Cloud | Create a key at <https://console.groq.com/keys>, then `export GROQ_API_KEY=...` |
| Ollama | Local, no key | Install from <https://ollama.com>, `ollama serve`, `ollama pull llama3.1`, then `--provider ollama` |

Config file alternative (`.recall/config.json`):

```json
{"api_keys": {"gemini": "..."}, "provider": "gemini", "session_minutes": 25}
```

Provider auto-detection order: a provider with a key (Gemini, then Groq), else a running Ollama. Override with `--provider`, `RECALL_PROVIDER`, `--model` or `RECALL_MODEL`. Default models: `gemini-2.5-flash`, `llama-3.3-70b-versatile`, `llama3.1` (model names change over time; override if one is retired). Free tiers are rate limited; Recall backs off on HTTP 429 and caches every response, so re-running resumes cheaply.

```bash
python -m recall build notes.md                         # a file
python -m recall build https://example.com/article      # a URL
cat paper.txt | python -m recall build - --topic "CRISPR"   # stdin, with a topic hint
python -m recall build --topic "quantum computing"      # topic only (ungrounded, labelled as such)
```

Other options: `--retention 0.9`, `--session-minutes 20`, `--new-per-day 15`, `--mastery 0.8`, `--deck ID`, `--data-dir`. `recall overview` prints the big picture and Mermaid diagram; `recall decks` lists decks.

## How it works

```mermaid
flowchart LR
  S[Text / URL / stdin / topic] --> I[ingest]
  I --> C[chunking]
  C --> M[map: concepts per chunk]
  M --> R[reduce: merge and dedupe]
  R --> T[topological order + units]
  T --> O[overview + Mermaid]
  T --> G[per-concept lesson, pretests, cards]
  G --> V[atomicity + grounding gates]
  V --> DB[(SQLite)]
  DB --> E[engine: gating, queue, interleave]
  E --> SCH[FSRS-style scheduler]
  E --> UI[terminal / web / quiz]
  DB --> X[Anki / CSV / JSON]
```

1. **Build**: the source is chunked; concepts and prerequisites are extracted per chunk and merged (map-reduce); concepts are topologically sorted into units; an overview is written; for each concept the model writes a lesson, pretests and cards. Every LLM reply is requested as JSON, fenced output is stripped, the shape is validated, and invalid replies get up to two repair retries.
2. **Gate**: each card passes the atomicity checks and, with a source, a fuzzy check that its excerpt appears in the source (word 3-gram containment, threshold 0.8).
3. **Study**: a unit starts with pretests and lessons. Cards are attempted, rated for confidence, revealed with an explanation (and the likely misconception when you were wrong), then self-graded Again/Hard/Good/Easy. The scheduler sets the next due time. Sessions interleave concepts, stop at the time cap, and end with weak concepts and what is due tomorrow.
4. **Quiz**: interleaved questions over cards you have met; scored with a weak-concept report. Quiz answers are logged but do *not* change the schedule.

See [docs/LEARNING_SCIENCE.md](docs/LEARNING_SCIENCE.md) for the principle-to-code map and research.

## Project structure

```
recall/
  cli.py            argparse entry point and command dispatch
  config.py         settings (defaults < config.json < env < flags)
  models.py         Concept / Card / Deck dataclasses
  ingest.py         file, URL (trafilatura) and stdin loading
  chunking.py       pure chunking + relevance selection
  conceptmap.py     pure topological ordering, units, Mermaid
  prompts.py        every LLM prompt, each tagged with its learning principle
  schemas.py        small JSON-shape validator
  llm.py            JSON client: cache, fence stripping, validation, repair, 429 backoff
  cache.py          on-disk response cache
  validation.py     card atomicity checks and source grounding
  pipeline.py       build: source -> concepts -> overview -> vetted cards -> deck
  scheduler.py      pure FSRS-style scheduler
  mastery.py        pure mastery gating
  session.py        pure queue planning and interleaving
  engine.py         stateful study/quiz engine shared by all front ends
  leech.py          LLM split / mnemonic repair of leech cards
  storage.py        SQLite store, migrations, full review log
  stats.py          retention and mastery statistics
  export.py         JSON / CSV / Anki export, JSON import
  presentation.py   front-end-neutral card rendering
  study_cli.py      terminal study session, quiz, stats
  webserver.py      stdlib http.server JSON API (127.0.0.1 only)
  web/              index.html, app.js, style.css (no remote assets)
  providers/        base.py, http.py, gemini.py, groq.py, ollama.py, replay.py
tests/              unittest suite (no real LLM calls)
examples/           sample_source.txt, sample_llm_output.json, sample_deck.json
docs/               LEARNING_SCIENCE.md, demo.gif (you record this)
```

## Adding a provider

Create one file in `recall/providers/`, for example `mistral.py`:

```python
from ..config import Settings
from .base import MissingKeyError, Provider, register
from .http import post_json

@register
class MistralProvider(Provider):
    name = "mistral"
    default_model = "mistral-small-latest"

    @classmethod
    def available(cls, settings: Settings) -> bool:      # used by auto-detect
        return bool(settings.key_for(("MISTRAL_API_KEY",), "mistral"))

    def complete(self, system: str, prompt: str) -> str:  # return the raw reply text (JSON)
        ...
```

Modules in the package are discovered automatically; raise `RateLimitError`, `MissingKeyError` or `ProviderUnavailable` (all in `base.py`) so retries and messages work. Use `--provider mistral`.

## Privacy

- Everything is stored locally in `./.recall/` (or `$RECALL_HOME`): the SQLite database (including your source text, answers, and review history) and the response cache. It is gitignored.
- Your source text and card content are sent to the provider you choose (Gemini, Groq) to generate the deck. Use Ollama or the offline `replay` provider to keep everything on your machine. Free tiers of hosted services may use submitted data under their own terms; check them before sending sensitive material.
- The web UI binds to `127.0.0.1`, checks the `Host` header, requires JSON for writes, and loads no remote scripts or styles. The only outbound traffic is to the LLM provider and, for URL input, the page you asked for.
- JSON exports include the source text. Do not share them if the source is private.

## Design decisions and tradeoffs

- **Own FSRS-style scheduler, standard library only.** Written from the published model description, not copied from GPL code. Default weights are the FSRS-4.5 defaults as recalled by the author and are *unverified and unfitted*; the full review log (with before/after stability and difficulty) is kept so weights can be re-fit later. Same-day short-term memory is handled by explicit minute-scale learning steps rather than the newer short-term stability formulas.
- **Self-grading.** The learner decides Again/Hard/Good/Easy after seeing the answer; there is no automatic answer checking, which keeps the tool free and offline-capable but relies on honest grading. Explain cards use a key-point checklist to suggest a grade.
- **Fuzzy grounding, not entailment.** The check verifies the excerpt exists in the source (3-gram containment), not that the card is a correct reading of it. Cards that fail are dropped, not repaired.
- **Atomicity is heuristic.** Regex and length rules are fast and free, and will have false positives and negatives. Rejected cards are listed (`build -v`).
- **Interleaving versus order.** Within a session, concepts are interleaved; new cards are gated so a concept's cards never start before its prerequisites' cards in the same session (`session.interleave` gates), and units unlock sequentially.
- **Mastery definition.** A card is mastered when it has graduated to review with stability of at least 3 days; a unit unlocks at 80 % of its cards. Both configurable. This is a heuristic, not a validated criterion.
- **Quizzes do not reschedule.** They are extra retrieval practice, logged for audit; letting a cramming quiz raise stability would distort the schedule.
- **Mermaid is not rendered in the web UI** because that needs a remote or vendored JS library; the UI shows the layered learning path and the Mermaid source (GitHub and most editors render it).
- **Replay provider.** A real provider module that serves recorded output keeps the offline demo and the tests on the same code path as a live run.
- **Assumptions.** Units hold 3 concepts; at most 16 concepts per deck; sources over ~400k characters are truncated and over 12 chunks are sampled; "tomorrow" uses the machine's local calendar day; one deck is active at a time (latest, or `--deck`).

## Development

```bash
make test      # python -m unittest discover -s tests -t .
```

## License

MIT. See [LICENSE](LICENSE).
