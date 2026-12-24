"""Schemas other programs' tools come with (MCP), checked as JSON Schema says."""

from __future__ import annotations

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


@pytest.mark.parametrize("pattern", ["^(?<owner>[^/]+)/", r"^\p{L}+$", "("])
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
