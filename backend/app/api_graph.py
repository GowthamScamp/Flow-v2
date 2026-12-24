"""Code graph REST: status, search, details, views, connections, path, impact,
insights, export.

Every endpoint addresses a registered workspace by id; the graph is built on
first use and kept current by the runtime's watcher.
"""

from __future__ import annotations

import asyncio
from pathlib import Path
from typing import Annotated, Any, Literal

from fastapi import APIRouter, Depends, HTTPException, Query

from .api_v1 import _workspace_root
from .auth import require_http_auth
from .codegraph import services
from .codegraph.index import CodeGraph
from .codegraph.runtime import get_codegraph_runtime
from .codegraph.schemas import (
    CodeGraphDetails,
    CodeGraphEdgeDetails,
    CodeGraphImpact,
    CodeGraphImpactRequest,
    CodeGraphInsights,
    CodeGraphModule,
    CodeGraphOverview,
    CodeGraphSearchResponse,
    CodeGraphStatus,
    CodeGraphView,
)
from .codegraph.source import read_lines

router = APIRouter(prefix="/api/v1", dependencies=[Depends(require_http_auth)])
_Hidden = Literal["tests", "vendored", "generated", "external"]


async def _root(workspace_id: str) -> Path:
    return await asyncio.to_thread(_workspace_root, workspace_id)


async def _graph(workspace_id: str) -> CodeGraph:
    runtime = get_codegraph_runtime()
    root = await _root(workspace_id)
    graph = await runtime.graph(root, wait=1.0)
    if graph is None:
        status = await runtime.status(root)
        if status["state"] == "error":
            # "Try again shortly" would never come true: say what went wrong.
            raise HTTPException(
                status_code=409,
                detail={
                    "code": "graph_failed",
                    "message": "The code graph could not be built: "
                    f"{status['error']} Build it again from the Graph panel.",
                },
            )
        raise HTTPException(
            status_code=409,
            detail={
                "code": "graph_building",
                "message": "The code graph is still being built. Try again shortly.",
            },
        )
    return graph


def _node(graph: CodeGraph, reference: str) -> str:
    node = services.resolve(graph, reference)
    if node is None:
        raise HTTPException(
            status_code=404,
            detail={
                "code": "graph_node_not_found",
                "message": f"Nothing in the code graph matches {reference[:200]!r}.",
            },
        )
    return node


@router.get("/workspaces/{workspace_id}/codegraph/status")
async def graph_status(workspace_id: str) -> CodeGraphStatus:
    runtime = get_codegraph_runtime()
    return CodeGraphStatus.model_validate(
        await runtime.status(await _root(workspace_id))
    )


@router.post("/workspaces/{workspace_id}/codegraph/build")
async def graph_build(workspace_id: str) -> CodeGraphStatus:
    runtime = get_codegraph_runtime()
    root = await _root(workspace_id)
    await runtime.rebuild(root)
    return CodeGraphStatus.model_validate(await runtime.status(root))


@router.get("/workspaces/{workspace_id}/codegraph/search")
async def graph_search(
    workspace_id: str,
    q: str = Query(min_length=1, max_length=200),
    limit: int = Query(default=20, ge=1, le=100),
) -> CodeGraphSearchResponse:
    graph = await _graph(workspace_id)
    results = await asyncio.to_thread(services.search, graph, q, limit=limit)
    return CodeGraphSearchResponse.model_validate({"results": results})


@router.get("/workspaces/{workspace_id}/codegraph/node")
async def graph_node(
    workspace_id: str, id: str = Query(min_length=1, max_length=2_000)
) -> CodeGraphDetails:
    graph = await _graph(workspace_id)
    detail = await asyncio.to_thread(services.details, graph, _node(graph, id))
    return CodeGraphDetails.model_validate(detail)


