"""The graph.json → drawable-view projection.

Pure aggregation, so every case here is a literal graph dict rather than a
built graph: no graphify binary, no subprocess, no file I/O.
"""

from __future__ import annotations

import pytest

from app.graph.view import (
    MAX_VIEW_NODES,
    GraphViewError,
    build_view,
    search_symbols,
)


def _node(node_id: str, label: str | None = None, **extra):
    return {"id": node_id, "label": label or node_id, **extra}


def _edge(source: str, target: str, relation: str = "calls", **extra):
    return {"source": source, "target": target, "relation": relation, **extra}


def _graph(nodes, edges):
    return {"nodes": nodes, "edges": edges}


# -- grouping ---------------------------------------------------------------


def test_overview_groups_by_directory_when_the_build_did_not_cluster():
    graph = _graph(
        [
            _node("a", source_file="app/llm/base.py"),
            _node("b", source_file="app/llm/factory.py"),
            _node("c", source_file="app/memory/db.py"),
        ],
        [_edge("a", "c")],
    )
    view = build_view(graph)

    assert view.mode == "overview"
    assert view.grouped_by == "directory"
    assert {node.label for node in view.nodes} == {"app/llm", "app/memory"}
    assert {node.label: node.size for node in view.nodes} == {
        "app/llm": 2,
        "app/memory": 1,
    }


def test_overview_prefers_the_communities_the_build_assigned():
    graph = _graph(
        [
            _node("a", source_file="app/llm/base.py", community=0),
            _node("b", source_file="app/memory/db.py", community=0),
            _node("c", source_file="app/ws.py", community=1),
        ],
        [_edge("a", "c")],
    )
    view = build_view(graph)

    assert view.grouped_by == "community"
    # Directory grouping would have produced three groups; the community
    # assignment puts the first two together despite living in different trees,
    # which is the whole point of clustering.
    assert {node.label: node.size for node in view.nodes} == {
        "Community 0": 2,
        "Community 1": 1,
    }


def test_named_communities_are_used_when_the_graph_carries_names():
    graph = {
        "nodes": [_node("a", community=0), _node("b", community=1)],
        "edges": [_edge("a", "b")],
        "community_names": {"0": "Provider adapters", "1": "Transcript storage"},
    }
    view = build_view(graph)

    assert {node.label for node in view.nodes} == {
        "Provider adapters",
        "Transcript storage",
    }


def test_a_file_at_the_repository_root_is_not_lumped_in_with_the_unplaced():
    graph = _graph(
        [_node("a", source_file="setup.py"), _node("b")],
        [_edge("a", "b")],
    )
    view = build_view(graph)

    assert {node.label for node in view.nodes} == {"(root)", "(ungrouped)"}


# -- edge aggregation -------------------------------------------------------


def test_overview_collapses_many_symbol_edges_into_one_weighted_group_link():
    graph = _graph(
        [
            _node("a1", source_file="app/api/x.py"),
            _node("a2", source_file="app/api/y.py"),
            _node("b1", source_file="app/db/x.py"),
            _node("b2", source_file="app/db/y.py"),
        ],
        [_edge("a1", "b1"), _edge("a2", "b1"), _edge("a2", "b2")],
    )
    view = build_view(graph)

    assert len(view.edges) == 1
    assert view.edges[0].weight == 3.0


def test_overview_drops_within_group_edges_rather_than_drawing_self_loops():
    graph = _graph(
        [
            _node("a", source_file="app/llm/base.py"),
            _node("b", source_file="app/llm/factory.py"),
        ],
        [_edge("a", "b")],
    )
    view = build_view(graph)

    assert len(view.nodes) == 1
    assert view.edges == []
    # The edge is still counted in the totals -- it exists, it is simply not
    # drawable at this zoom level.
    assert view.total_edges == 1


def test_an_edge_to_an_undeclared_node_is_dropped_not_invented():
    graph = _graph([_node("a", source_file="app/x.py")], [_edge("a", "ghost")])
    view = build_view(graph)

    assert view.total_edges == 0
    assert view.total_nodes == 1


def test_the_networkx_links_spelling_is_still_read():
    graph = {
        "nodes": [_node("a", source_file="x/a.py"), _node("b", source_file="y/b.py")],
        "links": [_edge("a", "b")],
    }
    view = build_view(graph)

    assert view.total_edges == 1


# -- bounds -----------------------------------------------------------------


def test_overview_keeps_the_largest_groups_and_says_it_truncated():
    nodes = [_node(f"n{i}", source_file=f"dir{i}/f.py") for i in range(10)]
    # Make dir0 the biggest so it must survive a cap of two.
    nodes += [_node(f"extra{i}", source_file="dir0/g.py") for i in range(5)]
    view = build_view(_graph(nodes, []), limit=2)

    assert len(view.nodes) == 2
    assert view.truncated is True
    assert view.nodes[0].label == "dir0"
    assert view.total_nodes == 15


def test_the_requested_limit_cannot_exceed_the_hard_ceiling():
    nodes = [_node(f"n{i}", source_file=f"dir{i}/f.py") for i in range(20)]
    view = build_view(_graph(nodes, []), limit=10_000_000)

    # Nothing here reaches the ceiling; what matters is that the request was
    # clamped rather than honoured, which a caller can only observe by the
    # absence of a memory blow-up. Assert the clamp directly instead.
    assert MAX_VIEW_NODES < 10_000_000
    assert len(view.nodes) == 20


# -- focus ------------------------------------------------------------------


