"""REST contracts for the workspace code-graph endpoints."""

from __future__ import annotations

import json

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
    from app.graph.runtime import GraphifyRuntime

    monkeypatch.setattr(GraphifyRuntime, "resolve_binary", lambda self: None)


def test_graph_status_reports_unavailable_without_binary(
    api_client, tmp_path, monkeypatch
):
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


def test_graph_query_validates_arguments_and_maps_failures(
    api_client, tmp_path, monkeypatch
):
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


def test_god_nodes_reaches_the_runtime_instead_of_the_path_branch(
    api_client, tmp_path, monkeypatch
):
    """Every admitted action needs its own argv branch.

    The handler's final `else` used to mean "path" implicitly, so an action
    added to the Literal without a branch was answered with a 422 demanding
    'source' and 'target' -- parameters that have nothing to do with it.
    """

    from app.graph.runtime import GraphifyRuntime

    workspace = tmp_path / "project"
    workspace.mkdir()
    workspace_id = _register_workspace(api_client, workspace)

    seen: list[tuple[str, list[str]]] = []

    async def fake_run_query(self, root, action, arguments):
        seen.append((action, list(arguments)))
        return "1. app.main (42 edges)"

    monkeypatch.setattr(GraphifyRuntime, "run_query", fake_run_query)

    response = api_client.post(
        f"/api/v1/workspaces/{workspace_id}/graph/query",
        headers=_headers(),
        json={"action": "god-nodes"},
    )
    assert response.status_code == 200, response.text
    assert response.json()["output"] == "1. app.main (42 edges)"
    assert seen == [("god-nodes", ["--top", "15"])]

    seen.clear()
    api_client.post(
        f"/api/v1/workspaces/{workspace_id}/graph/query",
        headers=_headers(),
        json={"action": "god-nodes", "top": 25},
    )
    assert seen == [("god-nodes", ["--top", "25"])]


def test_god_nodes_top_is_bounded_by_the_schema(api_client, tmp_path, monkeypatch):
    workspace = tmp_path / "project"
    workspace.mkdir()
    _force_missing_binary(monkeypatch, tmp_path)
    workspace_id = _register_workspace(api_client, workspace)

    for value in (0, 51):
        response = api_client.post(
            f"/api/v1/workspaces/{workspace_id}/graph/query",
            headers=_headers(),
            json={"action": "god-nodes", "top": value},
        )
        assert response.status_code == 422, value


# -- drawable graph data ----------------------------------------------------


def _write_graph(workspace, nodes, edges, **extra):
    out = workspace / "graphify-out"
    out.mkdir(parents=True, exist_ok=True)
    (out / "graph.json").write_text(
        json.dumps({"nodes": nodes, "edges": edges, **extra}), encoding="utf-8"
    )
    return out


def test_graph_data_without_a_built_graph_is_an_actionable_409(api_client, tmp_path):
    workspace = tmp_path / "project"
    workspace.mkdir()
    workspace_id = _register_workspace(api_client, workspace)

    response = api_client.get(
        f"/api/v1/workspaces/{workspace_id}/graph/data", headers=_headers()
    )
    assert response.status_code == 409
    detail = response.json()["detail"]
    assert detail["code"] == "graph_data_unavailable"
    assert "no code graph is built" in detail["message"]


def test_graph_data_returns_the_repository_collapsed_into_groups(api_client, tmp_path):
    workspace = tmp_path / "project"
    workspace.mkdir()
    _write_graph(
        workspace,
        [
            {"id": "a", "label": "parse", "source_file": "app/llm/base.py"},
            {"id": "b", "label": "build", "source_file": "app/llm/factory.py"},
            {"id": "c", "label": "store", "source_file": "app/memory/db.py"},
        ],
        [{"source": "a", "target": "c", "relation": "calls"}],
    )
    workspace_id = _register_workspace(api_client, workspace)

    body = api_client.get(
        f"/api/v1/workspaces/{workspace_id}/graph/data", headers=_headers()
    ).json()

    assert body["mode"] == "overview"
    assert body["grouped_by"] == "directory"
    assert body["total_nodes"] == 3
    assert {node["label"] for node in body["nodes"]} == {"app/llm", "app/memory"}
    assert len(body["edges"]) == 1
    assert body["truncated"] is False


