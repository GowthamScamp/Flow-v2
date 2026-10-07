"""code_graph — query the workspace's graphify knowledge graph.

Read-only: every action maps to a fixed-argv graphify subcommand run against
the workspace's ``graphify-out/graph.json``. The graph is built and updated in
the background by :class:`app.graph.runtime.GraphifyRuntime`; a missing graph
or binary is a normal failure observation, never a crash.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Any, ClassVar

from ..base import Tool, ToolContext, ToolResult

if TYPE_CHECKING:
    from ...graph.runtime import GraphifyRuntime

_MAX_INPUT_CHARS = 500


class CodeGraphTool(Tool):
    name = "code_graph"
    aliases = ("graph_query",)
    description = (
        "Query the pre-built code knowledge graph of this workspace. Prefer this "
        "over repeated grep for structural questions: action='god-nodes' "
        "lists the most connected nodes, which is the fastest way to orient in an "
        "unfamiliar repository; action='query' answers 'where/how is X "
        "implemented, what calls Y' (BFS over the graph); action='path' finds the "
        "relationship chain between two named nodes; action='explain' describes "
        "one node and its neighbors; action='affected' lists what breaks if a node "
        "changes. Fall back to grep when the graph lacks an answer."
    )
    # Spelled out rather than generated from ``GRAPH_QUERY_ACTIONS`` so the JSON
    # schema the model reads stays legible in one place -- but
    # ``test_graph_action_contract.py`` asserts this enum equals that set, so the
    # two cannot drift.
    parameters: ClassVar[dict[str, object]] = {
        "type": "object",
        "properties": {
            "action": {
                "type": "string",
                "enum": ["query", "path", "explain", "affected", "god-nodes"],
                "description": "Which graph operation to run.",
            },
            "query": {
                "type": "string",
                "description": "The question (query), node name (explain/affected).",
            },
            "source": {"type": "string", "description": "path action: the start node."},
            "target": {"type": "string", "description": "path action: the end node."},
            "depth": {
                "type": "integer",
                "description": (
                    "affected action: reverse traversal depth (1-5, default 2)."
                ),
            },
            "top": {
                "type": "integer",
                "description": (
                    "god-nodes action: how many hubs to list (1-50, default 15)."
                ),
            },
        },
        "required": ["action"],
    }

    def __init__(self, runtime: GraphifyRuntime | None = None) -> None:
        self._runtime = runtime

    def _resolve_runtime(self) -> GraphifyRuntime:
        if self._runtime is not None:
            return self._runtime
        from ...services import get_graphify_runtime

        return get_graphify_runtime()

    async def execute(self, args: dict[str, Any], ctx: ToolContext) -> ToolResult:
        if ctx.workspace_dir is None:
            return ToolResult.failure("code_graph requires a workspace.")
        action = str(args.get("action") or "").strip()

        def clean(key: str) -> str:
            return str(args.get(key) or "").strip()[:_MAX_INPUT_CHARS]

        if action == "query":
            question = clean("query")
            if not question:
                return ToolResult.failure(
                    "action 'query' requires a non-empty 'query'."
                )
            arguments = [question, "--budget", "2000"]
        elif action == "explain":
            node = clean("query")
            if not node:
                return ToolResult.failure(
                    "action 'explain' requires 'query' (the node name)."
                )
            arguments = [node]
        elif action == "affected":
            node = clean("query")
            if not node:
                return ToolResult.failure(
                    "action 'affected' requires 'query' (the node name)."
                )
            depth = args.get("depth")
            depth_value = depth if isinstance(depth, int) and 1 <= depth <= 5 else 2
            arguments = [node, "--depth", str(depth_value)]
        elif action == "path":
            source, target = clean("source"), clean("target")
            if not source or not target:
                return ToolResult.failure(
                    "action 'path' requires both 'source' and 'target'."
                )
            arguments = [source, target]
        elif action == "god-nodes":
            # No caller text at all: the only argument is a bounded count, so
            # nothing here can reach graphify's positional slots.
            top = args.get("top")
            top_value = (
                top
                if isinstance(top, int) and not isinstance(top, bool) and 1 <= top <= 50
                else 15
            )
            arguments = ["--top", str(top_value)]
        else:
            return ToolResult.failure(
                "action must be one of: query, path, explain, affected, god-nodes."
            )

        runtime = self._resolve_runtime()
        try:
            output = await runtime.run_query(ctx.workspace_dir, action, arguments)
        except Exception as exc:
            return ToolResult.failure(f"code_graph failed: {exc}")
        return ToolResult.success(output.strip() or "(the graph returned no output)")
