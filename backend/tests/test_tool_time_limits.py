"""How long a tool may take, and how quickly Stop ends it.

Every tool was cut off at the 60-second setting, whatever it asked for, so a test
suite over a minute was killed although run_tests offers 300 s. Stop did not reach
the project's checks at all: up to 300 s each, up to six of them.
"""

from __future__ import annotations

import asyncio
import time
from pathlib import Path
from typing import Any, ClassVar

import pytest

from app.agent.cancel import CancelToken, until_cancelled
from app.agent.coding_run import CodingRun, VerifySetup
from app.agent.factory import build_coding_loop
from app.agent.verify import Check, run_checks
from app.llm.mock_client import MockLLMClient
from app.sandbox.local_sandbox import LocalSandbox
from app.tools import registry as registry_module
from app.tools.base import (
    ApprovalDecision,
    ApprovalMode,
    ApprovalRequest,
    Tool,
    ToolContext,
    ToolResult,
)
from app.tools.code.run_command import RunCommandTool
from app.tools.code.run_tests import RunTestsTool
from app.tools.registry import ToolRegistry


class _Slow(Tool):
    """Sleeps as asked; says how long it may take when ``own`` is set."""

    name = "slow"
    description = "sleeps"
    parameters: ClassVar[dict[str, object]] = {
        "type": "object",
        "properties": {"s": {"type": "number"}},
    }

    def __init__(self, own: float | None = None) -> None:
        self.own = own

    def time_limit(self, args: dict[str, Any]) -> float | None:
        return self.own

    async def execute(self, args: dict[str, Any], ctx: ToolContext) -> ToolResult:
        await asyncio.sleep(float(args["s"]))
        return ToolResult.success("done")


async def _yes(_request: ApprovalRequest) -> ApprovalDecision:
    return ApprovalDecision.approve()


def _registry(tool: Tool, seconds: float, tmp_path: Path | None = None) -> ToolRegistry:
    ctx = ToolContext(
        workspace_dir=str(tmp_path) if tmp_path else None,
        sandbox=LocalSandbox(tmp_path) if tmp_path else None,
        approval_mode=ApprovalMode.FULL,
        approve=_yes,
    )
    ctx.tool_timeout_seconds = seconds
    registry = ToolRegistry(ctx)
    registry.register(tool)
    return registry


@pytest.mark.asyncio
async def test_a_tool_with_no_limit_of_its_own_gets_the_setting() -> None:
    result = await _registry(_Slow(), 0.05).dispatch("slow", '{"s": 1}')
    assert not result.ok
    assert "0.05-second" in (result.error or "")


@pytest.mark.asyncio
async def test_a_tools_own_limit_is_honoured_over_the_setting() -> None:
    result = await _registry(_Slow(own=30), 0.05).dispatch("slow", '{"s": 0.2}')
    assert result.ok, result.error


@pytest.mark.asyncio
async def test_a_shorter_own_limit_does_not_shorten_the_setting() -> None:
    result = await _registry(_Slow(own=0.01), 5).dispatch("slow", '{"s": 0.2}')
    assert result.ok, result.error


