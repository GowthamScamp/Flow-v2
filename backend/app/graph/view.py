"""Turn a graphify ``graph.json`` into a bounded view a browser can draw.

The graph is built for *traversal*, not for display: a real repository produces
tens of thousands of nodes, and `graph.json` is allowed to reach 50 MB. Sending
that to the renderer would stall the UI thread and draw an unreadable hairball
even if it arrived. Every view this module produces is therefore capped before
it leaves the process, and says so when it truncated.

Two shapes answer two different questions:

* **overview** — "what is this codebase?" Nodes are collapsed into groups: the
  communities graphify's clustering assigned, or, when a graph was built with
  ``--no-cluster`` (or by a build that predates clustering), the directory each
  symbol lives in. Directories are the honest fallback because they are always
  available and they are how a person already thinks about a project.
* **group** — "what is inside this group?" The members of one overview group,
  best connected first, which is what drilling into a group on the map shows.
* **focus** — "what is around X?" A bounded breadth-first neighbourhood of one
  node.

A group has two names. Its **key** (``GraphNode.group``) is opaque and unique --
``community:7`` or a directory path -- and is what a caller hands back to drill
in. Its **label** is what a person reads. They are kept apart because graphify
names communities after a representative symbol, and two communities can share
one (a real build named two of them ``Any``): keyed by label, they would merge.

Nothing here does file I/O or runs a subprocess, so the aggregation can be
tested directly against a literal graph dict.
"""

from __future__ import annotations

from collections import deque
from dataclasses import dataclass, field
from typing import Any

#: What a caller may ask for, and what they get if they ask for nothing.
DEFAULT_VIEW_NODES = 600
MAX_VIEW_NODES = 1_500
#: Edges are capped separately: a dense neighbourhood can carry far more edges
#: than nodes, and it is the edge count that decides whether a layout settles.
MAX_VIEW_EDGES = 4_000
MAX_FOCUS_DEPTH = 4

_MAX_LABEL_CHARS = 200
_UNGROUPED = "(ungrouped)"


@dataclass(frozen=True)
class GraphNode:
    id: str
    label: str
    kind: str
    file: str | None = None
    line: int | None = None
    group: str | None = None
    degree: int = 0
    size: int = 1

    def as_dict(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "label": self.label,
            "kind": self.kind,
            "file": self.file,
            "line": self.line,
            "group": self.group,
            "degree": self.degree,
            "size": self.size,
        }


@dataclass(frozen=True)
class GraphEdge:
    source: str
    target: str
    relation: str
    weight: float = 1.0

    def as_dict(self) -> dict[str, Any]:
        return {
            "source": self.source,
            "target": self.target,
            "relation": self.relation,
            "weight": self.weight,
        }


@dataclass(frozen=True)
class GraphView:
    mode: str
    nodes: list[GraphNode] = field(default_factory=list)
    edges: list[GraphEdge] = field(default_factory=list)
    total_nodes: int = 0
    total_edges: int = 0
    truncated: bool = False
    focus: str | None = None
    grouped_by: str | None = None

    def as_dict(self) -> dict[str, Any]:
        return {
            "mode": self.mode,
            "nodes": [node.as_dict() for node in self.nodes],
            "edges": [edge.as_dict() for edge in self.edges],
            "total_nodes": self.total_nodes,
            "total_edges": self.total_edges,
            "truncated": self.truncated,
            "focus": self.focus,
            "grouped_by": self.grouped_by,
        }


class GraphViewError(ValueError):
    """The graph document cannot be read as a graph."""


def _text(value: Any, fallback: str = "") -> str:
    if value is None:
        return fallback
    return str(value)[:_MAX_LABEL_CHARS]


def _line_of(value: Any) -> int | None:
    """graphify records a location as ``"L42"``; anything else is not a line."""

    raw = str(value or "").strip()
    if not raw.startswith("L"):
        return None
    try:
        line = int(raw[1:])
    except ValueError:
        return None
    return line if line > 0 else None


def _directory_of(source_file: str | None) -> str:
    if not source_file:
        return _UNGROUPED
    normalized = source_file.replace("\\", "/").strip("/")
    if "/" not in normalized:
        # A file at the repository root is its own group rather than being
        # lumped in with everything that has no source file at all.
        return "(root)"
    return normalized.rsplit("/", 1)[0]


@dataclass
class GraphIndex:
    """A slimmed, display-oriented projection of the parsed graph.

    The raw parse is discarded once this is built. A 50 MB graph.json holds far
    more per node than a view needs, and holding onto it would multiply the
    cost of the one cached workspace by an order of magnitude.
    """

    nodes: dict[str, GraphNode]
    adjacency: dict[str, list[tuple[str, str]]]
    edges: list[GraphEdge]
    total_nodes: int
    total_edges: int
    grouped_by: str
    label_index: dict[str, str]
    #: Group key -> the unique, human label shown for it.
    group_labels: dict[str, str] = field(default_factory=dict)


