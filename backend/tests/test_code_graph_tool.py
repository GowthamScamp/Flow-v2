"""code_graph tool: arg validation, registration gating, capability, prompt."""

from __future__ import annotations

import asyncio

import pytest

from app.graph.runtime import GraphifyError
from app.prompts.coding import coding_system_prompt
from app.tools.base import ToolContext
from app.tools.code.all import coding_tools
from app.tools.code.code_graph import CodeGraphTool
from app.tools.registry import _TOOL_CAPABILITIES


class _FakeRuntime:
    def __init__(
        self, *, output: str = "graph says hi", error: str | None = None
    ) -> None:
        self.output = output
        self.error = error
        self.calls: list[tuple[str, str, list[str]]] = []

    async def run_query(self, workspace_dir, action, arguments):
        self.calls.append((str(workspace_dir), action, list(arguments)))
        if self.error is not None:
            raise GraphifyError(self.error)
        return self.output


def _run(tool: CodeGraphTool, args: dict, workspace: str | None = "C:/ws"):
    return asyncio.run(tool.execute(args, ToolContext(workspace_dir=workspace)))


def test_requires_workspace():
    result = _run(
        CodeGraphTool(_FakeRuntime()), {"action": "query", "query": "x"}, workspace=None
    )
    assert not result.ok


def test_query_action_maps_to_budgeted_cli():
    runtime = _FakeRuntime()
    result = _run(
        CodeGraphTool(runtime), {"action": "query", "query": "where is auth?"}
    )
    assert result.ok and result.output == "graph says hi"
    assert runtime.calls == [("C:/ws", "query", ["where is auth?", "--budget", "2000"])]


def test_path_action_requires_source_and_target():
    runtime = _FakeRuntime()
    missing = _run(CodeGraphTool(runtime), {"action": "path", "source": "A"})
    assert not missing.ok
    ok = _run(CodeGraphTool(runtime), {"action": "path", "source": "A", "target": "B"})
    assert ok.ok
    assert runtime.calls == [("C:/ws", "path", ["A", "B"])]


def test_affected_action_clamps_depth():
    runtime = _FakeRuntime()
    _run(CodeGraphTool(runtime), {"action": "affected", "query": "Node", "depth": 99})
    assert runtime.calls == [("C:/ws", "affected", ["Node", "--depth", "2"])]
    runtime.calls.clear()
    _run(CodeGraphTool(runtime), {"action": "affected", "query": "Node", "depth": 4})
    assert runtime.calls == [("C:/ws", "affected", ["Node", "--depth", "4"])]


def test_explain_requires_node_and_unknown_action_fails():
    runtime = _FakeRuntime()
    assert not _run(CodeGraphTool(runtime), {"action": "explain"}).ok
    assert not _run(CodeGraphTool(runtime), {"action": "rebuild"}).ok
    assert runtime.calls == []


def test_runtime_error_is_failure_observation():
    runtime = _FakeRuntime(error="no code graph is built for this workspace yet")
    result = _run(CodeGraphTool(runtime), {"action": "query", "query": "x"})
    assert not result.ok
    assert "no code graph is built" in result.error


def test_registration_is_opt_in_and_capability_is_read_only():
    default_names = [tool.name for tool in coding_tools()]
    assert "code_graph" not in default_names
    with_graph = [tool.name for tool in coding_tools(include_graph=True)]
    assert with_graph[-1] == "code_graph"
    assert _TOOL_CAPABILITIES["code_graph"] == "filesystem_read"


def test_prompt_mentions_graph_only_when_available(tmp_path):
    without = coding_system_prompt(tmp_path)
    with_graph = coding_system_prompt(tmp_path, graph_available=True)
    assert "code_graph" not in without
    assert "code_graph" in with_graph
    assert "search_code" in with_graph


def test_dash_prefixed_arguments_are_refused_before_reaching_the_cli():
    """Node names and questions are positional; a flag-shaped value is refused.

    graphify 0.9.31 happens to read these positionally before scanning for
    flags, so "--graph=..." is merely an unmatched node name today. That is a
    property of an external CLI the user installs at a version of their
    choosing, so the boundary is enforced on this side instead.
    """

    from app.graph.runtime import GraphifyError, GraphifyRuntime

    runtime = GraphifyRuntime.__new__(GraphifyRuntime)
    for action, arguments in (
        ("query", ["--graph=/etc/passwd", "--budget", "2000"]),
        ("explain", ["--out"]),
        ("path", ["--graph", "target"]),
        ("affected", ["-x", "--depth", "2"]),
    ):
        with pytest.raises(GraphifyError, match="must not begin with"):
            asyncio.run(_run_query_checks(runtime, action, arguments))


async def _run_query_checks(runtime, action, arguments):
    """Exercise run_query's validation without needing a binary or a graph."""

    import app.graph.runtime as runtime_module

    runtime.resolve_binary = lambda: "graphify"
    original = runtime_module._graph_json
    runtime_module._graph_json = lambda _ws: _AlwaysFile()
    try:
        return await runtime_module.GraphifyRuntime.run_query(
            runtime, ".", action, arguments
        )
    finally:
        runtime_module._graph_json = original


class _AlwaysFile:
    def is_file(self) -> bool:
        return True


def test_god_nodes_action_sends_only_a_bounded_count():
    """The orientation query: no caller text reaches graphify's argv at all."""

    runtime = _FakeRuntime()
    result = _run(CodeGraphTool(runtime), {"action": "god-nodes"})
    assert result.ok
    assert runtime.calls == [("C:/ws", "god-nodes", ["--top", "15"])]


def test_god_nodes_clamps_top_and_refuses_non_integers():
    runtime = _FakeRuntime()
    for supplied, expected in (
        (30, "30"),
        (0, "15"),  # below the floor falls back to the default
        (500, "15"),  # above the ceiling too, rather than clamping to 50
        ("20", "15"),  # a string is not a count
        (True, "15"),  # bool is an int subclass; "--top True" is not a count
        (None, "15"),
    ):
        runtime.calls.clear()
        _run(CodeGraphTool(runtime), {"action": "god-nodes", "top": supplied})
        assert runtime.calls == [("C:/ws", "god-nodes", ["--top", expected])], supplied


def test_the_prompt_names_every_action_the_tool_offers(tmp_path):
    """A prompt that advertises a stale subset wastes the capability.

    The model only reaches for what the prompt tells it exists. When an action
    is added to the tool's enum and not to the prompt section, it is registered,
    permitted, and never called -- which is exactly how `god-nodes` sat unused.
    """

    prompt = coding_system_prompt(tmp_path, graph_available=True)
    actions = CodeGraphTool.parameters["properties"]["action"]["enum"]
    missing = [action for action in actions if action not in prompt]
    assert missing == []
