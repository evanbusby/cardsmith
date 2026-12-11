"""Split long sources into overlapping chunks for map-reduce extraction. Pure."""
from __future__ import annotations

import re
from dataclasses import dataclass


@dataclass(frozen=True)
class Chunk:
    index: int
    text: str


def _pieces(text: str, limit: int) -> list[str]:
    """Paragraphs, falling back to sentences, then to hard slices for oversize runs."""
    out: list[str] = []
    for para in re.split(r"\n\s*\n", text):
        para = para.strip()
        if not para:
            continue
        if len(para) <= limit:
            out.append(para)
            continue
        for sentence in re.split(r"(?<=[.!?])\s+", para):
            while len(sentence) > limit:
                out.append(sentence[:limit])
                sentence = sentence[limit:]
            if sentence:
                out.append(sentence)
    return out


def chunk_text(text: str, max_chars: int = 6000, overlap: int | None = None) -> list[Chunk]:
    """Greedy packing of paragraphs into chunks of at most `max_chars`.

    Each chunk after the first begins with the tail of the previous one (whole trailing
    pieces totalling at most `overlap` chars, default min(300, max_chars / 4)) so ideas spanning a boundary are not lost.
    """
    if max_chars < 100:
        raise ValueError("max_chars must be >= 100")
    overlap = min(300, max_chars // 4) if overlap is None else overlap
    if not 0 <= overlap < max_chars // 2:
        raise ValueError("overlap must be >= 0 and less than half of max_chars")
    pieces = _pieces(text, max_chars - overlap)
    chunks: list[list[str]] = []
    current: list[str] = []
    size = 0
    for piece in pieces:
        if current and size + len(piece) + 2 > max_chars:
            chunks.append(current)
            tail: list[str] = []
            tail_size = 0
            for prev in reversed(current):
                if tail_size + len(prev) > overlap:
                    break
                tail.insert(0, prev)
                tail_size += len(prev) + 2
            current, size = tail, tail_size
        current.append(piece)
        size += len(piece) + 2
    if current:
        chunks.append(current)
    return [Chunk(i, "\n\n".join(c)) for i, c in enumerate(chunks)]


_WORD = re.compile(r"[a-z0-9]+")


def select_relevant(chunks: list[Chunk], query: str, k: int = 3) -> list[Chunk]:
    """The `k` chunks sharing the most query words, returned in source order."""
    wanted = {w for w in _WORD.findall(query.lower()) if len(w) > 2}
    scored = sorted(chunks, key=lambda c: (-len(wanted & set(_WORD.findall(c.text.lower()))), c.index))
    return sorted(scored[:k], key=lambda c: c.index)
