"""Load source text from a file, URL, or stdin."""
from __future__ import annotations

import sys
from dataclasses import dataclass
from pathlib import Path

MIN_CHARS = 200
MAX_CHARS = 400_000


class IngestError(RuntimeError):
    pass


@dataclass(frozen=True)
class Source:
    text: str
    description: str


def _trafilatura():
    try:
        import trafilatura
    except ImportError as exc:
        raise IngestError("URL and HTML input needs trafilatura: pip install trafilatura") from exc
    return trafilatura


def load_source(target: str) -> Source:
    if target == "-":
        text, desc = sys.stdin.read(), "stdin"
    elif target.startswith(("http://", "https://")):
        tf = _trafilatura()
        html = tf.fetch_url(target)
        if not html:
            raise IngestError(f"Could not download {target}. Check the URL and your connection.")
        text = tf.extract(html, include_comments=False, include_tables=False) or ""
        desc = target
    else:
        path = Path(target)
        if not path.is_file():
            raise IngestError(f"File not found: {target}")
        text = path.read_text(encoding="utf-8", errors="replace")
        if path.suffix.lower() in (".html", ".htm"):
            text = _trafilatura().extract(text) or ""
        desc = path.name
    text = text.replace("\r\n", "\n").strip()
    if len(text) < MIN_CHARS:
        raise IngestError(f"Source is too short ({len(text)} chars; need {MIN_CHARS}+). "
                          "For a short subject, use `recall build --topic \"...\"` instead.")
    return Source(text[:MAX_CHARS], desc)
