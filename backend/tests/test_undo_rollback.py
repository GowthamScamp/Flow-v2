"""Undoing a rollback: the snapshot it takes first was kept, but nothing used it."""

from __future__ import annotations

from collections.abc import AsyncIterator
from dataclasses import dataclass
from pathlib import Path
from types import SimpleNamespace

import pytest
from fastapi import HTTPException

from app import api_code
from app.checkpoints import RollbackResult, TurnCheckpoints, git_available
from app.memory.db import SessionStore
from app.run_registry import begin_workspace_mutation, end_workspace_mutation

pytestmark = pytest.mark.skipif(not git_available(), reason="git is not installed")

RUN = "run-one"


@dataclass
class Turn:
    store: SessionStore
    session: str
    workspace: Path

    def text(self, name: str) -> str | None:
        path = self.workspace / name
        return path.read_text(encoding="utf-8") if path.exists() else None

    def write(self, name: str, text: str) -> None:
        (self.workspace / name).write_text(text, encoding="utf-8")


@pytest.fixture
async def turn(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> AsyncIterator[Turn]:
    """One finished turn: it changed a.txt, made new.txt and deleted old.txt."""

    monkeypatch.setattr(
        api_code,
        "config_module",
        SimpleNamespace(
            config=SimpleNamespace(
                db_path=tmp_path / "flow.db", data_dir=tmp_path / "data"
            )
        ),
    )
    store = SessionStore(tmp_path / "flow.db")
    workspace = tmp_path / "project"
    workspace.mkdir()
    session = await store.create_session(
        "coding", "t", workspace_snapshot={"path": str(workspace)}
    )
    made = Turn(store, session, workspace)
    made.write("a.txt", "before")
    made.write("old.txt", "old")
    checkpoints = TurnCheckpoints(tmp_path / "data")
    commit = await checkpoints.snapshot(workspace, "before")
    made.write("a.txt", "after")
    made.write("new.txt", "new")
    (workspace / "old.txt").unlink()
    after = await checkpoints.snapshot(workspace, "after")
    await store.create_run(session, RUN, f"turn-{RUN}")
    await store.upsert_artifact(
        f"turn-{RUN}",
        session,
        run_id=RUN,
        kind="turn_checkpoint",
        title="change it",
        content="",
        metadata={
            "commit": commit,
            "workspace": str(workspace),
            "after_commit": after,
        },
    )
    yield made


@pytest.mark.asyncio
async def test_a_rollback_can_be_undone_and_done_again(turn: Turn) -> None:
    done = await api_code.rollback_turn(turn.session, RUN)
    assert done["undo_commit"]
    assert (turn.text("a.txt"), turn.text("new.txt")) == ("before", None)

    preview = await api_code.preview_undo_rollback(turn.session, RUN)
    assert preview == {
        "restore": ["a.txt", "new.txt"],
        "remove": ["old.txt"],
        "changed_since": [],
        "left_out": [],
        "unsaved": [],
        "since_unknown": False,
    }
    undone = await api_code.undo_rollback(turn.session, RUN)

    assert undone["status"] == "rollback_undone"
    assert undone["restored"] == 2
    assert undone["removed"] == ["old.txt"]
    assert (turn.text("a.txt"), turn.text("new.txt")) == ("after", "new")
    assert turn.text("old.txt") is None
    row = await turn.store.artifact(f"turn-{RUN}")
    assert row is not None
    assert "rolled_back_at" not in row.metadata
    assert "undo_commit" not in row.metadata
    assert "undo_commits" not in row.metadata
    assert undone["undo_commit"] is None

    await api_code.rollback_turn(turn.session, RUN)
    assert (turn.text("a.txt"), turn.text("old.txt")) == ("before", "old")


@pytest.mark.asyncio
async def test_work_between_two_rollbacks_and_the_turns_own_both_come_back(
    turn: Turn,
) -> None:
    # One way back was kept, the newest: the turn's work could not be reached. Keeping
    # the first instead would have lost what was written since.
    first = await api_code.rollback_turn(turn.session, RUN)
    turn.write("a.txt", "written since")
    second = await api_code.rollback_turn(turn.session, RUN)
    assert turn.text("a.txt") == "before"
    assert first["undo_commit"] != second["undo_commit"]

    undone = await api_code.undo_rollback(turn.session, RUN)
    assert turn.text("a.txt") == "written since"
    assert undone["undo_commit"] == first["undo_commit"]
    row = await turn.store.artifact(f"turn-{RUN}")
    assert row is not None and row.metadata["rolled_back_at"]

    undone = await api_code.undo_rollback(turn.session, RUN)
    assert (turn.text("a.txt"), turn.text("new.txt")) == ("after", "new")
    assert turn.text("old.txt") is None
    assert undone["undo_commit"] is None
    with pytest.raises(HTTPException):
        await api_code.undo_rollback(turn.session, RUN)


@pytest.mark.asyncio
async def test_a_second_rollback_with_nothing_to_do_adds_no_step(turn: Turn) -> None:
    first = await api_code.rollback_turn(turn.session, RUN)
    again = await api_code.rollback_turn(turn.session, RUN)
    assert (again["restored"], again["removed"]) == (0, [])
    assert again["undo_commit"] == first["undo_commit"]

    undone = await api_code.undo_rollback(turn.session, RUN)

    assert undone["undo_commit"] is None
    assert (turn.text("a.txt"), turn.text("new.txt")) == ("after", "new")


@pytest.mark.asyncio
async def test_a_rollback_recorded_by_an_earlier_version_can_be_undone(
    turn: Turn,
) -> None:
    await api_code.rollback_turn(turn.session, RUN)
    row = await turn.store.artifact(f"turn-{RUN}")
    assert row is not None
    # Before there was a list, there was the one commit.
    await turn.store.upsert_artifact(
        row.id,
        turn.session,
        run_id=RUN,
        kind="turn_checkpoint",
        title=row.title,
        content="",
        metadata={k: v for k, v in row.metadata.items() if k != "undo_commits"},
    )

    await api_code.undo_rollback(turn.session, RUN)

    assert (turn.text("a.txt"), turn.text("new.txt")) == ("after", "new")


@pytest.mark.asyncio
async def test_flow_closed_in_the_middle_of_a_rollback_leaves_the_way_back(
    turn: Turn, monkeypatch: pytest.MonkeyPatch
) -> None:
    # Files were deleted and put back, and only then was the way back written down.
    real = TurnCheckpoints._rollback_sync

    def cut_off(
        self: TurnCheckpoints, workspace: Path, commit: str, undo: str | None = None
    ) -> RollbackResult:
        real(self, workspace, commit, undo)
        raise RuntimeError("closed")

    monkeypatch.setattr(TurnCheckpoints, "_rollback_sync", cut_off)
    with pytest.raises(RuntimeError, match="closed"):
        await api_code.rollback_turn(turn.session, RUN)
    monkeypatch.setattr(TurnCheckpoints, "_rollback_sync", real)
    assert turn.text("a.txt") == "before"

    await api_code.undo_rollback(turn.session, RUN)

    assert (turn.text("a.txt"), turn.text("new.txt")) == ("after", "new")


@pytest.mark.asyncio
async def test_the_question_names_what_was_changed_since_the_rollback(
    turn: Turn,
) -> None:
    await api_code.rollback_turn(turn.session, RUN)
    turn.write("a.txt", "my own edit")

    preview = await api_code.preview_undo_rollback(turn.session, RUN)

    assert preview["changed_since"] == ["a.txt"]
    assert turn.text("a.txt") == "my own edit"


@pytest.mark.asyncio
async def test_a_turn_not_rolled_back_has_nothing_to_undo(turn: Turn) -> None:
    for call in (api_code.preview_undo_rollback, api_code.undo_rollback):
        with pytest.raises(HTTPException) as refused:
            await call(turn.session, RUN)
        assert refused.value.status_code == 409
        assert "nothing_to_undo" in str(refused.value.detail)
    assert turn.text("a.txt") == "after"
    # A refusal gives the folder back.
    key = begin_workspace_mutation(turn.workspace)
    assert key is not None
    end_workspace_mutation(key)


@pytest.mark.asyncio
async def test_undoing_waits_for_a_run_as_a_rollback_does(turn: Turn) -> None:
    await api_code.rollback_turn(turn.session, RUN)
    key = begin_workspace_mutation(turn.workspace)
    assert key is not None
    try:
        with pytest.raises(HTTPException) as refused:
            await api_code.undo_rollback(turn.session, RUN)
    finally:
        end_workspace_mutation(key)
    assert refused.value.status_code == 409
    assert turn.text("a.txt") == "before"
