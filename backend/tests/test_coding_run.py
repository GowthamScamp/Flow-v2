"""The coding run without a socket, and the switches the evals turn off.

Verification used to live in the WebSocket connection, where nothing but the app
could reach it. These run the same code the evals do.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from app.agent.coding_run import CodingRun, VerifySetup
from app.agent.events import AgentEvent, ToolCall
from app.agent.factory import build_coding_loop
from app.agent.flags import BARE_LOOP, HarnessFlags
from app.llm.mock_client import MockLLMClient, MockTurn
from app.llm.ollama_client import OllamaClient, _seconds
from app.sandbox.local_sandbox import LocalSandbox
from app.tools.base import ApprovalDecision, ApprovalMode, ApprovalRequest


def _call(call_id: str, name: str, **arguments: Any) -> MockTurn:
    return MockTurn(
        tool_calls=[ToolCall(call_id, name, json.dumps(arguments, sort_keys=True))]
    )


async def _yes(_request: ApprovalRequest) -> ApprovalDecision:
    return ApprovalDecision.approve()


def _setup(
    workspace: Path, turns: list[MockTurn], *, flags: HarnessFlags | None = None
) -> tuple[CodingRun, list[dict[str, Any]]]:
    sandbox = LocalSandbox(workspace)
    loop = build_coding_loop(
        workspace_dir=workspace,
        llm=MockLLMClient(turns),
        sandbox=sandbox,
        approval_mode=ApprovalMode.FULL,
        approve=_yes,
        flags=flags,
    )
    run = CodingRun(loop)
    reports: list[dict[str, Any]] = []

    async def report(payload: dict[str, Any]) -> None:
        reports.append(payload)

    async def changed(_change: dict[str, Any]) -> None:
        run.note_file_change()

    loop.set_file_change_callback(changed)
    run.configure_verification(
        VerifySetup(
            sandbox=sandbox,
            workspace=str(workspace),
            decision="allow",
            rounds=2,
            overrides=["python check.py"],
        ),
        approve=_yes,
        report=report,
    )
    return run, reports


async def _events(run: CodingRun, prompt: str) -> list[AgentEvent]:
    return [event async for event in run.turns(prompt)]


async def test_failing_checks_go_back_to_the_model_and_passing_ones_end_the_run(
    tmp_path: Path,
) -> None:
    (tmp_path / "value.txt").write_text("bad\n", encoding="utf-8")
    (tmp_path / "check.py").write_text(
        "import pathlib, sys\n"
        "sys.exit(0 if 'good' in pathlib.Path('value.txt').read_text() else 1)\n",
        encoding="utf-8",
    )
    run, reports = _setup(
        tmp_path,
        [
            _call("1", "write_file", file_path="note.txt", content="first\n"),
            MockTurn(text="I wrote the note."),
            # The follow-up after the failed checks.
            _call("2", "read_file", file_path="value.txt"),
            _call(
                "3",
                "edit_file",
                file_path="value.txt",
                old_string="bad",
                new_string="good",
            ),
            MockTurn(text="Fixed."),
        ],
    )

    events = await _events(run, "Do the work.")

    assert [item["status"] for item in reports] == [
        "running",
        "failed",
        "running",
        "passed",
    ]
    assert [item["round"] for item in reports] == [1, 1, 2, 2]
    # Two passes, the user's and the one the failed checks caused, and one end
    # for the run (3.0, ADR-062).
    assert sum(event.type == "state" and event.state == "done" for event in events) == 2
    assert sum(event.type == "turn_end" for event in events) == 1
    assert events[-1].type == "turn_end"
    assert (tmp_path / "value.txt").read_text(encoding="utf-8") == "good\n"


async def test_a_turn_that_changed_nothing_runs_no_checks(tmp_path: Path) -> None:
    run, reports = _setup(tmp_path, [MockTurn(text="It is a question.")])

    await _events(run, "What is this?")

    assert reports == []


async def test_checks_that_may_not_run_say_why(tmp_path: Path) -> None:
    sandbox = LocalSandbox(tmp_path, allow_host_execution=False)
    loop = build_coding_loop(
        workspace_dir=tmp_path,
        llm=MockLLMClient(
            [
                _call("1", "write_file", file_path="note.txt", content="x\n"),
                MockTurn(text="Done."),
            ]
        ),
        sandbox=sandbox,
        approval_mode=ApprovalMode.FULL,
        approve=_yes,
    )
    run = CodingRun(loop)
    reports: list[dict[str, Any]] = []

    async def report(payload: dict[str, Any]) -> None:
        reports.append(payload)

    async def changed(_change: dict[str, Any]) -> None:
        run.note_file_change()

    loop.set_file_change_callback(changed)
    run.configure_verification(
        VerifySetup(sandbox, str(tmp_path), "allow", 2, ["python check.py"]),
        report=report,
    )

    await _events(run, "Write the note.")

    assert [item["status"] for item in reports] == ["skipped"]
    # The switch by the name and in the place the window has it.
    assert "Commands are off" in reports[0]["reason"]
    assert "Permissions & sandbox → “Where commands run”" in reports[0]["reason"]


async def test_the_bare_loop_runs_a_repeated_call_the_harness_refuses(
    tmp_path: Path,
) -> None:
    (tmp_path / "a.txt").write_text("a\n", encoding="utf-8")
    read = _call("1", "read_file", file_path="a.txt")
    script = [read, read, read, MockTurn(text="Done.")]

    guarded = [
        event
        async for event in build_coding_loop(
            workspace_dir=tmp_path,
            llm=MockLLMClient(script),
            sandbox=LocalSandbox(tmp_path),
        ).run_turn("Read it.")
        if event.type == "tool_result"
    ]
    bare = [
        event
        async for event in build_coding_loop(
            workspace_dir=tmp_path,
            llm=MockLLMClient(script),
            sandbox=LocalSandbox(tmp_path),
            flags=BARE_LOOP,
        ).run_turn("Read it.")
        if event.type == "tool_result"
    ]

    assert [event.ok for event in guarded] == [True, True, False]
    assert [event.ok for event in bare] == [True, True, True]


async def test_the_bare_loop_does_not_ask_again_after_an_empty_reply(
    tmp_path: Path,
) -> None:
    script = [MockTurn(text=""), MockTurn(text="Here it is.")]

    async def text_of(flags: HarnessFlags | None) -> str:
        loop = build_coding_loop(
            workspace_dir=tmp_path,
            llm=MockLLMClient(script),
            sandbox=LocalSandbox(tmp_path),
            flags=flags,
        )
        return "".join(
            [
                event.delta
                async for event in loop.run_turn("Answer.")
                if event.type == "text_delta"
            ]
        )

    assert await text_of(None) == "Here it is."
    assert await text_of(BARE_LOOP) == ""


def test_every_safeguard_is_on_unless_something_turns_it_off() -> None:
    flags = HarnessFlags()
    assert flags.verification and flags.repeat_guard
    assert flags.compaction and flags.recovery
    # Not a safeguard any more: the map is off unless a setting asks for it.
    assert not flags.repo_map
    assert not any(
        (
            BARE_LOOP.repo_map,
            BARE_LOOP.verification,
            BARE_LOOP.repeat_guard,
            BARE_LOOP.compaction,
            BARE_LOOP.recovery,
        )
    )


def test_a_seed_reaches_ollama_only_when_one_is_set() -> None:
    from app.agent.events import ChatMessage
    from app.llm.base import CompletionRequest

    request = CompletionRequest(messages=[ChatMessage(role="user", content="Hi")])
    seeded = OllamaClient(model="m", seed=7)._chat_payload(request)
    plain = OllamaClient(model="m")._chat_payload(request)
    assert seeded["options"]["seed"] == 7
    assert "seed" not in plain["options"]


def test_ollamas_durations_are_nanoseconds() -> None:
    assert _seconds(2_500_000_000) == 2.5
    assert _seconds(None) is None
    assert _seconds("not a number") is None
    assert _seconds(-1) is None


#: Fails whatever value.txt holds, and says so the same way each time for each value.
_ALWAYS_FAILS = (
    "import pathlib, sys\n"
    "value = pathlib.Path('value.txt').read_text().strip()\n"
    "print(f'FAILED test_value - expected the median, got {value}')\n"
    "sys.exit(1)\n"
)


def _back_and_forth() -> list[MockTurn]:
    """The final verification's real-server run, in miniature (B-207): the same
    file rewritten between two versions, the tests run after each."""

    turns: list[MockTurn] = []
    for n, value in enumerate(["A", "B", "A", "B"]):
        turns.append(_call(f"w{n}", "write_file", file_path="value.txt", content=value))
        turns.append(_call(f"t{n}", "run_tests", command="python check.py"))
    return [*turns, MockTurn(text="Done.")]


async def test_files_put_back_and_failing_again_end_the_turn_and_its_checks(
    tmp_path: Path,
) -> None:
    from app.agent.stuck import STOPPED_GOING_ROUND

    (tmp_path / "check.py").write_text(_ALWAYS_FAILS, encoding="utf-8")
    run, reports = _setup(tmp_path, _back_and_forth())

    events = await _events(run, "Make the check pass.")

    errors = [event for event in events if event.type == "error"]
    assert [error.code for error in errors] == ["run_stuck"]
    assert "value.txt" in errors[0].message
    text = "".join(event.delta for event in events if event.type == "text_delta")
    assert STOPPED_GOING_ROUND in text
    # Told after the first return to A, stopped after the second to B: all four
    # writes and runs happened, and the "Done." turn never did.
    assert sum(event.type == "tool_result" for event in events) == 8
    assert "Done." not in text
    # B-208: a stopped run is not sent straight back to work by its checks.
    assert reports == []
    assert sum(event.type == "turn_end" for event in events) == 1


async def test_without_the_revisit_check_the_same_run_goes_on(tmp_path: Path) -> None:
    (tmp_path / "check.py").write_text(_ALWAYS_FAILS, encoding="utf-8")
    run, reports = _setup(
        tmp_path, _back_and_forth(), flags=HarnessFlags(revisits=False)
    )

    events = await _events(run, "Make the check pass.")

    assert not any(event.type == "error" for event in events)
    assert "Done." in "".join(
        event.delta for event in events if event.type == "text_delta"
    )
    assert reports, "the checks ran after the turn, as they do"


async def test_a_turn_can_be_given_fewer_steps_than_the_budget(tmp_path: Path) -> None:
    from app.agent.budget import Budget

    loop = build_coding_loop(
        workspace_dir=tmp_path,
        llm=MockLLMClient([_call(str(n), "list_dir", path=".") for n in range(20)]),
        sandbox=LocalSandbox(tmp_path),
        approval_mode=ApprovalMode.FULL,
        approve=_yes,
        budget=Budget(max_turns=20),
    )
    events = [event async for event in loop.run_turn("Look.", max_turns=3)]
    assert loop.steps_taken == 3
    assert any("max turns = 3" in str(getattr(e, "message", "")) for e in events)
