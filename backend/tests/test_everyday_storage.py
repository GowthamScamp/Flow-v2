"""What stays, what goes, and what is shown of it: the store as people meet it."""

from __future__ import annotations

import asyncio
import base64
import os
import shutil
import sqlite3
import subprocess
from collections.abc import Iterator
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app import config as config_module
from app import services
from app.agent.events import ChatMessage, ToolCall
from app.harness.core import RAN_HINT
from app.main import app
from app.memory import db as db_module
from app.memory.db import SessionStore
from app.settings import MemorySecretStore
from app.tools.output import ToolOutputStore
from app.transcript_wire import message_wire


@pytest.fixture
def data_dir(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    folder = tmp_path / "data"
    folder.mkdir()
    monkeypatch.setattr(
        config_module,
        "config",
        config_module.config.model_copy(update={"data_dir": folder}),
    )
    monkeypatch.setattr(services, "build_secret_store", lambda: MemorySecretStore())
    return folder


@pytest.fixture
def client(data_dir: Path) -> Iterator[TestClient]:
    services.reset_services()
    with TestClient(app) as made:
        yield made
    services.reset_services()


def _workspace(client: TestClient, folder: Path) -> str:
    created = client.post(
        "/api/v1/workspaces", json={"name": "Project", "path": str(folder)}
    )
    assert created.status_code == 201, created.text
    return str(created.json()["id"])


# ---- the project's files -------------------------------------------------------


def test_one_large_folder_does_not_hide_the_rest(client, tmp_path, monkeypatch):
    # The listing went depth first until its allowance ran out, so everything
    # after the first big folder was missing: here, the code itself.
    import app.api_v1 as api

    monkeypatch.setattr(api, "_TREE_LIMIT", 40)
    project = tmp_path / "project"
    (project / "assets" / "icons").mkdir(parents=True)
    for index in range(60):
        (project / "assets" / "icons" / f"{index}.svg").write_text("", "utf-8")
    (project / "src").mkdir()
    (project / "src" / "main.py").write_text("", "utf-8")
    (project / "README.md").write_text("", "utf-8")
    workspace = _workspace(client, project)

    entries = client.get(f"/api/v1/workspaces/{workspace}/tree?depth=6").json()[
        "entries"
    ]

    by_name = {entry["name"]: entry for entry in entries}
    assert set(by_name) == {"assets", "src", "README.md"}
    assert [child["name"] for child in by_name["src"]["children"]] == ["main.py"]
    icons = by_name["assets"]["children"][0]["children"]
    assert len(icons) == 40 - 5, "the big folder takes what room is left"


def test_a_file_nested_deep_can_be_listed(client, tmp_path):
    project = tmp_path / "project"
    deep = project.joinpath("src", "main", "java", "com", "acme", "app", "core")
    deep.mkdir(parents=True)
    (deep / "App.java").write_text("", "utf-8")
    workspace = _workspace(client, project)
    entries = client.get(f"/api/v1/workspaces/{workspace}/tree?depth=32").json()[
        "entries"
    ]
    names = []
    while entries:
        names.append(entries[0]["name"])
        entries = entries[0].get("children", [])
    assert names == ["src", "main", "java", "com", "acme", "app", "core", "App.java"]


@pytest.mark.skipif(shutil.which("git") is None, reason="git is not installed")
def test_the_git_list_names_files_as_they_are_named(client, tmp_path):
    # Git wrote "r\303\251sum\303\251.txt", and choosing that opened nothing. A name
    # with a space is still quoted, which the window takes off.
    project = tmp_path / "project"
    project.mkdir()

    def git(*args: str) -> None:
        who = ("-c", "user.name=t", "-c", "user.email=t@example.invalid")
        subprocess.run(["git", *who, *args], cwd=project, check=True)

    git("init", "--quiet")
    (project / "old näme.txt").write_text("one\ntwo\nthree\n", "utf-8")
    git("add", "--all")
    git("commit", "--quiet", "--message", "x")
    git("mv", "old näme.txt", "new näme.txt")
    for name in ("résumé.txt", "my notes.txt", "it's.txt", "日本 語.md"):
        (project / name).write_text("", "utf-8")
    workspace = _workspace(client, project)

    status = client.get(f"/api/v1/workspaces/{workspace}/git").json()["status"]

    assert sorted(status) == sorted(
        [
            'R  "old näme.txt" -> "new näme.txt"',
            "?? résumé.txt",
            '?? "my notes.txt"',
            "?? it's.txt",
            '?? "日本 語.md"',
        ]
    )


# ---- what goes with a deleted task ----------------------------------------------


def _attached(data_dir: Path) -> list[str]:
    return [p.name for p in (data_dir / "attachments").glob("*/*") if p.is_file()]


def test_a_deleted_tasks_files_leave_the_disk(client, data_dir):
    session = client.post("/api/v1/sessions", json={"mode": "skeleton"}).json()["id"]
    added = client.post(
        "/api/v1/attachments",
        json={
            "filename": "payslip.txt",
            "media_type": "text/plain",
            "content_base64": base64.b64encode(b"private").decode(),
            "session_id": session,
        },
    )
    assert added.status_code == 201, added.text
    assert _attached(data_dir)
    assert client.delete(f"/api/v1/sessions/{session}").status_code == 200
    assert _attached(data_dir) == []


def test_a_deleted_tasks_tool_output_leaves_the_disk(client, data_dir):
    """What a command printed stayed readable for days after its task was gone."""

    outputs = ToolOutputStore(data_dir)
    store = SessionStore(config_module.config.db_path)
    sessions = {}
    for name in ("deleted", "undoable", "other"):
        body = client.post("/api/v1/sessions", json={"mode": "skeleton"}).json()
        sessions[name] = body["id"]
        client.portal.call(_run, store, body["id"], name)
        assert outputs.save(name, "call-1", f"private output of {name}")
    # The store leaves what was written in the last minutes alone.
    for item in (data_dir / "tool-output").glob("*/*"):
        os.utime(item, (1.0, 1.0))

    gone = client.delete(f"/api/v1/sessions/{sessions['undoable']}?undoable=true")
    assert gone.status_code == 200
    gone = client.delete(f"/api/v1/sessions/{sessions['deleted']}")
    assert gone.status_code == 200

    left = sorted(item.name for item in (data_dir / "tool-output").iterdir())
    assert left == ["other", "undoable"], "an undone delete must bring it all back"


# ---- finished runs ----------------------------------------------------------------


async def _run(store: SessionStore, session: str, run: str) -> None:
    await store.create_run(session, run, f"turn-{run}", {})
    await store.append_run_event(run, 1, "message_delta", {"type": "x"}, 1.0)
    await store.finish_run(run, status="completed", outcome="success")
    await asyncio.sleep(0.02)


@pytest.mark.asyncio
async def test_only_the_newest_runs_keep_their_frames(tmp_path: Path) -> None:
    store = SessionStore(tmp_path / "s.db")
    session = await store.create_session("chat")
    other = await store.create_session("chat")
    await _run(store, other, "elsewhere")
    for run in ("one", "two", "three"):
        await _run(store, session, run)
    # Starting the third dropped the first; the second may still be being read.
    assert await store.run_events("one") == []
    assert await store.run_events("two") and await store.run_events("three")
    assert await store.run_events("elsewhere")
    assert await store.get_run("one") is not None, "the run itself is still listed"


@pytest.mark.asyncio
async def test_a_running_answer_is_written_on_one_open_connection(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # Opening the database for each piece of an answer took 7 ms, the write 0.5.
    store = SessionStore(tmp_path / "s.db")
    session = await store.create_session("chat")
    await store.create_run(session, "going", "turn-going", {})
    opened: list[Path] = []
    real = db_module._open
    monkeypatch.setattr(
        db_module, "_open", lambda path: opened.append(path) or real(path)
    )

    for sequence in range(20):
        await store.append_run_event("going", sequence, "message_delta", {}, 1.0)

    assert len(opened) == 1
    kept = store._events._conn
    assert kept is not None
    # As safe as before: each write reaches the disk (2 is FULL).
    assert kept.execute("PRAGMA synchronous").fetchone()[0] == 2
    assert kept.execute("PRAGMA journal_mode").fetchone()[0] == "wal"

    await store.finish_run("going", status="completed", outcome="success")
    await store.append_run_event("going", 20, "run_completed", {}, 1.0)

    assert store._events._conn is None, "nothing is left open once the run is over"
    assert not (tmp_path / "s.db-wal").exists()
    assert len(await store.run_events("going")) == 21


@pytest.mark.asyncio
async def test_a_private_run_leaves_nothing_in_the_write_ahead_log(
    tmp_path: Path,
) -> None:
    store = SessionStore(tmp_path / "s.db")
    session = await store.create_session("chat")
    await store.create_run(session, "private", "turn", {}, retain_history=False)
    await store.append_run_event(
        "private", 1, "message_delta", {"delta": "a private sentence"}, 1.0
    )

    await store.finish_run("private", status="completed", outcome="success")

    assert not (tmp_path / "s.db-wal").exists()
    assert await store.run_events("private") == []
    # Nor in the file itself, where a deleted row's words stayed until reused.
    assert b"a private sentence" not in (tmp_path / "s.db").read_bytes()


@pytest.mark.asyncio
async def test_an_event_that_could_not_be_written_does_not_stop_the_next(
    tmp_path: Path,
) -> None:
    store = SessionStore(tmp_path / "s.db")
    session = await store.create_session("chat")
    await store.create_run(session, "going", "turn-going", {})

    with pytest.raises(sqlite3.Error):
        await store.append_run_event("no such run", 1, "message_delta", {}, 1.0)
    await store.append_run_event("going", 1, "message_delta", {}, 1.0)
    await store.finish_run("going", status="completed", outcome="success")

    assert len(await store.run_events("going")) == 1


@pytest.mark.asyncio
async def test_what_was_kept_before_is_dropped_too(tmp_path: Path) -> None:
    store = SessionStore(tmp_path / "s.db")
    session = await store.create_session("chat")
    for run in ("one", "two"):
        await _run(store, session, run)
    await store.create_run(session, "going", "turn-going", {})
    await store.append_run_event("one", 1, "message_delta", {"type": "x"}, 1.0)
    await store.append_run_event("going", 1, "message_delta", {"type": "x"}, 1.0)

    assert await store.prune_run_events() == 1

    assert await store.run_events("one") == []
    assert await store.run_events("two") and await store.run_events("going")
    assert await store.prune_run_events() == 0


@pytest.mark.asyncio
async def test_a_long_history_is_trimmed_a_part_at_a_time(tmp_path: Path) -> None:
    # The window waits for this at launch, 15 s at most. After an update from a
    # version that kept every frame, one pass over a long history took as long.
    store = SessionStore(tmp_path / "s.db")
    session = await store.create_session("chat")
    for run in ("one", "two", "three", "four"):
        await _run(store, session, run)
    for run in ("one", "two"):
        await store.append_run_event(run, 1, "message_delta", {"type": "x"}, 1.0)

    assert await store.prune_run_events(limit=2) == 2
    assert await store.prune_run_events(limit=2) == 1
    assert await store.run_events("four")


def test_cancelling_a_run_that_already_ended_badly_spares_the_current_one(
    client, monkeypatch
):
    import app.api_v1 as api

    stopped: list[str] = []
    monkeypatch.setattr(api, "active_session_run_id", lambda _session: "current")
    monkeypatch.setattr(
        api, "cancel_session_run", lambda session: stopped.append(session) or True
    )
    session = client.post("/api/v1/sessions", json={"mode": "skeleton"}).json()["id"]
    store = SessionStore(config_module.config.db_path)
    for run in ("leftover", "current"):
        asyncio.run(store.create_run(session, run, f"turn-{run}", {}))

    assert client.post("/api/v1/runs/leftover/cancel").json()["accepted"] is False
    assert stopped == []
    assert client.post("/api/v1/runs/current/cancel").json()["accepted"] is True
    assert stopped == [session]


# ---- the list of tasks --------------------------------------------------------------


@pytest.mark.asyncio
async def test_renaming_an_old_task_does_not_move_it_to_the_top(tmp_path: Path) -> None:
    store = SessionStore(tmp_path / "s.db")
    old = await store.create_session("chat", "old")
    await asyncio.sleep(0.02)
    new = await store.create_session("chat", "new")
    await store.update_session(old, title="tidied up")
    assert [row.id for row in await store.sessions()] == [new, old]


# ---- a reopened task ----------------------------------------------------------------


@pytest.mark.parametrize(
    ("stored", "failed"),
    [
        ("1\tprint('hi')", False),
        ("ERROR: no such file\nCorrect the call and try again.", True),
        (f"2 failed, 3 passed\n{RAN_HINT}", True),
        ("(no output)", False),
    ],
)
def test_a_failed_step_comes_back_as_failed(stored: str, failed: bool) -> None:
    # Reopened, every step that had failed was shown with a tick.
    wire = message_wire(
        ChatMessage(role="tool", content=stored, tool_call_id="c1", name="read_file")
    )
    assert wire.get("ok") is (False if failed else None)


def test_only_a_steps_result_says_whether_it_failed() -> None:
    answer = message_wire(ChatMessage(role="assistant", content="ERROR: is a prefix"))
    asked = message_wire(
        ChatMessage(role="assistant", tool_calls=[ToolCall("c1", "grep", "{}")])
    )
    assert "ok" not in answer and "ok" not in asked
