"""graph_query — structural questions about the workspace, answered from its index.

Read-only and local: the code graph is built from the source with tree-sitter
and kept current as files change. It answers where things are and how they
connect, which a text search can only approximate.
"""

from __future__ import annotations

import asyncio
import json
from typing import Any, ClassVar

from ...codegraph import services
from ...codegraph.runtime import get_codegraph_runtime
from ..base import Tool, ToolContext, ToolResult

_MAX_OUTPUT_CHARS = 24_000


def _workspace_path(name: str) -> str:
    """A workspace-relative path as the graph spells it. Only a leading ``./``
    is dropped: ``.github/x.py`` keeps its dot."""

    path = name.strip().replace("\\", "/")
    while path.startswith("./"):
        path = path[2:]
    return path.lstrip("/")


def _brief(items: list[dict[str, Any]], limit: int = 25) -> list[str]:
    lines = []
    for item in items[:limit]:
        where = (
            f"{item.get('path')}:{item.get('line')}"
            if item.get("line")
            else item.get("path")
        )
        name = item.get("qualname") or item.get("label")
        lines.append(f"{item.get('kind')} {name} — {where or item.get('id')}")
    if len(items) > limit:
        lines.append(f"… and {len(items) - limit} more")
    return lines


def _explain(graph: Any, node: str) -> str:
    """Everything the agent usually asks for about one symbol, in one answer:
    where it is, its signature, who calls it, what it calls, what it is
    tested by and how far a change to it reaches (graphify's ``explain``)."""

    detail = services.details(graph, node)
    attributes = detail.get("attributes") or {}
    where = (
        f"{detail.get('path')}:{detail.get('line')}"
        if detail.get("line")
        else (detail.get("path") or node)
    )
    name = detail.get("qualname") or detail.get("label")
    lines = [f"{detail.get('kind')} {name} — {where}"]
    signature = attributes.get("signature")
    if signature:
        lines.append(f"signature: {signature}")
    doc = str(attributes.get("doc") or attributes.get("docstring") or "").strip()
    if doc:
        lines.append(f"doc: {doc.splitlines()[0][:200]}")
    for title, key, limit in (
        ("called by", "callers", 12),
        ("calls", "callees", 12),
        ("extends", "extends", 6),
        ("subclassed by", "subclasses", 6),
        ("imported by", "imported_by", 10),
        ("contains", "contains", 15),
    ):
        items = detail.get(key) or []
        if items:
            lines.append(f"{title} ({len(items)}):")
            lines.extend(f"  {line}" for line in _brief(items, limit))
    tests = [item.get("path") for item in detail.get("tested_by") or []]
    try:
        reach = services.impact(graph, node, limit=200)
    except KeyError:
        reach = None
    if reach is not None:
        tests = list(dict.fromkeys([*tests, *reach["tests"]]))
        lines.append(
            f"a change here reaches {reach['count']} dependents in "
            f"{reach['file_count']} files"
        )
    lines.append(
        "tests that touch it: "
        + (", ".join(str(t) for t in tests[:15]) or "none found")
    )
    return "\n".join(lines)[:_MAX_OUTPUT_CHARS]


