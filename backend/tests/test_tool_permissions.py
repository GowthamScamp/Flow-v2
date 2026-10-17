"""Every agent tool can be set to allow, ask or deny on its own (task 2.7).

The per-tool setting sits on top of the capability policy: it can make a tool
stricter or let it skip a capability's question, but never revive a capability
the workspace denies. Each call records how it was decided and how long it took.
"""

from __future__ import annotations

import asyncio
from pathlib import Path
from typing import Any, ClassVar

import pytest

from app.sandbox.local_sandbox import LocalSandbox
from app.settings import WorkspacePermissionMode, permission_preset
from app.tools.base import (
    ApprovalDecision,
    ApprovalMode,
    ApprovalRequest,
    Tool,
    ToolContext,
    ToolResult,
)
from app.tools.code.run_command import RunCommandTool
from app.tools.code.write_file import WriteFileTool
from app.tools.registry import ToolRegistry


class _Spy(Tool):
    """A tool that only counts how often it actually ran."""

    description = "test tool"
    parameters: ClassVar[dict[str, object]] = {"type": "object", "properties": {}}

    def __init__(self, name: str, aliases: tuple[str, ...] = ()) -> None:
        self.name = name
        self.aliases = aliases
        self.runs = 0

    async def execute(self, args: dict[str, Any], ctx: ToolContext) -> ToolResult:
        self.runs += 1
        return ToolResult.success("ran")


class _Command(_Spy):
    """Stands in for run_command: its own gate asks before it runs."""

    parameters: ClassVar[dict[str, object]] = {
        "type": "object",
        "properties": {"command": {"type": "string"}},
        "required": ["command"],
    }

    async def execute(self, args: dict[str, Any], ctx: ToolContext) -> ToolResult:
        answer = await ctx.approve(
            ApprovalRequest(kind="command", summary=f"Run {args['command']}")
        )
        if not answer.approved:
            return ToolResult.failure("command not approved")
        return await super().execute(args, ctx)


class _Approver:
    def __init__(self, *answers: ApprovalDecision) -> None:
        self.answers = list(answers)
        self.requests: list[ApprovalRequest] = []

    async def __call__(self, request: ApprovalRequest) -> ApprovalDecision:
        self.requests.append(request)
        return self.answers.pop(0)


def _registry(
    tool: Tool,
    *,
    tool_permissions: dict[str, str],
    policy: dict[str, str] | None = None,
    approver: _Approver | None = None,
    workspace: Path | None = None,
    session_id: str | None = "s1",
) -> ToolRegistry:
    ctx = ToolContext(
        workspace_dir=str(workspace) if workspace else None,
        permission_policy=policy,
    )
    if approver is not None:
        ctx.approve = approver
    registry = ToolRegistry(ctx)
    registry.register(tool)
    registry.configure_runtime(session_id=session_id, tool_permissions=tool_permissions)
    return registry


@pytest.mark.asyncio
async def test_a_tool_set_to_deny_is_never_run() -> None:
    spy = _Spy("list_dir")
    approver = _Approver()
    registry = _registry(
        spy,
        tool_permissions={"list_dir": "deny"},
        policy={"filesystem_read": "allow"},
        approver=approver,
    )

    result = await registry.dispatch("list_dir", "{}")

    assert not result.ok and spy.runs == 0 and not approver.requests
    assert result.decision == "denied" and result.decided_by == "policy"
    assert result.error is not None and "set to Deny" in result.error


@pytest.mark.asyncio
async def test_allowing_a_tool_never_revives_a_denied_capability() -> None:
    spy = _Spy("list_dir")
    registry = _registry(
        spy,
        tool_permissions={"list_dir": "allow"},
        policy={"filesystem_read": "deny"},
    )

    result = await registry.dispatch("list_dir", "{}")

    assert not result.ok and spy.runs == 0 and result.decision == "denied"
    assert result.error is not None and "'filesystem_read' capability" in result.error


