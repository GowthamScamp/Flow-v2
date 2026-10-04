"""The provider HTTP client must not outlive a session that failed to start.

`_open_session` builds the provider client early, then does a good deal more
work -- workspace resolution, sandbox selection, Docker probing, search runtime,
loop construction -- before handing the client to the loop that owns it. Every
one of those steps can raise, and the failure path told the client about it and
closed the socket without closing the client.

That client is a real `httpx.AsyncClient` with a connection pool
(`_owns_client` in the Ollama and OpenAI-compatible adapters), and the triggers
are ordinary misconfiguration a user hits repeatedly while getting their setup
right: an untrusted workspace under trusted-host execution, Docker selected with
no daemon, a missing image. `operations/manager.py` already has the right shape
for this -- build, then `finally: await client.aclose()`.
"""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from app import config as config_module
from app import services
from app import ws as ws_module
from app.main import app
from app.settings import MemorySecretStore


class _RecordingClient:
    """Stands in for a provider adapter and remembers whether it was closed."""

    def __init__(self) -> None:
        self.closed = 0

    async def aclose(self) -> None:
        self.closed += 1


@pytest.fixture
def bound_session(tmp_path, monkeypatch):
    """A session bound to a real provider profile, so the client gets built."""

    workspace = tmp_path / "workspace"
    workspace.mkdir()
    data_dir = tmp_path / "data"
    data_dir.mkdir()

    monkeypatch.setattr(
        config_module,
        "config",
        config_module.config.model_copy(
            update={"workspace_dir": workspace, "data_dir": data_dir}
        ),
    )
    monkeypatch.setattr(services, "build_secret_store", lambda: MemorySecretStore())
    monkeypatch.setenv("OPEN_FRIDAY_AUTH_TOKEN", "lifecycle-token")
    services.reset_services()

    with TestClient(app, headers={"Authorization": "Bearer lifecycle-token"}) as client:
        assert (
            client.post(
                "/api/v1/providers",
                json={
                    "id": "cloud",
                    "name": "OpenRouter",
                    "kind": "openrouter",
                    "model": "agent-model",
                    "api_key": "lifecycle-secret",
                    "capabilities": {"tool_calling": True},
                },
            ).status_code
            == 201
        )
        assert (
            client.post(
                "/api/v1/workspaces",
                json={
                    "id": "project",
                    "name": "Project",
                    "path": str(workspace),
                    "permission_mode": "supervised",
                },
            ).status_code
            == 201
        )
        settings = client.get("/api/v1/settings").json()
        settings["selected_provider_id"] = "cloud"
        settings["selected_workspace_id"] = "project"
        settings["onboarding_completed"] = True
        assert client.put("/api/v1/settings", json=settings).status_code == 200

        created = client.post("/api/v1/sessions", json={"mode": "coding"})
        assert created.status_code == 201, created.text
        assert created.json()["provider_profile_id"] == "cloud"
        yield client, created.json()["id"]

    services.reset_services()


def test_closes_the_provider_client_when_session_start_fails(
    bound_session, monkeypatch
):
    client, session_id = bound_session
    recorded = _RecordingClient()

    monkeypatch.setattr(ws_module, "build_provider_client", lambda *a, **k: recorded)

    def explode(*args, **kwargs):
        # Stands for the real failures between the two points: a Docker daemon
        # that is not running, an untrusted workspace, a missing image.
        raise ValueError("Docker is selected but its daemon is not available")

    monkeypatch.setattr(ws_module, "_build_for_mode", explode)

    with client.websocket_connect(f"/api/v2/ws?session_id={session_id}") as ws:
        event = ws.receive_json()

    assert event["type"] == "error"
    assert event["payload"]["code"] == "session_start_failed"
    assert recorded.closed == 1, (
        "the provider client was built and then abandoned: its connection pool "
        "leaks once per failed session start"
    )


def test_closing_the_client_does_not_mask_the_original_failure(
    bound_session, monkeypatch
):
    """A failure to close must not replace the error the user needs to read."""

    client, session_id = bound_session

    class _RefusesToClose(_RecordingClient):
        async def aclose(self) -> None:
            self.closed += 1
            raise RuntimeError("socket already gone")

    recorded = _RefusesToClose()
    monkeypatch.setattr(ws_module, "build_provider_client", lambda *a, **k: recorded)

    def explode(*args, **kwargs):
        raise ValueError("trusted host execution requires a trusted workspace")

    monkeypatch.setattr(ws_module, "_build_for_mode", explode)

    with client.websocket_connect(f"/api/v2/ws?session_id={session_id}") as ws:
        event = ws.receive_json()

    assert event["type"] == "error"
    assert event["payload"]["code"] == "session_start_failed"
    # The workspace error, not the close error.
    assert "trusted workspace" in event["payload"]["message"]
    assert recorded.closed == 1


def test_a_successful_start_leaves_the_client_open(bound_session, monkeypatch):
    """The loop owns the client once it has it; closing it here would break the run.

    Without this, `finally: await client.aclose()` would look like a valid fix
    and would silently close the transport out from under every live session.
    """

    client, session_id = bound_session
    recorded = _RecordingClient()
    monkeypatch.setattr(ws_module, "build_provider_client", lambda *a, **k: recorded)

    with client.websocket_connect(f"/api/v2/ws?session_id={session_id}") as ws:
        ready = ws.receive_json()
        assert ready["type"] == "ready", ready
        assert recorded.closed == 0, (
            "the client was closed while the session still needed it"
        )
