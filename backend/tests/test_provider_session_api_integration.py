from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from app import config as config_module
from app import services
from app.main import app
from app.settings import MemorySecretStore


@pytest.fixture
def production_api(tmp_path, monkeypatch):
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
    secrets = MemorySecretStore()
    monkeypatch.setattr(services, "build_secret_store", lambda: secrets)
    monkeypatch.setenv("OPEN_FRIDAY_AUTH_TOKEN", "launch-token")
    services.reset_services()

    with TestClient(app, headers={"Authorization": "Bearer launch-token"}) as client:
        yield client, workspace, services.get_settings_service()

    services.reset_services()


def test_provider_workspace_session_snapshots_are_masked_and_stable(production_api):
    client, workspace, service = production_api

    assert (
        client.get("/api/v1/bootstrap", headers={"Authorization": ""}).status_code
        == 401
    )

    provider = client.post(
        "/api/v1/providers",
        json={
            "id": "cloud",
            "name": "OpenRouter",
            "kind": "openrouter",
            "model": "agent-model",
            "api_key": "integration-secret",
            "capabilities": {"tool_calling": True},
        },
    )
    assert provider.status_code == 201
    assert provider.json()["api_key_configured"] is True
    assert provider.json()["api_key_masked"] == "********"
    assert "integration-secret" not in provider.text
    assert "secret_ref" not in provider.text
    assert service.resolve_provider_secret("cloud") == "integration-secret"

    registered_workspace = client.post(
        "/api/v1/workspaces",
        json={
            "id": "project",
            "name": "Project",
            "path": str(workspace),
            "permission_mode": "supervised",
        },
    )
    assert registered_workspace.status_code == 201

    settings = client.get("/api/v1/settings").json()
    settings["selected_provider_id"] = "cloud"
    settings["selected_workspace_id"] = "project"
    settings["onboarding_completed"] = True
    selected = client.put("/api/v1/settings", json=settings)
    assert selected.status_code == 200

    created = client.post(
        "/api/v1/sessions",
        json={"mode": "coding", "title": "Snapshot integration"},
    )
    assert created.status_code == 201
    session = created.json()
    assert session["provider_profile_id"] == "cloud"
    assert session["provider"]["model"] == "agent-model"
    assert session["workspace_profile_id"] == "project"
    assert session["workspace"]["path"] == str(workspace.resolve())
    assert session["permission"]["mode"] == "supervised"
    assert session["permission"]["capabilities"]["filesystem_read"] == "allow"
    assert session["permission"]["capabilities"]["filesystem_write"] == "ask"
    assert session["permission"]["capabilities"]["external_apis"] == "ask"
    assert session["requires_rebind"] is False
    assert "integration-secret" not in created.text
    assert "secret_ref" not in created.text

    provider_update = client.put(
        "/api/v1/providers/cloud",
        json={"model": "new-model"},
    )
    workspace_update = client.put(
        "/api/v1/workspaces/project",
        json={"permission_mode": "strict"},
    )
    assert provider_update.status_code == 200
    assert workspace_update.status_code == 200

    restored = client.get(f"/api/v1/sessions/{session['id']}")
    assert restored.status_code == 200
    assert restored.json()["provider"]["model"] == "agent-model"
    assert restored.json()["permission"] == session["permission"]
    assert "integration-secret" not in restored.text
    assert "secret_ref" not in restored.text

    bootstrap = client.get("/api/v1/bootstrap")
    assert bootstrap.status_code == 200
    assert bootstrap.json()["onboarding_required"] is False
    assert "integration-secret" not in bootstrap.text
    assert "secret_ref" not in bootstrap.text


def test_permission_endpoints_apply_workspace_overrides(production_api):
    client, workspace, _service = production_api
    created = client.post(
        "/api/v1/workspaces",
        json={
            "id": "permission-project",
            "name": "Permission Project",
            "path": str(workspace),
            "permission_mode": "supervised",
        },
    )
    assert created.status_code == 201

    global_policy = client.get("/api/v1/settings/permissions")
    assert global_policy.status_code == 200
    defaults = global_policy.json()["defaults"]
    defaults["filesystem_write"] = "deny"
    saved_global = client.put(
        "/api/v1/settings/permissions", json={"defaults": defaults}
    )
    assert saved_global.status_code == 200

    saved_workspace = client.put(
        "/api/v1/workspaces/permission-project/permissions",
        json={"overrides": {"filesystem_write": "allow", "external_apis": "deny"}},
    )
    assert saved_workspace.status_code == 200
    body = saved_workspace.json()
    assert body["defaults"]["filesystem_write"] == "deny"
    assert body["overrides"]["filesystem_write"] == "allow"
    assert body["resolved"]["filesystem_write"] == "allow"
    assert body["resolved"]["external_apis"] == "deny"


def test_an_imported_conversation_is_bound_like_a_new_one(production_api):
    """An import with no provider binding was listed but could never reopen.

    The client connects a conversation only when it can resolve the provider
    the conversation is bound to, so an unbound import sat on "Restoring this
    conversation..." for good.
    """

    client, _workspace, _service = production_api
    document = {
        "format": "open-friday/1",
        "exported_at": 1_700_000_000.0,
        "session": {"title": "Imported", "mode": "chat"},
        "active_leaf": 1,
        "messages": [
            {"seq": 0, "parent": None, "role": "user", "content": "Hello?"},
            {"seq": 1, "parent": 0, "role": "assistant", "content": "Hi."},
        ],
    }

    unbound = client.post("/api/v1/sessions/import", json={"document": document})
    assert unbound.status_code == 201
    # Nothing selected yet: importing still works, there is just nothing to bind.
    assert (
        client.get(f"/api/v1/sessions/{unbound.json()['id']}").json()[
            "provider_profile_id"
        ]
        is None
    )

    assert (
        client.post(
            "/api/v1/providers",
            json={
                "id": "local",
                "name": "Local",
                "kind": "ollama",
                "model": "llama3",
            },
        ).status_code
        == 201
    )
    settings = client.get("/api/v1/settings").json()
    settings["selected_provider_id"] = "local"
    assert client.put("/api/v1/settings", json=settings).status_code == 200

    imported = client.post("/api/v1/sessions/import", json={"document": document})
    assert imported.status_code == 201
    session = client.get(f"/api/v1/sessions/{imported.json()['id']}").json()
    assert session["provider_profile_id"] == "local"
    assert session["provider"]["model"] == "llama3"
    assert session["requires_rebind"] is False
    assert [item["content"] for item in session["history"]] == ["Hello?", "Hi."]
