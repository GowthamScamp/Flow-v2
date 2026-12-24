"""
Phase 8 exit criteria (backend half): the review + control layer.

Three things must hold:

* **Stop halts the loop mid-run** — a cancel token tripped during a turn ends it
  at the next safe point, with history left wire-valid so the conversation can
  continue.
* **The plan is published as it changes** — the `plan` tool's checklist reaches
  the UI as `PlanEvent`s that tick from pending -> active -> done.
* **Edits are reviewed as a diff** — with ``confirm_writes`` on, write_file and
  edit_file hand the user a unified diff and honour Approve / Reject / Edit.
"""

from __future__ import annotations

import json

import pytest

from app.agent.cancel import CancelToken
from app.agent.events import ToolCall
from app.agent.factory import build_coding_loop
from app.llm.mock_client import MockLLMClient, MockTurn
from app.sandbox.local_sandbox import LocalSandbox
from app.tools.base import ApprovalDecision, ApprovalMode, ApprovalRequest, ToolContext
from app.tools.code.diff import unified_diff
from app.tools.code.edit_file import EditFileTool
from app.tools.code.write_file import WriteFileTool


@pytest.fixture(autouse=True)
def _force_local(monkeypatch):
    monkeypatch.setenv("SANDBOX", "local")


def _call(cid: str, name: str, **args) -> ToolCall:
    return ToolCall(id=cid, name=name, arguments=json.dumps(args))


async def _auto_yes(_req: ApprovalRequest) -> ApprovalDecision:
    return ApprovalDecision.approve()


def _ctx(tmp_path, *, approve=None, confirm_writes=True) -> ToolContext:
    return ToolContext(
        workspace_dir=str(tmp_path),
        sandbox=LocalSandbox(tmp_path),
        approval_mode=ApprovalMode.AUTO,
        approve=approve or _auto_yes,
        confirm_writes=confirm_writes,
    )


# ---- Stop / cancellation ----------------------------------------------------


@pytest.mark.asyncio
async def test_stop_halts_the_loop_mid_run(tmp_path):
    """A cancel tripped after the first tool round ends the turn at the next safe
    point — before the model is called again — and says so on the wire."""
    (tmp_path / "a.txt").write_text("one\n", encoding="utf-8")

    # A script that would keep calling tools forever if never cancelled.
    turns = [
        MockTurn(tool_calls=[_call(f"c{i}", "read_file", file_path="a.txt")])
        for i in range(10)
    ]
    loop = build_coding_loop(
        workspace_dir=str(tmp_path),
        llm=MockLLMClient(turns),
        approval_mode=ApprovalMode.AUTO,
        approve=_auto_yes,
    )

    cancel = CancelToken()
    events = []
    async for event in loop.run_turn("read it repeatedly", cancel=cancel):
        events.append(event)
        # Trip Stop as soon as the first tool result lands.
        if event.type == "tool_result":
            cancel.cancel()

    assert events[-1].type == "turn_end"
    assert events[-1].stopped is True
    assert any(e.type == "state" and e.state == "stopped" for e in events)
    # It really stopped early rather than running all ten scripted rounds.
    assert sum(1 for e in events if e.type == "tool_call") == 1


@pytest.mark.asyncio
async def test_stop_leaves_history_wire_valid(tmp_path):
    """Every tool message must still directly follow the assistant message that
    requested it — a torn history would 400 on the next real request."""
    (tmp_path / "a.txt").write_text("one\n", encoding="utf-8")
    turns = [
        MockTurn(tool_calls=[_call(f"c{i}", "read_file", file_path="a.txt")])
        for i in range(5)
    ]
    loop = build_coding_loop(
        workspace_dir=str(tmp_path),
        llm=MockLLMClient(turns),
        approve=_auto_yes,
    )

    cancel = CancelToken()
    async for event in loop.run_turn("read it", cancel=cancel):
        if event.type == "tool_result":
            cancel.cancel()

    history = loop.history
    asked = [call.id for message in history for call in message.tool_calls]
    answered = [message.tool_call_id for message in history if message.role == "tool"]
    assert asked == answered == ["c0"], "each call that was made has its answer"
    for i, msg in enumerate(history):
        if msg.role == "tool":
            prev = history[i - 1]
            assert prev.role == "assistant"
            assert any(tc.id == msg.tool_call_id for tc in prev.tool_calls)