def test_graph_data_focus_returns_a_neighbourhood(api_client, tmp_path):
    workspace = tmp_path / "project"
    workspace.mkdir()
    _write_graph(
        workspace,
        [
            {"id": "a", "label": "parse", "source_file": "x.py"},
            {"id": "b", "label": "build", "source_file": "x.py"},
            {"id": "c", "label": "far", "source_file": "x.py"},
        ],
        [
            {"source": "a", "target": "b", "relation": "calls"},
            {"source": "b", "target": "c", "relation": "calls"},
        ],
    )
    workspace_id = _register_workspace(api_client, workspace)

    body = api_client.get(
        f"/api/v1/workspaces/{workspace_id}/graph/data",
        headers=_headers(),
        params={"focus": "parse", "depth": 1},
    ).json()

    assert body["mode"] == "focus"
    assert body["focus"] == "parse"
    assert {node["label"] for node in body["nodes"]} == {"parse", "build"}


def test_graph_data_focus_on_an_unknown_node_is_a_409_not_an_empty_map(
    api_client, tmp_path
):
    workspace = tmp_path / "project"
    workspace.mkdir()
    _write_graph(workspace, [{"id": "a", "label": "parse"}], [])
    workspace_id = _register_workspace(api_client, workspace)

    response = api_client.get(
        f"/api/v1/workspaces/{workspace_id}/graph/data",
        headers=_headers(),
        params={"focus": "nothing-like-this"},
    )
    assert response.status_code == 409
    assert "no node named" in response.json()["detail"]["message"]


def test_graph_data_caps_are_enforced_by_the_contract_not_the_client(
    api_client, tmp_path
):
    workspace = tmp_path / "project"
    workspace.mkdir()
    _write_graph(workspace, [{"id": "a", "label": "parse"}], [])
    workspace_id = _register_workspace(api_client, workspace)

    for params in ({"limit": 100_000}, {"limit": 0}, {"depth": 99}, {"depth": 0}):
        response = api_client.get(
            f"/api/v1/workspaces/{workspace_id}/graph/data",
            headers=_headers(),
            params=params,
        )
        assert response.status_code == 422, params


# -- symbol completion ------------------------------------------------------


def test_graph_symbols_ranks_and_carries_the_location(api_client, tmp_path):
    workspace = tmp_path / "project"
    workspace.mkdir()
    _write_graph(
        workspace,
        [
            {
                "id": "1",
                "label": "build_loop",
                "source_file": "app/agent/factory.py",
                "source_location": "L48",
            },
            {
                "id": "2",
                "label": "build_coding_loop",
                "source_file": "app/agent/factory.py",
            },
        ],
        [],
    )
    workspace_id = _register_workspace(api_client, workspace)

    body = api_client.get(
        f"/api/v1/workspaces/{workspace_id}/graph/symbols",
        headers=_headers(),
        params={"q": "build_loop"},
    ).json()

    assert body["symbols"][0]["label"] == "build_loop"
    assert body["symbols"][0]["file"] == "app/agent/factory.py"
    assert body["symbols"][0]["line"] == 48


def test_graph_symbols_requires_a_query(api_client, tmp_path):
    workspace = tmp_path / "project"
    workspace.mkdir()
    workspace_id = _register_workspace(api_client, workspace)

    response = api_client.get(
        f"/api/v1/workspaces/{workspace_id}/graph/symbols", headers=_headers()
    )
    assert response.status_code == 422


# -- overview documents -----------------------------------------------------


def test_graph_overview_is_empty_rather_than_failing_when_nothing_was_written(
    api_client, tmp_path
):
    workspace = tmp_path / "project"
    workspace.mkdir()
    workspace_id = _register_workspace(api_client, workspace)

    body = api_client.get(
        f"/api/v1/workspaces/{workspace_id}/graph/overview", headers=_headers()
    ).json()
    assert body == {"report": None, "wiki": None}