def build_index(data: Any) -> GraphIndex:
    if not isinstance(data, dict):
        raise GraphViewError("the graph document is not an object")
    raw_nodes = data.get("nodes")
    # NetworkX <= 3.1 serialised edges as "links"; graphify remaps them on
    # write, but a graph.json written by an older build can still carry either.
    raw_edges = data.get("edges")
    if raw_edges is None:
        raw_edges = data.get("links")
    if not isinstance(raw_nodes, list):
        raise GraphViewError("the graph document has no node list")
    if not isinstance(raw_edges, list):
        raw_edges = []

    has_community = any(
        isinstance(node, dict) and node.get("community") is not None
        for node in raw_nodes
    )
    named_communities = _community_labels(data)
    grouped_by = "community" if has_community else "directory"
    # graphify writes a community's name onto each of its nodes rather than
    # into a top-level map; collected here so a build that wrote either works.
    node_community_names: dict[str, str] = {}

    nodes: dict[str, GraphNode] = {}
    label_index: dict[str, str] = {}
    degrees: dict[str, int] = {}
    for raw in raw_nodes:
        if not isinstance(raw, dict):
            continue
        node_id = _text(raw.get("id"))
        if not node_id or node_id in nodes:
            continue
        source_file = _text(raw.get("source_file")) or None
        if has_community:
            community = raw.get("community")
            if community is None:
                group = _UNGROUPED
            else:
                group = f"community:{community}"
                name = raw.get("community_name")
                if isinstance(name, str) and name.strip():
                    node_community_names.setdefault(str(community), _text(name.strip()))
        else:
            group = _directory_of(source_file)
        label = _text(raw.get("label")) or node_id
        nodes[node_id] = GraphNode(
            id=node_id,
            label=label,
            kind=_text(raw.get("file_type")) or "node",
            file=source_file,
            line=_line_of(raw.get("source_location")),
            group=group,
        )
        label_index.setdefault(label.lower(), node_id)

    adjacency: dict[str, list[tuple[str, str]]] = {}
    edges: list[GraphEdge] = []
    for raw in raw_edges:
        if not isinstance(raw, dict):
            continue
        source = _text(raw.get("source"))
        target = _text(raw.get("target"))
        # An edge to a node that was never declared cannot be drawn, and
        # silently inventing an endpoint for it would put a node on screen that
        # no query can explain.
        if source not in nodes or target not in nodes:
            continue
        relation = _text(raw.get("relation")) or "related"
        try:
            weight = float(raw.get("weight", 1.0))
        except (TypeError, ValueError):
            weight = 1.0
        edges.append(GraphEdge(source, target, relation, weight))
        adjacency.setdefault(source, []).append((target, relation))
        adjacency.setdefault(target, []).append((source, relation))
        degrees[source] = degrees.get(source, 0) + 1
        degrees[target] = degrees.get(target, 0) + 1

    for node_id, degree in degrees.items():
        nodes[node_id] = GraphNode(
            **{**nodes[node_id].as_dict(), "degree": degree}  # type: ignore[arg-type]
        )

    return GraphIndex(
        nodes=nodes,
        adjacency=adjacency,
        edges=edges,
        total_nodes=len(nodes),
        total_edges=len(edges),
        grouped_by=grouped_by,
        label_index=label_index,
        group_labels=_group_labels(nodes, named_communities, node_community_names),
    )


def _group_labels(
    nodes: dict[str, GraphNode],
    named: dict[str, str],
    per_node: dict[str, str],
) -> dict[str, str]:
    """A unique readable label for every group key.

    An explicit top-level name map wins, then the per-node name graphify writes,
    then ``Community N``. Directory groups are already readable. Labels that
    collide are suffixed in a stable order, so two communities both named
    ``Any`` read as ``Any (1)`` and ``Any (2)`` instead of as one group.
    """

    sizes: dict[str, int] = {}
    for node in nodes.values():
        key = node.group or _UNGROUPED
        sizes[key] = sizes.get(key, 0) + 1

    labels: dict[str, str] = {}
    for key in sizes:
        if key.startswith("community:"):
            community = key.split(":", 1)[1]
            labels[key] = (
                named.get(community) or per_node.get(community) or f"Community {community}"
            )
        else:
            labels[key] = key

    by_label: dict[str, list[str]] = {}
    for key, label in labels.items():
        by_label.setdefault(label, []).append(key)
    for label, keys in by_label.items():
        if len(keys) < 2:
            continue
        # Largest first, then by key, so the numbering is the same every build.
        ordered = sorted(keys, key=lambda k: (-sizes[k], k))
        for position, key in enumerate(ordered, start=1):
            labels[key] = f"{label} ({position})"
    return labels


