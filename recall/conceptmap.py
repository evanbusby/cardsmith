"""Prerequisite-aware concept ordering (principle 2). Pure and dependency-free."""
from __future__ import annotations

import re
from dataclasses import dataclass


@dataclass(frozen=True)
class ConceptOrder:
    order: list[str]
    dropped_edges: list[tuple[str, str]]  # (prerequisite, dependent) removed to break cycles


def slugify(name: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", name.lower()).strip("-") or "concept"


def clean_graph(nodes: list[str], prereqs: dict[str, list[str]]) -> dict[str, list[str]]:
    """Drop unknown prerequisites, self-references and duplicates, keeping node order."""
    known = set(nodes)
    cleaned: dict[str, list[str]] = {}
    for node in nodes:
        seen: list[str] = []
        for p in prereqs.get(node, []):
            if p in known and p != node and p not in seen:
                seen.append(p)
        cleaned[node] = seen
    return cleaned


def topological_order(nodes: list[str], prereqs: dict[str, list[str]]) -> ConceptOrder:
    """Order nodes so every prerequisite precedes its dependents (Kahn's algorithm).

    Ties resolve by original order, so the LLM's natural teaching order is preserved when
    the graph allows it. If the graph has a cycle, the node with the fewest unmet
    prerequisites (earliest first) is released and its remaining incoming edges are
    dropped and reported, so the result is always a complete ordering.
    """
    graph = clean_graph(nodes, prereqs)
    remaining = {n: set(ps) for n, ps in graph.items()}
    position = {n: i for i, n in enumerate(nodes)}
    order: list[str] = []
    dropped: list[tuple[str, str]] = []
    while remaining:
        ready = sorted((n for n, ps in remaining.items() if not ps), key=position.__getitem__)
        if ready:
            node = ready[0]
        else:
            node = min(remaining, key=lambda n: (len(remaining[n]), position[n]))
            dropped.extend((p, node) for p in sorted(remaining[node], key=position.__getitem__))
        del remaining[node]
        order.append(node)
        for ps in remaining.values():
            ps.discard(node)
    return ConceptOrder(order, dropped)


def assign_units(order: list[str], unit_size: int) -> dict[str, int]:
    """Group the ordered concepts into consecutive units of at most `unit_size` (1-based)."""
    if unit_size < 1:
        raise ValueError("unit_size must be >= 1")
    return {key: i // unit_size + 1 for i, key in enumerate(order)}


def _label(text: str) -> str:
    return re.sub(r'["\[\](){}<>|;#]', "", text).strip() or "concept"


def to_mermaid(order: list[str], names: dict[str, str], prereqs: dict[str, list[str]],
               units: dict[str, int]) -> str:
    """Mermaid flowchart of the prerequisite graph, one subgraph per unit (dual coding)."""
    graph = clean_graph(order, prereqs)
    ids = {key: f"c{i}" for i, key in enumerate(order)}
    lines = ["flowchart TD"]
    for unit in sorted(set(units.values())):
        lines.append(f"  subgraph U{unit}[Unit {unit}]")
        lines += [f'    {ids[k]}["{_label(names[k])}"]' for k in order if units[k] == unit]
        lines.append("  end")
    lines += [f"  {ids[p]} --> {ids[k]}" for k in order for p in graph[k]]
    return "\n".join(lines)
