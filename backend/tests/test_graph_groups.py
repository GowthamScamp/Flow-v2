"""Community names and group drill-in, as a real graphify build writes them.

Both defects here were invisible to the hand-built fixtures and surfaced the
first time the map was driven with a real graph (this repository's own
backend: 1,879 nodes, 101 communities):

* graphify names each community on the *node* -- ``community_name`` -- and the
  view only looked for a top-level name map, so every group on the map read
  ``Community 0`` .. ``Community 100``.
* A group's drill-in sent its display string as a node focus. No node is called
  ``Community 0``, so drilling into any community -- the map's primary
  interaction -- failed with "no node named 'Community 0' is in this graph".
"""

from __future__ import annotations

import pytest

from app.graph.view import GraphViewError, build_index, build_view, view_from_index


def _node(node_id, *, community=None, name=None, source_file=None, label=None):
    """A node in the exact shape graphify 0.x writes after clustering."""

    node = {
        "id": node_id,
        "label": label or node_id,
        "file_type": "code",
        "source_file": source_file or f"app/{node_id}.py",
        "source_location": "L1",
    }
    if community is not None:
        node["community"] = community
    if name is not None:
        node["community_name"] = name
    return node


def _edge(source, target):
    return {"source": source, "target": target, "relation": "calls"}


# -- names ------------------------------------------------------------------


def test_the_per_node_community_name_graphify_writes_is_used():
    graph = {
        "nodes": [
            _node("a", community=0, name="runtime.py"),
            _node("b", community=0, name="runtime.py"),
            _node("c", community=1, name="LLMClient"),
        ],
        "edges": [_edge("a", "c")],
    }

    labels = {node.label for node in build_view(graph).nodes}

    assert labels == {"runtime.py", "LLMClient"}


def test_two_communities_sharing_a_name_stay_two_groups():
    # The real graph had two communities both named "Any". Using the name as
    # the group key merged them into one bubble with the wrong size.
    graph = {
        "nodes": [
            _node("a", community=0, name="Any"),
            _node("b", community=0, name="Any"),
            _node("c", community=1, name="Any"),
        ],
        "edges": [_edge("a", "c")],
    }

    view = build_view(graph)

    assert sorted(node.size for node in view.nodes) == [1, 2]


def test_communities_sharing_a_name_are_labelled_distinguishably():
    graph = {
        "nodes": [
            _node("a", community=0, name="Any"),
            _node("c", community=1, name="Any"),
        ],
        "edges": [_edge("a", "c")],
    }

    labels = [node.label for node in build_view(graph).nodes]

    assert len(set(labels)) == 2, labels
    assert all(label.startswith("Any") for label in labels)


def test_an_unnamed_community_still_gets_a_placeholder():
    graph = {"nodes": [_node("a", community=3)], "edges": []}

    assert [node.label for node in build_view(graph).nodes] == ["Community 3"]


def test_a_top_level_name_map_still_wins_over_nothing():
    graph = {
        "nodes": [_node("a", community=0), _node("b", community=1)],
        "edges": [_edge("a", "b")],
        "community_names": {"0": "Provider adapters", "1": "Transcript storage"},
    }

    labels = {node.label for node in build_view(graph).nodes}

    assert labels == {"Provider adapters", "Transcript storage"}


# -- drill-in ---------------------------------------------------------------


def test_every_group_on_the_overview_can_be_drilled_into():
    # The regression guard for the broken map: whatever key the overview hands
    # out for a group must be accepted back as a group to drill into.
    graph = {
        "nodes": [
            _node("a", community=0, name="runtime.py"),
            _node("b", community=0, name="runtime.py"),
            _node("c", community=1, name="Any"),
            _node("d", community=2, name="Any"),
        ],
        "edges": [_edge("a", "b"), _edge("b", "c"), _edge("c", "d")],
    }
    index = build_index(graph)

    for group in view_from_index(index).nodes:
        drilled = view_from_index(index, group=group.group)
        assert drilled.mode == "group"
        assert len(drilled.nodes) == group.size, group.label


