from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from app import config as config_module
from app import services
from app.main import app
from app.search.base import SearchError, SearchResult
from app.settings import MemorySecretStore


@pytest.fixture
def search_api(tmp_path, monkeypatch):
    data_dir = tmp_path / "data"
    workspace = tmp_path / "workspace"
    data_dir.mkdir()
    workspace.mkdir()
    monkeypatch.setattr(
        config_module,
        "config",
        config_module.config.model_copy(
            update={"workspace_dir": workspace, "data_dir": data_dir}
        ),
    )
    monkeypatch.setenv("OPEN_FRIDAY_AUTH_TOKEN", "search-launch-token")
    secrets = MemorySecretStore()
    monkeypatch.setattr(services, "build_secret_store", lambda: secrets)
    services.reset_services()

    with TestClient(
        app, headers={"Authorization": "Bearer search-launch-token"}
    ) as client:
        yield client

    services.reset_services()


def test_authenticated_search_profile_crud_and_bootstrap_never_expose_secret(
    search_api,
):
    client = search_api
    assert (
        client.get("/api/v1/search-profiles", headers={"Authorization": ""}).status_code
        == 401
    )

    created = client.post(
        "/api/v1/search-profiles",
        json={
            "id": "tavily",
            "name": "Tavily",
            "kind": "tavily",
            "api_key": "tvly-api-secret",
            "max_results": 15,
            "timeout_seconds": 9,
        },
    )
    assert created.status_code == 201
    assert created.json()["api_key_configured"] is True
    assert "tvly-api-secret" not in created.text
    assert "secret_ref" not in created.text

    listed = client.get("/api/v1/search-profiles")
    bootstrap = client.get("/api/v1/bootstrap")
    assert [item["id"] for item in listed.json()["search_profiles"]] == ["tavily"]
    assert [item["id"] for item in bootstrap.json()["search_profiles"]] == ["tavily"]
    assert "tvly-api-secret" not in bootstrap.text
    assert "secret_ref" not in bootstrap.text

    updated = client.put(
        "/api/v1/search-profiles/tavily",
        json={"name": "Primary search", "max_results": 20},
    )
    assert updated.status_code == 200
    assert updated.json()["name"] == "Primary search"
    assert client.get("/api/v1/search-profiles/tavily").json()["max_results"] == 20

    invalid = client.post(
        "/api/v1/search-profiles",
        json={
            "name": "Invalid",
            "kind": "tavily",
            "api_key": "must-not-echo",
            "unexpected": True,
        },
    )
    assert invalid.status_code == 422
    assert "must-not-echo" not in invalid.text

    deleted = client.delete("/api/v1/search-profiles/tavily")
    assert deleted.status_code == 200
    assert deleted.json()["id"] == "tavily"
    assert client.get("/api/v1/search-profiles").json() == {"search_profiles": []}


def test_search_profile_connection_test_records_success_and_failure(
    search_api, monkeypatch
):
    import app.api_v1 as api_module

    client = search_api
    created = client.post(
        "/api/v1/search-profiles",
        json={
            "id": "local",
            "name": "Local SearXNG",
            "kind": "searxng",
            "base_url": "http://127.0.0.1:8080",
        },
    )
    assert created.status_code == 201

    class Healthy:
        async def search(self, query, *, max_results=5):
            assert query == "open Friday connectivity test"
            assert max_results == 1
            return [
                SearchResult(title="Connected", url="https://example.com", snippet="ok")
            ]

    monkeypatch.setattr(
        api_module,
        "build_profile_search_provider",
        lambda profile, *, api_key=None, require_enabled=True: Healthy(),
    )
    healthy = client.post("/api/v1/search-profiles/local/test")
    assert healthy.status_code == 200
    assert healthy.json()["ok"] is True
    assert healthy.json()["result_count"] == 1
    assert healthy.json()["profile"]["last_health"] == "healthy"
    assert healthy.json()["profile"]["last_checked_at"] is not None

    class Offline:
        async def search(self, query, *, max_results=5):
            raise SearchError("SearXNG daemon is offline")

    monkeypatch.setattr(
        api_module,
        "build_profile_search_provider",
        lambda profile, *, api_key=None, require_enabled=True: Offline(),
    )
    failed = client.post("/api/v1/search-profiles/local/test")
    assert failed.status_code == 502
    assert failed.json()["detail"]["code"] == "search_provider_error"
    restored = client.get("/api/v1/search-profiles/local").json()
    assert restored["last_health"] == "unhealthy"
    assert restored["last_error"] == "SearXNG daemon is offline"


def test_search_profile_connection_test_has_timestamp_fallback(search_api, monkeypatch):
    import app.api_v1 as api_module

    client = search_api
    assert (
        client.post(
            "/api/v1/search-profiles",
            json={
                "id": "fallback-time",
                "name": "Fallback timestamp",
                "kind": "searxng",
                "base_url": "http://127.0.0.1:8080",
            },
        ).status_code
        == 201
    )

    class Healthy:
        async def search(self, query, *, max_results=5):
            return []

    service = api_module.get_settings_service()
    original_record = service.record_search_health

    def record_without_timestamp(profile_id, *, healthy, error=None):
        public = original_record(profile_id, healthy=healthy, error=error)
        return public.model_copy(update={"last_checked_at": None})

    monkeypatch.setattr(
        api_module, "build_profile_search_provider", lambda *args, **kwargs: Healthy()
    )
    monkeypatch.setattr(service, "record_search_health", record_without_timestamp)

    response = client.post("/api/v1/search-profiles/fallback-time/test")

    assert response.status_code == 200
    assert response.json()["checked_at"] is not None
    assert response.json()["profile"]["last_checked_at"] is None
