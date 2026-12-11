"""Tiny JSON-shape validator with readable error paths (no third-party dependency)."""
from __future__ import annotations

from collections.abc import Callable
from typing import Any

Validator = Callable[[Any, str], None]


class SchemaError(ValueError):
    """Raised when LLM output does not match the expected shape."""


def string(min_len: int = 0) -> Validator:
    def check(value: Any, path: str) -> None:
        if not isinstance(value, str):
            raise SchemaError(f"{path}: expected a string, got {type(value).__name__}")
        if len(value.strip()) < min_len:
            raise SchemaError(f"{path}: must not be empty")
    return check


def one_of(*allowed: str) -> Validator:
    def check(value: Any, path: str) -> None:
        if value not in allowed:
            raise SchemaError(f"{path}: must be one of {list(allowed)}, got {value!r}")
    return check


def list_of(item: Validator, min_items: int = 0) -> Validator:
    def check(value: Any, path: str) -> None:
        if not isinstance(value, list):
            raise SchemaError(f"{path}: expected a list, got {type(value).__name__}")
        if len(value) < min_items:
            raise SchemaError(f"{path}: needs at least {min_items} item(s), got {len(value)}")
        for i, element in enumerate(value):
            item(element, f"{path}[{i}]")
    return check


def obj(required: dict[str, Validator], optional: dict[str, Validator] | None = None) -> Validator:
    optional = optional or {}

    def check(value: Any, path: str) -> None:
        if not isinstance(value, dict):
            raise SchemaError(f"{path}: expected an object, got {type(value).__name__}")
        for key, validator in required.items():
            if key not in value:
                raise SchemaError(f"{path}: missing required field '{key}'")
            validator(value[key], f"{path}.{key}")
        for key, validator in optional.items():
            if key in value and value[key] is not None:
                validator(value[key], f"{path}.{key}")
    return check


def validate(schema: Validator, value: Any) -> Any:
    schema(value, "$")
    return value


_STR = string()
_NAME = string(1)

CONCEPTS = obj({"concepts": list_of(obj(
    {"name": _NAME, "summary": _NAME},
    {"prerequisites": list_of(_STR), "kind": one_of("conceptual", "procedural")}), 1)})

OVERVIEW = obj({
    "title": _NAME, "what_it_is": _NAME, "why_it_matters": _NAME,
    "core_ideas": list_of(obj({"name": _NAME, "one_line": _NAME}), 1),
    "relationships": list_of(obj({"from": _NAME, "to": _NAME, "label": _NAME})),
})

_CARD = obj(
    {"type": one_of("qa", "cloze", "elaborate", "explain", "discriminate", "faded", "problem"),
     "front": _NAME, "back": _NAME},
    {"explanation": _STR, "misconception": _STR, "excerpt": _STR,
     "key_points": list_of(_NAME), "options": list_of(_NAME)})

_PRETEST = obj({"question": _NAME, "answer": _NAME}, {"explanation": _STR, "excerpt": _STR})

CARDS = obj(
    {"lesson": _NAME, "example": _NAME, "non_example": _NAME, "pretests": list_of(_PRETEST),
     "cards": list_of(_CARD, 1)},
    {"visual": _STR,
     "worked_example": obj({"problem": _NAME, "steps": list_of(_NAME, 1), "answer": _NAME})})

LEECH = obj({"cards": list_of(_CARD, 1)})