def _community_labels(data: dict[str, Any]) -> dict[str, str]:
    """Read human names for communities if the build wrote any.

    Naming is an optional LLM step that this app deliberately never triggers
    (builds run under a scrubbed environment), so a user who labelled their
    graph with the graphify CLI directly gets those names and everyone else
    gets ``Community N``.
    """

    for key in ("community_names", "communities", "community_labels"):
        candidate = data.get(key)
        if not isinstance(candidate, dict):
            continue
        labels: dict[str, str] = {}
        for community_id, value in candidate.items():
            if isinstance(value, str) and value.strip():
                labels[str(community_id)] = _text(value)
            elif isinstance(value, dict):
                name = value.get("name") or value.get("label")
                if isinstance(name, str) and name.strip():
                    labels[str(community_id)] = _text(name)
        if labels:
            return labels
    return {}


def build_overview(index: GraphIndex, *, limit: int) -> GraphView:
    """Collapse the graph into its groups, largest first."""

    members: dict[str, list[GraphNode]] = {}
    for node in index.nodes.values():
        members.setdefault(node.group or _UNGROUPED, []).append(node)

    ranked = sorted(members.items(), key=lambda item: (-len(item[1]), item[0]))
    truncated = len(ranked) > limit
    kept = ranked[:limit]
    kept_keys = {key for key, _ in kept}

    group_ids = {key: f"group:{key}" for key, _ in kept}
    nodes = [
        GraphNode(
            id=group_ids[key],
            label=index.group_labels.get(key, key),
            kind="group",
            group=key,
            size=len(group_members),
            degree=0,
        )
        for key, group_members in kept
    ]

    # Aggregate every edge whose endpoints fall in two kept groups into one
    # weighted link, so a group pair is drawn once however many symbols connect
    # them. Within-group edges are the group's internal cohesion and are not
    # drawn at all -- they would be self-loops on the super-node.
    weights: dict[tuple[str, str], float] = {}
    for edge in index.edges:
        source_group = index.nodes[edge.source].group or _UNGROUPED
        target_group = index.nodes[edge.target].group or _UNGROUPED
        if source_group == target_group:
            continue
        if source_group not in kept_keys or target_group not in kept_keys:
            continue
        pair = (source_group, target_group) if source_group < target_group else (target_group, source_group)
        weights[pair] = weights.get(pair, 0.0) + 1.0

    ordered = sorted(weights.items(), key=lambda item: (-item[1], item[0]))
    if len(ordered) > MAX_VIEW_EDGES:
        ordered = ordered[:MAX_VIEW_EDGES]
        truncated = True
    edges = [
        GraphEdge(group_ids[source], group_ids[target], "connects", weight)
        for (source, target), weight in ordered
    ]

    degree_of: dict[str, float] = {}
    for edge in edges:
        degree_of[edge.source] = degree_of.get(edge.source, 0) + 1
        degree_of[edge.target] = degree_of.get(edge.target, 0) + 1
    nodes = [
        GraphNode(**{**node.as_dict(), "degree": int(degree_of.get(node.id, 0))})  # type: ignore[arg-type]
        for node in nodes
    ]

    return GraphView(
        mode="overview",
        nodes=nodes,
        edges=edges,
        total_nodes=index.total_nodes,
        total_edges=index.total_edges,
        truncated=truncated,
        grouped_by=index.grouped_by,
    )


def resolve_node(index: GraphIndex, wanted: str) -> str | None:
    """Find a node by id, then by label, then case-insensitively by label.

    The ids graphify mints are path-qualified and not what a person types, so a
    focus request usually arrives carrying a label.
    """

    needle = wanted.strip()
    if not needle:
        return None
    if needle in index.nodes:
        return needle
    return index.label_index.get(needle.lower())


def build_focus(index: GraphIndex, focus: str, *, depth: int, limit: int) -> GraphView:
    """A bounded breadth-first neighbourhood around one node."""

    start = resolve_node(index, focus)
    if start is None:
        raise GraphViewError(f"no node named {focus!r} is in this graph")

    depth = max(1, min(int(depth), MAX_FOCUS_DEPTH))
    seen = {start}
    order = [start]
    queue: deque[tuple[str, int]] = deque([(start, 0)])
    truncated = False
    while queue:
        current, distance = queue.popleft()
        if distance >= depth:
            continue
        # Walk the densest neighbours first: when the cap cuts the traversal
        # short, the part kept is the part that explains the most.
        neighbours = sorted(
            index.adjacency.get(current, []),
            key=lambda item: -index.nodes[item[0]].degree,
        )
        for neighbour, _relation in neighbours:
            if neighbour in seen:
                continue
            if len(order) >= limit:
                truncated = True
                queue.clear()
                break
            seen.add(neighbour)
            order.append(neighbour)
            queue.append((neighbour, distance + 1))

    nodes = [index.nodes[node_id] for node_id in order]
    edges = [
        edge
        for edge in index.edges
        if edge.source in seen and edge.target in seen
    ]
    if len(edges) > MAX_VIEW_EDGES:
        edges = edges[:MAX_VIEW_EDGES]
        truncated = True

    return GraphView(
        mode="focus",
        nodes=nodes,
        edges=edges,
        total_nodes=index.total_nodes,
        total_edges=index.total_edges,
        truncated=truncated,
        focus=index.nodes[start].label,
        grouped_by=index.grouped_by,
    )


