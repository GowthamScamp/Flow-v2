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
        shim.write_text(f'@echo off\r\n"{sys.executable}" "{shim_py}" %*\r\n', encoding="utf-8")
    else:
        shim = tmp_path / "graphify-shim"
        shim.write_text(f'#!/bin/sh\nexec "{sys.executable}" "{shim_py}" "$@"\n', encoding="utf-8")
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


async def _wait_terminal(service: SettingsService, operation_id: str) -> OperationStatus:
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
        assert (await _wait_terminal(service, operation.id)) is OperationStatus.SUCCEEDED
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
    output = asyncio.run(runtime.run_query(workspace, "query", ["what is A", "--budget", "2000"]))
    assert "GRAPH OUTPUT: what is A --budget 2000" in output

    with pytest.raises(GraphifyError, match="unsupported graph action"):
        asyncio.run(runtime.run_query(workspace, "install", []))