def test_drilling_into_a_community_returns_exactly_its_members():
    graph = {
        "nodes": [
            _node("a", community=0, name="runtime.py"),
            _node("b", community=0, name="runtime.py"),
            _node("c", community=1, name="LLMClient"),
        ],
        "edges": [_edge("a", "b"), _edge("b", "c")],
    }
    index = build_index(graph)
    key = next(n.group for n in view_from_index(index).nodes if n.label == "runtime.py")

    drilled = view_from_index(index, group=key)

    assert {node.id for node in drilled.nodes} == {"a", "b"}
    # Named by what the reader saw on the map, not by an internal key.
    assert drilled.focus == "runtime.py"


def test_drilling_into_a_directory_group_returns_its_files():
    graph = {
        "nodes": [
            _node("a", source_file="app/llm/base.py"),
            _node("b", source_file="app/llm/factory.py"),
            _node("c", source_file="app/memory/db.py"),
        ],
        "edges": [_edge("a", "c")],
    }
    index = build_index(graph)
    key = next(n.group for n in view_from_index(index).nodes if n.label == "app/llm")

    assert {node.id for node in view_from_index(index, group=key).nodes} == {"a", "b"}


def test_a_group_view_keeps_only_edges_between_its_own_members():
    graph = {
        "nodes": [
            _node("a", community=0, name="one"),
            _node("b", community=0, name="one"),
            _node("c", community=1, name="two"),
        ],
        "edges": [_edge("a", "b"), _edge("b", "c")],
    }
    index = build_index(graph)
    key = next(n.group for n in view_from_index(index).nodes if n.label == "one")

    drilled = view_from_index(index, group=key)

    assert [(e.source, e.target) for e in drilled.edges] == [("a", "b")]


def test_a_large_group_is_capped_to_its_best_connected_members():
    members = [_node(f"m{i}", community=0, name="big") for i in range(10)]
    # m0 is the hub; everything else touches it once.
    edges = [_edge("m0", f"m{i}") for i in range(1, 10)] + [_edge("m1", "m2")]
    index = build_index({"nodes": members, "edges": edges})
    key = view_from_index(index).nodes[0].group

    drilled = view_from_index(index, group=key, limit=3)

    assert len(drilled.nodes) == 3
    assert drilled.truncated is True
    assert "m0" in {node.id for node in drilled.nodes}


def test_a_group_that_fits_is_not_reported_as_truncated():
    index = build_index(
        {
            "nodes": [
                _node("a", community=0, name="x"),
                _node("b", community=0, name="x"),
            ],
            "edges": [_edge("a", "b")],
        }
    )
    key = view_from_index(index).nodes[0].group

    assert view_from_index(index, group=key).truncated is False


def test_an_unknown_group_says_so():
    index = build_index({"nodes": [_node("a", community=0)], "edges": []})

    with pytest.raises(GraphViewError, match="no group"):
        view_from_index(index, group="community:99")


def test_a_node_focus_still_works_alongside_groups():
    graph = {
        "nodes": [
            _node("a", community=0, name="runtime.py", label="parse"),
            _node("b", community=1, name="LLMClient", label="build"),
        ],
        "edges": [_edge("a", "b")],
    }

    view = view_from_index(build_index(graph), focus="parse")

    assert view.mode == "focus"
    assert {node.label for node in view.nodes} == {"parse", "build"}


def test_a_focus_by_id_lands_on_that_node_when_labels_collide():
    # 410 of 1,879 nodes in a real graph share a label. The map drills by id
    # for exactly this reason, so the id has to resolve before any label match.
    graph = {
        "nodes": [
            _node("loop_init", label=".__init__()", source_file="app/agent/loop.py"),
            _node("audit_init", label=".__init__()", source_file="app/audit.py"),
            _node("other", label="other", source_file="app/audit.py"),
        ],
        "edges": [_edge("audit_init", "other")],
    }

    view = view_from_index(build_index(graph), focus="audit_init", depth=1)

    assert view.nodes[0].id == "audit_init"
    assert {node.id for node in view.nodes} == {"audit_init", "other"}