def build_group(index: GraphIndex, group: str, *, limit: int) -> GraphView:
    """The members of one overview group, best connected first."""

    members = [
        node for node in index.nodes.values() if (node.group or _UNGROUPED) == group
    ]
    if not members:
        raise GraphViewError(f"no group {group!r} is in this graph")

    # When the cap bites, keep the members that hold the group together.
    members.sort(key=lambda node: (-node.degree, node.label))
    truncated = len(members) > limit
    kept = members[:limit]
    kept_ids = {node.id for node in kept}
    edges = [
        edge
        for edge in index.edges
        if edge.source in kept_ids and edge.target in kept_ids
    ]
    if len(edges) > MAX_VIEW_EDGES:
        edges = edges[:MAX_VIEW_EDGES]
        truncated = True

    return GraphView(
        mode="group",
        nodes=kept,
        edges=edges,
        total_nodes=index.total_nodes,
        total_edges=index.total_edges,
        truncated=truncated,
        focus=index.group_labels.get(group, group),
        grouped_by=index.grouped_by,
    )


def view_from_index(
    index: GraphIndex,
    *,
    focus: str | None = None,
    group: str | None = None,
    depth: int = 2,
    limit: int = DEFAULT_VIEW_NODES,
) -> GraphView:
    """An overview, or a neighbourhood when focused, from an existing index.

    Separate from :func:`build_view` so a caller that holds a cached index --
    the runtime does, because parsing a large graph.json repeatedly for every
    pan and click would be the dominant cost -- never re-parses.
    """

    bounded = max(1, min(int(limit), MAX_VIEW_NODES))
    if focus and group:
        # Two different questions; answering one silently would be a guess.
        raise GraphViewError("ask for a node focus or a group, not both")
    if group:
        return build_group(index, group, limit=bounded)
    if focus:
        return build_focus(index, focus, depth=depth, limit=bounded)
    return build_overview(index, limit=bounded)


def build_view(
    data: Any,
    *,
    focus: str | None = None,
    group: str | None = None,
    depth: int = 2,
    limit: int = DEFAULT_VIEW_NODES,
) -> GraphView:
    """The one entry point: an overview, a group, or a node's neighbourhood."""

    return view_from_index(
        build_index(data), focus=focus, group=group, depth=depth, limit=limit
    )


def symbols_from_index(
    index: GraphIndex, query: str, *, limit: int = 20
) -> list[dict[str, Any]]:
    """Node labels matching ``query``, for the composer's ``@symbol`` mentions.

    Ranked so an exact match wins, then a prefix match, then a substring one,
    and within each tier the better-connected node comes first -- typing "app"
    should offer the module everything imports before an obscure local variable
    that happens to contain those letters.
    """

    needle = query.strip().lower()
    if not needle:
        return []
    scored: list[tuple[int, int, str, GraphNode]] = []
    for node in index.nodes.values():
        label = node.label.lower()
        if label == needle:
            rank = 0
        elif label.startswith(needle):
            rank = 1
        elif needle in label:
            rank = 2
        else:
            continue
        scored.append((rank, -node.degree, node.label, node))
    scored.sort(key=lambda item: (item[0], item[1], item[2]))
    return [
        {
            "id": node.id,
            "label": node.label,
            "kind": node.kind,
            "file": node.file,
            "line": node.line,
            "degree": node.degree,
        }
        for _rank, _degree, _label, node in scored[: max(1, min(int(limit), 50))]
    ]


def search_symbols(data: Any, query: str, *, limit: int = 20) -> list[dict[str, Any]]:
    """Convenience wrapper for callers that hold a parsed document, not an index."""

    if not query.strip():
        return []
    return symbols_from_index(build_index(data), query, limit=limit)


__all__ = [
    "DEFAULT_VIEW_NODES",
    "GraphEdge",
    "GraphIndex",
    "GraphNode",
    "GraphView",
    "GraphViewError",
    "MAX_FOCUS_DEPTH",
    "MAX_VIEW_EDGES",
    "MAX_VIEW_NODES",
    "build_index",
    "build_view",
    "search_symbols",
    "symbols_from_index",
    "view_from_index",
]
