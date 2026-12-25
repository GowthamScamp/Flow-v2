"""What a connection is opened with: how the agent may act, how much a local model is
given, and what is not waited for (2026-12-25).

Real sockets on the real app, with a scripted model in place of the provider's.
"""

from __future__ import annotations

import asyncio
import json
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient

from app import api_v1, services
from app import config as config_module
from app import ws as ws_module
from app.agent.content import content_text
from app.agent.events import ChatMessage
from app.llm.base import CompletionRequest, CompletionResult, StreamDone
from app.main import app
from app.memory.db import SessionStore
from app.memory.vector import DisabledVectorStore, Recollection
from app.sandbox import docker_sandbox
from app.settings import MemorySecretStore

WINDOW = 262_144


class _Model:
    """Answers at once and keeps every request."""

    name = "scripted"

    def __init__(self) -> None:
        self.requests: list[CompletionRequest] = []

    async def stream(self, request: CompletionRequest):
        self.requests.append(request)
        yield StreamDone(
            CompletionResult(
                message=ChatMessage(role="assistant", content="ok"),
                stop_reason="end_turn",
            )
        )

    async def aclose(self) -> None:
        return None

    def tools(self) -> set[str]:
        return {tool["name"] for tool in self.requests[-1].tools}

    def heard(self) -> str:
        return "\n".join(
            content_text(message.content)
            for request in self.requests
            for message in request.messages
        )

    def newest(self) -> str:
        return content_text(
            [m for m in self.requests[-1].messages if m.role == "user"][-1].content
        )


class _App:
    def __init__(
        self, client: TestClient, model: _Model, built: list[dict], data: Path
    ):
        self.client, self.model, self.built, self.data = client, model, built, data

    def session(self, mode: str = "work", **extra: Any) -> str:
        made = self.client.post("/api/v1/sessions", json={"mode": mode, **extra})
        assert made.status_code == 201, made.text
        return made.json()["id"]

    def open(self, session_id: str):
        return self.client.websocket_connect(f"/api/v2/ws?session_id={session_id}")

    def change(self, session_id: str, mode: str) -> None:
        changed = self.client.patch(
            f"/api/v1/sessions/{session_id}", json={"permission_mode": mode}
        )
        assert changed.status_code == 200, changed.text


def _until(ws, *types: str) -> dict[str, Any]:
    while True:
        event = ws.receive_json()
        if event["type"] in types:
            return event


def _ask(ws, text: str) -> None:
    ws.send_json({"type": "prompt", "text": text})
    ended = _until(ws, "run_completed", "error")
    assert ended["type"] == "run_completed", ended["payload"]


