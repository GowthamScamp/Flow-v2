"""Questions about a workspace graph, with bounded answers.

Every function takes an immutable snapshot of the graph (a networkx DiGraph
from ``WorkspaceIndex.snapshot``) and returns plain data small enough for a
REST response or a tool result.
"""

from __future__ import annotations

from collections import Counter, deque
from collections.abc import Iterable
from io import BytesIO
from pathlib import PurePosixPath
from typing import Any

import networkx as nx
from rapidfuzz import fuzz, process

from .index import CodeGraph

SYMBOL_KINDS = frozenset(
    {"class", "interface", "type", "function", "method", "constant"}
)
CODE_EDGES = frozenset({"imports", "calls", "extends", "implements", "tests"})
MAX_VIEW_NODES = 2_500


def _node(graph: CodeGraph, node: str, **extra: Any) -> dict[str, Any]:
    data = graph.nodes[node]
    return {
        "id": node,
        "kind": data.get("kind"),
        "label": data.get("label"),
        "qualname": data.get("qualname") or None,
        "path": data.get("path") or None,
        "line": data.get("line"),
        **extra,
    }


def _code_graph(graph: CodeGraph) -> CodeGraph:
    """Only code relationships (no containment)."""

    view: CodeGraph = nx.DiGraph()
    view.add_nodes_from(graph.nodes(data=True))
    view.add_edges_from(
        (u, v, d) for u, v, d in graph.edges(data=True) if d.get("kind") in CODE_EDGES
    )
    return view


# -- search and details ------------------------------------------------------


def search(graph: CodeGraph, query: str, *, limit: int = 20) -> list[dict[str, Any]]:
    """Fuzzy match over symbol names, qualified names and file paths."""

    query = query.strip()
    if not query:
        return []
    choices: dict[str, str] = {}
    for node, data in graph.nodes(data=True):
        kind = data.get("kind")
        if kind in SYMBOL_KINDS:
            choices[node] = str(data.get("qualname") or data.get("label"))
        elif kind == "file":
            choices[node] = str(data.get("path"))
    matches = process.extract(
        query, choices, scorer=fuzz.WRatio, limit=max(limit * 3, limit), score_cutoff=55
    )
    ranked = []
    for _text, score, node in matches:
        data = graph.nodes[node]
        label = str(data.get("label", ""))
        # Exact and prefix name matches first; then fuzzy score; then importance.
        boost = (
            30
            if label.lower() == query.lower()
            else 12
            if label.lower().startswith(query.lower())
            else 0
        )
        ranked.append((score + boost + min(graph.degree(node), 30) * 0.2, node))
    ranked.sort(reverse=True)
    return [
        _node(
            graph,
            node,
            score=round(score, 1),
            signature=graph.nodes[node].get("signature"),
        )
        for score, node in ranked[:limit]
    ]


def _related(
    graph: CodeGraph, node: str, *, incoming: bool, kinds: set[str], limit: int = 50
) -> list[dict[str, Any]]:
    edges = (
        graph.in_edges(node, data=True)
        if incoming
        else graph.out_edges(node, data=True)
    )
    found = []
    for u, v, data in edges:
        if data.get("kind") in kinds:
            found.append(_node(graph, u if incoming else v, edge=data.get("kind")))
            if len(found) >= limit:
                break
    return found


def details(graph: CodeGraph, node: str) -> dict[str, Any]:
    if not graph.has_node(node):
        raise KeyError(node)
    data = dict(graph.nodes[node])
    is_file = data.get("kind") == "file"
    contains = [
        _node(graph, child)
        for _, child, d in graph.out_edges(node, data=True)
        if d.get("kind") == "contains"
    ][:200]
    tested_by = _related(
        graph,
        node if is_file else f"file:{data.get('path')}",
        incoming=True,
        kinds={"tests"},
    )
    return {
        **_node(graph, node),
        "attributes": {k: v for k, v in data.items() if k not in {"label"}},
        "callers": _related(graph, node, incoming=True, kinds={"calls"}),
        "callees": _related(graph, node, incoming=False, kinds={"calls"}),
        "imports": _related(graph, node, incoming=False, kinds={"imports"})
        if is_file
        else [],
        "imported_by": _related(graph, node, incoming=True, kinds={"imports"})
        if is_file
        else [],
        "extends": _related(
            graph, node, incoming=False, kinds={"extends", "implements"}
        ),
        "subclasses": _related(
            graph, node, incoming=True, kinds={"extends", "implements"}
        ),
        "tested_by": tested_by,
        "contains": contains,
    }