@router.get("/workspaces/{workspace_id}/codegraph/view")
async def graph_view(
    workspace_id: str,
    level: Literal["clusters", "folders", "files", "symbols"] = "files",
    focus: str | None = Query(default=None, max_length=2_000),
    depth: int = Query(default=1, ge=1, le=4),
    hide: Annotated[list[_Hidden] | None, Query()] = None,
    limit: int = Query(default=1_500, ge=10, le=services.MAX_VIEW_NODES),
) -> CodeGraphView:
    graph = await _graph(workspace_id)
    resolved = focus
    if focus and not focus.startswith(("community:", "file:", "sym:", "dir:", "pkg:")):
        resolved = _node(graph, focus)
    try:
        projection = await asyncio.to_thread(
            services.view,
            graph,
            level=level,
            focus=resolved,
            depth=depth,
            hide=hide or [],
            limit=limit,
        )
    except KeyError as exc:
        # A file deleted or renamed since the map was drawn.
        raise HTTPException(
            status_code=404,
            detail={
                "code": "graph_node_not_found",
                "message": "That is no longer in the code graph. Go back to the "
                "whole map.",
            },
        ) from exc
    return CodeGraphView.model_validate(projection)


@router.get("/workspaces/{workspace_id}/codegraph/edge")
async def graph_edge(
    workspace_id: str,
    source: str = Query(min_length=1, max_length=2_000),
    target: str = Query(min_length=1, max_length=2_000),
) -> CodeGraphEdgeDetails:
    """Why two drawn nodes connect: imports with their names, calls, lines."""

    root = await _root(workspace_id)
    graph = await _graph(workspace_id)

    def explain() -> dict[str, Any]:
        found = services.edge_details(graph, source, target)
        texts = read_lines(
            root, ((item["path"], item["line"]) for item in found["occurrences"])
        )
        for item in found["occurrences"]:
            item["text"] = texts.get((item["path"], item["line"]))
        return found

    try:
        details = await asyncio.to_thread(explain)
    except KeyError as exc:
        raise HTTPException(
            status_code=404,
            detail={
                "code": "graph_node_not_found",
                "message": "One end of that connection is not in the code graph.",
            },
        ) from exc
    return CodeGraphEdgeDetails.model_validate(details)


@router.get("/workspaces/{workspace_id}/codegraph/impact")
async def graph_impact(
    workspace_id: str,
    id: str = Query(min_length=1, max_length=2_000),
    depth: int = Query(default=6, ge=1, le=12),
) -> CodeGraphImpact:
    graph = await _graph(workspace_id)
    result = await asyncio.to_thread(
        services.impact, graph, _node(graph, id), depth=depth
    )
    return CodeGraphImpact.model_validate(result)


@router.post("/workspaces/{workspace_id}/codegraph/impact")
async def graph_impact_of_files(
    workspace_id: str, request: CodeGraphImpactRequest
) -> CodeGraphImpact:
    """What depends on any of these files: the blast radius of a set of edits."""

    graph = await _graph(workspace_id)
    paths = [path.replace("\\", "/").removeprefix("./") for path in request.paths]
    result = await asyncio.to_thread(services.impact_of_files, graph, paths)
    return CodeGraphImpact.model_validate(result)


@router.get("/workspaces/{workspace_id}/codegraph/insights")
async def graph_insights(workspace_id: str) -> CodeGraphInsights:
    graph = await _graph(workspace_id)
    return CodeGraphInsights.model_validate(
        await asyncio.to_thread(services.insights, graph)
    )


@router.get("/workspaces/{workspace_id}/codegraph/overview")
async def graph_overview(workspace_id: str) -> CodeGraphOverview:
    """An architecture summary computed locally; no model is involved."""

    graph = await _graph(workspace_id)
    return CodeGraphOverview.model_validate(
        await asyncio.to_thread(services.overview, graph)
    )


@router.get("/workspaces/{workspace_id}/codegraph/module")
async def graph_module(
    workspace_id: str, path: str = Query(min_length=1, max_length=2_000)
) -> CodeGraphModule:
    graph = await _graph(workspace_id)
    try:
        summary = await asyncio.to_thread(services.module_summary, graph, path)
    except KeyError as exc:
        raise HTTPException(
            status_code=404,
            detail={
                "code": "graph_node_not_found",
                "message": "That file is not in the code graph.",
            },
        ) from exc
    return CodeGraphModule.model_validate(summary)


__all__ = ["router"]