@pytest.fixture
def flow(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[_App]:
    data = tmp_path / "data"
    data.mkdir()
    monkeypatch.setattr(
        config_module,
        "config",
        config_module.config.model_copy(update={"data_dir": data}),
    )
    monkeypatch.setattr(services, "build_secret_store", lambda: MemorySecretStore())
    monkeypatch.setenv("FLOW_AUTH_TOKEN", "rules-token")
    services.reset_services()
    model, built = _Model(), []

    def build(*_args: object, **options: Any) -> _Model:
        built.append(options)
        return model

    monkeypatch.setattr(ws_module, "build_provider_client", build)
    with TestClient(app, headers={"Authorization": "Bearer rules-token"}) as client:
        created = client.post(
            "/api/v1/providers",
            json={
                "id": "local",
                "name": "Ollama",
                "kind": "ollama",
                "model": "scripted",
                "context_window": WINDOW,
                "capabilities": {"tool_calling": True},
            },
        )
        assert created.status_code == 201, created.text
        settings = client.get("/api/v1/settings").json()
        settings["selected_provider_id"] = "local"
        settings["onboarding_completed"] = True
        settings["agent"]["context_window"] = 123_333
        # Its request would come between the ones these tests look at.
        settings["chat"]["auto_titles"] = False
        assert client.put("/api/v1/settings", json=settings).status_code == 200
        yield _App(client, model, built, data)
    services.reset_services()


@pytest.fixture
def project(flow: _App, tmp_path: Path) -> dict[str, Any]:
    folder = tmp_path / "project"
    folder.mkdir()
    made = flow.client.post(
        "/api/v1/workspaces", json={"name": "Project", "path": str(folder)}
    )
    assert made.status_code == 201, made.text
    return made.json()


# ---- how the agent may act -------------------------------------------------------


def test_a_new_connection_has_the_mode_that_was_saved(flow, project):
    session = flow.session("coding", workspace_id=project["id"])
    with flow.open(session) as ws:
        _until(ws, "ready")
        _ask(ws, "first")
    assert {"edit_file", "run_command"} <= flow.model.tools()

    flow.change(session, "ask_only")
    with flow.open(session) as ws:
        _until(ws, "ready")
        _ask(ws, "second")

    assert not {"edit_file", "write_file", "run_command"} & flow.model.tools()


def test_a_window_opened_under_the_old_mode_runs_nothing_more(flow, project):
    # The change closes the window's own connection first. This is every other
    # way to be late: a second window, a message already on its way.
    session = flow.session(
        "coding", workspace_id=project["id"], permission_mode="auto_edit"
    )
    with flow.open(session) as ws:
        _until(ws, "ready")
        _ask(ws, "first")

        flow.change(session, "ask_only")
        ws.send_json({"type": "prompt", "text": "delete everything"})
        refused = _until(ws, "error", "run_completed")

        assert refused["type"] == "error"
        # Not "retryable": the window puts the message back in its box.
        assert refused["payload"]["retryable"] is False
        assert "was changed" in refused["payload"]["message"]
        assert ws.receive()["type"] == "websocket.close"

    assert "delete everything" not in flow.model.heard()
    with flow.open(session) as ws:
        _until(ws, "ready")
        _ask(ws, "delete everything")
    assert "edit_file" not in flow.model.tools()


def test_a_window_opened_under_the_old_mode_resumes_nothing_either(flow, project):
    session = flow.session(
        "coding", workspace_id=project["id"], permission_mode="auto_edit"
    )
    with flow.open(session) as ws:
        _until(ws, "ready")
        _ask(ws, "first")
        asked = len(flow.model.requests)

        flow.change(session, "ask_only")
        ws.send_json(
            {"type": "research_control", "action": "resume", "run_id": "earlier"}
        )
        refused = _until(ws, "error", "run_completed")

        assert "was changed" in refused["payload"]["message"]
        assert ws.receive()["type"] == "websocket.close"
    assert len(flow.model.requests) == asked


def test_a_run_that_starts_while_its_rules_are_changed_keeps_them_as_they_were(
    flow, project, monkeypatch
):
    # Not running when the change was asked for, and running once it is ready to save.
    session = flow.session(
        "coding", workspace_id=project["id"], permission_mode="auto_edit"
    )
    answers = iter([False, True])
    with monkeypatch.context() as patched:
        patched.setattr(api_v1, "session_run_active", lambda _id: next(answers))
        changed = flow.client.patch(
            f"/api/v1/sessions/{session}", json={"permission_mode": "ask_only"}
        )

    assert changed.status_code == 409
    assert changed.json()["detail"]["code"] == "session_busy"
    kept = flow.client.get(f"/api/v1/sessions/{session}").json()
    assert kept["permission"]["mode"] == "auto_edit"


def test_a_rename_or_a_pin_does_not_count_as_new_rules(flow):
    session = flow.session()
    with flow.open(session) as ws:
        _until(ws, "ready")
        renamed = flow.client.patch(
            f"/api/v1/sessions/{session}", json={"title": "Named", "pinned": True}
        )
        assert renamed.status_code == 200
        _ask(ws, "hello")
    assert flow.model.newest() == "hello"


# ---- a local model's own limit -------------------------------------------------


@pytest.mark.parametrize("mode", ["work", "coding"])
def test_a_session_budgets_what_its_local_model_was_loaded_with(flow, project, mode):
    extra = {"workspace_id": project["id"]} if mode == "coding" else {}
    with flow.open(flow.session(mode, **extra)) as ws:
        _until(ws, "ready")
        ws.send_json({"type": "prompt", "text": "hello"})
        context = _until(ws, "context", "run_completed")

    assert context["type"] == "context", "the turn never said how much it may read"
    # The limit for this computer, not the 123,333 set for every model: with any
    # other number Ollama loads the model a second time.
    assert context["payload"]["context_budget"] == 32_768
    assert {options["context_limit"] for options in flow.built} == {32_768}


# ---- what is not waited for or sent twice ----------------------------------------


def test_only_code_waits_for_docker(flow, project, monkeypatch):
    asked: list[str] = []

    def probe() -> bool:
        asked.append("docker")
        return False

    monkeypatch.setattr(ws_module, "active_sandbox_name", lambda: probe() or "local")
    monkeypatch.setattr(docker_sandbox, "docker_available", probe)
    monkeypatch.setattr(docker_sandbox, "_probe_cache", (float("inf"), True))

    for mode in ("work", "research"):
        with flow.open(flow.session(mode)) as ws:
            _until(ws, "ready")
    assert asked == []

    with flow.open(flow.session("coding", workspace_id=project["id"])) as ws:
        _until(ws, "ready")
    assert asked


class _Memory(DisabledVectorStore):
    def __init__(self) -> None:
        self.asked: list[str] = []

    async def recall(
        self, query: str, limit: int = 3, **_: object
    ) -> list[Recollection]:
        self.asked.append(query)
        return [Recollection("you said blue", {}, 0.1)]


def test_earlier_messages_are_recalled_only_once_some_were_shortened(flow, monkeypatch):
    memory = _Memory()
    monkeypatch.setattr(ws_module, "build_vector_store", lambda **_: memory)
    session = flow.session()
    with flow.open(session) as ws:
        _until(ws, "ready")
        _ask(ws, "my colour is blue")
        _ask(ws, "which colour?")
    # All of it is in what the model reads already.
    assert memory.asked == []
    assert flow.model.newest() == "which colour?"

    store = SessionStore(config_module.config.db_path)
    asyncio.run(store.update_session(session, context_summary="Earlier: colours."))
    with flow.open(session) as ws:
        _until(ws, "ready")
        _ask(ws, "which one again?")
    assert memory.asked == ["which one again?"]
    assert "you said blue" in flow.model.newest()


def test_a_task_tells_the_client_which_task_it_is(flow):
    session = flow.session()
    with flow.open(session) as ws:
        _until(ws, "ready")
    assert flow.built[0]["task_id"] == session
    assert session not in json.dumps(
        {key: str(value) for key, value in flow.built[0].items() if key != "task_id"}
    )
