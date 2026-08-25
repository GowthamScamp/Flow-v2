"""REST contracts for the workspace code-graph endpoints."""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from app.services import reset_services

_TOKEN = "test-local-auth-token"


@pytest.fixture
def api_client(tmp_path, monkeypatch):
    import app.config as config_module
    from app.main import app

    monkeypatch.setenv("DATA_DIR", str(tmp_path / "data"))
    monkeypatch.setenv("OPEN_FRIDAY_AUTH_TOKEN", _TOKEN)
    monkeypatch.setattr(config_module, "config", config_module.load_config())
    reset_services()
    with TestClient(app) as client:
        yield client
    reset_services()


def _headers() -> dict[str, str]:
    return {"Authorization": f"Bearer {_TOKEN}"}


def _register_workspace(client: TestClient, path) -> str:
    response = client.post(
        "/api/v1/workspaces",
        headers=_headers(),
        json={"id": "graph-ws", "name": "Graph workspace", "path": str(path)},
    )
    assert response.status_code == 201, response.text
    return "graph-ws"


def _force_missing_binary(monkeypatch, tmp_path) -> None:
    from app import api_v1 as api_module
    from app.graph.runtime import GraphifyRuntime

    monkeypatch.setattr(GraphifyRuntime, "resolve_binary", lambda self: None)


def test_graph_status_reports_unavailable_without_binary(api_client, tmp_path, monkeypatch):
    workspace = tmp_path / "project"
    workspace.mkdir()
    _force_missing_binary(monkeypatch, tmp_path)
    workspace_id = _register_workspace(api_client, workspace)

    response = api_client.get(
        f"/api/v1/workspaces/{workspace_id}/graph", headers=_headers()
    )
    assert response.status_code == 200
    body = response.json()
    assert body["available"] is False
    assert body["built"] is False
    assert body["building"] is False


def test_graph_build_conflicts_when_binary_missing(api_client, tmp_path, monkeypatch):
    workspace = tmp_path / "project"
    workspace.mkdir()
    _force_missing_binary(monkeypatch, tmp_path)
    workspace_id = _register_workspace(api_client, workspace)

    response = api_client.post(
        f"/api/v1/workspaces/{workspace_id}/graph/build", headers=_headers()
    )
    assert response.status_code == 409
    assert response.json()["detail"]["code"] == "graphify_missing"


def test_graph_query_validates_arguments_and_maps_failures(api_client, tmp_path, monkeypatch):
    workspace = tmp_path / "project"
    workspace.mkdir()
    _force_missing_binary(monkeypatch, tmp_path)
    workspace_id = _register_workspace(api_client, workspace)

    missing_query = api_client.post(
        f"/api/v1/workspaces/{workspace_id}/graph/query",
        headers=_headers(),
        json={"action": "query"},
    )
    assert missing_query.status_code == 422

    missing_target = api_client.post(
        f"/api/v1/workspaces/{workspace_id}/graph/query",
        headers=_headers(),
        json={"action": "path", "source": "A"},
    )
    assert missing_target.status_code == 422

    # Binary missing → the runtime's actionable error surfaces as a 409.
    no_binary = api_client.post(
        f"/api/v1/workspaces/{workspace_id}/graph/query",
        headers=_headers(),
        json={"action": "query", "query": "where is auth?"},
    )
    assert no_binary.status_code == 409
    assert no_binary.json()["detail"]["code"] == "graph_query_failed"


def test_graph_endpoints_unknown_workspace_404(api_client):
    response = api_client.get("/api/v1/workspaces/nope/graph", headers=_headers())
    assert response.status_code == 404
