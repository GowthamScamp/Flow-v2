"""GraphifyRuntime: degradation, build lifecycle, scrubbed env, debounce."""

from __future__ import annotations

import asyncio
import json
import sys
from pathlib import Path

import pytest

from app.graph.runtime import GraphifyError, GraphifyRuntime
from app.operations.models import OperationKind, OperationStatus
from app.settings import SettingsService, SettingsStore
from app.settings.models import CodeGraphSettings
from app.settings.secrets import MemorySecretStore


def _service(tmp_path: Path) -> SettingsService:
    return SettingsService(SettingsStore(tmp_path / "settings.db"), MemorySecretStore())


def _make_shim(tmp_path: Path) -> Path:
    """A fake graphify binary that writes a canned graph and records its env."""

    shim_py = tmp_path / "shim.py"
    shim_py.write_text(
        """
import json, os, sys
from pathlib import Path

args = sys.argv[1:]
mode = args[0] if args else ""
if mode in ("extract", "update"):
    out = Path(args[1]) / "graphify-out"
    out.mkdir(parents=True, exist_ok=True)
    (out / "graph.json").write_text(json.dumps({
        "nodes": [{"id": "A"}, {"id": "B"}],
        "edges": [{"source": "A", "target": "B"}],
    }))
    (out / "env.json").write_text(json.dumps(dict(os.environ)))
    print("extracted 2 nodes")
elif mode in ("query", "explain", "affected", "path", "god-nodes"):
    print("GRAPH OUTPUT: " + " ".join(args[1:]))
else:
    print("ok")
""",
        encoding="utf-8",
    )
    if sys.platform == "win32":
        shim = tmp_path / "graphify-shim.bat"
        shim.write_text(
            f'@echo off\r\n"{sys.executable}" "{shim_py}" %*\r\n', encoding="utf-8"
        )
    else:
        shim = tmp_path / "graphify-shim"
        shim.write_text(
            f'#!/bin/sh\nexec "{sys.executable}" "{shim_py}" "$@"\n', encoding="utf-8"
        )
        shim.chmod(0o755)
    return shim


def _configure(runtime: GraphifyRuntime, monkeypatch, **overrides) -> None:
    config = CodeGraphSettings.model_construct(
        enabled=overrides.get("enabled", True),
        binary_path=overrides.get("binary_path"),
        auto_build=overrides.get("auto_build", True),
        auto_update=overrides.get("auto_update", True),
        update_debounce_seconds=overrides.get("update_debounce_seconds", 0.05),
        build_timeout_seconds=overrides.get("build_timeout_seconds", 60.0),
    )
    monkeypatch.setattr(runtime, "_config", lambda: config)


async def _wait_terminal(
    service: SettingsService, operation_id: str
) -> OperationStatus:
    for _ in range(400):
        record = service.store.get_operation(operation_id)
        if record.status in {
            OperationStatus.SUCCEEDED,
            OperationStatus.FAILED,
            OperationStatus.CANCELLED,
        }:
            return record.status
        await asyncio.sleep(0.05)
    raise AssertionError("operation never reached a terminal status")


def test_status_unavailable_without_binary(tmp_path, monkeypatch):
    runtime = GraphifyRuntime(_service(tmp_path))
    _configure(runtime, monkeypatch, binary_path=tmp_path / "missing-binary")
    workspace = tmp_path / "ws"
    workspace.mkdir()
    status = runtime.status(workspace)
    assert status.available is False
    assert status.built is False
    assert asyncio.run(runtime.ensure_built("ws", workspace)) is None


def test_build_succeeds_records_operation_and_scrubs_env(tmp_path, monkeypatch):
    monkeypatch.setenv("SOME_PROVIDER_API_KEY", "must-not-leak")
    service = _service(tmp_path)
    runtime = GraphifyRuntime(service)
    shim = _make_shim(tmp_path)
    _configure(runtime, monkeypatch, binary_path=shim)
    workspace = tmp_path / "ws"
    workspace.mkdir()

    async def scenario():
        operation = await runtime.ensure_built("ws-profile", workspace)
        assert operation is not None
        assert operation.kind is OperationKind.GRAPH_BUILD
        # Duplicate request while in flight coalesces to the same operation.
        duplicate = await runtime.ensure_built("ws-profile", workspace)
        assert duplicate is not None and duplicate.id == operation.id
        assert (
            await _wait_terminal(service, operation.id)
        ) is OperationStatus.SUCCEEDED
        return operation

    asyncio.run(scenario())
    graph = workspace / "graphify-out" / "graph.json"
    assert graph.is_file()
    child_env = json.loads((workspace / "graphify-out" / "env.json").read_text())
    assert "SOME_PROVIDER_API_KEY" not in child_env

    status = runtime.status(workspace)
    assert status.built is True
    assert status.node_count == 2
    assert status.edge_count == 1
    assert status.last_error is None