class GraphQueryTool(Tool):
    name = "graph_query"
    aliases = ("code_graph",)
    description = (
        "Answer structural questions from the code graph. Actions: explain (a "
        "symbol's definition, signature, callers, callees and the tests that touch "
        "it, in one call -- start here), find_symbol, callers, callees, path (A to "
        "B), impact (what depends on X, including tests), module_summary, imports, "
        "importers, hotspots, overview. Prefer it to repeated grep; use grep for "
        "exact text."
    )
    parameters: ClassVar[dict[str, object]] = {
        "type": "object",
        "properties": {
            "action": {
                "type": "string",
                "enum": [
                    "explain",
                    "find_symbol",
                    "callers",
                    "callees",
                    "path",
                    "impact",
                    "module_summary",
                    "imports",
                    "importers",
                    "hotspots",
                    "overview",
                ],
            },
            "name": {
                "type": "string",
                "maxLength": 500,
                "description": "Symbol, qualified name or file path.",
            },
            "target": {
                "type": "string",
                "maxLength": 500,
                "description": "path action: where it ends.",
            },
        },
        "required": ["action"],
    }

    async def execute(self, args: dict[str, Any], ctx: ToolContext) -> ToolResult:
        if ctx.workspace_dir is None:
            return ToolResult.failure("graph_query needs a workspace.")
        runtime = get_codegraph_runtime()
        graph = await runtime.graph(ctx.workspace_dir, wait=20.0)
        if graph is None:
            status = await runtime.status(ctx.workspace_dir)
            if status["state"] == "error":
                return ToolResult.failure(
                    f"The code graph could not be built: {status['error']}. Use grep "
                    "and glob instead. The user can build it again from the Graph "
                    "panel."
                )
            progress = status.get("progress") or {}
            return ToolResult.failure(
                "The code graph is still being built "
                f"({progress.get('done', 0)}/{progress.get('total', '?')} files). "
                "Use grep or glob for now."
            )
        action = str(args["action"])
        name = str(args.get("name") or "").strip()

        def run() -> str:
            if action == "overview":
                return json.dumps(services.overview(graph), indent=1)[
                    :_MAX_OUTPUT_CHARS
                ]
            if action == "hotspots":
                found = services.hotspots(graph)
                if not found:
                    return "No hotspots: this workspace has no git history to rank by."
                return "\n".join(
                    [
                        "Files that change most and are largest (commits in the "
                        "last 1,000; lines):",
                        *(
                            f"{item['path']} — {item['churn']} commits, "
                            f"{item['loc']:,} lines"
                            for item in found
                        ),
                    ]
                )
            if not name:
                return "error: this action needs `name`."
            if action == "imports":
                path = _workspace_path(name)
                items = services.imports_of(graph, path)
                if not items:
                    return f"{path} imports nothing the graph could resolve."
                return "\n".join(
                    [
                        f"{path} imports:",
                        *(
                            f"- {item['from']}: "
                            + (", ".join(item["names"]) or "the module itself")
                            + (f" (line {item['lines'][0]})" if item["lines"] else "")
                            for item in items[:60]
                        ),
                    ]
                )
            if action == "find_symbol":
                found = services.find_symbol(graph, name, limit=15)
                if not found:
                    return f"No symbol or file matches {name!r}."
                return "\n".join(
                    f"{item['kind']} {item['qualname'] or item['label']} — "
                    f"{item['path']}:{item['line']}"
                    + (f"\n    {item['signature']}" if item.get("signature") else "")
                    for item in found
                )
            if action == "module_summary":
                summary = services.module_summary(graph, _workspace_path(name))
                return json.dumps(summary, indent=1)[:_MAX_OUTPUT_CHARS]
            node = services.resolve(graph, name)
            if node is None:
                return (
                    f"Nothing in the graph matches {name!r}; try find_symbol or grep."
                )
            if action == "importers":
                items = services.importers_of(graph, node)
                label = graph.nodes[node].get("qualname") or graph.nodes[node].get(
                    "path"
                )
                if not items:
                    return f"Nothing in the indexed code imports {label}."
                return "\n".join(
                    [
                        f"Imported by ({len(items)}):",
                        *(
                            f"- {item['path']}"
                            + (f": {', '.join(item['names'])}" if item["names"] else "")
                            for item in items
                        ),
                    ]
                )
            if action == "explain":
                return _explain(graph, node)
            if action in {"callers", "callees"}:
                detail = services.details(graph, node)
                items = detail["callers" if action == "callers" else "callees"]
                header = f"{action} of {detail['label']} ({detail['path']}):"
                return "\n".join([header, *(_brief(items) or ["(none found)"])])
            if action == "impact":
                result = services.impact(graph, node)
                lines = [
                    f"{result['count']} dependents across {result['file_count']} files "
                    f"(tests: {len(result['tests'])}).",
                    *_brief(result["nodes"], 40),
                ]
                if result["tests"]:
                    lines.append("Tests to run: " + ", ".join(result["tests"][:20]))
                return "\n".join(lines)
            if action == "path":
                target = services.resolve(graph, str(args.get("target") or ""))
                if target is None:
                    return "path needs a `target` that exists in the graph."
                hops = services.path_between(graph, node, target)
                if not hops:
                    return "No connection found between them."
                return " → ".join(
                    f"{hop['qualname'] or hop['label']}"
                    + (f" [{hop['via']['kind']}]" if hop.get("via") else "")
                    for hop in hops
                )
            return f"unknown action: {action}"

        try:
            output = await asyncio.to_thread(run)
        except KeyError:
            return ToolResult.failure(f"{name!r} is not in the code graph.")
        if output.startswith("error:"):
            return ToolResult.failure(output.removeprefix("error: "))
        return ToolResult.success(output)
