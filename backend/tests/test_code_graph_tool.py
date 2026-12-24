"""graph_query tool: registration gating, capability, prompt, and real answers."""

from __future__ import annotations

import asyncio
from pathlib import Path

import pytest

import app.codegraph.runtime as runtime_module
from app.codegraph.runtime import CodeGraphRuntime
from app.prompts.coding import coding_system_prompt
from app.tools.base import ToolContext
from app.tools.code.all import coding_tools
from app.tools.code.graph_query import GraphQueryTool
from app.tools.registry import _TOOL_CAPABILITIES, ToolRegistry
from tests.test_codegraph import _workspace


def test_registration_is_opt_in_and_capability_is_read_only():
    default_names = [tool.name for tool in coding_tools()]
    assert "graph_query" not in default_names
    with_graph = [tool.name for tool in coding_tools(include_graph=True)]
    assert with_graph[-1] == "graph_query"
    assert _TOOL_CAPABILITIES["graph_query"] == "filesystem_read"
    # Saved permissions under the former name still resolve.
    assert _TOOL_CAPABILITIES["code_graph"] == "filesystem_read"


def test_the_former_name_resolves_to_graph_query():
    registry = ToolRegistry()
    for tool in coding_tools(include_graph=True):
        registry.register(tool)
    resolved = registry.get("code_graph")
    assert resolved is not None and resolved.name == "graph_query"


def test_prompt_mentions_graph_only_when_available(tmp_path):
    without = coding_system_prompt(tmp_path)
    with_graph = coding_system_prompt(tmp_path, graph_available=True)
    assert "graph_query" not in without
    assert "graph_query" in with_graph
    assert "grep" in with_graph


def test_the_model_is_told_every_action_the_tool_offers():
    """The model only reaches for what it is told exists.

    In the tool's description, which travels with the tool, so the prompt need not
    say it too on every request.
    """

    actions = GraphQueryTool.parameters["properties"]["action"]["enum"]
    missing = [a for a in actions if a not in GraphQueryTool.description]
    assert missing == []


def test_the_prompt_says_to_use_the_graph(tmp_path):
    prompt = coding_system_prompt(tmp_path, graph_available=True)
    assert "graph_query" in prompt
    assert "action=overview" in prompt


def test_requires_workspace():
    result = asyncio.run(
        GraphQueryTool().execute(
            {"action": "overview"}, ToolContext(workspace_dir=None)
        )
    )
    assert not result.ok


@pytest.fixture
def answers(tmp_path: Path, monkeypatch):
    workspace = _workspace(tmp_path / "ws")
    runtime = CodeGraphRuntime(tmp_path / "data")
    monkeypatch.setattr(runtime_module, "_runtime", runtime)

    def ask(**args: str):
        async def go():
            try:
                return await GraphQueryTool().execute(
                    args, ToolContext(workspace_dir=str(workspace))
                )
            finally:
                await runtime.shutdown()

        return asyncio.run(go())

    return ask


def test_find_symbol(answers):
    result = answers(action="find_symbol", name="helper")
    assert result.ok
    assert "pkg/core.py:11" in result.output
    assert "def helper(" in result.output


def test_callers_and_callees(answers):
    callers = answers(action="callers", name="helper")
    assert callers.ok and "App.start" in callers.output and "Base.run" in callers.output
    callees = answers(action="callees", name="App.start")
    assert callees.ok and "helper" in callees.output
    assert "Base.run" not in callees.output


def test_impact_lists_tests_to_run(answers):
    result = answers(action="impact", name="helper")
    assert result.ok
    assert "tests/test_core.py" in result.output
    assert "dependents across" in result.output


def test_path_needs_a_target(answers):
    assert "target" in answers(action="path", name="main").output


def test_path_between_symbols(answers):
    result = answers(action="path", name="main", target="helper")
    assert result.ok and result.output.startswith("main") and "helper" in result.output


def test_module_summary_and_overview(answers):
    summary = answers(action="module_summary", name="./pkg/core.py")
    assert summary.ok and "tests/test_core.py" in summary.output
    overview = answers(action="overview")
    assert overview.ok and "python" in overview.output