def test_ensure_built_noops_when_graph_exists_unless_forced(tmp_path, monkeypatch):
    service = _service(tmp_path)
    runtime = GraphifyRuntime(service)
    shim = _make_shim(tmp_path)
    _configure(runtime, monkeypatch, binary_path=shim)
    workspace = tmp_path / "ws"
    (workspace / "graphify-out").mkdir(parents=True)
    (workspace / "graphify-out" / "graph.json").write_text('{"nodes": [], "edges": []}')

    async def scenario():
        assert await runtime.ensure_built("ws", workspace) is None
        forced = await runtime.ensure_built("ws", workspace, force=True)
        assert forced is not None
        await _wait_terminal(service, forced.id)

    asyncio.run(scenario())


def test_build_failure_lands_in_status_last_error(tmp_path, monkeypatch):
    service = _service(tmp_path)
    runtime = GraphifyRuntime(service)
    if sys.platform == "win32":
        bad = tmp_path / "bad.bat"
        bad.write_text("@echo off\r\necho boom\r\nexit /b 3\r\n", encoding="utf-8")
    else:
        bad = tmp_path / "bad"
        bad.write_text("#!/bin/sh\necho boom\nexit 3\n", encoding="utf-8")
        bad.chmod(0o755)
    _configure(runtime, monkeypatch, binary_path=bad)
    workspace = tmp_path / "ws"
    workspace.mkdir()

    async def scenario():
        operation = await runtime.ensure_built("ws", workspace)
        assert operation is not None
        assert (await _wait_terminal(service, operation.id)) is OperationStatus.FAILED

    asyncio.run(scenario())
    status = runtime.status(workspace)
    assert status.built is False
    assert status.last_error


def test_schedule_update_debounces_and_runs_once(tmp_path, monkeypatch):
    service = _service(tmp_path)
    runtime = GraphifyRuntime(service)
    shim = _make_shim(tmp_path)
    _configure(runtime, monkeypatch, binary_path=shim, update_debounce_seconds=0.05)
    workspace = tmp_path / "ws"
    (workspace / "graphify-out").mkdir(parents=True)
    graph = workspace / "graphify-out" / "graph.json"
    graph.write_text('{"nodes": [], "edges": []}')

    async def scenario():
        # Rapid successive changes collapse into one update run.
        runtime.schedule_update(workspace)
        runtime.schedule_update(workspace)
        runtime.schedule_update(workspace)
        assert len([t for t in runtime._update_timers.values() if not t.done()]) == 1
        for _ in range(200):
            if json.loads(graph.read_text()).get("nodes"):
                break
            await asyncio.sleep(0.05)
        assert json.loads(graph.read_text())["nodes"], "update never ran"
        await runtime.aclose()

    asyncio.run(scenario())


def test_run_query_requires_graph_and_caps_output(tmp_path, monkeypatch):
    service = _service(tmp_path)
    runtime = GraphifyRuntime(service)
    shim = _make_shim(tmp_path)
    _configure(runtime, monkeypatch, binary_path=shim)
    workspace = tmp_path / "ws"
    workspace.mkdir()

    with pytest.raises(GraphifyError, match="no code graph is built"):
        asyncio.run(runtime.run_query(workspace, "query", ["q", "--budget", "2000"]))

    (workspace / "graphify-out").mkdir()
    (workspace / "graphify-out" / "graph.json").write_text('{"nodes": [], "edges": []}')
    output = asyncio.run(
        runtime.run_query(workspace, "query", ["what is A", "--budget", "2000"])
    )
    assert "GRAPH OUTPUT: what is A --budget 2000" in output

    with pytest.raises(GraphifyError, match="unsupported graph action"):
        asyncio.run(runtime.run_query(workspace, "install", []))


# -- drawable views ---------------------------------------------------------


def _runtime(tmp_path) -> GraphifyRuntime:
    return GraphifyRuntime(_service(tmp_path))


def _build_graph_file(workspace: Path, nodes, edges) -> Path:
    out = workspace / "graphify-out"
    out.mkdir(parents=True, exist_ok=True)
    graph = out / "graph.json"
    graph.write_text(json.dumps({"nodes": nodes, "edges": edges}), encoding="utf-8")
    return graph