def find_symbol(
    graph: CodeGraph, name: str, *, limit: int = 10
) -> list[dict[str, Any]]:
    """Exact symbol names first, then fuzzy matches."""

    exact = [
        _node(graph, node, signature=data.get("signature"))
        for node, data in graph.nodes(data=True)
        if data.get("kind") in SYMBOL_KINDS
        and (data.get("label") == name or data.get("qualname") == name)
    ]
    return exact[:limit] if exact else search(graph, name, limit=limit)


def resolve(graph: CodeGraph, reference: str) -> str | None:
    """A node id from an id, a workspace path, a qualified name or a name."""

    if graph.has_node(reference):
        return reference
    if graph.has_node(f"file:{reference}"):
        return f"file:{reference}"
    found = find_symbol(graph, reference, limit=1)
    return str(found[0]["id"]) if found else None


# -- relationships -----------------------------------------------------------


def neighbourhood(
    graph: CodeGraph, node: str, *, depth: int = 1, limit: int = 300
) -> set[str]:
    code = _code_graph(graph).to_undirected(as_view=True)
    seen = {node}
    frontier = deque([(node, 0)])
    while frontier and len(seen) < limit:
        current, distance = frontier.popleft()
        if distance >= depth:
            continue
        for neighbour in code.neighbors(current):
            if neighbour not in seen:
                seen.add(neighbour)
                frontier.append((neighbour, distance + 1))
                if len(seen) >= limit:
                    break
    return seen


def path_between(graph: CodeGraph, source: str, target: str) -> list[dict[str, Any]]:
    """The shortest chain of code relationships, followed in either direction."""

    code = _code_graph(graph)
    # A file reaches its own symbols (and they reach what they call).
    code.add_edges_from(
        (u, v, d)
        for u, v, d in graph.edges(data=True)
        if d.get("kind") == "contains" and str(u).startswith(("file:", "sym:"))
    )
    try:
        nodes = nx.shortest_path(code, source, target)
    except (nx.NetworkXNoPath, nx.NodeNotFound):
        try:
            nodes = nx.shortest_path(code.to_undirected(as_view=True), source, target)
        except (nx.NetworkXNoPath, nx.NodeNotFound):
            return []
    hops = []
    for index, node in enumerate(nodes):
        edge = None
        if index:
            previous = nodes[index - 1]
            data = (
                code.get_edge_data(previous, node)
                or code.get_edge_data(node, previous)
                or {}
            )
            edge = {
                "kind": data.get("kind"),
                "direction": "forward" if code.has_edge(previous, node) else "backward",
            }
        hops.append(_node(graph, node, via=edge))
    return hops


def impact(
    graph: CodeGraph, node: str, *, depth: int = 6, limit: int = 500
) -> dict[str, Any]:
    """Everything that depends on ``node``, transitively: callers, importers,
    subclasses."""

    if not graph.has_node(node):
        raise KeyError(node)
    code = _code_graph(graph)
    starts = {node}
    if graph.nodes[node].get("kind") == "file":
        # A file's impact includes what depends on its symbols.
        starts.update(
            child
            for _, child, d in graph.out_edges(node, data=True)
            if d.get("kind") == "contains"
        )
    distance = {start: 0 for start in starts}
    frontier = deque(starts)
    while frontier:
        current = frontier.popleft()
        if distance[current] >= depth:
            continue
        for predecessor in code.predecessors(current):
            if predecessor not in distance:
                distance[predecessor] = distance[current] + 1
                frontier.append(predecessor)
    affected = [n for n in distance if n not in starts]
    files = sorted(
        {
            str(graph.nodes[n].get("path"))
            for n in affected
            if graph.nodes[n].get("path")
        }
    )
    affected.sort(key=lambda n: (distance[n], str(n)))
    return {
        "count": len(affected),
        "files": files[:limit],
        "file_count": len(files),
        "tests": sorted(
            {f for f in files if graph.nodes.get(f"file:{f}", {}).get("test")}
        ),
        "nodes": [_node(graph, n, distance=distance[n]) for n in affected[:limit]],
    }