def test_missing_names_are_reported_not_raised(answers):
    assert not answers(action="find_symbol").ok
    result = answers(action="module_summary", name="nope.py")
    assert not result.ok and "not in the code graph" in result.error
    assert "Nothing in the graph" in answers(action="callers", name="zzzzqqq").output


def test_imports_and_importers_name_what_moves_between_files(answers):
    imports = answers(action="imports", name="pkg/app.py")
    assert imports.ok
    assert "- pkg/core.py: Base, helper (line 1)" in imports.output
    assert "requests (external)" in imports.output
    importers = answers(action="importers", name="helper")
    assert importers.ok
    assert "- pkg/app.py: helper" in importers.output
    assert "- tests/test_core.py: helper" in importers.output


def test_hotspots_say_when_there_is_no_history(answers):
    result = answers(action="hotspots")
    assert result.ok and "no git history" in result.output


def test_a_dotted_folder_keeps_its_dot(tmp_path: Path, monkeypatch):
    # ``lstrip("./")`` turned ``.github/check.py`` into ``github/check.py``.
    workspace = tmp_path / "ws"
    (workspace / ".github").mkdir(parents=True)
    (workspace / ".github" / "check.py").write_text(
        "def lint():\n    return 1\n", encoding="utf-8"
    )
    runtime = CodeGraphRuntime(tmp_path / "data")
    monkeypatch.setattr(runtime_module, "_runtime", runtime)

    async def go():
        try:
            return await GraphQueryTool().execute(
                {"action": "module_summary", "name": "./.github/check.py"},
                ToolContext(workspace_dir=str(workspace)),
            )
        finally:
            await runtime.shutdown()

    result = asyncio.run(go())
    assert result.ok, result.error
    assert '"path": ".github/check.py"' in result.output


def test_explain_answers_the_usual_questions_in_one_call(answers):
    """graphify's ``explain``: definition, signature, callers, callees, tests
    and reach, so the model need not ask four times (batch 6)."""

    result = answers(action="explain", name="helper")
    assert result.ok
    text = result.output
    assert "pkg/core.py:11" in text
    assert "signature: def helper(" in text
    assert "called by" in text and "App.start" in text and "Base.run" in text
    assert "tests that touch it: " in text and "tests/test_core.py" in text
    assert "a change here reaches" in text


def test_explain_of_a_name_not_in_the_graph_says_so(answers):
    result = answers(action="explain", name="zzzzqqq")
    assert "Nothing in the graph" in result.output


def test_the_repository_map_says_what_it_leaves_out(tmp_path: Path):
    from app.codegraph import services
    from app.codegraph.index import WorkspaceIndex

    workspace = _workspace(tmp_path / "ws")
    built = WorkspaceIndex(workspace, tmp_path / "data")
    built.build()
    full = services.repo_map(built.graph)
    assert full.splitlines()[-1].startswith("Shown: all ")
    small = services.repo_map(built.graph, budget=360)
    assert len(small) <= 360
    assert "more via graph_query or glob" in small.splitlines()[-1]


async def test_a_build_that_failed_is_not_called_still_being_built(
    tmp_path, monkeypatch
):
    """The model waited 20 seconds each time and was told to try again, for a
    graph that was not coming."""

    root = _workspace(tmp_path / "w")
    runtime = CodeGraphRuntime(tmp_path / "data", watch_enabled=lambda: False)
    monkeypatch.setattr(runtime_module, "_runtime", runtime)

    def broken(self, progress=None):
        raise OSError("the disk is full")

    monkeypatch.setattr(runtime_module.WorkspaceIndex, "build", broken)
    ctx = ToolContext(workspace_dir=str(root))
    try:
        async with asyncio.timeout(5):
            first = await GraphQueryTool().execute({"action": "overview"}, ctx)
            again = await GraphQueryTool().execute({"action": "overview"}, ctx)
    finally:
        await runtime.shutdown()
    for result in (first, again):
        assert not result.ok
        assert "could not be built: the disk is full" in result.error
        assert "still being built" not in result.error
        assert "grep" in result.error
