"""
Shared approval-gate helpers used by the mutating/executing tools. Centralizes the
approval-mode logic so write_file, edit_file, run_command, and run_tests all apply
the same rule.

A gate returns one of:
* ``None``  — the action may proceed as-is.
* a ``ToolResult.failure(...)`` — the action is refused; the message goes back to
  the model as an observation.
* (for writes) a ``str`` — approved, but the user *edited* the content; write this
  instead. Only ``gate_write`` can return this.
"""

from __future__ import annotations

from ..base import (
    ApprovalMode,
    ApprovalRequest,
    ToolContext,
    ToolResult,
)


def _denied(ctx: ToolContext, action: str, capability: str) -> ToolResult:
    """A refusal naming the capability the workspace denies (B-077).

    Every gate used to blame "read-only mode", which a workspace in Full auto
    with one capability turned off is not.
    """

    ctx.current_decision = "denied"
    return ToolResult.failure(
        f"{action} refused: the '{capability}' capability is denied for this workspace."
    )


def _read_only(ctx: ToolContext, message: str) -> ToolResult:
    ctx.current_decision = "denied"
    return ToolResult.failure(message)


async def gate_secret_read(ctx: ToolContext, rel: str) -> ToolResult | None:
    """Ask before a file that may hold secrets goes to the model, in every mode."""

    decision = await ctx.approve(
        ApprovalRequest(
            kind="secret_read",
            summary=f"Read {rel}, which may hold secrets",
            tool_call_id=ctx.current_tool_call_id,
        )
    )
    if decision.approved:
        return None
    return ToolResult.failure(
        f"{rel} may hold secrets, and the user did not allow reading it. Work "
        "without it, or ask the user for what you need from it."
    )


async def gate_write(
    ctx: ToolContext,
    summary: str,
    detail: str = "",
    *,
    proposed_content: str | None = None,
    original_content: str | None = None,
    protected_reason: str | None = None,
) -> ToolResult | str | None:
    """Gate a file write/edit.

    * read-only mode -> refused.
    * auto/full with ``confirm_writes`` off -> proceeds silently (headless/scripted).
    * auto with ``confirm_writes`` on -> the user is shown the diff and must approve;
      rejecting refuses the write, and choosing "Edit" returns the edited content
      (a ``str``) for the tool to write instead.
    * ``protected_reason`` (sandbox/protected.py) -> the user is asked in every mode
      that can write, and the request says why.
    """
    capability_decision = ctx.permission("filesystem_write")
    if capability_decision == "deny":
        return _denied(ctx, "write", "filesystem_write")
    if capability_decision is None and ctx.approval_mode == ApprovalMode.READ_ONLY:
        return _read_only(
            ctx,
            "write refused: the agent is in read-only mode. Switch to auto/full to "
            "allow edits.",
        )

    # Only interactive review (confirm_writes) gates a write; otherwise permit it so
    # demos/tests and `full` mode aren't blocked by the default deny-all callback.
    if (
        protected_reason is not None
        or capability_decision == "ask"
        or (
            capability_decision is None
            and ctx.approval_mode == ApprovalMode.AUTO
            and ctx.confirm_writes
        )
    ):
        decision = await ctx.approve(
            ApprovalRequest(
                kind="write" if protected_reason is None else "protected_write",
                summary=(
                    summary
                    if protected_reason is None
                    else f"{summary}: {protected_reason}"
                ),
                detail=detail,
                proposed_content=proposed_content,
                original_content=original_content,
                tool_call_id=ctx.current_tool_call_id,
            )
        )
        if not decision.approved:
            return ToolResult.failure(f"change not approved by the user: {summary}")
        if decision.edited_content is not None:
            return decision.edited_content
    return None


async def gate_command(
    ctx: ToolContext,
    *,
    needs_approval: bool,
    summary: str,
    detail: str = "",
    kind: str = "command",
    capability: str = "shell_commands",
    allow_prefix: str | None = None,
) -> ToolResult | None:
    """Gate a command execution against the approval mode + policy verdict."""
    capability_decision = ctx.permission(capability)
    if capability_decision == "deny":
        return _denied(ctx, "command", capability)
    if capability_decision is None and ctx.approval_mode == ApprovalMode.READ_ONLY:
        return _read_only(
            ctx,
            "command refused: the agent is in read-only mode, which cannot execute "
            "commands.",
        )
    if capability_decision == "allow":
        return None
    if capability_decision is None and ctx.approval_mode == ApprovalMode.FULL:
        return None  # everything runs (still denylist-blocked upstream)

    # AUTO: destructive commands require explicit confirmation.
    if capability_decision == "ask" or needs_approval:
        decision = await ctx.approve(
            ApprovalRequest(
                kind=kind,
                summary=summary,
                detail=detail,
                tool_call_id=ctx.current_tool_call_id,
                allow_prefix=allow_prefix if ctx.remember_command else None,
            )
        )
        if not decision.approved:
            return ToolResult.failure(f"command not approved by the user: {summary}")
    return None


def gate_listed_command(ctx: ToolContext, capability: str) -> ToolResult | None:
    """A listed command runs without a question, where commands may run at all."""

    decision = ctx.permission(capability)
    if decision == "deny":
        return _denied(ctx, "command", capability)
    if decision is None and ctx.approval_mode == ApprovalMode.READ_ONLY:
        return _read_only(
            ctx,
            "command refused: the agent is in read-only mode, which cannot execute "
            "commands.",
        )
    return None


async def gate_network(ctx: ToolContext, *, command: str) -> ToolResult | None:
    """Require a separate one-shot decision for network egress.

    Network permission applies even in full mode: autonomy over a trusted
    workspace is not implicit permission to transmit its data externally.
    """
    capability_decision = ctx.permission("external_apis")
    if capability_decision == "deny":
        return _denied(ctx, "network command", "external_apis")
    if capability_decision is None and ctx.approval_mode == ApprovalMode.READ_ONLY:
        return _read_only(
            ctx, "network command refused: read-only mode cannot execute commands."
        )
    if capability_decision == "allow":
        return None
    decision = await ctx.approve(
        ApprovalRequest(
            kind="network",
            summary=f"Allow network access for: {command}",
            # Says why this is a second question about the same command: the
            # dialog used to follow the command's own approval with no reason
            # given, which read as the app asking twice by mistake.
            detail=(
                "Commands here are not network-isolated, so reaching the network is "
                "a separate decision. With it, this command could send workspace "
                "data out or download code. This applies to this command only."
            ),
            tool_call_id=ctx.current_tool_call_id,
        )
    )
    if not decision.approved:
        return ToolResult.failure(f"network access not approved by the user: {command}")
    return None


async def gate_unrecognized_command(
    ctx: ToolContext,
    *,
    command: str,
    kind: str = "unknown_test_command",
    detail: str,
    capability: str = "code_execution",
) -> ToolResult | None:
    """Always confirm opaque/unrecognized shell input, including in full mode."""
    capability_decision = ctx.permission(capability)
    if capability_decision == "deny":
        return _denied(ctx, "command", capability)
    if capability_decision is None and ctx.approval_mode == ApprovalMode.READ_ONLY:
        return _read_only(
            ctx,
            "command refused: the agent is in read-only mode, which cannot execute "
            "commands.",
        )
    decision = await ctx.approve(
        ApprovalRequest(
            kind=kind,
            summary=command,
            detail=detail,
            tool_call_id=ctx.current_tool_call_id,
        )
    )
    if not decision.approved:
        return ToolResult.failure(f"command not approved by the user: {command}")
    return None