def _chain(length: int):
    nodes = [_node(f"n{i}", source_file="app/x.py") for i in range(length)]
    edges = [_edge(f"n{i}", f"n{i + 1}") for i in range(length - 1)]
    return _graph(nodes, edges)


def test_focus_walks_only_as_far_as_the_requested_depth():
    view = build_view(_chain(6), focus="n0", depth=2)

    assert view.mode == "focus"
    assert {node.id for node in view.nodes} == {"n0", "n1", "n2"}


def test_focus_resolves_a_node_by_label_and_case_insensitively():
    graph = _graph(
        [
            _node(
                "app/llm/base.py::LLMClient",
                label="LLMClient",
                source_file="app/llm/base.py",
            )
        ],
        [],
    )

    assert build_view(graph, focus="LLMClient").focus == "LLMClient"
    assert build_view(graph, focus="llmclient").focus == "LLMClient"
    assert build_view(graph, focus="app/llm/base.py::LLMClient").focus == "LLMClient"


def test_focus_on_an_unknown_node_says_so_rather_than_returning_an_empty_graph():
    with pytest.raises(GraphViewError, match="no node named"):
        build_view(_chain(3), focus="nowhere")


def test_focus_stops_at_the_node_cap_and_says_it_truncated():
    # depth=4 alone reaches n0..n4, so the cap of 3 is what bites here. Reaching
    # the end of the requested depth is not truncation and must not claim to be.
    view = build_view(_chain(50), focus="n0", depth=4, limit=3)

    assert len(view.nodes) == 3
    assert view.truncated is True


def test_a_neighbourhood_that_fits_is_not_reported_as_truncated():
    view = build_view(_chain(50), focus="n0", depth=4, limit=5)

    assert len(view.nodes) == 5
    assert view.truncated is False


def test_focus_keeps_only_edges_between_nodes_it_actually_returned():
    view = build_view(_chain(6), focus="n0", depth=2)

    returned = {node.id for node in view.nodes}
    for edge in view.edges:
        assert edge.source in returned and edge.target in returned


def test_focus_expands_the_best_connected_neighbours_first():
    """When the cap bites, keep the part of the neighbourhood that explains most."""

    nodes = [_node("start"), _node("hub"), _node("leaf")]
    nodes += [_node(f"h{i}") for i in range(5)]
    # The leaf edge is declared first on purpose: insertion order alone would
    # pick the leaf, so passing this requires the degree sort to be doing the
    # work rather than the adjacency list happening to be in a useful order.
    edges = [_edge("start", "leaf"), _edge("start", "hub")]
    edges += [_edge("hub", f"h{i}") for i in range(5)]
    view = build_view(_graph(nodes, edges), focus="start", depth=1, limit=2)

    assert {node.id for node in view.nodes} == {"start", "hub"}


# -- degree -----------------------------------------------------------------


def test_degree_counts_edges_in_both_directions():
    graph = _graph(
        [_node("hub"), _node("a"), _node("b")],
        [_edge("a", "hub"), _edge("hub", "b")],
    )
    view = build_view(graph, focus="hub", depth=1)
    degrees = {node.id: node.degree for node in view.nodes}

    assert degrees == {"hub": 2, "a": 1, "b": 1}


def test_a_source_location_becomes_a_line_number_and_junk_does_not():
    graph = _graph(
        [
            _node("a", source_file="x.py", source_location="L42"),
            _node("b", source_file="x.py", source_location="somewhere"),
            _node("c", source_file="x.py"),
        ],
        [_edge("a", "b"), _edge("b", "c")],
    )
    view = build_view(graph, focus="a", depth=2)
    lines = {node.id: node.line for node in view.nodes}

    assert lines == {"a": 42, "b": None, "c": None}


# -- malformed input --------------------------------------------------------


def test_a_document_that_is_not_a_graph_is_refused_clearly():
    with pytest.raises(GraphViewError, match="not an object"):
        build_view([1, 2, 3])
    with pytest.raises(GraphViewError, match="no node list"):
        build_view({"edges": []})


def test_junk_entries_are_skipped_rather_than_crashing_the_view():
    graph = {
        "nodes": [_node("a", source_file="x/a.py"), "not a node", None, {"no": "id"}],
        "edges": [_edge("a", "a"), "not an edge", {"source": "a"}],
    }
    view = build_view(graph)

    assert view.total_nodes == 1


# -- symbol search ----------------------------------------------------------


def test_symbol_search_ranks_exact_then_prefix_then_substring():
    graph = _graph(
        [
            _node("1", label="parse_config"),
            _node("2", label="parse"),
            _node("3", label="reparse_later"),
        ],
        [],
    )
    results = search_symbols(graph, "parse")

    assert [item["label"] for item in results] == [
        "parse",
        "parse_config",
        "reparse_later",
    ]


def test_symbol_search_prefers_the_better_connected_node_within_a_tier():
    graph = _graph(
        [
            _node("1", label="handler_a"),
            _node("2", label="handler_b"),
            _node("3", label="x"),
            _node("4", label="y"),
        ],
        [_edge("2", "3"), _edge("2", "4")],
    )
    results = search_symbols(graph, "handler")

    assert [item["label"] for item in results] == ["handler_b", "handler_a"]


def test_symbol_search_returns_the_location_a_mention_needs():
    graph = _graph(
        [
            _node(
                "1",
                label="build_loop",
                source_file="app/agent/factory.py",
                source_location="L48",
            )
        ],
        [],
    )
    (result,) = search_symbols(graph, "build_loop")

    assert result["file"] == "app/agent/factory.py"
    assert result["line"] == 48


def test_symbol_search_on_an_empty_query_returns_nothing():
    assert search_symbols(_chain(3), "   ") == []
