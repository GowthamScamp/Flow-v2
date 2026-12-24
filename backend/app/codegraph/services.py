"""Questions about a workspace graph, with bounded answers.

Every function takes an immutable snapshot of the graph (a networkx DiGraph
from ``WorkspaceIndex.snapshot``) and returns plain data small enough for a
REST response or a tool result. Whole-graph analyses (PageRank, communities,
the file graph) are computed once per frozen snapshot and reused by every
question about it.
"""

from __future__ import annotations

import math
import re
import threading
from collections import Counter, deque
from collections.abc import Callable, Iterable
from pathlib import PurePosixPath
from typing import Any, TypeVar
from weakref import WeakKeyDictionary

import networkx as nx
from rapidfuzz import fuzz, process

from .index import CodeGraph

SYMBOL_KINDS = frozenset(
    {"class", "interface", "type", "function", "method", "constant"}
)
CODE_EDGES = frozenset({"imports", "calls", "extends", "implements", "tests"})
MAX_VIEW_NODES = 2_500
#: Relationships and occurrences one connection's details list.
MAX_EDGE_ITEMS = 30
#: Symbols a file's outline lists, all levels together.
MAX_OUTLINE_ITEMS = 300
#: Characters the agent's repository map may take (about 1,500 tokens).
REPO_MAP_CHARS = 6_000
#: File names that say little about what an area does.
_PLAIN_STEMS = frozenset({"__init__", "index", "mod", "main", "lib"})
#: With more groups than this, the small ones fold into one area.
_FOLD_AREAS_ABOVE = 8
_MIN_AREA_FILES = 3
_MAX_AREAS = 24
#: The area holding the groups too small to stand alone.
FOLDED_AREA_NAME = "Smaller groups"

#: A node's own id, as against a name to look for (``ns::f`` is a name).
_NODE_ID = re.compile(r"(?:file|sym|dir|pkg|community):(?!:)")

_T = TypeVar("_T")
_cache_lock = threading.Lock()
_PAGERANK: WeakKeyDictionary[CodeGraph, dict[str, float]] = WeakKeyDictionary()
_COMMUNITIES: WeakKeyDictionary[CodeGraph, list[dict[str, Any]]] = WeakKeyDictionary()
_FILE_GRAPHS: WeakKeyDictionary[CodeGraph, CodeGraph] = WeakKeyDictionary()


def _memo(
    cache: WeakKeyDictionary[CodeGraph, _T],
    graph: CodeGraph,
    compute: Callable[[], _T],
) -> _T:
    """``compute()`` once per frozen snapshot; every time for a graph that may
    still change."""

    if not nx.is_frozen(graph):
        return compute()
    with _cache_lock:
        if graph in cache:
            return cache[graph]
    value = compute()
    with _cache_lock:
        return cache.setdefault(graph, value)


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


def _excluded(data: dict[str, Any]) -> bool:
    return bool(data.get("test") or data.get("vendored") or data.get("generated"))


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
            extra: dict[str, Any] = {"edge": data.get("kind")}
            if data.get("names"):
                extra["names"] = list(data["names"])
            found.append(_node(graph, u if incoming else v, **extra))
            if len(found) >= limit:
                break
    return found


def _symbol_importers(
    graph: CodeGraph, node: str, *, limit: int = 50
) -> list[dict[str, Any]]:
    """Files that import a symbol by name (its top-level name, for a method)."""

    data = graph.nodes[node]
    path = data.get("path")
    qualname = str(data.get("qualname") or data.get("label") or "")
    top = qualname.split(".", 1)[0]
    if not path or not top:
        return []
    found = []
    for u, _v, edge in graph.in_edges(f"file:{path}", data=True):
        if edge.get("kind") in {"imports", "tests"} and top in (
            edge.get("names") or ()
        ):
            found.append(_node(graph, u, edge="imports", names=[top]))
            if len(found) >= limit:
                break
    return found


