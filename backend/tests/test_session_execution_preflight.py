"""A coding session that cannot start is refused before it is created.

The execution profile was only checked when the session's socket opened, so
"Docker is not running" arrived after the conversation already existed, and it
stayed in the history as an empty "(untitled)" entry.
"""

from __future__ import annotations

import sys

import pytest
from fastapi.testclient import TestClient

from app import config as config_module
from app import services
from app.main import app
from app.sandbox import select as sandbox_select
from app.settings import MemorySecretStore


@pytest.fixture
def api(tmp_path, monkeypatch):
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
    monkeypatch.setenv("FLOW_AUTH_TOKEN", "launch-token")
    services.reset_services()
    with TestClient(app, headers={"Authorization": "Bearer launch-token"}) as client:
        assert (
            client.post(
                "/api/v1/providers",
                json={
                    "id": "local",
                    "name": "Local",
                    "kind": "ollama",
                    "model": "some-model",
                    "capabilities": {"tool_calling": True},
                },
            ).status_code
            == 201
        )
        yield client, workspace
    services.reset_services()


def _select(client, workspace, **profile) -> None:
    created = client.post(
        "/api/v1/workspaces",
        json={
            "id": "project",
            "name": "Project",
            "path": str(workspace),
            "permission_mode": "supervised",
            **profile,
        },
    )
    assert created.status_code == 201, created.text
    settings = client.get("/api/v1/settings").json()
    settings.update(
        selected_provider_id="local",
        selected_workspace_id="project",
        onboarding_completed=True,
    )
    assert client.put("/api/v1/settings", json=settings).status_code == 200


def test_docker_not_running_refuses_the_session_and_says_what_to_do(api, monkeypatch):
    client, workspace = api
    monkeypatch.setattr(sandbox_select, "docker_available", lambda: False)
    _select(client, workspace, execution_profile="docker")

    response = client.post("/api/v1/sessions", json={"mode": "coding"})

    assert response.status_code >= 400
    assert "Docker is not running" in response.text
    assert "Permissions & sandbox → “Where commands run”" in response.text
    assert client.get("/api/v1/sessions").json()["sessions"] == []


def test_a_workspace_that_can_run_still_gets_its_session(api):
    client, workspace = api
    _select(client, workspace)

    response = client.post("/api/v1/sessions", json={"mode": "coding"})

    assert response.status_code == 201, response.text


@pytest.mark.skipif(sys.platform != "win32", reason="a drive locked by Windows")
def test_a_folder_on_a_locked_drive_is_named_as_the_reason(api, monkeypatch):
    # "Unexpected internal error" was all that was said, here and in Settings.
    import ntpath

    client, workspace = api
    _select(client, workspace)
    resolved = ntpath._getfinalpathname

    def locked(path):
        if "workspace" in str(path):
            raise OSError(22, "locked by BitLocker", str(path), -2144272384)
        return resolved(path)

    monkeypatch.setattr(ntpath, "_getfinalpathname", locked)
    folder = {"name": "Another", "path": str(workspace / "sub")}
    for answer in (
        client.post("/api/v1/sessions", json={"mode": "coding"}),
        client.post("/api/v1/workspaces", json=folder),
        client.get("/api/v1/workspaces/project/commands"),
    ):
        assert answer.status_code == 409, answer.text
        assert answer.json()["detail"]["code"] == "workspace_unavailable"
        assert "drive is connected and unlocked" in answer.text
    assert client.get("/api/v1/sessions").json()["sessions"] == []

    monkeypatch.setattr(ntpath, "_getfinalpathname", resolved)
    assert client.post("/api/v1/sessions", json={"mode": "coding"}).status_code == 201
