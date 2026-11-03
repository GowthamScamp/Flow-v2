"""Shared command execution with optional live stdout/stderr forwarding."""

from __future__ import annotations

from pathlib import Path

from ...sandbox.base import BoundedText, ExecResult
from ..base import ToolContext
from .policy import command_only_reads

_MAX_EVENT_CHARS = 16_384
_MAX_LIVE_OUTPUT_CHARS = 1_000_000


async def execute_command(
    ctx: ToolContext,
    command: str,
    *,
    timeout_s: int,
    network: bool,
) -> ExecResult:
    sandbox = ctx.sandbox
    if sandbox is None:
        raise RuntimeError("no sandbox is configured")
    if ctx.before_change is not None and not command_only_reads(
        command, workspace=Path(ctx.workspace_dir) if ctx.workspace_dir else None
    ):
        await ctx.before_change(None)
    if ctx.emit_output is None:
        return await sandbox.run(command, timeout_s=timeout_s, network=network)

    stdout = BoundedText()
    stderr = BoundedText()
    live_emitted = 0
    live_truncated = False
    async for chunk in sandbox.stream(command, timeout_s=timeout_s, network=network):
        if chunk.stream == "stdout":
            stdout.append(chunk.text)
        elif chunk.stream == "stderr":
            stderr.append(chunk.text)
        else:
            continue
        if ctx.retain_output is not None:
            await ctx.retain_output(
                ctx.current_tool_call_id or "",
                ctx.current_tool_name or "command",
                chunk.stream,
                chunk.text,
            )
        remaining = _MAX_LIVE_OUTPUT_CHARS - live_emitted
        text = chunk.text[: max(0, remaining)]
        for start in range(0, len(text), _MAX_EVENT_CHARS):
            await ctx.emit_output(
                ctx.current_tool_call_id or "",
                ctx.current_tool_name or "command",
                chunk.stream,
                text[start : start + _MAX_EVENT_CHARS],
            )
        live_emitted += len(text)
        if len(text) < len(chunk.text) and not live_truncated:
            live_truncated = True
            await ctx.emit_output(
                ctx.current_tool_call_id or "",
                ctx.current_tool_name or "command",
                chunk.stream,
                "\n[live output truncated; the process continues to be drained]\n",
            )
    return sandbox.result_from_stream(stdout.value(), stderr.value())


__all__ = ["execute_command"]