def _outline(graph: CodeGraph, node: str, budget: list[int]) -> list[dict[str, Any]]:
    """A file's or class's symbols, nested by containment, in line order."""

    children = [
        child
        for _, child, d in graph.out_edges(node, data=True)
        if d.get("kind") == "contains" and str(child).startswith("sym:")
    ]
    children.sort(key=lambda child: int(graph.nodes[child].get("line") or 0))
    items: list[dict[str, Any]] = []
    for child in children:
        if budget[0] <= 0:
            break
        budget[0] -= 1
        data = graph.nodes[child]
        items.append(
            {
                "id": child,
                "label": data.get("label"),
                "kind": data.get("kind"),
                "line": data.get("line"),
                "end_line": data.get("end_line"),
                "signature": data.get("signature") or None,
                "children": _outline(graph, child, budget),
            }
        )
    return items


def _metrics(graph: CodeGraph, node: str) -> dict[str, int]:
    data = graph.nodes[node]
    path = data.get("path")
    churn = data.get("churn")
    if churn is None and path:
        churn = graph.nodes.get(f"file:{path}", {}).get("churn")
    return {
        "loc": int(data.get("loc") or 0),
        "churn": int(churn or 0),
        "fan_in": sum(
            1
            for _, _, d in graph.in_edges(node, data=True)
            if d.get("kind") in CODE_EDGES
        ),
        "fan_out": sum(
            1
            for _, _, d in graph.out_edges(node, data=True)
            if d.get("kind") in CODE_EDGES
        ),
    }