@pytest.mark.asyncio
async def test_allowing_a_tool_skips_its_capabilitys_question() -> None:
    spy = _Spy("list_dir")
    approver = _Approver()
    registry = _registry(
        spy,
        tool_permissions={"list_dir": "allow"},
        policy={"filesystem_read": "ask"},
        approver=approver,
    )

    result = await registry.dispatch("list_dir", "{}")

    assert result.ok and spy.runs == 1 and not approver.requests
    assert (result.decision, result.decided_by) == ("policy_allow", "policy")


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("answer", "ran", "decision"),
    [
        (ApprovalDecision.approve(), True, "approved"),
        (ApprovalDecision.reject(), False, "rejected"),
    ],
)
async def test_a_tool_set_to_ask_runs_only_once_approved(
    answer: ApprovalDecision, ran: bool, decision: str
) -> None:
    spy = _Spy("list_dir")
    approver = _Approver(answer)
    registry = _registry(
        spy,
        tool_permissions={"list_dir": "ask"},
        policy={"filesystem_read": "allow"},
        approver=approver,
    )

    result = await registry.dispatch("list_dir", "{}", tool_call_id="call-1")

    assert result.ok is ran and spy.runs == int(ran)
    assert (result.decision, result.decided_by) == (decision, "user")
    [request] = approver.requests
    assert request.tool_name == "list_dir" and request.tool_call_id == "call-1"
    assert result.duration_ms >= 0


@pytest.mark.asyncio
async def test_an_unanswered_question_times_out_without_running_the_tool() -> None:
    spy = _Spy("list_dir")
    registry = _registry(spy, tool_permissions={"list_dir": "ask"})

    async def never_answers(_request: ApprovalRequest) -> ApprovalDecision:
        await asyncio.Event().wait()
        raise AssertionError("unreachable")

    registry.context.approve = never_answers
    registry.configure_runtime(
        session_id="s1",
        tool_permissions={"list_dir": "ask"},
        approval_timeout_seconds=0.05,
    )

    result = await registry.dispatch("list_dir", "{}")

    assert not result.ok and spy.runs == 0
    assert (result.decision, result.decided_by) == ("timed_out", "timeout")
    assert result.error is not None and "timed out" in result.error


@pytest.mark.asyncio
async def test_a_tool_with_no_capability_is_denied_and_asked_about_plainly() -> None:
    spy = _Spy("note")
    approver = _Approver(ApprovalDecision.reject())
    denied = _registry(spy, tool_permissions={"note": "deny"})
    asked = _registry(spy, tool_permissions={"note": "ask"}, approver=approver)

    refusal = await denied.dispatch("note", "{}")
    rejection = await asked.dispatch("note", "{}")

    assert spy.runs == 0
    texts = [refusal.error, rejection.error, approver.requests[0].detail]
    assert all(text and "None" not in text for text in texts), texts
    assert "Settings" in approver.requests[0].detail


@pytest.mark.asyncio
async def test_a_permission_saved_under_a_former_name_still_applies() -> None:
    spy = _Spy("grep", aliases=("search_code",))
    registry = _registry(spy, tool_permissions={"search_code": "deny"})

    by_new_name = await registry.dispatch("grep", "{}")
    by_old_name = await registry.dispatch("search_code", "{}")

    assert spy.runs == 0
    assert by_new_name.decision == by_old_name.decision == "denied"


@pytest.mark.asyncio
async def test_allow_for_this_session_covers_only_the_same_command() -> None:
    command = _Command("run_command")
    approver = _Approver(
        ApprovalDecision(approved=True, remember_session=True),
        ApprovalDecision.approve(),
    )
    registry = _registry(command, tool_permissions={}, approver=approver)
    tests = '{"command": "pytest -q"}'

    first = await registry.dispatch("run_command", tests)
    again = await registry.dispatch("run_command", tests)
    other = await registry.dispatch("run_command", '{"command": "pytest -x"}')

    assert command.runs == 3
    assert len(approver.requests) == 2  # the repeat was not asked again
    assert (first.decision, first.decided_by) == ("approved", "user")
    assert (again.decision, again.decided_by) == ("approved_session", "session")
    assert other.decision == "approved"


@pytest.mark.asyncio
async def test_a_remembered_approval_ends_when_the_permissions_change() -> None:
    command = _Command("run_command")
    approver = _Approver(
        ApprovalDecision(approved=True, remember_session=True),
        ApprovalDecision.approve(),
    )
    registry = _registry(command, tool_permissions={}, approver=approver)
    tests = '{"command": "pytest -q"}'

    await registry.dispatch("run_command", tests)
    registry.configure_runtime(session_id="s1", tool_permissions={"grep": "ask"})
    await registry.dispatch("run_command", tests)

    assert len(approver.requests) == 2


