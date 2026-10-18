"""The code graph (ADR-029): extraction, the index, incremental updates, services.

A small mixed-language workspace is indexed for real (tree-sitter, SQLite); no
part of the pipeline is mocked.
"""

from __future__ import annotations

import asyncio
import json
import xml.etree.ElementTree as ET
from pathlib import Path

import pytest

from app.codegraph import services
from app.codegraph.extract import extract, language_of
from app.codegraph.index import WorkspaceIndex, is_test_path
from app.codegraph.runtime import CodeGraphRuntime
from tests.links import directory_link

CORE = '''"""Core helpers."""


class Base:
    """A base class."""

    def run(self):
        return helper()


def helper():
    """Return one."""
    return 1
'''

APP = """from pkg.core import Base, helper
import requests


class App(Base):
    def start(self):
        return helper()


def main():
    App().start()
"""

TEST_CORE = """from pkg.core import helper


def test_helper():
    assert helper() == 1
"""

UTIL_TS = """export function add(a: number, b: number): number {
  return a + b;
}
"""

MAIN_TS = """import { add } from "./util";
import React from "react";

export const total = add(1, 2);
"""


def _workspace(root: Path) -> Path:
    files = {
        "pkg/__init__.py": "",
        "pkg/core.py": CORE,
        "pkg/app.py": APP,
        "pkg/cycle_a.py": "from pkg import cycle_b\n",
        "pkg/cycle_b.py": "from pkg import cycle_a\n",
        "tests/test_core.py": TEST_CORE,
        "web/util.ts": UTIL_TS,
        "web/main.ts": MAIN_TS,
        "node_modules/lib/index.js": "export function hidden() {}\n",
        "README.md": "# not code\n",
    }
    for relative, text in files.items():
        path = root / relative
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8", newline="\n")
    return root


@pytest.fixture
def index(tmp_path: Path) -> WorkspaceIndex:
    workspace = _workspace(tmp_path / "ws")
    built = WorkspaceIndex(workspace, tmp_path / "data")
    built.build()
    return built


# -- extraction --------------------------------------------------------------


def test_language_detection_by_extension():
    assert language_of("a/b.py") == "python"
    assert language_of("a/b.tsx") == "tsx"
    assert language_of("a/b.RS") == "rust"
    assert language_of("README.md") is None


def test_python_outline_has_kinds_qualnames_docs_and_references():
    outline = extract("pkg/core.py", CORE.encode())
    by_qualname = {symbol.qualname: symbol for symbol in outline.symbols}
    assert by_qualname["Base"].kind == "class"
    assert by_qualname["Base"].doc == "A base class."
    assert by_qualname["Base.run"].kind == "method"
    assert by_qualname["helper"].kind == "function"
    assert by_qualname["helper"].start_line == 11
    assert by_qualname["helper"].signature.startswith("def helper(")
    calls = {
        (ref.source, ref.target) for ref in outline.references if ref.kind == "call"
    }
    assert ("Base.run", "helper") in calls


def test_python_outline_records_imports_and_bases():
    outline = extract("pkg/app.py", APP.encode())
    imports = {ref.target for ref in outline.references if ref.kind == "import"}
    assert {"pkg.core", "requests"} <= imports
    extends = [ref for ref in outline.references if ref.kind == "extends"]
    assert [(ref.source, ref.target) for ref in extends] == [("App", "Base")]


def test_typescript_outline_marks_exports():
    outline = extract("web/util.ts", UTIL_TS.encode())
    [add] = outline.symbols
    assert (add.kind, add.name, add.exported) == ("function", "add", True)
    main = extract("web/main.ts", MAIN_TS.encode())
    assert {ref.target for ref in main.references if ref.kind == "import"} == {
        "./util",
        "react",
    }


def test_unparseable_and_unknown_files_do_not_raise():
    assert extract("x.py", b"def broken(:\n  ???").path == "x.py"
    assert extract("notes.txt", b"hello").symbols == []


# -- the index ---------------------------------------------------------------


def test_build_links_files_symbols_and_packages(index: WorkspaceIndex):
    graph = index.snapshot()
    edge = graph.get_edge_data
    assert edge("file:pkg/app.py", "file:pkg/core.py")["kind"] == "imports"
    assert edge("file:pkg/app.py", "pkg:requests")["kind"] == "imports"
    assert edge("sym:pkg/app.py#App", "sym:pkg/core.py#Base")["kind"] == "extends"
    assert edge("sym:pkg/app.py#App.start", "sym:pkg/core.py#helper")["kind"] == "calls"
    assert edge("sym:pkg/core.py#Base.run", "sym:pkg/core.py#helper")["kind"] == "calls"
    assert edge("file:web/main.ts", "file:web/util.ts")["kind"] == "imports"
    assert edge("file:pkg/core.py", "sym:pkg/core.py#Base")["kind"] == "contains"
    assert (
        edge("sym:pkg/core.py#Base", "sym:pkg/core.py#Base.run")["kind"] == "contains"
    )


