"""REST contracts for ``/workspaces/{id}/codegraph/*`` (ADR-029)."""

from __future__ import annotations

import time

import pytest
from fastapi.testclient import TestClient

from app.services import reset_services
from tests.test_codegraph import _workspace

_TOKEN = "test-local-auth-token"
_HEADERS = {"Authorization": f"Bearer {_TOKEN}"}


@pytest.fixture
def client(tmp_path, monkeypatch):
    import app.codegraph.runtime as runtime_module
    import app.config as config_module
    from app.main import app

    monkeypatch.setenv("DATA_DIR", str(tmp_path / "data"))
    monkeypatch.setenv("FLOW_AUTH_TOKEN", _TOKEN)
    monkeypatch.setattr(config_module, "config", config_module.load_config())
    monkeypatch.setattr(runtime_module, "_runtime", None)
    reset_services()
    with TestClient(app) as test_client:
        response = test_client.post(
            "/api/v1/workspaces",
            headers=_HEADERS,
            json={
                "id": "graph-ws",
                "name": "Graph workspace",
                "path": str(_workspace(tmp_path / "ws")),
            },
        )
        assert response.status_code == 201, response.text
        yield test_client
    reset_services()


_BASE = "/api/v1/workspaces/graph-ws/codegraph"


def _ready(client: TestClient) -> dict:
    deadline = time.monotonic() + 30
    while time.monotonic() < deadline:
        status = client.get(f"{_BASE}/status", headers=_HEADERS).json()
        if status["state"] == "ready":
            return status
        assert status["state"] in {"idle", "building"}, status
        time.sleep(0.05)
    raise AssertionError("the code graph never became ready")


def test_requires_auth(client):
    assert client.get(f"{_BASE}/status").status_code == 401


def test_unknown_workspace_is_404(client):
    response = client.get("/api/v1/workspaces/nope/codegraph/status", headers=_HEADERS)
    assert response.status_code == 404


def test_status_builds_and_reports_counts(client, tmp_path):
    status = _ready(client)
    assert status["files"] >= 7 and status["symbols"] >= 6 and status["edges"] > 0
    assert not (tmp_path / "ws" / "graphify-out").exists()


def test_search_node_path_impact(client):
    _ready(client)
    results = client.get(
        f"{_BASE}/search", params={"q": "helpr"}, headers=_HEADERS
    ).json()["results"]
    assert any(item["id"] == "sym:pkg/core.py#helper" for item in results)

    node = client.get(f"{_BASE}/node", params={"id": "helper"}, headers=_HEADERS).json()
    assert node["id"] == "sym:pkg/core.py#helper"
    assert node["tested_by"][0]["path"] == "tests/test_core.py"

    impact = client.get(
        f"{_BASE}/impact", params={"id": "helper"}, headers=_HEADERS
    ).json()
    assert impact["count"] >= 3 and "tests/test_core.py" in impact["tests"]

    missing = client.get(f"{_BASE}/node", params={"id": "zzzqqqxx"}, headers=_HEADERS)
    assert missing.status_code == 404


def test_views_respect_level_hide_and_limit(client, tmp_path):
    for number in range(5):
        (tmp_path / "ws" / f"extra_{number}.py").write_text("X = 1\n", encoding="utf-8")
    _ready(client)
    files = client.get(
        f"{_BASE}/view", params={"level": "files"}, headers=_HEADERS
    ).json()
    assert any(node["test"] for node in files["nodes"])
    hidden = client.get(
        f"{_BASE}/view",
        params=[("level", "files"), ("hide", "tests"), ("hide", "vendored")],
        headers=_HEADERS,
    ).json()
    assert not any(node["test"] for node in hidden["nodes"])
    focused = client.get(
        f"{_BASE}/view",
        params={"level": "symbols", "focus": "pkg/core.py"},
        headers=_HEADERS,
    ).json()
    assert any(node["id"] == "sym:pkg/core.py#helper" for node in focused["nodes"])
    limited = client.get(
        f"{_BASE}/view", params={"level": "files", "limit": 10}, headers=_HEADERS
    ).json()
    assert len(files["nodes"]) > 10 and not files["truncated"]
    assert len(limited["nodes"]) == 10 and limited["truncated"]

    bad = client.get(f"{_BASE}/view", params={"hide": "everything"}, headers=_HEADERS)
    assert bad.status_code == 422


def test_insights_overview_module(client):
    _ready(client)
    insights = client.get(f"{_BASE}/insights", headers=_HEADERS).json()
    assert ["pkg/cycle_a.py", "pkg/cycle_b.py"] in insights["cycles"]
    overview = client.get(f"{_BASE}/overview", headers=_HEADERS).json()
    assert "python" in overview["languages"]
    module = client.get(
        f"{_BASE}/module", params={"path": "pkg/core.py"}, headers=_HEADERS
    ).json()
    assert module["tested_by"] == ["tests/test_core.py"]
    assert (
        client.get(
            f"{_BASE}/module", params={"path": "nope.py"}, headers=_HEADERS
        ).status_code
        == 404
    )


def test_the_map_offers_no_export_or_path_finding(client):
    # Removed with the map's controls that did not help read the code; the
    # agent's graph_query still finds paths through the service.
    _ready(client)
    assert client.get(f"{_BASE}/export", headers=_HEADERS).status_code == 404
    path = client.get(
        f"{_BASE}/path",
        params={"source": "main", "target": "helper"},
        headers=_HEADERS,
    )
    assert path.status_code == 404


def test_rebuild_returns_status(client):
    _ready(client)
    response = client.post(f"{_BASE}/build", headers=_HEADERS)
    assert response.status_code == 200
    assert response.json()["state"] in {"building", "ready"}
    _ready(client)


def test_a_connection_explains_itself_with_names_and_lines(client):
    _ready(client)
    found = client.get(
        f"{_BASE}/edge",
        params={"source": "file:pkg/app.py", "target": "file:pkg/core.py"},
        headers=_HEADERS,
    )
    assert found.status_code == 200, found.text
    body = found.json()
    assert body["names"] == ["Base", "helper"]
    first = next(item for item in body["occurrences"] if item["line"] == 1)
    assert first["text"] == "from pkg.core import Base, helper"
    missing = client.get(
        f"{_BASE}/edge",
        params={"source": "file:nope.py", "target": "file:pkg/core.py"},
        headers=_HEADERS,
    )
    assert missing.status_code == 404


def test_the_folders_level_and_the_impact_of_several_files(client):
    _ready(client)
    folders = client.get(
        f"{_BASE}/view", params={"level": "folders"}, headers=_HEADERS
    ).json()
    assert folders["level"] == "folders"
    assert "dir:pkg" in {node["id"] for node in folders["nodes"]}
    impact = client.post(
        f"{_BASE}/impact",
        json={"paths": ["pkg\\core.py", "./web/util.ts"]},
        headers=_HEADERS,
    )
    assert impact.status_code == 200, impact.text
    body = impact.json()
    assert body["changed"] == ["pkg/core.py", "web/util.ts"]
    assert "pkg/app.py" in body["files"] and "web/main.ts" in body["files"]
    too_many = client.post(
        f"{_BASE}/impact", json={"paths": ["a.py"] * 501}, headers=_HEADERS
    )
    assert too_many.status_code == 422
