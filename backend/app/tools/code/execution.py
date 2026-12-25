"""Judging a command, and running it with optional live stdout/stderr forwarding."""

from __future__ import annotations

import asyncio
from dataclasses import replace
from pathlib import Path

from ...audit import hide_forms
from ...sandbox.base import BoundedText, ExecResult, Sandbox
from ...sandbox.protected import is_secret_path
from ..base import ToolContext
from .git_history import secret_git_shows
from .masking import HIDDEN_NOTE, HidingStream, hidden_forms
from .policy import PolicyResult, Verdict, command_only_reads, evaluate_command
from .secret_reads import forget_secret_files

_MAX_EVENT_CHARS = 16_384
_MAX_LIVE_OUTPUT_CHARS = 1_000_000


async def judge_command(command: str, workspace: Path | None) -> PolicyResult:
    """What the policy says of a command, and what only the repository can say."""

    # Off the loop: a search is judged by the secret files that are there.
    policy = await asyncio.to_thread(evaluate_command, command, workspace=workspace)
    if policy.verdict is Verdict.DENY or policy.always_ask or workspace is None:
        return policy
    shown = await secret_git_shows(command, workspace)
    if shown is None:
        return policy
    return PolicyResult(
        Verdict.NEEDS_APPROVAL,
        f"showing {shown} from Git's history, which may hold secrets"
        if is_secret_path(shown)
        else f"showing {shown}, which may hold secrets",
        always_ask=True,
    )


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
    only_reads = await asyncio.to_thread(
        command_only_reads,
        command,
        workspace=Path(ctx.workspace_dir) if ctx.workspace_dir else None,
    )
    if ctx.before_change is not None and not only_reads:
        await ctx.before_change(None)
    try:
        if ctx.emit_output is None:
            result = await sandbox.run(command, timeout_s=timeout_s, network=network)
            found = False
        else:
            result, found = await _stream(
                ctx, sandbox, command, timeout_s=timeout_s, network=network
            )
    finally:
        if not only_reads:
            forget_secret_files(ctx.workspace_dir)  # It may have made one.
    return await _without_secrets(ctx, result, found=found)


async def _stream(
    ctx: ToolContext, sandbox: Sandbox, command: str, *, timeout_s: int, network: bool
) -> tuple[ExecResult, bool]:
    """Run it, showing what it prints as it comes. True: secrets were taken out."""

    # Those there before it runs; the whole of it is looked through again at the end.
    known = await hidden_forms(ctx.workspace_dir)
    hiding = {"stdout": HidingStream(known), "stderr": HidingStream(known)}
    kept = {"stdout": BoundedText(), "stderr": BoundedText()}
    emitted = 0
    truncated = False

    async def show(stream: str, text: str) -> None:
        nonlocal emitted, truncated
        if not text:
            return
        kept[stream].append(text)
        call, name = ctx.current_tool_call_id or "", ctx.current_tool_name or "command"
        if ctx.retain_output is not None:
            await ctx.retain_output(call, name, stream, text)
        if ctx.emit_output is None:
            return
        live = text[: max(0, _MAX_LIVE_OUTPUT_CHARS - emitted)]
        for start in range(0, len(live), _MAX_EVENT_CHARS):
            await ctx.emit_output(
                call, name, stream, live[start : start + _MAX_EVENT_CHARS]
            )
        emitted += len(live)
        if len(live) < len(text) and not truncated:
            truncated = True
            await ctx.emit_output(
                call,
                name,
                stream,
                "\n[live output truncated; the process continues to be drained]\n",
            )

    async for chunk in sandbox.stream(command, timeout_s=timeout_s, network=network):
        if chunk.stream in hiding:
            await show(chunk.stream, hiding[chunk.stream].take(chunk.text))
    for stream, hidden in hiding.items():
        await show(stream, hidden.rest())
    result = sandbox.result_from_stream(kept["stdout"].value(), kept["stderr"].value())
    return result, any(hidden.found for hidden in hiding.values())


async def _without_secrets(
    ctx: ToolContext, result: ExecResult, *, found: bool
) -> ExecResult:
    """The result without the values in the project's secret files. ``found``: some
    have been taken out already."""

    if not result.stdout and not result.stderr:
        return result
    forms = await hidden_forms(ctx.workspace_dir)
    stdout, stderr = hide_forms(result.stdout, forms), hide_forms(result.stderr, forms)
    if not found and stdout == result.stdout and stderr == result.stderr:
        return result
    return replace(result, stdout=f"{stdout.rstrip()}\n{HIDDEN_NOTE}", stderr=stderr)


__all__ = ["execute_command", "judge_command"]