def test_test_files_are_flagged_and_linked_to_the_code_they_test(
    index: WorkspaceIndex,
):
    graph = index.snapshot()
    assert is_test_path("tests/test_core.py")
    assert graph.nodes["file:tests/test_core.py"]["test"] is True
    assert graph.nodes["file:pkg/core.py"]["test"] is False
    assert (
        graph.get_edge_data("file:tests/test_core.py", "file:pkg/core.py")["kind"]
        == "tests"
    )


def test_ignored_directories_and_non_code_are_not_indexed(index: WorkspaceIndex):
    paths = {data.get("path") for _, data in index.snapshot().nodes(data=True)}
    assert not any(str(path).startswith("node_modules") for path in paths)
    assert "README.md" not in paths


def test_the_index_lives_outside_the_workspace(tmp_path: Path, index: WorkspaceIndex):
    assert (tmp_path / "data" / "index.db").is_file()
    workspace_files = {p.name for p in (tmp_path / "ws").rglob("*")}
    assert "index.db" not in workspace_files
    assert "graphify-out" not in workspace_files


def test_a_warm_build_reuses_stored_outlines(tmp_path: Path, index: WorkspaceIndex):
    stats = index.stats()
    again = WorkspaceIndex(tmp_path / "ws", tmp_path / "data")
    again.build()
    assert again.stats()["files"] == stats["files"]
    assert again.stats()["edges"] == stats["edges"]


def test_incremental_update_adds_changes_and_removes(
    tmp_path: Path, index: WorkspaceIndex
):
    core = tmp_path / "ws" / "pkg" / "core.py"
    core.write_text(CORE + "\n\ndef extra():\n    return helper()\n", encoding="utf-8")
    before = index.version
    assert index.update_files([core]) == {"pkg/core.py"}
    graph = index.snapshot()
    assert index.version > before
    assert graph.has_edge("sym:pkg/core.py#extra", "sym:pkg/core.py#helper")
    # Edges from other files into the re-indexed file survive the update.
    assert graph.has_edge("sym:pkg/app.py#App.start", "sym:pkg/core.py#helper")
    assert graph.has_edge("file:pkg/app.py", "file:pkg/core.py")

    core.unlink()
    assert index.update_files([core]) == {"pkg/core.py"}
    graph = index.snapshot()
    assert not graph.has_node("file:pkg/core.py")
    assert not graph.has_node("sym:pkg/core.py#helper")
    assert not graph.has_edge("sym:pkg/app.py#App.start", "sym:pkg/core.py#helper")


def test_incremental_update_links_a_new_definition_to_existing_callers(
    tmp_path: Path, index: WorkspaceIndex
):
    caller = tmp_path / "ws" / "pkg" / "caller.py"
    caller.write_text(
        "from pkg.later import later\n\n\ndef go():\n    return later()\n",
        encoding="utf-8",
    )
    index.update_files([caller])
    assert not index.snapshot().has_node("sym:pkg/later.py#later")

    later = tmp_path / "ws" / "pkg" / "later.py"
    later.write_text("def later():\n    return 2\n", encoding="utf-8")
    index.update_files([later])
    graph = index.snapshot()
    assert graph.has_edge("sym:pkg/caller.py#go", "sym:pkg/later.py#later")
    assert graph.has_edge("file:pkg/caller.py", "file:pkg/later.py")


def test_update_ignores_paths_outside_the_workspace(
    tmp_path: Path, index: WorkspaceIndex
):
    outside = tmp_path / "elsewhere.py"
    outside.write_text("def x():\n    pass\n", encoding="utf-8")
    assert index.update_files([outside]) == set()


# -- services ----------------------------------------------------------------


def test_search_is_fuzzy_and_ranks_exact_names_first(index: WorkspaceIndex):
    graph = index.snapshot()
    assert services.search(graph, "helper")[0]["id"] == "sym:pkg/core.py#helper"
    assert any(
        item["id"] == "sym:pkg/core.py#helper"
        for item in services.search(graph, "helpr")
    )
    assert services.search(graph, "   ") == []


def test_resolve_accepts_ids_paths_and_names(index: WorkspaceIndex):
    graph = index.snapshot()
    assert services.resolve(graph, "file:pkg/app.py") == "file:pkg/app.py"
    assert services.resolve(graph, "pkg/app.py") == "file:pkg/app.py"
    assert services.resolve(graph, "App.start") == "sym:pkg/app.py#App.start"
    assert services.resolve(graph, "") is None


