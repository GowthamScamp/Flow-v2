"""The graph action allowlist is spelled in three places; they must agree.

``GraphifyRuntime.run_query`` decides which graphify subcommands a caller may
reach. Two independent callers describe that same set to their own clients: the
``code_graph`` tool's JSON-Schema ``action`` enum, which is what the model sees,
and the REST ``Literal`` in ``api/schemas.py``, which is what the OpenAPI
contract and the generated TypeScript client see.

Nothing linked them. The result was an allowlist entry (``god-nodes``) that the
runtime permitted but neither caller could produce -- dead surface in a
security-relevant list -- and, going the other way, the standing risk that a new
action added to the runtime stays unreachable, or that one added to a caller is
rejected at the boundary with a confusing error.

These tests compare the three sets directly, so drift fails here rather than
being discovered from a user's bug report.
"""

from __future__ import annotations

from typing import Literal, get_args, get_origin

from app.api.schemas import GraphQueryRequest
from app.graph.runtime import GRAPH_QUERY_ACTIONS
from app.tools.code.code_graph import CodeGraphTool


def _tool_actions() -> set[str]:
    """The enum the model is shown for ``code_graph``'s ``action`` argument."""

    action = CodeGraphTool.parameters["properties"]["action"]
    enum = action.get("enum")
    assert isinstance(enum, list), "code_graph's action property must declare an enum"
    return {str(value) for value in enum}


def _rest_actions() -> set[str]:
    """The values ``POST /workspaces/{id}/graph/query`` admits."""

    annotation = GraphQueryRequest.model_fields["action"].annotation
    assert get_origin(annotation) is Literal, (
        "GraphQueryRequest.action must stay a Literal -- a bare `str` with a "
        "pattern is erased to `string` in the OpenAPI schema, so the generated "
        "client could not express the constraint the backend enforces."
    )
    return {str(value) for value in get_args(annotation)}


def test_the_three_sets_are_found_at_all() -> None:
    # Without this, a refactor that broke any one of the three readers above
    # would leave an empty set compared against an empty set, and the equality
    # assertions below would pass while proving nothing.
    assert len(GRAPH_QUERY_ACTIONS) >= 4
    assert len(_tool_actions()) >= 4
    assert len(_rest_actions()) >= 4


def test_the_tool_offers_exactly_what_the_runtime_permits() -> None:
    assert _tool_actions() == set(GRAPH_QUERY_ACTIONS)


def test_the_rest_contract_offers_exactly_what_the_runtime_permits() -> None:
    assert _rest_actions() == set(GRAPH_QUERY_ACTIONS)


def test_architectural_hubs_are_reachable() -> None:
    """``god-nodes`` answers "what are the load-bearing parts of this repo?".

    It is the single most useful orientation query graphify offers and it was
    the entry that had gone dead in the allowlist. Named explicitly so that
    removing it again is a deliberate act with a failing test attached, not a
    silent regression of the three-way equality above.
    """

    assert "god-nodes" in GRAPH_QUERY_ACTIONS
    assert "god-nodes" in _tool_actions()
    assert "god-nodes" in _rest_actions()