# -- whole-graph analysis ----------------------------------------------------


def _file_graph(graph: CodeGraph) -> CodeGraph:
    """Files as nodes, imports plus cross-file calls as weighted edges."""

    files: CodeGraph = nx.DiGraph()
    for node, data in graph.nodes(data=True):
        if data.get("kind") == "file":
            files.add_node(node, **data)
    for u, v, data in graph.edges(data=True):
        if data.get("kind") not in CODE_EDGES:
            continue
        a = u if str(u).startswith("file:") else f"file:{graph.nodes[u].get('path')}"
        b = v if str(v).startswith("file:") else f"file:{graph.nodes[v].get('path')}"
        if a == b or not files.has_node(a) or not files.has_node(b):
            continue
        weight = files.get_edge_data(a, b, {}).get("weight", 0) + 1
        files.add_edge(a, b, weight=weight, kind=data.get("kind"))
    return files


def pagerank(
    graph: CodeGraph, *, damping: float = 0.85, iterations: int = 40
) -> dict[str, float]:
    """Power iteration over code edges (no SciPy needed)."""

    code = _code_graph(graph)
    nodes = list(code.nodes)
    if not nodes:
        return {}
    count = len(nodes)
    rank = dict.fromkeys(nodes, 1.0 / count)
    out_degree = {node: code.out_degree(node) for node in nodes}
    for _ in range(iterations):
        dangling = damping * sum(rank[n] for n in nodes if out_degree[n] == 0) / count
        updated = dict.fromkeys(nodes, (1.0 - damping) / count + dangling)
        for node in nodes:
            if out_degree[node]:
                share = damping * rank[node] / out_degree[node]
                for target in code.successors(node):
                    updated[target] += share
        rank = updated
    return rank


def communities(graph: CodeGraph) -> list[dict[str, Any]]:
    """Louvain clusters of files, each named after its dominant directory."""

    files = _file_graph(graph)
    if files.number_of_nodes() == 0:
        return []
    groups = nx.community.louvain_communities(
        files.to_undirected(), weight="weight", seed=7, resolution=1.0
    )
    result = []
    for index, members in enumerate(sorted(groups, key=len, reverse=True)):
        directories = Counter(
            str(files.nodes[m].get("directory") or ".") for m in members
        )
        top_dir, _ = directories.most_common(1)[0]
        result.append(
            {
                "id": f"community:{index}",
                "name": top_dir if top_dir != "." else "root",
                "size": len(members),
                "files": sorted(str(m)[5:] for m in members),
            }
        )
    return result


def import_cycles(graph: CodeGraph, *, limit: int = 50) -> list[list[str]]:
    imports: CodeGraph = nx.DiGraph(
        (u, v)
        for u, v, d in graph.edges(data=True)
        if d.get("kind") == "imports"
        and str(u).startswith("file:")
        and str(v).startswith("file:")
    )
    cycles = [
        sorted(str(n)[5:] for n in component)
        for component in nx.strongly_connected_components(imports)
        if len(component) > 1
    ]
    cycles.sort(key=len, reverse=True)
    return cycles[:limit]


def insights(graph: CodeGraph) -> dict[str, Any]:
    files = _file_graph(graph)
    ranks = pagerank(graph)
    file_ranks = sorted(
        ((ranks.get(node, 0.0), node) for node in files.nodes), reverse=True
    )
    entry_names = {"main", "index", "app", "__main__", "server", "cli", "manage"}
    entry_points = [
        str(node)[5:]
        for node in files.nodes
        if files.in_degree(node) == 0
        and (
            PurePosixPath(str(node)[5:]).stem in entry_names
            or files.out_degree(node) > 0
        )
        and not files.nodes[node].get("test")
    ][:30]
    hubs = [
        _node(graph, node, degree=graph.degree(node), rank=round(score * 1000, 3))
        for score, node in file_ranks[:15]
    ]
    orphans = [
        _node(graph, node)
        for node, data in graph.nodes(data=True)
        if data.get("kind") in {"function", "method", "class"}
        and not data.get("exported")
        and not data.get("test")
        and not any(
            d.get("kind") in {"calls", "extends", "implements"}
            for _, _, d in graph.in_edges(node, data=True)
        )
        and not str(data.get("label", "")).startswith("__")
    ][:50]
    return {
        "entry_points": entry_points,
        "hubs": hubs,
        "cycles": import_cycles(graph),
        "orphans": orphans,
        "communities": [
            {k: v for k, v in item.items() if k != "files"}
            | {"sample": item["files"][:5]}
            for item in communities(graph)[:12]
        ],
    }


