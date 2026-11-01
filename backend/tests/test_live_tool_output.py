from __future__ import annotations

from collections.abc import AsyncIterator

import pytest

from app.sandbox.base import BoundedText, ExecResult, OutputChunk, Sandbox
from app.tools.base import ApprovalDecision, ApprovalMode, ToolContext
from app.tools.code.run_command import RunCommandTool
from app.tools.code.run_tests import RunTestsTool
from app.tools.registry import ToolRegistry


class StreamingSandbox(Sandbox):
    name = "test"
    network_isolated = True

    async def stream(
        self, command: str, *, timeout_s: int = 60, network: bool = False
    ) -> AsyncIterator[OutputChunk]:
        del command, timeout_s, network
        yield OutputChunk("stdout", "first\n")
        yield OutputChunk("stderr", "second\n")

    async def run(
        self, command: str, *, timeout_s: int = 60, network: bool = False
    ) -> ExecResult:
        del command, timeout_s, network
        return ExecResult(0, "complete\n", "")

    def result_from_stream(self, stdout: str, stderr: str) -> ExecResult:
        return ExecResult(0, stdout, stderr)


@pytest.mark.asyncio
async def test_command_streams_correlated_stdout_and_stderr() -> None:
    chunks: list[tuple[str, str, str, str]] = []

    async def emit(call_id: str, name: str, stream: str, text: str) -> None:
        chunks.append((call_id, name, stream, text))

    registry = ToolRegistry(
        ToolContext(
            sandbox=StreamingSandbox(),
            approval_mode=ApprovalMode.FULL,
            emit_output=emit,
        )
    )
    registry.register(RunCommandTool())

    result = await registry.dispatch(
        "run_command", '{"command":"echo hello"}', tool_call_id="call-stream-1"
    )

    assert result.ok
    assert chunks == [
        ("call-stream-1", "run_command", "stdout", "first\n"),
        ("call-stream-1", "run_command", "stderr", "second\n"),
    ]


@pytest.mark.asyncio
async def test_approval_inherits_active_tool_call_id() -> None:
    observed: list[str | None] = []

    async def approve(request):
        observed.append(request.tool_call_id)
        return ApprovalDecision.approve()

    registry = ToolRegistry(
        ToolContext(
            sandbox=StreamingSandbox(),
            approval_mode=ApprovalMode.FULL,
            approve=approve,
        )
    )
    registry.register(RunTestsTool())

    result = await registry.dispatch(
        "run_tests",
        '{"command":"custom-test-runner --verify"}',
        tool_call_id="call-approval-7",
    )

    assert result.ok
    assert observed == ["call-approval-7"]


def test_incremental_output_buffer_stays_bounded() -> None:
    output = BoundedText(limit=10)
    for value in ("12345", "67890", "the end"):
        output.append(value)

    text = output.value()
    assert text.startswith("123")
    assert text.endswith("the end")
    assert "7 more chars" in text
    assert len(text) < 100