def details(graph: CodeGraph, node: str) -> dict[str, Any]:
    if not graph.has_node(node):
        raise KeyError(node)
    data = dict(graph.nodes[node])
    kind = data.get("kind")
    is_file = kind == "file"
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
    if is_file:
        imported_by = _related(graph, node, incoming=True, kinds={"imports"})
    elif kind in SYMBOL_KINDS:
        imported_by = _symbol_importers(graph, node)
    else:
        imported_by = []
    return {
        **_node(graph, node),
        "attributes": {k: v for k, v in data.items() if k not in {"label"}},
        "callers": _related(graph, node, incoming=True, kinds={"calls"}),
        "callees": _related(graph, node, incoming=False, kinds={"calls"}),
        "imports": _related(graph, node, incoming=False, kinds={"imports", "tests"})
        if is_file
        else [],
        "imported_by": imported_by,
        "extends": _related(
            graph, node, incoming=False, kinds={"extends", "implements"}
        ),
        "subclasses": _related(
            graph, node, incoming=True, kinds={"extends", "implements"}
        ),
        "tested_by": tested_by,
        "contains": contains,
        "outline": _outline(graph, node, [MAX_OUTLINE_ITEMS])
        if is_file or kind in {"class", "interface", "type"}
        else [],
        "metrics": _metrics(graph, node) if is_file or kind in SYMBOL_KINDS else None,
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
    if _NODE_ID.match(reference):
        # The id of something gone. The closest name is something else, and was
        # shown under this one's.
        return None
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


def _impact(
    graph: CodeGraph,
    starts: set[str],
    *,
    depth: int,
    limit: int,
    exclude: set[str] | None = None,
) -> dict[str, Any]:
    code = _code_graph(graph)
    seeds = set(starts)
    # A file's impact includes what depends on its symbols, and a class's what
    # depends on its methods: everything they contain, however deep.
    inner = [n for n in starts if graph.nodes[n].get("kind") != "directory"]
    while inner:
        for _, child, d in graph.out_edges(inner.pop(), data=True):
            if d.get("kind") == "contains" and child not in seeds:
                seeds.add(child)
                inner.append(child)
    distance = dict.fromkeys(seeds, 0)
    frontier = deque(seeds)
    while frontier:
        current = frontier.popleft()
        if distance[current] >= depth:
            continue
        for predecessor in code.predecessors(current):
            if predecessor not in distance:
                distance[predecessor] = distance[current] + 1
                frontier.append(predecessor)
    affected = [n for n in distance if n not in seeds]
    files = sorted(
        {
            str(graph.nodes[n].get("path"))
            for n in affected
            if graph.nodes[n].get("path")
        }
        - (exclude or set())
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


def impact(
    graph: CodeGraph, node: str, *, depth: int = 6, limit: int = 500
) -> dict[str, Any]:
    """Everything that depends on ``node``, transitively: callers, importers,
    subclasses."""

    if not graph.has_node(node):
        raise KeyError(node)
    return _impact(graph, {node}, depth=depth, limit=limit)


def impact_of_files(
    graph: CodeGraph, paths: Iterable[str], *, depth: int = 6, limit: int = 500
) -> dict[str, Any]:
    """What depends on any of these files (changed files, say), and the tests
    among it. The files themselves are listed as ``changed``, not as
    dependents."""

    present = sorted({p for p in paths if graph.has_node(f"file:{p}")})
    if not present:
        return {
            "count": 0,
            "files": [],
            "file_count": 0,
            "tests": [],
            "nodes": [],
            "changed": [],
        }
    found = _impact(
        graph,
        {f"file:{p}" for p in present},
        depth=depth,
        limit=limit,
        exclude=set(present),
    )
    return {**found, "changed": present}


# -- connections -------------------------------------------------------------


def _members(graph: CodeGraph, node: str) -> set[str]:
    """The nodes a drawn node stands for: a file with its symbols, a class with
    its members, a folder or area with everything in its files."""

    data = graph.nodes[node]
    kind = data.get("kind")
    if kind == "package":
        return {node}
    if kind == "community":
        return set()
    paths: set[str] = set()
    if kind == "file":
        paths = {str(data.get("path"))}
    elif kind == "directory":
        base = str(data.get("path") or "")
        paths = {
            str(d.get("path"))
            for _, d in graph.nodes(data=True)
            if d.get("kind") == "file"
            and (not base or str(d.get("path")).startswith(base + "/"))
        }
    else:
        qualname = str(data.get("qualname") or "")
        path = data.get("path")
        return {
            n
            for n, d in graph.nodes(data=True)
            if d.get("path") == path
            and str(n).startswith("sym:")
            and (
                str(d.get("qualname") or "") == qualname
                or str(d.get("qualname") or "").startswith(qualname + ".")
            )
        }
    return {
        n
        for n, d in graph.nodes(data=True)
        if d.get("path") in paths
        and (d.get("kind") == "file" or str(n).startswith("sym:"))
    }


def _community(graph: CodeGraph, node: str) -> dict[str, Any] | None:
    """The area a ``community:<n>`` id names (areas exist only in views)."""

    _, _, number = node.partition(":")
    if not node.startswith("community:") or not number.isdigit():
        return None
    found = communities(graph)
    index = int(number)
    return found[index] if index < len(found) else None


def _community_members(graph: CodeGraph, area: dict[str, Any]) -> set[str]:
    paths = set(area["files"])
    return {
        n
        for n, d in graph.nodes(data=True)
        if d.get("path") in paths
        and (d.get("kind") == "file" or str(n).startswith("sym:"))
    }


def _describe(graph: CodeGraph, node: str) -> dict[str, Any]:
    area = _community(graph, node)
    if area is not None:
        return {
            "id": node,
            "kind": "community",
            "label": area["name"],
            "qualname": None,
            "path": None,
            "line": None,
        }
    return _node(graph, node)


def edge_details(
    graph: CodeGraph, source: str, target: str, *, limit: int = MAX_EDGE_ITEMS
) -> dict[str, Any]:
    """Why ``source`` connects to ``target``: the imports (with the names they
    bring in), the calls and inheritance between their code, and the lines.

    Works for any two drawn nodes -- symbols, files, packages, folders or
    areas -- by gathering the code each stands for. Occurrence lines are
    workspace-relative; their text is read by the caller.
    """

    def members(node: str) -> set[str]:
        area = _community(graph, node)
        if area is not None:
            return _community_members(graph, area)
        if not graph.has_node(node):
            raise KeyError(node)
        return _members(graph, node)

    sources = members(source)
    targets = members(target)
    kinds: set[str] = set()
    names: set[str] = set()
    imports: list[dict[str, Any]] = []
    pairs: list[dict[str, Any]] = []
    occurrences: list[dict[str, Any]] = []
    file_pairs: Counter[tuple[str, str]] = Counter()
    for u in sources:
        for _, v, data in graph.out_edges(u, data=True):
            kind = data.get("kind")
            if kind not in CODE_EDGES or v not in targets:
                continue
            kinds.add(str(kind))
            lines = [int(line) for line in data.get("lines") or ()]
            where = str(graph.nodes[u].get("path") or "")
            if str(u).startswith("file:") and not str(v).startswith("sym:"):
                edge_names = [str(name) for name in data.get("names") or ()]
                names.update(edge_names)
                imports.append(
                    {
                        "source": where,
                        "target": str(graph.nodes[v].get("path") or "")
                        or str(graph.nodes[v].get("label") or v),
                        "kind": kind,
                        "names": edge_names,
                        "lines": lines[:5],
                    }
                )
            else:
                pairs.append(
                    {
                        "source": _node(graph, u),
                        "target": _node(graph, v),
                        "kind": kind,
                        "lines": lines[:5],
                    }
                )
            target_path = str(graph.nodes[v].get("path") or "")
            if where and target_path:
                file_pairs[(where, target_path)] += 1
            occurrences.extend(
                {"path": where, "line": line, "kind": kind} for line in lines[:3]
            )
    imports.sort(key=lambda item: (item["source"], item["target"]))
    pairs.sort(
        key=lambda item: (
            str(item["source"].get("path") or ""),
            int(item["source"].get("line") or 0),
            str(item["target"].get("id")),
        )
    )
    occurrences.sort(key=lambda item: (item["path"], item["line"]))
    unique: list[dict[str, Any]] = []
    seen: set[tuple[str, int]] = set()
    for item in occurrences:
        key = (item["path"], item["line"])
        if key not in seen:
            seen.add(key)
            unique.append(item)
    return {
        "source": _describe(graph, source),
        "target": _describe(graph, target),
        "kinds": sorted(kinds),
        "names": sorted(names),
        "imports": imports[:limit],
        "pairs": pairs[:limit],
        "occurrences": unique[:limit],
        "files": [
            {"source": a, "target": b, "weight": weight}
            for (a, b), weight in file_pairs.most_common(limit)
            if a != b
        ],
        "total": len(imports) + len(pairs),
    }


# -- whole-graph analysis ----------------------------------------------------


def _file_graph(graph: CodeGraph) -> CodeGraph:
    """Files as nodes, imports plus cross-file calls as weighted edges.

    In sorted order: a saved file goes to the end of the graph's own, and the
    grouping into areas depends on the order, so an area open on the map became
    a different one under the old name.
    """

    def build() -> CodeGraph:
        files: CodeGraph = nx.DiGraph()
        for node in sorted(graph.nodes):
            data = graph.nodes[node]
            if data.get("kind") == "file":
                files.add_node(node, **data)
        for u, v in sorted(graph.edges):
            data = graph.edges[u, v]
            if data.get("kind") not in CODE_EDGES:
                continue
            a = (
                u
                if str(u).startswith("file:")
                else f"file:{graph.nodes[u].get('path')}"
            )
            b = (
                v
                if str(v).startswith("file:")
                else f"file:{graph.nodes[v].get('path')}"
            )
            if a == b or not files.has_node(a) or not files.has_node(b):
                continue
            weight = files.get_edge_data(a, b, {}).get("weight", 0) + 1
            files.add_edge(a, b, weight=weight, kind=data.get("kind"))
        nx.freeze(files)
        return files

    return _memo(_FILE_GRAPHS, graph, build)


def pagerank(
    graph: CodeGraph, *, damping: float = 0.85, iterations: int = 40
) -> dict[str, float]:
    """Power iteration over code edges (no SciPy needed)."""

    def compute() -> dict[str, float]:
        code = _code_graph(graph)
        nodes = list(code.nodes)
        if not nodes:
            return {}
        count = len(nodes)
        rank = dict.fromkeys(nodes, 1.0 / count)
        out_degree = {node: code.out_degree(node) for node in nodes}
        for _ in range(iterations):
            dangling = (
                damping * sum(rank[n] for n in nodes if out_degree[n] == 0) / count
            )
            updated = dict.fromkeys(nodes, (1.0 - damping) / count + dangling)
            for node in nodes:
                if out_degree[node]:
                    share = damping * rank[node] / out_degree[node]
                    for target in code.successors(node):
                        updated[target] += share
            rank = updated
        return rank

    if damping != 0.85 or iterations != 40:
        return compute()
    return _memo(_PAGERANK, graph, compute)


def _grouped_files(files: CodeGraph) -> list[set[str]]:
    """Files grouped by the code that connects them; tests follow what they test.

    Clustered with the tests in, a test that imports from all over pulled
    unrelated code together, and the group was then named after the tests. So the
    code groups first, and each test joins the group it uses most.
    """

    undirected = files.to_undirected()
    code = [node for node, data in files.nodes(data=True) if not data.get("test")]
    if not code:
        return [
            set(group)
            for group in nx.community.louvain_communities(
                undirected, weight="weight", seed=7, resolution=1.0
            )
        ]
    # Not ``subgraph()``: it can go through its nodes in a set's order, which is
    # another one each time Flow starts.
    connected: nx.Graph[str] = nx.Graph()
    connected.add_nodes_from(code)
    connected.add_edges_from(
        (a, b, data)
        for a, b, data in undirected.edges(data=True)
        if connected.has_node(a) and connected.has_node(b)
    )
    groups = [
        set(group)
        for group in nx.community.louvain_communities(
            connected, weight="weight", seed=7, resolution=1.0
        )
    ]
    owner = {member: index for index, group in enumerate(groups) for member in group}
    unattached: dict[str, set[str]] = {}
    for node, data in files.nodes(data=True):
        if not data.get("test"):
            continue
        links: Counter[int] = Counter()
        for neighbour, edge in undirected[node].items():
            if neighbour in owner:
                links[owner[neighbour]] += int(edge.get("weight", 1))
        if links:
            groups[min(links, key=lambda index: (-links[index], index))].add(node)
        else:
            directory = str(data.get("directory") or ".")
            unattached.setdefault(directory, set()).add(node)
    return [*groups, *unattached.values()]


def _fold_small_groups(groups: list[set[str]]) -> tuple[list[set[str]], set[str]]:
    """The groups that stand alone, largest first, and the small ones together.

    A map of a hundred dots, most of them one or two files, says nothing about a
    codebase. A small repository keeps every group: there they are the map.
    """

    ordered = sorted(groups, key=lambda group: (-len(group), min(group)))
    if len(ordered) <= _FOLD_AREAS_ABOVE:
        return ordered, set()
    kept = [group for group in ordered if len(group) >= _MIN_AREA_FILES][:_MAX_AREAS]
    # All tiny: the largest still stand alone, or the map would be a single dot.
    kept = kept or ordered[:_MAX_AREAS]
    return kept, set().union(*ordered[len(kept) :])


def _name_areas_uniquely(areas: list[dict[str, Any]]) -> None:
    """Tell apart areas that share a folder, by the file each leans on most."""

    named = Counter(item["name"] for item in areas)
    for item in areas:
        central = str(item["central"])
        if named[item["name"]] > 1:
            item["name"] = (
                central
                if item["size"] == 1
                else f"{item['name']} ({PurePosixPath(central).stem})"
            )
    # Files named alike (three base.py) in different folders: say which folder.
    named = Counter(item["name"] for item in areas)
    for item in areas:
        if named[item["name"]] > 1:
            place = PurePosixPath(str(item["central"]))
            base = str(item["name"]).split(" (", 1)[0]
            item["name"] = f"{base} ({place.parent.name}/{place.stem})"
    seen: Counter[str] = Counter()
    for item in areas:
        seen[item["name"]] += 1
        if seen[item["name"]] > 1:
            item["name"] = f"{item['name']} {seen[item['name']]}"
        del item["central"]


def communities(graph: CodeGraph) -> list[dict[str, Any]]:
    """Louvain clusters of files, each named after its code's dominant directory."""

    def compute() -> list[dict[str, Any]]:
        files = _file_graph(graph)
        if files.number_of_nodes() == 0:
            return []
        kept, folded = _fold_small_groups(_grouped_files(files))
        result: list[dict[str, Any]] = []
        for index, members in enumerate(kept):
            # Named for its code: tests only name an area that is nothing else.
            code = [m for m in members if not files.nodes[m].get("test")] or list(
                members
            )
            directories = Counter(
                str(files.nodes[m].get("directory") or ".") for m in code
            )
            top_dir, _ = directories.most_common(1)[0]
            # The file most of the area leans on -- a real module rather than
            # a package's __init__ where there is one -- to tell apart two
            # areas in the same folder.
            ordered = sorted(code, key=lambda m: (-files.degree(m), str(m)))
            central = next(
                (m for m in ordered if PurePosixPath(str(m)).stem not in _PLAIN_STEMS),
                ordered[0],
            )
            result.append(
                {
                    "id": f"community:{index}",
                    "name": top_dir if top_dir != "." else "root",
                    "size": len(members),
                    "files": sorted(str(m)[5:] for m in members),
                    "central": str(central)[5:],
                }
            )
        _name_areas_uniquely(result)
        if folded:
            result.append(
                {
                    "id": f"community:{len(result)}",
                    "name": FOLDED_AREA_NAME,
                    "size": len(folded),
                    "files": sorted(str(m)[5:] for m in folded),
                }
            )
        return result

    return _memo(_COMMUNITIES, graph, compute)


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


def hotspots(graph: CodeGraph, *, limit: int = 15) -> list[dict[str, Any]]:
    """Files that change often and are large: where bugs and reviews cluster.

    Scored by git churn (commits in the last 1,000 touching the file) times the
    logarithm of its size, both scaled to the largest; empty without git.
    """

    files = [
        (int(data.get("churn") or 0), int(data.get("loc") or 0), str(data["path"]))
        for _, data in graph.nodes(data=True)
        if data.get("kind") == "file" and not _excluded(data)
    ]
    files = [item for item in files if item[0] > 0]
    if not files:
        return []
    top_churn = max(item[0] for item in files)
    top_size = max(math.log1p(item[1]) for item in files) or 1.0
    scored = sorted(
        (
            (churn / top_churn) * (math.log1p(loc) / top_size),
            path,
            churn,
            loc,
        )
        for churn, loc, path in files
    )
    scored.reverse()
    return [
        {"path": path, "churn": churn, "loc": loc, "score": round(score, 3)}
        for score, path, churn, loc in scored[:limit]
    ]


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
    # The files the code leans on: a test or generated file is no place to start.
    central_files = [
        (score, node) for score, node in file_ranks if not _excluded(files.nodes[node])
    ] or file_ranks
    hubs = [
        _node(graph, node, degree=graph.degree(node), rank=round(score * 1000, 3))
        for score, node in central_files[:15]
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
            # An example of what the area does, not of what tests it.
            | {
                "sample": sorted(
                    item["files"],
                    key=lambda path: (
                        bool(files.nodes[f"file:{path}"].get("test")),
                        path,
                    ),
                )[:5]
            }
            for item in communities(graph)[:12]
        ],
        "hotspots": hotspots(graph),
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
            for item in _related(
                graph, node, incoming=False, kinds={"imports", "tests"}
            )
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


def imports_of(graph: CodeGraph, path: str) -> list[dict[str, Any]]:
    """What a file imports, from where, by name."""

    node = f"file:{path}"
    if not graph.has_node(node):
        raise KeyError(path)
    return [
        {
            "from": str(graph.nodes[v].get("path") or "")
            or f"{graph.nodes[v].get('label')} (external)",
            "names": [str(name) for name in d.get("names") or ()],
            "lines": [int(line) for line in d.get("lines") or ()][:5],
        }
        for _, v, d in graph.out_edges(node, data=True)
        if d.get("kind") in {"imports", "tests"}
    ]


def importers_of(graph: CodeGraph, node: str) -> list[dict[str, Any]]:
    """Who imports a file, or a symbol by name, and which names they take."""

    kind = graph.nodes[node].get("kind")
    if kind == "file":
        items = _related(graph, node, incoming=True, kinds={"imports", "tests"})
    elif kind in SYMBOL_KINDS:
        items = _symbol_importers(graph, node)
    else:
        items = []
    return [
        {"path": item.get("path"), "names": item.get("names") or []} for item in items
    ]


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


def _short_signature(data: dict[str, Any]) -> str:
    signature = " ".join(str(data.get("signature") or "").split())
    signature = signature.rstrip("{:(").rstrip()
    if not signature or signature.endswith("="):
        # ``export const backend = {`` says less than "constant backend".
        return f"{data.get('kind')} {data.get('label')}"
    return signature if len(signature) <= 100 else signature[:99] + "…"


def _map_footer(shown: int, total: int) -> str:
    """The repository map's last line: what it leaves out, and where to look."""

    if shown >= total:
        return f"Shown: all {total} files."
    more = total - shown
    return f"Shown: {shown} of {total} files; {more} more via graph_query or glob."


def repo_map(graph: CodeGraph, *, budget: int = REPO_MAP_CHARS) -> str:
    """A compact map of the repository for the agent's context, in the style of
    Aider's repo map: the most-connected files first, each with its main
    exported definitions, cut at ``budget`` characters. "" for an empty graph.
    """

    ranks = pagerank(graph)
    header = (
        "Repository map (from the code graph: the most-connected files first, "
        "each with its main definitions). It is a starting point; use graph_query "
        "and read_file for the rest."
    )
    files = sorted(
        (
            node
            for node, data in graph.nodes(data=True)
            if data.get("kind") == "file" and not _excluded(data)
        ),
        key=lambda node: (-ranks.get(node, 0.0), str(node)),
    )
    blocks: list[str] = []
    used = len(header)
    footer_room = len(_map_footer(len(files) - 1, len(files))) + 1
    for node in files:
        data = graph.nodes[node]
        symbols = [
            child
            for _, child, d in graph.out_edges(node, data=True)
            if d.get("kind") == "contains"
            and graph.nodes[child].get("kind") in SYMBOL_KINDS
        ]
        symbols.sort(
            key=lambda child: (
                not graph.nodes[child].get("exported"),
                -ranks.get(child, 0.0),
                int(graph.nodes[child].get("line") or 0),
            )
        )
        lines = [f"{data.get('path')} ({int(data.get('loc') or 0):,} lines)"]
        lines.extend(
            f"  {_short_signature(graph.nodes[child])}" for child in symbols[:6]
        )
        block = "\n".join(lines)
        # Room is kept for the closing line saying what was left out.
        if used + len(block) + 1 + footer_room > budget:
            if blocks:
                break
            continue
        blocks.append(block)
        used += len(block) + 1
    if not blocks:
        return ""
    return "\n".join([header, *blocks, _map_footer(len(blocks), len(files))])


# -- projections for the UI --------------------------------------------------


def _hidden(data: dict[str, Any], hide: set[str]) -> bool:
    return bool(
        ("tests" in hide and data.get("test"))
        or ("vendored" in hide and data.get("vendored"))
        or ("generated" in hide and data.get("generated"))
        or ("external" in hide and data.get("kind") == "package")
    )


def _folder_view(
    graph: CodeGraph, focus: str | None, hide: set[str], limit: int
) -> dict[str, Any]:
    """Folders as nodes, joined by the code that connects them.

    At the root: the top-level folders and the files beside them. Opening a
    folder shows its sub-folders and files; folders elsewhere that its code
    connects to appear as context, by their top-level name.
    """

    base = ""
    if focus and focus.startswith("dir:"):
        base = focus[4:]
        base = "" if base == "." else base
    files_graph = _file_graph(graph)

    def group_of(path: str) -> tuple[str, bool]:
        """The node a file is drawn as, and whether it lies outside ``base``."""

        if not base or path.startswith(base + "/"):
            rest = path[len(base) + 1 :] if base else path
            head, separator, _ = rest.partition("/")
            if not separator:
                return f"file:{path}", False
            return f"dir:{base}/{head}" if base else f"dir:{head}", False
        top, separator, _ = path.partition("/")
        return (f"dir:{top}" if separator else "dir:."), True

    groups: dict[str, dict[str, Any]] = {}
    member_of: dict[str, str] = {}
    for node, data in graph.nodes(data=True):
        if data.get("kind") != "file" or _hidden(data, hide):
            continue
        path = str(data["path"])
        group, outside = group_of(path)
        member_of[str(node)] = group
        entry = groups.setdefault(
            group,
            {
                "files": 0,
                "loc": 0,
                "churn": 0,
                "languages": Counter(),
                "context": outside,
                "tests": 0,
            },
        )
        entry["files"] += 1
        entry["loc"] += int(data.get("loc") or 0)
        entry["churn"] += int(data.get("churn") or 0)
        entry["languages"][str(data.get("language") or "")] += 1
        entry["tests"] += 1 if data.get("test") else 0
    weights: Counter[tuple[str, str]] = Counter()
    for u, v, d in files_graph.edges(data=True):
        a, b = member_of.get(str(u)), member_of.get(str(v))
        if a is None or b is None or a == b:
            continue
        if groups[a]["context"] and groups[b]["context"]:
            continue
        weights[(a, b)] += int(d.get("weight", 1))
    linked = {node for pair in weights for node in pair}
    shown = [
        group
        for group, entry in groups.items()
        if not entry["context"] or group in linked
    ]
    truncated = len(shown) > limit
    shown.sort(key=lambda group: (groups[group]["context"], -groups[group]["files"]))
    shown = shown[:limit]
    visible = set(shown)
    degree: Counter[str] = Counter()
    edges = []
    for (a, b), weight in weights.most_common(20_000):
        if a in visible and b in visible:
            degree[a] += 1
            degree[b] += 1
            edges.append(
                {"source": a, "target": b, "kind": "depends", "weight": weight}
            )
    # Each folder its own colour; the files beside them share one.
    colour: dict[str, int] = {}
    for group in shown:
        if not groups[group]["context"]:
            key = group if group.startswith("dir:") else "files"
            colour.setdefault(key, len(colour))
    nodes = []
    for group in shown:
        entry = groups[group]
        language = entry["languages"].most_common(1)[0][0] if entry["languages"] else ""
        if group.startswith("file:"):
            data = graph.nodes[group]
            path = str(data.get("path"))
            label = str(data.get("label"))
            kind = "file"
            directory = str(data.get("directory") or "")
        else:
            path = group[4:] if group != "dir:." else ""
            label = PurePosixPath(path).name if path else "(root)"
            kind = "directory"
            directory = path
        nodes.append(
            {
                "id": group,
                "label": label,
                "kind": kind,
                "path": path or None,
                "line": None,
                "language": language or None,
                "directory": directory or None,
                "community": None
                if entry["context"]
                else colour[group if group.startswith("dir:") else "files"],
                "degree": degree[group],
                "rank": float(entry["files"]),
                "loc": entry["loc"],
                "churn": entry["churn"],
                "test": entry["tests"] == entry["files"],
                "size": entry["files"],
                "context": entry["context"],
            }
        )
    return {"level": "folders", "nodes": nodes, "edges": edges, "truncated": truncated}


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

    ``clusters``: one node per community, edges aggregated. ``folders``: the
    folder tree as an architecture diagram (``focus`` opens a folder).
    ``files``: files and packages with import/call edges. ``symbols``: the
    symbols inside one file or community (``focus``), or around one node when
    ``focus`` is a node.
    """

    hide_set = set(hide)
    limit = max(1, min(limit, MAX_VIEW_NODES))
    if level == "folders":
        return _folder_view(graph, focus, hide_set, limit)
    if focus and (
        _community(graph, focus) is None
        if focus.startswith("community:")
        else not graph.has_node(focus)
    ):
        raise KeyError(focus)
    ranks = pagerank(graph)
    comms = communities(graph)
    community_of: dict[str, int] = {}
    for index, item in enumerate(comms):
        for path in item["files"]:
            community_of[path] = index

    def decorate(node: str) -> dict[str, Any]:
        data = graph.nodes[node]
        path = str(data.get("path") or "")
        churn = data.get("churn")
        if churn is None and path:
            churn = graph.nodes.get(f"file:{path}", {}).get("churn")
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
            "churn": int(churn or 0),
            "test": bool(data.get("test")),
        }

    if level == "clusters":
        files = _file_graph(graph)
        # The filters apply here too: an area counts what is shown, and one
        # holding nothing else goes with its files.
        hidden_files = {
            str(node)
            for node, data in files.nodes(data=True)
            if _hidden(data, hide_set)
        }
        nodes = []
        for index, item in enumerate(comms):
            shown = [p for p in item["files"] if f"file:{p}" not in hidden_files]
            if not shown:
                continue
            nodes.append(
                {
                    "id": item["id"],
                    "label": item["name"],
                    "kind": "community",
                    "community": index,
                    "degree": len(shown),
                    "rank": len(shown),
                    "loc": sum(graph.nodes[f"file:{p}"].get("loc", 0) for p in shown),
                    "churn": sum(
                        int(graph.nodes[f"file:{p}"].get("churn") or 0) for p in shown
                    ),
                    "size": len(shown),
                }
            )
        weights: Counter[tuple[int, int]] = Counter()
        for u, v, d in files.edges(data=True):
            if str(u) in hidden_files or str(v) in hidden_files:
                continue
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