def module_summary(graph: CodeGraph, path: str) -> dict[str, Any]:
    node = f"file:{path}"
    if not graph.has_node(node):
        raise KeyError(path)
    data = graph.nodes[node]
    symbols = [
        _node(
            graph,
            child,
            signature=graph.nodes[child].get("signature"),
            doc=graph.nodes[child].get("doc"),
        )
        for _, child, d in graph.out_edges(node, data=True)
        if d.get("kind") == "contains"
    ]
    return {
        "path": path,
        "language": data.get("language"),
        "loc": data.get("loc"),
        "churn": data.get("churn"),
        "symbols": symbols[:100],
        "imports": [
            item["path"] or item["label"]
            for item in _related(graph, node, incoming=False, kinds={"imports"})
        ],
        "imported_by": [
            item["path"]
            for item in _related(graph, node, incoming=True, kinds={"imports"})
        ],
        "tested_by": [
            item["path"]
            for item in _related(graph, node, incoming=True, kinds={"tests"})
        ],
    }


def overview(graph: CodeGraph) -> dict[str, Any]:
    """An architecture summary computed locally (no model)."""

    languages = Counter(
        str(data.get("language"))
        for _, data in graph.nodes(data=True)
        if data.get("kind") == "file"
    )
    packages = Counter(
        str(v)[4:]
        for _, v, d in graph.edges(data=True)
        if d.get("kind") == "imports" and str(v).startswith("pkg:")
    )
    found = insights(graph)
    return {
        "languages": dict(languages.most_common()),
        "external_packages": [name for name, _ in packages.most_common(20)],
        "areas": found["communities"],
        "entry_points": found["entry_points"][:10],
        "hubs": [hub["path"] for hub in found["hubs"][:10]],
        "cycles": len(found["cycles"]),
    }


# -- projections for the UI --------------------------------------------------


def _hidden(data: dict[str, Any], hide: set[str]) -> bool:
    return bool(
        ("tests" in hide and data.get("test"))
        or ("vendored" in hide and data.get("vendored"))
        or ("generated" in hide and data.get("generated"))
    )