@pytest.mark.asyncio
async def test_cancelled_before_start_ends_immediately(tmp_path):
    """A token already tripped stops the turn before any model call."""
    loop = build_coding_loop(
        workspace_dir=str(tmp_path), llm=MockLLMClient(), approve=_auto_yes
    )
    cancel = CancelToken()
    cancel.cancel()

    events = [e async for e in loop.run_turn("hello", cancel=cancel)]
    assert [e.type for e in events] == ["state", "turn_end"]
    assert events[-1].stopped is True


# ---- The live plan checklist ------------------------------------------------


@pytest.mark.asyncio
async def test_plan_tool_publishes_a_ticking_checklist(tmp_path):
    """The model publishes a plan, then updates it; the loop emits a PlanEvent per
    change with the steps ticking pending -> active -> done."""
    (tmp_path / "a.txt").write_text("one\n", encoding="utf-8")
    turns = [
        MockTurn(
            tool_calls=[
                _call(
                    "p1",
                    "plan",
                    steps=[
                        {"text": "Read the file", "status": "active"},
                        {"text": "Report", "status": "pending"},
                    ],
                )
            ]
        ),
        MockTurn(tool_calls=[_call("c1", "read_file", file_path="a.txt")]),
        MockTurn(
            tool_calls=[
                _call(
                    "p2",
                    "plan",
                    steps=[
                        {"text": "Read the file", "status": "done"},
                        {"text": "Report", "status": "active"},
                    ],
                )
            ]
        ),
        MockTurn(text="Done."),
    ]
    loop = build_coding_loop(
        workspace_dir=str(tmp_path), llm=MockLLMClient(turns), approve=_auto_yes
    )

    events = [e async for e in loop.run_turn("do it")]
    plans = [e for e in events if e.type == "plan"]

    assert len(plans) == 2, "one PlanEvent per plan change"
    assert [s.status for s in plans[0].steps] == ["active", "pending"]
    assert [s.status for s in plans[1].steps] == ["done", "active"]
    assert plans[1].steps[0].text == "Read the file"


@pytest.mark.asyncio
async def test_plan_is_not_republished_when_unchanged(tmp_path):
    """A round that doesn't touch the plan emits no PlanEvent."""
    (tmp_path / "a.txt").write_text("one\n", encoding="utf-8")
    turns = [
        MockTurn(tool_calls=[_call("p1", "plan", steps=[{"text": "Only step"}])]),
        MockTurn(tool_calls=[_call("c1", "read_file", file_path="a.txt")]),
        MockTurn(text="Done."),
    ]
    loop = build_coding_loop(
        workspace_dir=str(tmp_path), llm=MockLLMClient(turns), approve=_auto_yes
    )
    events = [e async for e in loop.run_turn("do it")]
    assert sum(1 for e in events if e.type == "plan") == 1


@pytest.mark.asyncio
async def test_plan_rejects_a_bad_status(tmp_path):
    """A malformed plan is a recoverable observation, not a crash. The schema
    validator catches the bad enum before the tool body even runs, and the model
    gets a corrective hint naming the allowed values."""
    turns = [
        MockTurn(
            tool_calls=[
                _call("p1", "plan", steps=[{"text": "x", "status": "nonsense"}])
            ]
        ),
        MockTurn(text="ok"),
    ]
    loop = build_coding_loop(
        workspace_dir=str(tmp_path), llm=MockLLMClient(turns), approve=_auto_yes
    )
    events = [e async for e in loop.run_turn("plan it")]
    result = next(e for e in events if e.type == "tool_result" and e.name == "plan")
    assert result.ok is False
    assert "$.steps[0].status" in result.summary
    assert "'pending', 'active', 'done'" in result.summary
    # No plan was published, so no PlanEvent reached the UI.
    assert not any(e.type == "plan" for e in events)


# ---- Diff review: approve / reject / edit -----------------------------------


def test_unified_diff_shows_added_and_removed_lines():
    diff = unified_diff("bank.py", "a\nb\n", "a\nc\n")
    assert "-b" in diff and "+c" in diff
    assert "a/bank.py" in diff and "b/bank.py" in diff
    assert unified_diff("x.py", "same\n", "same\n") == "", "no change -> no diff"


