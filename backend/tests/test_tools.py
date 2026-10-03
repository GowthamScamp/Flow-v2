"""Registry dispatch hardening and the schema validator's edge cases."""

from __future__ import annotations

import math

import pytest

from app.tools.base import ToolContext
from app.tools.echo import EchoTool
from app.tools.registry import ToolRegistry
from app.tools.validate import validate_against_schema


@pytest.mark.asyncio
async def test_echo_returns_its_input():
    reg = ToolRegistry(ToolContext())
    reg.register(EchoTool())
    result = await reg.dispatch("echo", '{"text": "hi"}')
    assert result.ok and result.output == "hi"


@pytest.mark.asyncio
async def test_malformed_json_is_a_failure_not_an_exception():
    reg = ToolRegistry(ToolContext())
    reg.register(EchoTool())
    result = await reg.dispatch("echo", "{not json")
    assert not result.ok and "valid JSON" in result.error


@pytest.mark.asyncio
async def test_non_object_arguments_are_rejected():
    reg = ToolRegistry(ToolContext())
    reg.register(EchoTool())
    result = await reg.dispatch("echo", "[1, 2, 3]")
    assert not result.ok and "JSON object" in result.error


@pytest.mark.asyncio
async def test_empty_arguments_default_to_empty_object():
    # echo requires `text`, so empty args fail *validation* (not parsing).
    reg = ToolRegistry(ToolContext())
    reg.register(EchoTool())
    result = await reg.dispatch("echo", "")
    assert not result.ok and "required property missing" in result.error


def test_validator_type_and_required():
    schema = {
        "type": "object",
        "properties": {"n": {"type": "number"}, "s": {"type": "string"}},
        "required": ["n"],
    }
    assert validate_against_schema(schema, {"n": 1, "s": "x"}) == []
    assert validate_against_schema(schema, {"s": "x"})  # missing required n
    assert validate_against_schema(schema, {"n": "not a number"})


def test_validator_rejects_non_finite_and_bool_as_number():
    schema = {"type": "object", "properties": {"n": {"type": "number"}}}
    assert validate_against_schema(schema, {"n": math.inf})
    assert validate_against_schema(schema, {"n": math.nan})
    assert validate_against_schema(schema, {"n": True})  # bool is not a number
    assert validate_against_schema(schema, {"n": 3.5}) == []


def test_validator_enum():
    schema = {
        "type": "object",
        "properties": {"mode": {"type": "string", "enum": ["a", "b"]}},
    }
    assert validate_against_schema(schema, {"mode": "a"}) == []
    assert validate_against_schema(schema, {"mode": "c"})


def test_validator_enforces_anyof_unknown_fields_and_bounds():
    schema = {
        "type": "object",
        "additionalProperties": False,
        "properties": {
            "text": {"type": "string", "minLength": 1, "maxLength": 3},
            "n": {"type": "integer", "minimum": 1, "maximum": 5},
            "start": {"type": "integer"},
        },
        "anyOf": [{"required": ["text"]}, {"required": ["start"]}],
    }

    assert validate_against_schema(schema, {"text": "ok", "n": 3}) == []
    assert validate_against_schema(schema, {"n": 0})
    assert validate_against_schema(schema, {"text": "long", "extra": True})


@pytest.mark.asyncio
async def test_registry_rejects_unknown_and_oversized_arguments():
    reg = ToolRegistry(ToolContext())
    reg.register(EchoTool())

    unknown = await reg.dispatch("echo", '{"text":"ok","unexpected":true}')
    oversized = await reg.dispatch(
        "echo", '{"text":"' + ("x" * (2 * 1024 * 1024)) + '"}'
    )

    assert not unknown.ok and "unknown property" in unknown.error
    assert not oversized.ok and "2 MiB" in oversized.error