def view(
    graph: CodeGraph,
    *,
    level: str = "files",
    focus: str | None = None,
    depth: int = 1,
    hide: Iterable[str] = (),
    limit: int = 1_500,
) -> dict[str, Any]:
    """A bounded slice of the graph for drawing.

    ``clusters``: one node per community, edges aggregated. ``files``: files
    and packages with import/call edges. ``symbols``: the symbols inside one
    file or community (``focus``), or around one node when ``focus`` is a node.
    """

    hide_set = set(hide)
    limit = max(1, min(limit, MAX_VIEW_NODES))
    ranks = pagerank(graph)
    comms = communities(graph)
    community_of: dict[str, int] = {}
    for index, item in enumerate(comms):
        for path in item["files"]:
            community_of[path] = index

    def decorate(node: str) -> dict[str, Any]:
        data = graph.nodes[node]
        path = str(data.get("path") or "")
        return {
            "id": node,
            "label": data.get("label"),
            "kind": data.get("kind"),
            "path": path or None,
            "line": data.get("line"),
            "language": data.get("language") or None,
            "directory": data.get("directory") or None,
            "community": community_of.get(path),
            "degree": graph.degree(node),
            "rank": round(ranks.get(node, 0.0) * 1000, 4),
            "loc": data.get("loc") or 0,
            "test": bool(data.get("test")),
        }

    if level == "clusters":
        files = _file_graph(graph)
        nodes = [
            {
                "id": item["id"],
                "label": item["name"],
                "kind": "community",
                "community": index,
                "degree": item["size"],
                "rank": item["size"],
                "loc": sum(
                    graph.nodes[f"file:{p}"].get("loc", 0) for p in item["files"]
                ),
                "size": item["size"],
            }
            for index, item in enumerate(comms)
        ]
        weights: Counter[tuple[int, int]] = Counter()
        for u, v, d in files.edges(data=True):
            a, b = community_of.get(str(u)[5:]), community_of.get(str(v)[5:])
            if a is not None and b is not None and a != b:
                weights[(a, b)] += int(d.get("weight", 1))
        edges = [
            {
                "source": f"community:{a}",
                "target": f"community:{b}",
                "kind": "depends",
                "weight": w,
            }
            for (a, b), w in weights.most_common(2_000)
        ]
        return {"level": level, "nodes": nodes, "edges": edges, "truncated": False}

    if level == "symbols" and focus:
        if focus.startswith("community:"):
            index = int(focus.split(":", 1)[1])
            members = set(comms[index]["files"]) if index < len(comms) else set()
            selected = {
                n
                for n, d in graph.nodes(data=True)
                if str(d.get("path") or "") in members
                and d.get("kind") in SYMBOL_KINDS | {"file"}
            }
        elif focus.startswith("file:"):
            selected = {focus} | {
                n
                for n, d in graph.nodes(data=True)
                if d.get("path") == focus[5:] and d.get("kind") in SYMBOL_KINDS
            }
            selected |= {
                v
                for n in list(selected)
                for _, v, d in graph.out_edges(n, data=True)
                if d.get("kind") in CODE_EDGES
            }
            selected |= {
                u
                for n in list(selected)
                for u, _, d in graph.in_edges(n, data=True)
                if d.get("kind") in CODE_EDGES
            }
        else:
            selected = neighbourhood(graph, focus, depth=depth, limit=limit)
    elif focus and graph.has_node(focus):
        selected = neighbourhood(graph, focus, depth=depth, limit=limit)
    else:
        selected = {
            n for n, d in graph.nodes(data=True) if d.get("kind") in {"file", "package"}
        }
    selected = {n for n in selected if not _hidden(graph.nodes[n], hide_set)}
    truncated = len(selected) > limit
    if truncated:
        selected = set(
            sorted(selected, key=lambda n: ranks.get(n, 0.0), reverse=True)[:limit]
        )
    edges = []
    if level == "files" and not focus:
        files = _file_graph(graph)
        for u, v, d in files.edges(data=True):
            if u in selected and v in selected:
                edges.append(
                    {
                        "source": u,
                        "target": v,
                        "kind": d.get("kind"),
                        "weight": d.get("weight", 1),
                    }
                )
        for u, v, d in graph.edges(data=True):
            if (
                d.get("kind") == "imports"
                and u in selected
                and str(v).startswith("pkg:")
                and v in selected
            ):
                edges.append({"source": u, "target": v, "kind": "imports", "weight": 1})
    else:
        for u, v, d in graph.edges(data=True):
            if (
                u in selected
                and v in selected
                and d.get("kind") in CODE_EDGES | {"contains"}
            ):
                edges.append(
                    {"source": u, "target": v, "kind": d.get("kind"), "weight": 1}
                )
    return {
        "level": level,
        "nodes": [decorate(n) for n in selected],
        "edges": edges[:20_000],
        "truncated": truncated,
    }


def export_graphml(graph: CodeGraph) -> bytes:
    clean: CodeGraph = nx.DiGraph()
    for node, data in graph.nodes(data=True):
        clean.add_node(
            node,
            **{
                k: (v if isinstance(v, (str, int, float, bool)) else str(v))
                for k, v in data.items()
                if v is not None
            },
        )
    clean.add_edges_from(
        (u, v, {"kind": d.get("kind", "")}) for u, v, d in graph.edges(data=True)
    )
    buffer = BytesIO()
    nx.write_graphml(clean, buffer)
    return buffer.getvalue()


def export_json(graph: CodeGraph) -> dict[str, Any]:
    return {
        "format": "open-friday-codegraph/1",
        "nodes": [
            {"id": n, **{k: v for k, v in d.items() if v is not None}}
            for n, d in graph.nodes(data=True)
        ],
        "edges": [
            {"source": u, "target": v, "kind": d.get("kind")}
            for u, v, d in graph.edges(data=True)
        ],
    }
