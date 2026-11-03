"""Ask, Plan, Edit and Auto: what each may do, and what it is told.

Stored values stay valid, so a conversation from before Ask existed keeps its mode.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from app.agent.factory import apply_reading_mode, build_coding_loop
from app.llm.mock_client import MockLLMClient
from app.sandbox.local_sandbox import LocalSandbox
from app.settings.models import (
    PermissionCapability,
    WorkspacePermissionMode,
    permission_preset,
)
from app.tools.base import ApprovalMode


def _loop(tmp_path: Path):
    return build_coding_loop(
        workspace_dir=tmp_path,
        llm=MockLLMClient(),
        sandbox=LocalSandbox(tmp_path),
        approval_mode=ApprovalMode.READ_ONLY,
    )


def _tool_names(loop) -> set[str]:
    return {schema["name"] for schema in loop._tools.schemas()}


def _prompt(loop) -> str:
    return str(loop.history[0].content)


@pytest.mark.parametrize(
    "mode",
    [WorkspacePermissionMode.ASK_ONLY, WorkspacePermissionMode.STRICT],
)
def test_ask_and_plan_change_nothing_and_run_nothing(
    mode: WorkspacePermissionMode,
) -> None:
    policy = permission_preset(mode)
    for capability in (
        PermissionCapability.FILESYSTEM_WRITE,
        PermissionCapability.FILESYSTEM_DELETE,
        PermissionCapability.SHELL_COMMANDS,
        PermissionCapability.CODE_EXECUTION,
        PermissionCapability.PACKAGE_INSTALLATION,
        PermissionCapability.GIT_WRITE,
        PermissionCapability.GIT_REMOTE,
    ):
        assert policy[capability].value == "deny", capability
    assert policy[PermissionCapability.FILESYSTEM_READ].value == "allow"
    assert policy[PermissionCapability.GIT_READ].value == "allow"


def test_every_stored_mode_still_loads() -> None:
    for value in ("ask_only", "strict", "supervised", "auto_edit", "full"):
        assert WorkspacePermissionMode(value).value == value


def test_edit_stays_the_default_shape() -> None:
    edit = permission_preset(WorkspacePermissionMode.SUPERVISED)
    assert edit[PermissionCapability.FILESYSTEM_WRITE].value == "ask"
    assert edit[PermissionCapability.SHELL_COMMANDS].value == "ask"


def test_ask_offers_only_what_it_allows(tmp_path: Path) -> None:
    loop = _loop(tmp_path)
    apply_reading_mode(loop, "ask_only")
    names = _tool_names(loop)
    assert {"read_file", "list_dir", "glob", "grep"} <= names
    assert not names & {"write_file", "edit_file", "run_command", "run_tests"}
    assert "Ask mode" in _prompt(loop)


def test_plan_offers_only_what_it_allows_and_asks_for_a_plan(tmp_path: Path) -> None:
    loop = _loop(tmp_path)
    apply_reading_mode(loop, "strict")
    names = _tool_names(loop)
    assert "read_file" in names
    assert "plan" in names
    assert "write_file" not in names
    assert "Plan mode" in _prompt(loop)
    assert "approves the plan" in _prompt(loop)


@pytest.mark.parametrize("mode", ["supervised", "auto_edit", "full", None])
def test_other_modes_keep_their_tools_and_prompt(
    tmp_path: Path, mode: str | None
) -> None:
    loop = _loop(tmp_path)
    before = _prompt(loop)
    apply_reading_mode(loop, mode)
    assert "write_file" in _tool_names(loop)
    assert "run_tests" in _tool_names(loop)
    assert _prompt(loop) == before


@pytest.mark.asyncio
async def test_a_removed_tool_is_refused_if_called_anyway(tmp_path: Path) -> None:
    loop = _loop(tmp_path)
    apply_reading_mode(loop, "ask_only")
    result = await loop._tools.dispatch(
        "write_file", '{"file_path": "a.txt", "content": "x"}'
    )
    assert not result.ok
    assert "unknown tool" in (result.error or "")
    assert not (tmp_path / "a.txt").exists()
