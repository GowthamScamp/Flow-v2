"""
Command execution: the local sandbox fallback plus run_command / run_tests with
the policy + approval gate. Forced to the local sandbox so tests never spawn
Docker containers.
"""

from __future__ import annotations

import pytest

from app.sandbox.local_sandbox import LocalSandbox
from app.tools.base import ApprovalDecision, ApprovalMode, ApprovalRequest, ToolContext
from app.tools.code.run_command import RunCommandTool
from app.tools.code.run_tests import RunTestsTool


@pytest.fixture(autouse=True)
def _force_local(monkeypatch):
    monkeypatch.setenv("SANDBOX", "local")


def _ctx(tmp_path, mode=ApprovalMode.AUTO, approve=None):
    async def _auto_yes(_req: ApprovalRequest) -> ApprovalDecision:
        return ApprovalDecision.approve()

    return ToolContext(
        workspace_dir=str(tmp_path),
        sandbox=LocalSandbox(tmp_path),
        approval_mode=mode,
        approve=approve or _auto_yes,
    )


@pytest.mark.asyncio
async def test_local_sandbox_runs_and_captures_output(tmp_path):
    box = LocalSandbox(tmp_path)
    result = await box.run("echo hello-sandbox", timeout_s=15)
    assert result.exit_code == 0
    assert "hello-sandbox" in result.stdout


@pytest.mark.asyncio
async def test_run_command_ordinary(tmp_path):
    r = await RunCommandTool().execute({"command": "echo ordinary-ok"}, _ctx(tmp_path))
    assert r.ok and "ordinary-ok" in r.output


@pytest.mark.asyncio
async def test_run_command_denied_by_policy(tmp_path):
    r = await RunCommandTool().execute({"command": "rm -rf /"}, _ctx(tmp_path))
    assert not r.ok and "refused by policy" in r.error


@pytest.mark.asyncio
async def test_destructive_command_needs_approval_and_can_be_refused(tmp_path):
    async def _deny(_req):
        return ApprovalDecision.reject()

    r = await RunCommandTool().execute(
        {"command": "rm somefile"}, _ctx(tmp_path, approve=_deny)
    )
    assert not r.ok and "not approved" in r.error


@pytest.mark.asyncio
async def test_destructive_command_runs_when_approved(tmp_path):
    (tmp_path / "victim.txt").write_text("x")
    seen: list[str] = []

    async def _yes(req):
        seen.append(req.kind)
        return ApprovalDecision.approve()

    r = await RunCommandTool().execute(
        {"command": "rm victim.txt"}, _ctx(tmp_path, approve=_yes)
    )
    assert r.ok
    assert seen == ["destructive_command"]
    assert not (tmp_path / "victim.txt").exists()


@pytest.mark.asyncio
async def test_read_only_mode_blocks_commands(tmp_path):
    r = await RunCommandTool().execute(
        {"command": "echo hi"}, _ctx(tmp_path, mode=ApprovalMode.READ_ONLY)
    )
    assert not r.ok and "read-only" in r.error


@pytest.mark.asyncio
async def test_run_tests_reports_pass_and_fail(tmp_path):
    # A trivially passing "test command" and a failing one, exercised via the
    # shell rather than a real runner, to stay language-agnostic and fast.
    ctx = _ctx(tmp_path)
    ok = await RunTestsTool().execute({"command": "exit 0"}, ctx)
    assert ok.ok and "code 0" in ok.output
    bad = await RunTestsTool().execute({"command": "exit 1"}, ctx)
    assert not bad.ok and "code 1" in bad.error


@pytest.mark.asyncio
async def test_a_test_run_is_reviewed_as_a_command_with_its_reasons_in_words(tmp_path):
    # Every recognised test run was presented as a "destructive command", with
    # the policy's internal label -- "ordinary command" -- as its explanation,
    # and the separate network question never said why it was being asked.
    seen: list[ApprovalRequest] = []

    async def _record(req: ApprovalRequest) -> ApprovalDecision:
        seen.append(req)
        return ApprovalDecision.reject()

    ctx = ToolContext(
        workspace_dir=str(tmp_path),
        sandbox=LocalSandbox(tmp_path, allow_host_execution=True),
        approval_mode=ApprovalMode.AUTO,
        approve=_record,
        permission_policy={"code_execution": "ask", "external_apis": "ask"},
    )
    await RunTestsTool().execute({"command": "pytest"}, ctx)

    assert [req.kind for req in seen] == ["command"]
    assert "ordinary command" not in seen[0].detail
    assert "did not flag it" in seen[0].detail


@pytest.mark.asyncio
async def test_the_network_question_says_why_it_is_separate(tmp_path):
    seen: list[ApprovalRequest] = []

    async def _approve(req: ApprovalRequest) -> ApprovalDecision:
        seen.append(req)
        return ApprovalDecision(approved=req.kind != "network")

    ctx = ToolContext(
        workspace_dir=str(tmp_path),
        sandbox=LocalSandbox(tmp_path, allow_host_execution=True),
        approval_mode=ApprovalMode.AUTO,
        approve=_approve,
        permission_policy={"shell_commands": "ask", "external_apis": "ask"},
    )
    await RunCommandTool().execute({"command": "curl https://example.test"}, ctx)

    assert [req.kind for req in seen] == ["command", "network"]
    assert "not network-isolated" in seen[1].detail
