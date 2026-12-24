"""Watching a background command is not going round in circles while it moves on."""

from __future__ import annotations

from typing import Any

import pytest

from app.agent.events import ToolCall
from app.harness.core import CallState, TurnState
from app.harness.extensions import RepeatGuard
from app.tools.base import ToolResult


def _poll(guard: RepeatGuard, output: str, name: str = "command_status") -> Any:
    """One round's look; returns what the guard answered instead, if it did."""

    state = TurnState(limit=25)
    call = CallState(call=ToolCall(id="c", name=name, arguments='{"id": "bg1"}'))
    instead = guard.before_tool_call(state, call)
    if instead is None:
        call.result = ToolResult.success(output)
        guard.after_tool_call(state, call)
    return instead


def _guard() -> RepeatGuard:
    guard = RepeatGuard(True)
    guard.start_turn(TurnState(limit=25))
    return guard


def test_a_build_that_keeps_reporting_can_be_watched() -> None:
    guard = _guard()
    for step in range(6):
        assert _poll(guard, f"bg1 still running\ncompiled {step} of 6") is None


def test_one_with_nothing_new_to_say_is_refused_as_before() -> None:
    guard = _guard()
    assert _poll(guard, "bg1 still running\n(no output yet)") is None
    assert _poll(guard, "bg1 still running\n(no output yet)") is None
    assert _poll(guard, "bg1 still running\n(no output yet)") is not None


@pytest.mark.parametrize("name", ["web_search", "read_file"])
def test_other_tools_are_still_held_to_two(name: str) -> None:
    guard = _guard()
    assert _poll(guard, "one", name) is None
    assert _poll(guard, "two", name) is None
    assert _poll(guard, "three", name) is not None