def test_details_lists_callers_callees_hierarchy_and_tests(index: WorkspaceIndex):
    graph = index.snapshot()
    helper = services.details(graph, "sym:pkg/core.py#helper")
    callers = {item["id"] for item in helper["callers"]}
    assert {"sym:pkg/app.py#App.start", "sym:pkg/core.py#Base.run"} <= callers
    assert [item["path"] for item in helper["tested_by"]] == ["tests/test_core.py"]
    base = services.details(graph, "sym:pkg/core.py#Base")
    assert [item["id"] for item in base["subclasses"]] == ["sym:pkg/app.py#App"]
    core = services.details(graph, "file:pkg/core.py")
    assert "file:pkg/app.py" in {item["id"] for item in core["imported_by"]}
    with pytest.raises(KeyError):
        services.details(graph, "sym:missing#x")


def test_impact_counts_transitive_dependents_and_tests(index: WorkspaceIndex):
    graph = index.snapshot()
    result = services.impact(graph, "sym:pkg/core.py#helper")
    ids = {item["id"] for item in result["nodes"]}
    assert {"sym:pkg/app.py#App.start", "sym:pkg/app.py#main"} <= ids
    assert result["count"] == len(result["nodes"])
    assert "tests/test_core.py" in result["tests"]
    file_impact = services.impact(graph, "file:pkg/core.py")
    assert "pkg/app.py" in file_impact["files"]


def test_path_between_follows_calls_and_containment(index: WorkspaceIndex):
    graph = index.snapshot()
    hops = services.path_between(graph, "sym:pkg/app.py#main", "sym:pkg/core.py#helper")
    assert hops[0]["id"] == "sym:pkg/app.py#main"
    assert hops[-1]["id"] == "sym:pkg/core.py#helper"
    assert all(hop["via"] for hop in hops[1:])
    assert services.path_between(graph, "sym:pkg/app.py#main", "pkg:react") == []


def test_insights_find_cycles_entry_points_and_communities(index: WorkspaceIndex):
    graph = index.snapshot()
    found = services.insights(graph)
    assert ["pkg/cycle_a.py", "pkg/cycle_b.py"] in found["cycles"]
    assert found["communities"]
    assert found["hubs"]
    overview = services.overview(graph)
    assert overview["languages"]["python"] >= 5
    assert {"requests", "react"} <= set(overview["external_packages"])


def test_areas_are_named_after_their_dominant_folder(index: WorkspaceIndex):
    # B-043: the map's top level said "Community 0, 1, …", which tells the
    # reader nothing about the code.
    graph = index.snapshot()
    areas = services.communities(graph)
    names = [area["name"] for area in areas]
    # Two areas in one folder are told apart by their central file.
    assert len(set(names)) == len(names)
    for area in areas:
        folders = [path.rpartition("/")[0] or "root" for path in area["files"]]
        most = max(folders.count(folder) for folder in folders)
        if area["size"] == 1 and "/" in area["name"]:
            assert area["name"] == area["files"][0]
            continue
        base = area["name"].split(" (", 1)[0]
        assert folders.count(base) == most
        assert not area["name"].startswith("Community")
        assert base in {"pkg", "tests", "web", "root"}
    clusters = services.view(graph, level="clusters")
    assert [node["label"] for node in clusters["nodes"]] == [a["name"] for a in areas]


def test_code_behind_a_link_out_of_the_workspace_is_not_indexed(tmp_path: Path):
    # B-068. The indexer reads every file the workspace walk yields, and the
    # walk followed a Windows junction out of the workspace: outside code was
    # parsed, and its symbols answered graph queries.
    workspace = tmp_path / "ws"
    workspace.mkdir()
    (workspace / "app.py").write_text(
        "def visible():\n    return 1\n", encoding="utf-8"
    )
    outside = tmp_path / "outside"
    outside.mkdir()
    (outside / "secret.py").write_text(
        "def hidden():\n    return 2\n", encoding="utf-8"
    )
    directory_link(outside, workspace / "link")

    built = WorkspaceIndex(workspace, tmp_path / "data")
    built.build()

    paths = {data.get("path") for _node, data in built.snapshot().nodes(data=True)}
    assert "app.py" in paths
    assert not any(str(path or "").startswith("link") for path in paths)


def test_module_summary(index: WorkspaceIndex):
    summary = services.module_summary(index.snapshot(), "pkg/core.py")
    assert {item["label"] for item in summary["symbols"]} >= {"Base", "helper"}
    assert "pkg/app.py" in summary["imported_by"]
    assert summary["tested_by"] == ["tests/test_core.py"]
    with pytest.raises(KeyError):
        services.module_summary(index.snapshot(), "nope.py")