def test_read_confined_refuses_a_path_that_escapes_the_graph_directory(tmp_path):
    """The confinement check, exercised without needing symlink privileges.

    The endpoint only ever passes two fixed relative paths, so a traversal
    cannot arrive through it -- but the check is what stops a symlink planted in
    a user-supplied workspace from redirecting the read, and that is the case
    this asserts on platforms where a test cannot create one.
    """

    from app.graph.runtime import _read_confined

    root = tmp_path / "graphify-out"
    root.mkdir()
    (root / "GRAPH_REPORT.md").write_text("inside", encoding="utf-8")
    (tmp_path / "outside.md").write_text("PRIVATE", encoding="utf-8")

    assert _read_confined(root, "GRAPH_REPORT.md") == "inside"
    assert _read_confined(root, "../outside.md") is None
    assert _read_confined(root, "missing.md") is None


def test_read_confined_truncates_an_oversized_document(tmp_path, monkeypatch):
    import app.graph.runtime as runtime_module

    root = tmp_path / "graphify-out"
    root.mkdir()
    (root / "GRAPH_REPORT.md").write_text("x" * 5_000, encoding="utf-8")
    monkeypatch.setattr(runtime_module, "_MAX_OVERVIEW_DOC_BYTES", 1_000)
    monkeypatch.setattr(runtime_module, "_MAX_OVERVIEW_DOC_CHARS", 100)

    text = runtime_module._read_confined(root, "GRAPH_REPORT.md")
    assert text is not None
    assert text.startswith("x" * 100)
    assert text.endswith("*(truncated)*")


def test_load_index_reuses_the_parse_until_the_graph_changes(tmp_path, monkeypatch):
    workspace = tmp_path / "project"
    workspace.mkdir()
    graph = _build_graph_file(workspace, [{"id": "a", "label": "a"}], [])
    runtime = _runtime(tmp_path)

    parses = 0
    import app.graph.view as view_module

    original = view_module.build_index

    def counting_build_index(data):
        nonlocal parses
        parses += 1
        return original(data)

    monkeypatch.setattr("app.graph.runtime.build_index", counting_build_index)

    runtime._load_index(workspace)
    runtime._load_index(workspace)
    assert parses == 1, "a repeated view of an unchanged graph must not re-parse it"

    # A rebuild changes size and mtime; the stale index must not be served.
    graph.write_text(
        json.dumps({"nodes": [{"id": "a"}, {"id": "b"}], "edges": []}), encoding="utf-8"
    )
    index = runtime._load_index(workspace)
    assert parses == 2
    assert index.total_nodes == 2


def test_load_index_refuses_a_graph_larger_than_the_parse_cap(tmp_path, monkeypatch):
    import app.graph.runtime as runtime_module

    workspace = tmp_path / "project"
    workspace.mkdir()
    _build_graph_file(workspace, [{"id": "a"}], [])
    monkeypatch.setattr(runtime_module, "_MAX_STATUS_PARSE_BYTES", 4)
    runtime = _runtime(tmp_path)

    with pytest.raises(GraphifyError, match="larger than"):
        runtime._load_index(workspace)


def test_load_index_reports_unreadable_json_instead_of_crashing(tmp_path):
    workspace = tmp_path / "project"
    workspace.mkdir()
    out = workspace / "graphify-out"
    out.mkdir()
    (out / "graph.json").write_text("{not json", encoding="utf-8")
    runtime = _runtime(tmp_path)

    with pytest.raises(GraphifyError, match="could not be read"):
        runtime._load_index(workspace)


def test_graph_view_and_symbols_run_off_the_event_loop(tmp_path):
    workspace = tmp_path / "project"
    workspace.mkdir()
    _build_graph_file(
        workspace,
        [
            {"id": "a", "label": "parse", "source_file": "app/x.py"},
            {"id": "b", "label": "store", "source_file": "app/db/y.py"},
        ],
        [{"source": "a", "target": "b", "relation": "calls"}],
    )
    runtime = _runtime(tmp_path)

    view = asyncio.run(runtime.graph_view(workspace))
    assert view.mode == "overview"
    assert view.total_nodes == 2

    symbols = asyncio.run(runtime.graph_symbols(workspace, "par"))
    assert [item["label"] for item in symbols] == ["parse"]
    assert asyncio.run(runtime.graph_symbols(workspace, "   ")) == []