@pytest.mark.asyncio
async def test_edit_file_sends_a_diff_for_review(tmp_path):
    """With review on, the approval request carries a real unified diff and the
    proposed content — exactly what the UI renders red/green."""
    target = tmp_path / "bank.py"
    target.write_text("balance = 0\n", encoding="utf-8")

    seen: dict = {}

    async def _capture(req: ApprovalRequest) -> ApprovalDecision:
        seen["kind"] = req.kind
        seen["detail"] = req.detail
        seen["proposed"] = req.proposed_content
        return ApprovalDecision.approve()

    r = await EditFileTool().execute(
        {
            "file_path": "bank.py",
            "old_string": "balance = 0",
            "new_string": "balance = 100",
        },
        _ctx(tmp_path, approve=_capture),
    )

    assert r.ok
    assert seen["kind"] == "write"
    assert "-balance = 0" in seen["detail"]
    assert "+balance = 100" in seen["detail"]
    assert seen["proposed"] == "balance = 100\n"
    assert target.read_text(encoding="utf-8") == "balance = 100\n"


@pytest.mark.asyncio
async def test_rejecting_a_diff_leaves_the_file_untouched(tmp_path):
    target = tmp_path / "bank.py"
    target.write_text("balance = 0\n", encoding="utf-8")

    async def _reject(_req: ApprovalRequest) -> ApprovalDecision:
        return ApprovalDecision.reject()

    r = await EditFileTool().execute(
        {
            "file_path": "bank.py",
            "old_string": "balance = 0",
            "new_string": "balance = 100",
        },
        _ctx(tmp_path, approve=_reject),
    )

    assert not r.ok
    assert "not approved" in r.error
    assert target.read_text(encoding="utf-8") == "balance = 0\n", (
        "rejected edit must not land"
    )


@pytest.mark.asyncio
async def test_editing_a_diff_writes_the_users_version(tmp_path):
    """The Edit path: the user approves with replacement content, and *that* is
    what hits disk — not what the model proposed."""
    target = tmp_path / "bank.py"
    target.write_text("balance = 0\n", encoding="utf-8")

    async def _edit(_req: ApprovalRequest) -> ApprovalDecision:
        return ApprovalDecision.approve(edited_content="balance = 42  # hand-tuned\n")

    r = await EditFileTool().execute(
        {
            "file_path": "bank.py",
            "old_string": "balance = 0",
            "new_string": "balance = 100",
        },
        _ctx(tmp_path, approve=_edit),
    )

    assert r.ok
    assert target.read_text(encoding="utf-8") == "balance = 42  # hand-tuned\n"


@pytest.mark.asyncio
async def test_write_file_review_covers_new_files(tmp_path):
    """A brand-new file diffs against empty, so the whole body shows as added."""
    seen: dict = {}

    async def _capture(req: ApprovalRequest) -> ApprovalDecision:
        seen["detail"] = req.detail
        return ApprovalDecision.approve()

    r = await WriteFileTool().execute(
        {"file_path": "new.py", "content": "print('hi')\n"},
        _ctx(tmp_path, approve=_capture),
    )

    assert r.ok
    assert "+print('hi')" in seen["detail"]
    assert (tmp_path / "new.py").read_text(encoding="utf-8") == "print('hi')\n"


@pytest.mark.asyncio
async def test_writes_are_not_gated_when_review_is_off(tmp_path):
    """Headless/scripted runs (demos, tests) must not be blocked by the gate — the
    default deny-all callback would otherwise refuse every edit."""
    target = tmp_path / "a.txt"
    target.write_text("old\n", encoding="utf-8")

    called = False

    async def _tracker(_req: ApprovalRequest) -> ApprovalDecision:
        nonlocal called
        called = True
        return ApprovalDecision.reject()

    r = await EditFileTool().execute(
        {"file_path": "a.txt", "old_string": "old", "new_string": "new"},
        _ctx(tmp_path, approve=_tracker, confirm_writes=False),
    )

    assert r.ok, "with review off the write proceeds"
    assert called is False, "the approval callback is never consulted"
    assert target.read_text(encoding="utf-8") == "new\n"
