from __future__ import annotations

from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.settings import MemorySecretStore, ModelInfo, ProviderTestResult, SettingsService, SettingsStore
from app.settings.router import create_settings_router


class _Runtime:
    async def list_models(self, provider_id):
        return [ModelInfo(id="qwen3:8b", name="qwen3:8b")]

    async def test_provider(self, provider_id):
        return ProviderTestResult(
            ok=True,
            provider_id=provider_id,
            message="connected",
            models=await self.list_models(provider_id),
        )


def _client(tmp_path):
    service = SettingsService(SettingsStore(tmp_path / "settings.db"), MemorySecretStore())
    app = FastAPI()
    app.include_router(create_settings_router(service, _Runtime()), prefix="/api/v1")
    return TestClient(app), service


def test_provider_routes_mask_credentials_and_expose_discovery(tmp_path):
    client, service = _client(tmp_path)
    response = client.post(
        "/api/v1/providers",
        json={
            "id": "cloud",
            "name": "OpenRouter",
            "kind": "openrouter",
            "model": "agent-model",
            "api_key": "never-return-me",
        },
    )
    assert response.status_code == 201
    body = response.json()
    assert body["api_key_configured"] is True
    assert body["api_key_masked"] == "********"
    assert "secret_ref" not in body
    assert "never-return-me" not in response.text
    assert service.resolve_provider_secret("cloud") == "never-return-me"

    models = client.get("/api/v1/providers/cloud/models")
    assert models.status_code == 200
    assert models.json()[0]["id"] == "qwen3:8b"
    tested = client.post("/api/v1/providers/cloud/test")
    assert tested.status_code == 200
    assert tested.json()["ok"] is True


def test_openrouter_provider_uses_credential_store_and_canonical_api_root(tmp_path):
    client, service = _client(tmp_path)
    response = client.post(
        "/api/v1/providers",
        json={
            "id": "openrouter",
            "name": "OpenRouter",
            "kind": "openrouter",
            # Repair the common website URL mistake shown by the old onboarding UI.
            "base_url": "https://openrouter.ai/models",
            "model": "openrouter/free",
            "api_key": "openrouter-secret",
        },
    )

    assert response.status_code == 201
    body = response.json()
    assert body["kind"] == "openrouter"
    assert body["base_url"] == "https://openrouter.ai/api/v1"
    assert body["model"] == "openrouter/free"
    assert body["api_key_configured"] is True
    assert body["api_key_masked"] == "********"
    assert "openrouter-secret" not in response.text
    assert service.resolve_provider_secret("openrouter") == "openrouter-secret"


def test_workspace_and_settings_routes_validate_references(tmp_path):
    client, _ = _client(tmp_path)
    workspace = tmp_path / "project"
    workspace.mkdir()
    created = client.post(
        "/api/v1/workspaces",
        json={"id": "project", "name": "Project", "path": str(workspace)},
    )
    assert created.status_code == 201

    settings = client.get("/api/v1/settings").json()
    settings["selected_workspace_id"] = "project"
    updated = client.put("/api/v1/settings", json=settings)
    assert updated.status_code == 200
    assert updated.json()["selected_workspace_id"] == "project"

    settings["selected_provider_id"] = "missing"
    invalid = client.put("/api/v1/settings", json=settings)
    assert invalid.status_code == 404
    assert invalid.json()["detail"]["code"] == "settings_not_found"


def test_invalid_provider_url_does_not_echo_api_key(tmp_path):
    client, _ = _client(tmp_path)
    response = client.post(
        "/api/v1/providers",
        json={
            "name": "Unsafe",
            "kind": "vllm",
            "base_url": "http://8.8.8.8:8000/v1",
            "model": "m",
            "api_key": "must-not-appear",
        },
    )
    assert response.status_code == 422
    assert response.json()["detail"]["code"] == "settings_invalid"
    assert "must-not-appear" not in response.text
