"""
run_tests — run the project's test command in the sandbox. It's a thin, safe
convenience over run_command: it only runs a test runner (not arbitrary shell),
so it never needs destructive-command approval, and it makes "verify with tests"
a first-class step for the coding mode's explore→plan→verify discipline.
"""

from __future__ import annotations

from typing import Any, ClassVar

from ..base import Tool, ToolContext, ToolResult
from .execution import execute_command
from .gate import gate_command, gate_network, gate_unrecognized_command
from .policy import (
    Verdict,
    command_capabilities,
    command_requests_network,
    evaluate_command,
    review_detail,
)

DEFAULT_TIMEOUT_S = 300

# Recognized runners the model may name; anything else must go via run_command.
_KNOWN = {
    "pytest": "pytest -q",
    "python": "pytest -q",
    "npm": "npm test",
    "node": "npm test",
    "jest": "npx jest",
    "vitest": "npx vitest run",
    "go": "go test ./...",
    "cargo": "cargo test",
}


class RunTestsTool(Tool):
    name = "run_tests"
    description = (
        "Run the project's tests in the sandbox and return the results. Give the "
        "runner (pytest, npm, jest, vitest, go, cargo) or a full test command."
    )
    requires_approval = True
    parameters: ClassVar[dict[str, object]] = {
        "type": "object",
        "properties": {
            "command": {
                "type": "string",
                "minLength": 1,
                "maxLength": 32_768,
                "description": (
                    "A test runner name (e.g. 'pytest') or a full test command."
                ),
            },
            "timeout_s": {
                "type": "integer",
                "minimum": 1,
                "maximum": 1_800,
                "description": f"Max seconds (default {DEFAULT_TIMEOUT_S}).",
            },
        },
        "required": ["command"],
    }

    async def execute(self, args: dict[str, Any], ctx: ToolContext) -> ToolResult:
        if ctx.sandbox is None:
            return ToolResult.failure("no sandbox is configured for this run.")
        raw = str(args["command"]).strip()
        command = _KNOWN.get(raw, raw)
        if not command:
            return ToolResult.failure("no test command given.")

        policy = evaluate_command(command)
        if policy.verdict == Verdict.DENY:
            ctx.current_decision = "denied"
            return ToolResult.failure(
                f"test command refused by policy — {policy.reason}."
            )

        is_known = raw in _KNOWN or _looks_like_known_test_command(command)
        if is_known:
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
        for capability in command_capabilities(command):
            capability_gate = await gate_command(
                ctx,
                needs_approval=False,
                summary=command,
                detail=f"This test command requires the '{capability}' capability.",
                kind=capability,
                capability=capability,
            )
            if capability_gate is not None:
                return capability_gate

        network = not bool(
            getattr(ctx.sandbox, "network_isolated", False)
        ) or command_requests_network(command)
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
        text = f"{header}\n{body}" if body else f"{header}\n(no output)"
        return ToolResult.success(text) if result.ok else ToolResult.failure(text)


def _int(value: Any, fallback: int) -> int:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return fallback
    try:
        return max(1, min(int(value), 1_800))
    except (ValueError, OverflowError):
        return fallback


_TEST_COMMANDS = (
    r"^(?:python(?:\.exe)?\s+-m\s+)?pytest(?:\s|$)",
    r"^python(?:\.exe)?\s+run_tests\.py(?:\s|$)",
    r"^(?:npm|pnpm|yarn)\s+(?:run\s+)?test(?:\s|$)",
    r"^npx\s+(?:jest|vitest)(?:\s|$)",
    r"^go\s+test(?:\s|$)",
    r"^cargo\s+test(?:\s|$)",
)


def _looks_like_known_test_command(command: str) -> bool:
    import re

    if re.search(r"(?:&&|\|\||[;&|<>`]|\$\(|\r|\n)", command):
        return False
    return any(re.search(pattern, command, re.IGNORECASE) for pattern in _TEST_COMMANDS)