def test_graph_overview_returns_what_graphify_wrote(api_client, tmp_path):
    workspace = tmp_path / "project"
    workspace.mkdir()
    out = _write_graph(workspace, [{"id": "a"}], [])
    (out / "GRAPH_REPORT.md").write_text(
        "# Architecture\n\nIt has layers.", encoding="utf-8"
    )
    (out / "wiki").mkdir()
    (out / "wiki" / "index.md").write_text("# Wiki\n\nStart here.", encoding="utf-8")
    workspace_id = _register_workspace(api_client, workspace)

    body = api_client.get(
        f"/api/v1/workspaces/{workspace_id}/graph/overview", headers=_headers()
    ).json()

    assert "It has layers." in body["report"]
    assert "Start here." in body["wiki"]


def test_graph_overview_refuses_a_symlink_out_of_the_graph_directory(
    api_client, tmp_path
):
    """``graphify-out/`` lives in a user-supplied workspace, so it is not trusted.

    Without the confinement check this read would follow a planted link and
    return the contents of any file the backend process can open.
    """

    workspace = tmp_path / "project"
    workspace.mkdir()
    out = _write_graph(workspace, [{"id": "a"}], [])
    secret = tmp_path / "secret.md"
    secret.write_text("PRIVATE KEY MATERIAL", encoding="utf-8")
    try:
        (out / "GRAPH_REPORT.md").symlink_to(secret)
    except (OSError, NotImplementedError):
        pytest.skip("this platform/account cannot create symlinks")
    workspace_id = _register_workspace(api_client, workspace)

    body = api_client.get(
        f"/api/v1/workspaces/{workspace_id}/graph/overview", headers=_headers()
    ).json()

    assert body["report"] is None


def _community_graph(workspace):
    """The shape a real graphify build writes: names on the nodes."""

    _write_graph(
        workspace,
        [
            {
                "id": "a",
                "label": "parse",
                "source_file": "app/a.py",
                "community": 0,
                "community_name": "runtime.py",
            },
            {
                "id": "b",
                "label": "build",
                "source_file": "app/b.py",
                "community": 0,
                "community_name": "runtime.py",
            },
            {
                "id": "c",
                "label": "store",
                "source_file": "app/c.py",
                "community": 1,
                "community_name": "LLMClient",
            },
        ],
        [
            {"source": "a", "target": "b", "relation": "calls"},
            {"source": "b", "target": "c", "relation": "calls"},
        ],
    )


def test_the_overview_shows_community_names_and_hands_out_drillable_keys(
    api_client, tmp_path
):
    workspace = tmp_path / "project"
    workspace.mkdir()
    _community_graph(workspace)
    workspace_id = _register_workspace(api_client, workspace)

    overview = api_client.get(
        f"/api/v1/workspaces/{workspace_id}/graph/data", headers=_headers()
    ).json()
    assert {node["label"] for node in overview["nodes"]} == {"runtime.py", "LLMClient"}

    # Round-trip every key the overview handed out, exactly as the map does on
    # a double-click. This is the request that used to fail for every group.
    for group in overview["nodes"]:
        response = api_client.get(
            f"/api/v1/workspaces/{workspace_id}/graph/data",
            headers=_headers(),
            params={"group": group["group"]},
        )
        assert response.status_code == 200, response.text
        body = response.json()
        assert body["mode"] == "group"
        assert body["focus"] == group["label"]
        assert len(body["nodes"]) == group["size"]


def test_an_unknown_group_is_an_actionable_409(api_client, tmp_path):
    workspace = tmp_path / "project"
    workspace.mkdir()
    _community_graph(workspace)
    workspace_id = _register_workspace(api_client, workspace)

    response = api_client.get(
        f"/api/v1/workspaces/{workspace_id}/graph/data",
        headers=_headers(),
        params={"group": "community:99"},
    )

    assert response.status_code == 409
    assert "no group" in response.json()["detail"]["message"]


def test_asking_for_a_focus_and_a_group_at_once_is_refused(api_client, tmp_path):
    workspace = tmp_path / "project"
    workspace.mkdir()
    _community_graph(workspace)
    workspace_id = _register_workspace(api_client, workspace)

    response = api_client.get(
        f"/api/v1/workspaces/{workspace_id}/graph/data",
        headers=_headers(),
        params={"group": "community:0", "focus": "parse"},
    )

    assert response.status_code == 422
    assert response.json()["detail"]["code"] == "graph_view_ambiguous"