def test_views_are_bounded_and_can_hide_tests(index: WorkspaceIndex):
    graph = index.snapshot()
    files = services.view(graph, level="files")
    ids = {node["id"] for node in files["nodes"]}
    assert "file:tests/test_core.py" in ids and "pkg:requests" in ids
    hidden = services.view(graph, level="files", hide=["tests"])
    assert "file:tests/test_core.py" not in {node["id"] for node in hidden["nodes"]}
    node_ids = {node["id"] for node in hidden["nodes"]}
    assert all(
        e["source"] in node_ids and e["target"] in node_ids for e in hidden["edges"]
    )

    external = services.view(graph, level="files", hide=["external"])
    assert "pkg:requests" not in {node["id"] for node in external["nodes"]}
    assert "file:pkg/app.py" in {node["id"] for node in external["nodes"]}

    limited = services.view(graph, level="files", limit=2)
    assert limited["truncated"] and len(limited["nodes"]) == 2

    clusters = services.view(graph, level="clusters")
    assert clusters["nodes"] and all(
        n["kind"] == "community" for n in clusters["nodes"]
    )

    symbols = services.view(graph, level="symbols", focus="file:pkg/core.py")
    symbol_ids = {node["id"] for node in symbols["nodes"]}
    assert {"sym:pkg/core.py#helper", "sym:pkg/app.py#App.start"} <= symbol_ids


def test_exports_are_valid_graphml_and_json(index: WorkspaceIndex):
    graph = index.snapshot()
    root = ET.fromstring(services.export_graphml(graph))
    assert root.tag.endswith("graphml")
    exported = services.export_json(graph)
    json.dumps(exported)
    assert len(exported["nodes"]) == graph.number_of_nodes()
    assert len(exported["edges"]) == graph.number_of_edges()


# -- runtime -----------------------------------------------------------------


def test_runtime_builds_in_the_background_and_reports_progress(tmp_path: Path):
    workspace = _workspace(tmp_path / "ws")

    async def scenario() -> tuple[dict, list[dict], bool]:
        runtime = CodeGraphRuntime(tmp_path / "data")
        events: list[dict] = []

        async def listen(event: dict) -> None:
            events.append(event)

        unsubscribe = runtime.subscribe(workspace, listen)
        try:
            graph = await runtime.graph(workspace, wait=30.0)
            status = await runtime.status(workspace)
            source = workspace / "pkg" / "fresh.py"
            source.write_text("def fresh():\n    return 3\n", encoding="utf-8")
            await runtime.touch(workspace, [source])
            refreshed = await runtime.graph(workspace)
            return (
                status,
                events,
                graph is not None
                and refreshed is not None
                and refreshed.has_node("sym:pkg/fresh.py#fresh"),
            )
        finally:
            unsubscribe()
            await runtime.shutdown()

    status, events, refreshed = asyncio.run(scenario())
    assert status["state"] == "ready" and status["files"] >= 7
    assert refreshed
    kinds = [event["type"] for event in events]
    assert "graph_progress" in kinds and "graph_status" in kinds
    assert kinds[-1] == "graph_updated"
    assert not (tmp_path / "ws" / "graphify-out").exists()


def test_runtime_does_not_watch_when_auto_update_is_off(tmp_path: Path):
    workspace = _workspace(tmp_path / "ws")
    runtime = CodeGraphRuntime(tmp_path / "data", watch_enabled=lambda: False)

    async def scenario() -> bool:
        try:
            entry = await runtime.ensure(workspace)
            return entry.watcher is None
        finally:
            await runtime.shutdown()

    assert asyncio.run(scenario())


def test_retired_graphify_settings_still_load():
    from app.settings.models import CodeGraphSettings

    loaded = CodeGraphSettings.model_validate(
        {
            "enabled": False,
            "binary_path": "C:/tools/graphify.exe",
            "auto_build": True,
            "update_debounce_seconds": 30.0,
            "build_timeout_seconds": 600.0,
        }
    )
    assert loaded.model_dump() == {
        "enabled": False,
        "auto_update": True,
        "repo_map": True,
    }


def test_runtime_entries_follow_the_event_loop(tmp_path: Path):
    """A second event loop (a restarted server, another test client) gets a
    working entry instead of events bound to a loop that no longer runs."""

    workspace = _workspace(tmp_path / "ws")
    runtime = CodeGraphRuntime(tmp_path / "data")

    async def ready() -> bool:
        return await runtime.graph(workspace, wait=30.0) is not None

    assert asyncio.run(ready())
    assert asyncio.run(ready())

    async def close() -> None:
        await runtime.shutdown()

    asyncio.run(close())
