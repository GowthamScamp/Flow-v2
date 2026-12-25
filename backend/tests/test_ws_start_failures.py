"""A task that cannot be opened says why, instead of reconnecting for ever.

The window reconnects after a bare close. So a failure between building the
connection and its first frame showed "Reconnecting…" without end or reason, and
each try left one more model client open. One Settings choice was enough: a
research worker model whose provider has no key.
"""

from __future__ import annotations

import sqlite3
from collections.abc import Iterator
from typing import Any

import pytest
from fastapi.testclient import TestClient

from app import config as config_module
from app import services
from app import ws as ws_module
from app.llm.errors import ProviderConfigurationError
from app.main import app
from app.memory.db import SessionStore
from app.settings import MemorySecretStore, SecretStoreError

HEADERS = {"Authorization": "Bearer start-token"}


class _Client:
    """Stands in for the task's own model client, and counts its closing."""

    def __init__(self) -> None:
        self.closed = 0

    async def aclose(self) -> None:
        self.closed += 1


@pytest.fixture
def opened(tmp_path, monkeypatch) -> Iterator[tuple[TestClient, _Client]]:
    data_dir = tmp_path / "data"
    data_dir.mkdir()
    monkeypatch.setattr(
        config_module,
        "config",
        config_module.config.model_copy(update={"data_dir": data_dir}),
    )
    monkeypatch.setattr(services, "build_secret_store", lambda: MemorySecretStore())
    monkeypatch.setenv("FLOW_AUTH_TOKEN", "start-token")
    services.reset_services()
    own = _Client()
    build = ws_module.build_provider_client

    def build_or_fail(profile: Any, **kwargs: Any) -> Any:
        # The worker's client is the real one: it is the real refusal that matters.
        return own if profile.id == "local" else build(profile, **kwargs)

    monkeypatch.setattr(ws_module, "build_provider_client", build_or_fail)
    with TestClient(app, headers=HEADERS) as client:
        for profile in (
            {"id": "local", "name": "Ollama", "kind": "ollama", "model": "small"},
            {"id": "cloud", "name": "Cloud", "kind": "openrouter", "model": "big"},
        ):
            created = client.post("/api/v1/providers", json=profile)
            assert created.status_code == 201, created.text
        settings = client.get("/api/v1/settings").json()
        settings["selected_provider_id"] = "local"
        settings["onboarding_completed"] = True
        settings["research"]["worker_provider_id"] = "cloud"
        saved = client.put("/api/v1/settings", json=settings)
        assert saved.status_code == 200, saved.text
        yield client, own
    services.reset_services()


def _session(client: TestClient, mode: str) -> str:
    created = client.post("/api/v1/sessions", json={"mode": mode})
    assert created.status_code == 201, created.text
    return str(created.json()["id"])


def test_a_research_worker_without_a_key_leaves_research_usable(opened) -> None:
    client, _own = opened
    with client.websocket_connect(
        f"/api/v2/ws?session_id={_session(client, 'research')}"
    ) as ws:
        assert ws.receive_json()["type"] == "ready"


@pytest.mark.parametrize(
    "problem",
    [
        ProviderConfigurationError("no key", code="provider_secret_missing"),
        SecretStoreError("the credential vault is locked"),
    ],
)
def test_any_reason_the_worker_cannot_be_built_falls_back(
    opened, monkeypatch, problem
) -> None:
    client, own = opened

    def refuse(profile: Any, **_kwargs: Any) -> Any:
        if profile.id == "local":
            return own
        raise problem

    monkeypatch.setattr(ws_module, "build_provider_client", refuse)
    with client.websocket_connect(
        f"/api/v2/ws?session_id={_session(client, 'research')}"
    ) as ws:
        assert ws.receive_json()["type"] == "ready"


def test_a_failure_after_the_connection_was_made_is_said_and_closed(
    opened, monkeypatch
) -> None:
    client, own = opened

    async def broken(*_args: object) -> str:
        raise RuntimeError("the project's files could not be read")

    monkeypatch.setattr(ws_module, "_standing_instructions", broken)
    with client.websocket_connect(
        f"/api/v2/ws?session_id={_session(client, 'chat')}"
    ) as ws:
        frame = ws.receive_json()
        closed = ws.receive()

    assert frame["type"] == "error"
    # The code the window does not reconnect on (frontend/src/ws/client.ts).
    assert frame["payload"]["code"] == "session_start_failed"
    assert "This task could not start" in frame["payload"]["message"]
    assert "could not be read" not in frame["payload"]["message"]
    assert closed["type"] == "websocket.close"
    assert own.closed == 1, "the model's client is not left open"


@pytest.mark.parametrize("where", ["attachments", "path"])
def test_a_database_that_is_busy_is_tried_again(opened, monkeypatch, where) -> None:
    client, own = opened
    session_id = _session(client, "chat")
    read = getattr(SessionStore, where)
    busy = [True]

    async def once(self: SessionStore, *args: Any, **kwargs: Any) -> Any:
        # The first reading is the storage check, which had its own answer before.
        if busy and (where == "attachments" or len(busy) == 2):
            busy.clear()
            raise sqlite3.OperationalError("database is locked")
        busy.append(True)
        return await read(self, *args, **kwargs)

    monkeypatch.setattr(SessionStore, where, once)
    with client.websocket_connect(f"/api/v2/ws?session_id={session_id}") as ws:
        frame = ws.receive_json()
        closed = ws.receive()

    # Not `session_start_failed`: the window gives up at that, and its words are
    # about the model and the folder.
    assert frame["payload"]["code"] == "memory_unavailable"
    assert (closed["type"], closed["code"]) == ("websocket.close", 1011)
    assert own.closed == 1
    monkeypatch.undo()


def test_a_failure_before_there_is_a_connection_is_said_too(
    opened, monkeypatch
) -> None:
    client, _own = opened

    def broken() -> str:
        raise RuntimeError("Docker answered with nonsense")

    session_id = _session(client, "coding")
    monkeypatch.setattr(ws_module, "active_sandbox_name", broken)
    with client.websocket_connect(f"/api/v2/ws?session_id={session_id}") as ws:
        frame = ws.receive_json()

    assert frame["payload"]["code"] == "session_start_failed"
    assert "This session could not start" in frame["payload"]["message"]
