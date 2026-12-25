"""Schemas other programs' tools come with (MCP), checked as JSON Schema says."""

from __future__ import annotations

import time
from typing import Any

import pytest

from app.tools.validate import validate_against_schema


def _text(pattern: str) -> dict[str, Any]:
    return {
        "type": "object",
        "properties": {"value": {"type": "string", "pattern": pattern}},
    }


@pytest.mark.parametrize(
    ("pattern", "fits", "does_not"),
    [
        # A pattern is looked for anywhere: ^ and $ make it the whole value.
        ("^https?://", "https://example.com/a", "ftp://example.com"),
        ("[0-9]", "room 12", "room"),
        ("^[a-z]+$", "abc", "abc1"),
    ],
)
def test_a_pattern_may_match_part_of_the_value(
    pattern: str, fits: str, does_not: str
) -> None:
    assert validate_against_schema(_text(pattern), {"value": fits}) == []
    [error] = validate_against_schema(_text(pattern), {"value": does_not})
    assert error.path == "$.value" and "pattern" in error.message


@pytest.mark.parametrize(
    "pattern",
    ["^(?<owner>[^/]+)/", r"^\p{L}+$", "(", "a{4294967296}", "(" * 5_000],
    ids=lambda text: text[:24],
)
def test_a_pattern_python_cannot_read_is_left_to_the_server(pattern: str) -> None:
    assert validate_against_schema(_text(pattern), {"value": "ana/flow"}) == []


def test_a_schema_may_be_a_plain_yes_or_no() -> None:
    schema: dict[str, Any] = {
        "type": "object",
        "properties": {
            "any": True,
            "never": False,
            "list": {"type": "array", "items": True},
            "either": {"anyOf": [False, True]},
        },
    }
    value = {"any": {"deep": [1]}, "list": ["a", 2], "either": 3}

    assert validate_against_schema(schema, value) == []
    [error] = validate_against_schema(schema, {"never": 1})
    assert error.path == "$.never"


@pytest.mark.parametrize(
    ("pattern", "value"),
    [
        # Repeats in a repeat: each letter more doubles the time.
        ("(a+)+$", "a" * 40 + "!"),
        (r"^(\w+\s?)*$", "word " * 9 + "wor!"),
        ("^(a|a)*$", "a" * 40 + "!"),
        ("^(?=(a+)+$)", "a" * 40 + "!"),
        ("a?" * 40 + "a" * 40, "a" * 40),
        # Several in a row: the time grows with a power of the length.
        ("(.*)(.*)(.*)(.*)(.*)x", "a" * 300),
        (r"[\w.+-]+@[\w-]+\.[\w.]+", "QUJD" * 15_000),
        (r"\S+\s*$", "word " * 4_000 + "!  x"),
        (".{30000}x", "a" * 60_000),
        (r"(?m)^\s*x", "\n" * 60_000),
        (r"^(.*)\1\1x", "a" * 60_000),
    ],
    ids=lambda text: text[:24],
)
def test_no_pattern_can_hold_flow_up(pattern: str, value: str) -> None:
    started = time.perf_counter()

    assert validate_against_schema(_text(pattern), {"value": value}) == []
    assert time.perf_counter() - started < 1


@pytest.mark.parametrize(
    ("pattern", "fits", "does_not"),
    [
        (r"^[^@\s]+@[^@\s]+\.[^@\s]+$", "ana.silva@example.com", "ana at example"),
        (r"^\d{4}-\d{2}-\d{2}$", "2026-12-25", "25.12.2026"),
        (r"^(\d{1,3}\.){3}\d{1,3}$", "192.168.0.1", "192.168.0"),
        ("^https?://", "https://e.com/" + "a" * 60_000, "x" * 60_000),
        ("^.{1,500}$", "a" * 500, "a" * 501),
        (r"[a-z]+@[a-z]+", "a" * 140 + "@b", "a" * 140),
    ],
    ids=["mail", "date", "address", "link", "length", "anywhere"],
)
def test_everyday_patterns_are_still_checked(
    pattern: str, fits: str, does_not: str
) -> None:
    assert validate_against_schema(_text(pattern), {"value": fits}) == []
    assert validate_against_schema(_text(pattern), {"value": does_not})


def test_a_schema_with_empty_fields_is_read() -> None:
    schema: dict[str, Any] = {
        "type": "object",
        "properties": None,
        "required": None,
        "additionalProperties": False,
    }

    assert validate_against_schema(schema, {}) == []
    assert validate_against_schema(schema, {"x": 1})
