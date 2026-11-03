"""A command can outlive its call; it never outlives the conversation."""

from __future__ import annotations

import asyncio
import sys
from pathlib import Path

import pytest

from app.sandbox.local_sandbox import LocalSandbox
from app.tools.background import MAX_RUNNING, BackgroundCommands
from app.tools.base import ApprovalMode, ToolContext
from app.tools.code.command_status import CommandStatusTool
from app.tools.code.run_command import RunCommandTool
from app.tools.registry import ToolRegistry

PYTHON = Path(sys.executable).as_posix()
#: Prints a line, then waits far longer than any of these tests.
SERVER = f'"{PYTHON}" -u -c "print(\'listening\'); import time; time.sleep(120)"'


def _registry(tmp_path: Path) -> ToolRegistry:
    registry = ToolRegistry(
        ToolContext(
            workspace_dir=str(tmp_path),
            sandbox=LocalSandbox(tmp_path),
            approval_mode=ApprovalMode.FULL,
        )
    )
    registry.register(RunCommandTool())
    registry.register(CommandStatusTool())
    return registry


async def _until_output(commands: BackgroundCommands, command_id: str) -> None:
    item = commands.get(command_id)
    assert item is not None
    for _ in range(200):
        if item.output.value().strip():
            return
        await asyncio.sleep(0.05)
    raise AssertionError("no output in time")


@pytest.mark.asyncio
async def test_it_returns_at_once_and_its_output_can_be_read(tmp_path: Path) -> None:
    registry = _registry(tmp_path)
    started = await registry.dispatch(
        "run_command",
        '{"command": ' + _json(SERVER) + ', "background": true}',
    )
    assert started.ok, started.error
    assert "bg-1" in (started.output or "")
    background = registry.context.background
    try:
        await _until_output(background, "bg-1")
        status = await registry.dispatch("command_status", '{"id": "bg-1"}')
        assert status.ok
        assert "still running" in (status.output or "")
        assert "listening" in (status.output or "")
    finally:
        await background.stop_all()


@pytest.mark.asyncio
async def test_stopping_it_ends_it(tmp_path: Path) -> None:
    registry = _registry(tmp_path)
    await registry.dispatch(
        "run_command", '{"command": ' + _json(SERVER) + ', "background": true}'
    )
    background = registry.context.background
    await _until_output(background, "bg-1")

    status = await registry.dispatch("command_status", '{"id": "bg-1", "stop": true}')

    assert "stopped" in (status.output or "")
    item = background.get("bg-1")
    assert item is not None
    assert not item.running
    assert background.running() == []


@pytest.mark.asyncio
async def test_one_that_ends_by_itself_reports_how(tmp_path: Path) -> None:
    registry = _registry(tmp_path)
    await registry.dispatch(
        "run_command",
        '{"command": ' + _json(f'"{PYTHON}" -c "import sys; sys.exit(3)"') + ","
        ' "background": true}',
    )
    item = registry.context.background.get("bg-1")
    assert item is not None and item.task is not None
    await asyncio.wait_for(asyncio.shield(item.task), timeout=30)

    status = await registry.dispatch("command_status", '{"id": "bg-1"}')

    assert "ended with exit code 3" in (status.output or "")


@pytest.mark.asyncio
async def test_an_unknown_id_says_what_exists(tmp_path: Path) -> None:
    result = await _registry(tmp_path).dispatch("command_status", '{"id": "bg-9"}')
    assert not result.ok
    assert "none yet" in (result.error or "")


@pytest.mark.asyncio
async def test_there_is_a_limit_on_how_many_run(tmp_path: Path) -> None:
    registry = _registry(tmp_path)
    arguments = '{"command": ' + _json(SERVER) + ', "background": true}'
    try:
        for _ in range(MAX_RUNNING):
            assert (await registry.dispatch("run_command", arguments)).ok
        refused = await registry.dispatch("run_command", arguments)
        assert not refused.ok
        assert "already running" in (refused.error or "")
    finally:
        await registry.context.background.stop_all()


@pytest.mark.asyncio
async def test_one_ending_does_not_answer_for_the_command_being_waited_on(
    tmp_path: Path,
) -> None:
    registry = _registry(tmp_path)
    await registry.dispatch(
        "run_command",
        '{"command": ' + _json(f'"{PYTHON}" -c "import sys; sys.exit(7)"') + ","
        ' "background": true}',
    )
    result = await registry.dispatch("run_command", '{"command": "exit 0"}')
    assert result.ok


@pytest.mark.asyncio
async def test_a_refused_command_does_not_start_in_the_background(
    tmp_path: Path,
) -> None:
    registry = _registry(tmp_path)
    result = await registry.dispatch(
        "run_command", '{"command": "rm -rf /", "background": true}'
    )
    assert not result.ok
    assert registry.context.background.known_ids() == []


def _json(text: str) -> str:
    import json

    return json.dumps(text)
