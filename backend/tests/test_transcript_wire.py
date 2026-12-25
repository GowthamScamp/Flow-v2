"""What a stored conversation looks like to the window, and which prompt is newest.

After automatic checks fail, Flow sends their output back to the model as a
message of its own. The user never typed it: shown as theirs, it was the bubble
Edit, Regenerate and Rewind acted on, so an edited prompt left the original
request in the model's history.
"""

from __future__ import annotations

import pytest

from app.agent.events import ChatMessage
from app.agent.verify import Check, CheckResult, feedback_message, is_feedback
from app.memory.db import SessionStore
from app.transcript_wire import last_prompt_wire, path_wire


def _feedback(attempt: int) -> str:
    check = Check(name="tests", command="pytest -q")
    return feedback_message(
        [CheckResult(check, False, 1, False, "1 failed")], attempt, 2
    )


async def _checked_turn(tmp_path) -> tuple[SessionStore, str]:
    store = SessionStore(tmp_path / "s.db")
    session_id = await store.create_session("coding")
    await store.append_many(
        session_id,
        [
            ChatMessage(role="user", content="Fix the total"),
            ChatMessage(role="assistant", content="Changed it."),
            ChatMessage(role="user", content=_feedback(1)),
            ChatMessage(role="assistant", content="Fixed the test too."),
        ],
        run_id="run-1",
    )
    return store, session_id


@pytest.mark.asyncio
async def test_the_checks_output_is_not_the_users_newest_prompt(tmp_path) -> None:
    store, session_id = await _checked_turn(tmp_path)

    landed = last_prompt_wire(await store.path(session_id))

    assert landed == {"user_seq": 0, "run_id": "run-1"}


@pytest.mark.asyncio
async def test_the_checks_output_is_not_shown_as_the_users_message(tmp_path) -> None:
    store, session_id = await _checked_turn(tmp_path)

    shown = path_wire(await store.path(session_id))

    assert [(item["role"], item["content"]) for item in shown] == [
        ("user", "Fix the total"),
        ("assistant", "Changed it."),
        ("assistant", "Fixed the test too."),
    ]


@pytest.mark.asyncio
async def test_a_version_started_at_the_checks_output_can_be_reached(tmp_path) -> None:
    # An earlier build took that message for the prompt, so an edit made there
    # branched at it. It carries the arrows: hidden, the newer version was lost.
    store, session_id = await _checked_turn(tmp_path)
    await store.begin_branch(session_id, 2)
    await store.append_many(
        session_id,
        [
            ChatMessage(role="user", content="Fix the total, with tests"),
            ChatMessage(role="assistant", content="Second version."),
        ],
    )

    def arrows(shown: list[dict[str, object]]) -> list[tuple[object, object]]:
        return [(item["seq"], item["branch"]) for item in shown if "branch" in item]

    second = arrows(path_wire(await store.path(session_id)))
    first = arrows(path_wire(await store.select_branch(session_id, 2)))

    assert second == [(4, {"index": 1, "count": 2, "siblings": [2, 4]})]
    assert first == [(2, {"index": 0, "count": 2, "siblings": [2, 4]})]


def test_every_form_of_the_checks_message_is_known() -> None:
    check = Check(name="tests", command="pytest -q")
    old = feedback_message(
        [CheckResult(check, False, 1, False, "old", pre_existing=True)], 1, 2
    )

    assert all(is_feedback(text) for text in (_feedback(1), _feedback(2), old))
    assert not is_feedback("Why did the automatic verification fail?")
