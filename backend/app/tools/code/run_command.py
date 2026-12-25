"""
run_command — run a shell command in the sandbox, subject to the command policy
and the approval gate. Denylisted commands are refused outright; destructive ones
require confirmation; ordinary ones run per the approval mode. Output is streamed
by the sandbox and returned combined.
"""

from __future__ import annotations

import asyncio
from collections.abc import Sequence
from pathlib import Path
from typing import Any, ClassVar

from ...sandbox.base import ExecResult
from ..background import MAX_RUNNING
from ..base import Tool, ToolContext, ToolResult
from .execution import execute_command, judge_command
from .gate import (
    gate_command,
    gate_listed_command,
    gate_network,
    gate_unrecognized_command,
)
from .policy import (
    Verdict,
    command_allowlisted,
    command_capabilities,
    command_only_reads,
    command_requests_network,
    review_detail,
    suggest_allow_prefix,
)
from .secret_reads import forget_secret_files

DEFAULT_TIMEOUT_S = 120


class RunCommandTool(Tool):
    name = "run_command"
    description = (
        "Run a shell command in the workspace and return its output and exit code. "
        "Destructive commands ask the user first, and some are refused."
    )
    requires_approval = True
    parameters: ClassVar[dict[str, object]] = {
        "type": "object",
        "properties": {
            "command": {
                "type": "string",
                "minLength": 1,
                "maxLength": 32_768,
                "description": "The shell command to run.",
            },
            "timeout_s": {
                "type": "integer",
                "minimum": 1,
                "maximum": 600,
                "description": f"Max seconds to run (default {DEFAULT_TIMEOUT_S}).",
            },
            "network": {
                "type": "boolean",
                "description": (
                    "Allow network egress (default false). Sandbox-enforced."
                ),
            },
            "background": {
                "type": "boolean",
                "description": (
                    "Start it and return at once, for a server or a long run. Read "
                    "it with command_status."
                ),
            },
        },
        "required": ["command"],
    }

    def time_limit(self, args: dict[str, Any]) -> float:
        return _int(args.get("timeout_s"), DEFAULT_TIMEOUT_S)

    async def execute(self, args: dict[str, Any], ctx: ToolContext) -> ToolResult:
        command = str(args["command"]).strip()
        if not command:
            return ToolResult.failure("command must not be empty.")
        if ctx.sandbox is None:
            return ToolResult.failure("no sandbox is configured for this run.")

        workspace = Path(ctx.workspace_dir) if ctx.workspace_dir else None
        policy = await judge_command(command, workspace)
        if policy.verdict == Verdict.DENY:
            ctx.current_decision = "denied"
            return ToolResult.failure(f"command refused by policy — {policy.reason}.")

        async def on_list(prefixes: Sequence[str]) -> bool:
            # Off the loop, like the rest of the judging: a line can be long.
            return bool(prefixes) and await asyncio.to_thread(
                command_allowlisted, command, prefixes, workspace=workspace
            )

        # A destructive command still asks, whatever prefix it happens to match.
        listed = policy.verdict == Verdict.ALLOW and await on_list(ctx.allowed_commands)
        if policy.always_ask:
            asked = await gate_unrecognized_command(
                ctx,
                command=command,
                kind="protected_command",
                detail=review_detail(policy),
                capability="shell_commands",
            )
            if asked is not None:
                return asked
            listed = True  # just answered; nothing else needs asking
        elif listed:
            refused = gate_listed_command(ctx, "shell_commands")
            if refused is not None:
                return refused
        elif ctx.command_allowlist and not await on_list(ctx.command_allowlist):
            # Full auto runs only what the user listed; anything else is asked
            # about, whatever the capability says.
            unlisted = await gate_unrecognized_command(
                ctx,
                command=command,
                kind="command_not_allowlisted",
                detail=(
                    "This command is not on the workspace's command allowlist, so it "
                    "does not run unattended. Add a prefix to the allowlist in "
                    "Settings > Permissions to stop being asked."
                ),
                capability="shell_commands",
            )
            if unlisted is not None:
                return unlisted

        if not listed:
            gate = await gate_command(
                ctx,
                needs_approval=policy.verdict == Verdict.NEEDS_APPROVAL,
                summary=command,
                detail=review_detail(policy),
                kind="destructive_command"
                if policy.verdict == Verdict.NEEDS_APPROVAL
                else "command",
                # It looks through the whole workspace once more.
                allow_prefix=await asyncio.to_thread(
                    suggest_allow_prefix, command, workspace=workspace
                ),
            )
            if gate is not None:
                return gate
            # "Always allow" just answered every question about this command.
            capabilities = (
                ()
                if await on_list(ctx.allowed_commands)
                else await asyncio.to_thread(command_capabilities, command)
            )
            for capability in capabilities:
                capability_gate = await gate_command(
                    ctx,
                    needs_approval=False,
                    summary=command,
                    detail=f"This command requires the '{capability}' capability.",
                    kind=capability,
                    capability=capability,
                )
                if capability_gate is not None:
                    return capability_gate

        timeout_s = _int(args.get("timeout_s"), DEFAULT_TIMEOUT_S)
        # Only a command that may need the network asks about it. Docker enforces
        # `--network none`. A trusted host cannot stop a program opening a socket, so
        # this is a question about intent, not a limit, and the sandbox tier says so.
        network = bool(args.get("network", False)) or (
            not listed and await asyncio.to_thread(command_requests_network, command)
        )
        if network:
            network_gate = await gate_network(ctx, command=command)
            if network_gate is not None:
                return network_gate
        if args.get("background"):
            return await _start_in_background(ctx, command, network, workspace)
        result = await execute_command(
            ctx, command, timeout_s=timeout_s, network=network
        )
        return _format(command, result)


async def _start_in_background(
    ctx: ToolContext, command: str, network: bool, workspace: Path | None
) -> ToolResult:
    assert ctx.sandbox is not None
    only_reads = await asyncio.to_thread(
        command_only_reads, command, workspace=workspace
    )
    if ctx.before_change is not None and not only_reads:
        await ctx.before_change(None)
    forget_secret_files(workspace)
    started = ctx.background.start(ctx.sandbox, command, network=network)
    if started is None:
        return ToolResult.failure(
            f"{MAX_RUNNING} background commands are already running. Stop one with "
            "command_status first."
        )
    return ToolResult.success(
        f"Started in the background as {started.id}. Read how it is doing with "
        "command_status."
    )


def _format(command: str, result: ExecResult) -> ToolResult:
    body = "\n".join(p for p in (result.stdout, result.stderr) if p).strip()
    if result.timed_out:
        return ToolResult.failure(f"command timed out\n{body}")
    header = f"exit code {result.exit_code}"
    text = f"{header}\n{body}" if body else f"{header}\n(no output)"
    # A non-zero exit is reported as a failure so the model sees it clearly, with
    # the output included, but the tool itself worked.
    return (
        ToolResult.success(text)
        if result.ok
        else ToolResult.reported(text, result.exit_code)
    )


def _int(value: Any, fallback: int) -> int:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return fallback
    try:
        return max(1, min(int(value), 600))
    except (ValueError, OverflowError):
        return fallback