@pytest.mark.asyncio
async def test_nothing_is_remembered_without_a_session() -> None:
    command = _Command("run_command")
    approver = _Approver(
        ApprovalDecision(approved=True, remember_session=True),
        ApprovalDecision.approve(),
    )
    registry = _registry(
        command, tool_permissions={}, approver=approver, session_id=None
    )

    await registry.dispatch("run_command", '{"command": "ls"}')
    await registry.dispatch("run_command", '{"command": "ls"}')

    assert len(approver.requests) == 2


@pytest.mark.asyncio
@pytest.mark.parametrize("override", ["ask", "deny"])
async def test_a_write_tool_set_stricter_than_its_capability_is_held_back(
    tmp_path: Path, override: str
) -> None:
    approver = _Approver(ApprovalDecision.reject())
    registry = _registry(
        WriteFileTool(),
        tool_permissions={"write_file": override},
        policy={"filesystem_write": "allow"},
        approver=approver,
        workspace=tmp_path,
    )

    result = await registry.dispatch(
        "write_file", '{"file_path": "a.txt", "content": "x"}'
    )

    assert not result.ok and not (tmp_path / "a.txt").exists()
    assert len(approver.requests) == (1 if override == "ask" else 0)
    assert result.decision == ("rejected" if override == "ask" else "denied")


# -- the real command and write gates (B-077) ------------------------------------


def _full_auto(**overrides: str) -> dict[str, str]:
    policy = {
        capability.value: decision.value
        for capability, decision in permission_preset(
            WorkspacePermissionMode.FULL
        ).items()
    }
    policy.update(overrides)
    return policy


def _gated(
    tmp_path: Path,
    tool: Tool,
    *,
    mode: ApprovalMode,
    policy: dict[str, str] | None,
) -> ToolRegistry:
    registry = ToolRegistry(
        ToolContext(
            workspace_dir=str(tmp_path),
            sandbox=LocalSandbox(tmp_path),
            approval_mode=mode,
            permission_policy=policy,
        )
    )
    registry.register(tool)
    return registry


async def test_a_denied_secondary_capability_is_named_not_called_read_only(
    tmp_path: Path,
) -> None:
    # Full auto with package installs denied refused `pip install` with "the
    # agent is in read-only mode", which it was not.
    registry = _gated(
        tmp_path,
        RunCommandTool(),
        mode=ApprovalMode.FULL,
        policy=_full_auto(package_installation="deny"),
    )

    result = await registry.dispatch("run_command", '{"command": "pip install x"}')

    assert not result.ok and result.error is not None
    assert "'package_installation' capability is denied" in result.error
    assert "read-only" not in result.error
    assert result.decision == "denied"


async def test_denied_network_access_says_which_capability(tmp_path: Path) -> None:
    registry = _gated(
        tmp_path,
        RunCommandTool(),
        mode=ApprovalMode.FULL,
        policy=_full_auto(external_apis="deny"),
    )

    result = await registry.dispatch(
        "run_command", '{"command": "curl https://example.com"}'
    )

    assert not result.ok and result.error is not None
    assert "'external_apis' capability is denied" in result.error
    assert "read-only" not in result.error
    assert result.decision == "denied"


async def test_read_only_mode_records_its_refusals_as_denied(tmp_path: Path) -> None:
    command = _gated(
        tmp_path, RunCommandTool(), mode=ApprovalMode.READ_ONLY, policy=None
    )
    write = _gated(tmp_path, WriteFileTool(), mode=ApprovalMode.READ_ONLY, policy=None)

    ran = await command.dispatch("run_command", '{"command": "echo hi"}')
    wrote = await write.dispatch("write_file", '{"file_path": "a.txt", "content": "x"}')

    assert not ran.ok and "read-only mode" in (ran.error or "")
    assert not wrote.ok and "read-only mode" in (wrote.error or "")
    assert ran.decision == wrote.decision == "denied"
    assert not (tmp_path / "a.txt").exists()
