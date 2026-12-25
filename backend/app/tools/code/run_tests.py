"""
run_tests — run the project's test command in the sandbox. It's a thin, safe
convenience over run_command: it only runs a test runner (not arbitrary shell),
so it never needs destructive-command approval, and it makes "verify with tests"
a first-class step for the coding mode's explore→plan→verify discipline.
"""

from __future__ import annotations

import asyncio
import json
import re
from pathlib import Path
from typing import Any, ClassVar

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
    command_requests_network,
    review_detail,
    suggest_allow_prefix,
)
from .project_python import with_project_python

DEFAULT_TIMEOUT_S = 300

# Recognized runners the model may name; anything else must go via run_command.
_KNOWN = {
    # Through Python, so the active environment's pytest runs with the project's
    # folder importable; a bare `pytest` may be another install, or none.
    "pytest": "python -m pytest -q",
    "python": "python -m pytest -q",
    "npm": "npm test",
    "node": "npm test",
    "jest": "npx jest",
    "vitest": "npx vitest run",
    "go": "go test ./...",
    "cargo": "cargo test",
}


def detect_test_command(workspace: Path) -> str | None:
    """The command that runs this project's tests, from the files declaring it."""

    try:
        manifest = json.loads((workspace / "package.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        manifest = None
    if isinstance(manifest, dict):
        scripts = manifest.get("scripts")
        test = scripts.get("test") if isinstance(scripts, dict) else None
        if isinstance(test, str) and "no test specified" not in test:
            return "npm test"
    markers = ("pyproject.toml", "pytest.ini", "setup.py", "tox.ini", "conftest.py")
    if (
        any((workspace / name).is_file() for name in markers)
        or any((workspace / name).is_dir() for name in ("tests", "test"))
        or any(workspace.glob("test_*.py"))
    ):
        return "python -m pytest -q"
    if (workspace / "Cargo.toml").is_file():
        return "cargo test"
    if (workspace / "go.mod").is_file():
        return "go test ./..."
    try:
        makefile = (workspace / "Makefile").read_text(
            encoding="utf-8", errors="replace"
        )
    except OSError:
        return None
    return "make test" if re.search(r"^test\s*:", makefile, re.MULTILINE) else None


class RunTestsTool(Tool):
    name = "run_tests"
    description = (
        "Run the project's tests. Leave out command to run them as the project "
        "declares; name a runner or a full command for something narrower."
    )
    requires_approval = True
    parameters: ClassVar[dict[str, object]] = {
        "type": "object",
        "properties": {
            "command": {
                "type": "string",
                "maxLength": 32_768,
                "description": (
                    "A test runner name (e.g. 'pytest') or a full test command. "
                    "Optional."
                ),
            },
            "timeout_s": {
                "type": "integer",
                "minimum": 1,
                "maximum": 1_800,
                "description": f"Max seconds (default {DEFAULT_TIMEOUT_S}).",
            },
        },
    }

    def time_limit(self, args: dict[str, Any]) -> float:
        return _int(args.get("timeout_s"), DEFAULT_TIMEOUT_S)

    async def execute(self, args: dict[str, Any], ctx: ToolContext) -> ToolResult:
        if ctx.sandbox is None:
            return ToolResult.failure("no sandbox is configured for this run.")
        raw = str(args.get("command") or "").strip()
        detected = None
        if not raw and ctx.workspace_dir:
            detected = await asyncio.to_thread(
                detect_test_command, Path(ctx.workspace_dir)
            )
        command = detected or _KNOWN.get(raw, raw)
        if not command:
            return ToolResult.failure(
                "this project does not declare how to run its tests. Name the "
                "command to run, or the runner (pytest, npm, go, cargo)."
            )

        workspace = Path(ctx.workspace_dir) if ctx.workspace_dir else None
        # This computer's environment is of no use inside a container.
        if (
            workspace is not None
            and ctx.sandbox.name == "local"
            and looks_like_test_command(command)
        ):
            command = await asyncio.to_thread(with_project_python, command, workspace)
        policy = await judge_command(command, workspace)
        if policy.verdict == Verdict.DENY:
            ctx.current_decision = "denied"
            return ToolResult.failure(
                f"test command refused by policy — {policy.reason}."
            )

        async def on_list() -> bool:
            # Off the loop, like the rest of the judging: a line can be long.
            return bool(ctx.allowed_commands) and await asyncio.to_thread(
                command_allowlisted,
                command,
                ctx.allowed_commands,
                workspace=workspace,
            )

        # A destructive command still asks, whatever prefix it happens to match.
        listed = policy.verdict == Verdict.ALLOW and await on_list()
        is_known = raw in _KNOWN or looks_like_test_command(command)
        if policy.always_ask:
            gate = await gate_unrecognized_command(
                ctx,
                command=command,
                kind="protected_command",
                detail=review_detail(policy),
                capability="code_execution",
            )
            listed = True  # just answered; nothing else needs asking
        elif listed:
            gate = gate_listed_command(ctx, "code_execution")
        elif is_known:
            gate = await gate_command(
                ctx,
                needs_approval=policy.verdict == Verdict.NEEDS_APPROVAL,
                summary=command,
                detail=review_detail(policy),
                # Only a command the policy flags is destructive. This said so
                # for every test run, so the review dialog introduced
                # `python -m pytest` as a destructive command.
                kind=(
                    "destructive_command"
                    if policy.verdict == Verdict.NEEDS_APPROVAL
                    else "command"
                ),
                capability="code_execution",
                allow_prefix=await asyncio.to_thread(
                    suggest_allow_prefix, command, workspace=workspace
                ),
            )
        else:
            gate = await gate_unrecognized_command(
                ctx,
                command=command,
                kind=(
                    "destructive_command"
                    if policy.verdict == Verdict.NEEDS_APPROVAL
                    else "unknown_test_command"
                ),
                detail=(
                    "Unrecognized test command; this will "
                    "execute as arbitrary shell code. "
                    f"Policy classification: {policy.reason}."
                ),
                capability="code_execution",
            )
        if gate is not None:
            return gate
        # "Always allow" just answered every question about this command.
        if await on_list():
            listed = True
        if not listed:
            for capability in await asyncio.to_thread(command_capabilities, command):
                capability_gate = await gate_command(
                    ctx,
                    needs_approval=False,
                    summary=command,
                    detail=(
                        f"This test command requires the '{capability}' capability."
                    ),
                    kind=capability,
                    capability=capability,
                )
                if capability_gate is not None:
                    return capability_gate

        # Only a command that may need the network asks about it (run_command).
        network = not listed and await asyncio.to_thread(
            command_requests_network, command
        )
        if network:
            network_gate = await gate_network(ctx, command=command)
            if network_gate is not None:
                return network_gate

        timeout_s = _int(args.get("timeout_s"), DEFAULT_TIMEOUT_S)
        result = await execute_command(
            ctx, command, timeout_s=timeout_s, network=network
        )

        body = "\n".join(p for p in (result.stdout, result.stderr) if p).strip()
        if result.timed_out:
            return ToolResult.failure(f"tests timed out after {timeout_s}s\n{body}")
        header = f"tests exited with code {result.exit_code}"
        if detected or command != raw:
            header += f" (ran {command})"
        text = f"{header}\n{body}" if body else f"{header}\n(no output)"
        return (
            ToolResult.success(text)
            if result.ok
            else ToolResult.reported(text, result.exit_code)
        )


def _int(value: Any, fallback: int) -> int:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return fallback
    try:
        return max(1, min(int(value), 1_800))
    except (ValueError, OverflowError):
        return fallback


#: Python by its name, or as the project's own environment has it.
_PYTHON = r"(?:(?:\./)?\.?venv[\\/](?:scripts|bin)[\\/])?python(?:\.exe)?"
_TEST_COMMANDS = (
    rf"^(?:{_PYTHON}\s+-m\s+)?pytest(?:\s|$)",
    rf"^{_PYTHON}\s+run_tests\.py(?:\s|$)",
    r"^(?:npm|pnpm|yarn)\s+(?:run\s+)?test(?:\s|$)",
    r"^npx\s+(?:--no(?:-install)?\s+)?(?:jest|vitest)(?:\s|$)",
    r"^go\s+test(?:\s|$)",
    r"^cargo\s+test(?:\s|$)",
    r"^make\s+test(?:\s|$)",
)


def looks_like_test_command(command: str) -> bool:
    """A known test runner and nothing else: no shell operator chains another
    command onto it. The loop also reads such a run_command as a check (B-207)."""

    if re.search(r"(?:&&|\|\||[;&|<>`]|\$\(|\r|\n)", command):
        return False
    return any(re.search(pattern, command, re.IGNORECASE) for pattern in _TEST_COMMANDS)