@pytest.mark.asyncio
async def test_the_timeout_message_gives_the_limit_that_applied(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # A tool's own limit carries a margin for stopping what it started.
    monkeypatch.setattr(registry_module, "STOP_MARGIN_S", 0.0)
    result = await _registry(_Slow(own=0.05), 0.01).dispatch("slow", '{"s": 1}')
    assert not result.ok
    assert "0.05-second" in (result.error or "")


@pytest.mark.parametrize(
    ("args", "expected"),
    [
        ({}, 120),
        ({"timeout_s": 300}, 300),
        ({"timeout_s": 10_000}, 600),
        ({"timeout_s": "soon"}, 120),
    ],
)
def test_run_commands_limit(args: dict[str, Any], expected: int) -> None:
    assert RunCommandTool().time_limit(args) == expected


@pytest.mark.parametrize(
    ("args", "expected"),
    [({}, 300), ({"timeout_s": 900}, 900), ({"timeout_s": 10_000}, 1_800)],
)
def test_run_tests_limit(args: dict[str, Any], expected: int) -> None:
    assert RunTestsTool().time_limit(args) == expected


@pytest.mark.asyncio
async def test_a_long_command_outlives_the_setting(tmp_path: Path) -> None:
    registry = _registry(RunCommandTool(), 0.2, tmp_path)
    result = await registry.dispatch(
        "run_command", '{"command": "sleep 1; echo finished", "timeout_s": 30}'
    )
    assert result.ok, result.error
    assert "finished" in (result.output or "")


@pytest.mark.asyncio
async def test_a_commands_own_timeout_still_ends_it(tmp_path: Path) -> None:
    registry = _registry(RunCommandTool(), 60, tmp_path)
    started = time.monotonic()
    result = await registry.dispatch(
        "run_command", '{"command": "sleep 30", "timeout_s": 1}'
    )
    assert not result.ok
    assert "timed out" in (result.error or "")
    assert time.monotonic() - started < 20


@pytest.mark.asyncio
async def test_until_cancelled_returns_the_work_when_not_stopped() -> None:
    async def work() -> str:
        return "done"

    assert await until_cancelled(work(), CancelToken()) == "done"
    assert await until_cancelled(work(), None) == "done"


@pytest.mark.asyncio
async def test_until_cancelled_ends_the_work_on_stop() -> None:
    ended = asyncio.Event()

    async def work() -> str:
        try:
            await asyncio.sleep(30)
        except asyncio.CancelledError:
            ended.set()
            raise
        return "done"

    token = CancelToken()
    asyncio.get_running_loop().call_later(0.05, token.cancel)
    assert await until_cancelled(work(), token) is None
    assert ended.is_set()


@pytest.mark.asyncio
async def test_until_cancelled_passes_on_the_works_own_failure() -> None:
    async def work() -> str:
        raise ValueError("broken")

    with pytest.raises(ValueError, match="broken"):
        await until_cancelled(work(), CancelToken())


@pytest.mark.asyncio
async def test_stop_reaches_a_running_check(tmp_path: Path) -> None:
    token = CancelToken()
    asyncio.get_running_loop().call_later(0.5, token.cancel)
    marker = tmp_path / "second-check-ran"
    started = time.monotonic()

    results = await run_checks(
        LocalSandbox(tmp_path),
        [Check("slow", "sleep 30"), Check("next", f"touch {marker.name}")],
        cancel=token,
    )

    assert time.monotonic() - started < 10
    assert results == []
    assert not marker.exists()


@pytest.mark.asyncio
async def test_checks_finish_normally_without_a_stop(tmp_path: Path) -> None:
    results = await run_checks(
        LocalSandbox(tmp_path), [Check("quick", "exit 0")], cancel=CancelToken()
    )
    assert [result.ok for result in results] == [True]


@pytest.mark.asyncio
async def test_a_run_says_its_checks_were_stopped(tmp_path: Path) -> None:
    sandbox = LocalSandbox(tmp_path)
    loop = build_coding_loop(
        workspace_dir=tmp_path, llm=MockLLMClient(), sandbox=sandbox
    )
    run = CodingRun(loop)
    reports: list[dict[str, Any]] = []

    async def report(payload: dict[str, Any]) -> None:
        reports.append(payload)
        if payload["status"] == "running":
            asyncio.get_running_loop().call_later(0.2, token.cancel)

    token = CancelToken()
    run.configure_verification(
        VerifySetup(sandbox, str(tmp_path), "allow", 2, ["sleep 30"]),
        report=report,
    )
    started = time.monotonic()
    results = await run.verification(1, token)

    assert results is None
    assert time.monotonic() - started < 10
    assert [item["status"] for item in reports] == ["running", "skipped"]
    assert "Stopped" in reports[-1]["reason"]
