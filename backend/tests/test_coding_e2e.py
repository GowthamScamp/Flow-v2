"""
Phase 4 exit criterion: coding mode end-to-end. The agent (scripted, so it runs
with no API key) explores the bundled sample repo, fixes its bug with an exact-
string edit, runs the repo's own tests to verify, and reports. We assert the file
was actually corrected AND that the previously-failing test suite now passes when
run for real in the sandbox.

Forced to the local sandbox so it never spawns Docker; the sample's test runner
is dependency-free (bare ``python run_tests.py``).
"""

from __future__ import annotations

import pytest

from app.agent.factory import build_coding_loop
from app.llm.mock_client import MockLLMClient
from app.llm.scenarios import (
    fix_bank_overdraft_scenario,
    fix_bank_with_failed_edit_then_recovery,
)
from app.sandbox.local_sandbox import LocalSandbox
from app.samples.fixture import materialize_sample
from app.tools.base import ApprovalDecision, ApprovalMode, ApprovalRequest


@pytest.fixture(autouse=True)
def _force_local(monkeypatch):
    monkeypatch.setenv("SANDBOX", "local")


async def _auto_yes(_req: ApprovalRequest) -> ApprovalDecision:
    return ApprovalDecision.approve()


@pytest.mark.asyncio
async def test_agent_fixes_sample_repo_and_tests_pass(tmp_path):
    ws = materialize_sample(tmp_path)

    # Sanity: the bug is real — the suite fails before the agent touches it.
    before = await LocalSandbox(ws).run("python run_tests.py", timeout_s=60)
    assert before.exit_code != 0, "sample repo should start with a failing test"

    loop = build_coding_loop(
        workspace_dir=str(ws),
        llm=MockLLMClient(fix_bank_overdraft_scenario()),
        approval_mode=ApprovalMode.AUTO,
        approve=_auto_yes,
    )

    events = [
        e
        async for e in loop.run_turn("Fix the overdraft bug and verify with the tests.")
    ]

    # The agent edited the file and ran the tests within the turn.
    tool_names = [e.name for e in events if e.type == "tool_call"]
    assert "edit_file" in tool_names
    assert "run_tests" in tool_names

    # The run_tests observation the agent saw was a pass.
    test_results = [
        e for e in events if e.type == "tool_result" and e.name == "run_tests"
    ]
    assert test_results and test_results[0].ok, (
        "run_tests should report success after the fix"
    )

    # The fix is really in the file...
    fixed = (ws / "bank.py").read_text()
    assert "InsufficientFunds" in fixed and "amount > self.balance" in fixed

    # ...and the suite genuinely passes now when run independently.
    after = await LocalSandbox(ws).run("python run_tests.py", timeout_s=60)
    assert after.exit_code == 0, (
        f"tests should pass after the fix; got:\n{after.stdout}\n{after.stderr}"
    )

    # And the loop ended cleanly with a report.
    assert events[-1].type == "turn_end"
    assert (loop.history[-1].content or "").strip()


@pytest.mark.asyncio
async def test_agent_recovers_from_a_mis_quoted_edit(tmp_path):
    """A first edit whose old_string doesn't match returns an error; the agent
    retries and still lands the fix. Proves errors are recoverable observations."""
    ws = materialize_sample(tmp_path)
    loop = build_coding_loop(
        workspace_dir=str(ws),
        llm=MockLLMClient(fix_bank_with_failed_edit_then_recovery()),
        approval_mode=ApprovalMode.AUTO,
        approve=_auto_yes,
    )
    events = [e async for e in loop.run_turn("Fix the overdraft bug.")]

    edit_results = [
        e for e in events if e.type == "tool_result" and e.name == "edit_file"
    ]
    assert len(edit_results) == 2
    assert not edit_results[0].ok  # first attempt failed (mis-quoted)
    assert edit_results[1].ok  # recovery succeeded

    after = await LocalSandbox(ws).run("python run_tests.py", timeout_s=60)
    assert after.exit_code == 0
    assert events[-1].type == "turn_end"


@pytest.mark.asyncio
async def test_read_only_mode_blocks_the_fix(tmp_path):
    """In read-only mode the same scenario cannot edit — the gate refuses."""
    ws = materialize_sample(tmp_path)
    loop = build_coding_loop(
        workspace_dir=str(ws),
        llm=MockLLMClient(fix_bank_overdraft_scenario()),
        approval_mode=ApprovalMode.READ_ONLY,
        approve=_auto_yes,
    )
    events = [e async for e in loop.run_turn("Fix it.")]
    edit_results = [
        e for e in events if e.type == "tool_result" and e.name == "edit_file"
    ]
    assert edit_results and not edit_results[0].ok
    assert "read-only" in edit_results[0].summary
    # File untouched.
    assert (
        "InsufficientFunds" not in (ws / "bank.py").read_text().split("def withdraw")[1]
    )
