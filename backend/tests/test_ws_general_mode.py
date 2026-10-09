from __future__ import annotations

from app.llm.mock_client import MockLLMClient
from app.prompts.sections import GENERAL_ASSISTANCE
from app.ws import _build_for_mode


def test_non_tool_provider_can_answer_in_coding_mode_without_tools():
    llm = MockLLMClient([])
    loop = _build_for_mode(
        "coding",
        None,
        "supervised",
        lambda *_args: False,
        llm=llm,
        tools_enabled=False,
    )

    assert loop.history[0].content == GENERAL_ASSISTANCE
    assert loop._tools.schemas() == []


def test_non_tool_provider_can_answer_in_research_mode_without_fake_sources():
    llm = MockLLMClient([])
    loop = _build_for_mode(
        "research",
        None,
        "supervised",
        lambda *_args: False,
        llm=llm,
        tools_enabled=False,
    )

    assert loop.history[0].content == GENERAL_ASSISTANCE
    assert loop._tools.schemas() == []


def test_chat_mode_builds_general_loop_with_no_tools():
    llm = MockLLMClient([])
    loop = _build_for_mode(
        "chat",
        None,
        "supervised",
        lambda *_args: False,
        llm=llm,
    )

    assert loop.history[0].content == GENERAL_ASSISTANCE
    assert loop._tools.schemas() == []


def test_coding_mode_registers_code_graph_only_when_available(tmp_path):
    llm = MockLLMClient([])
    base = _build_for_mode(
        "coding",
        str(tmp_path),
        "auto",
        lambda *_args: False,
        llm=llm,
    )
    with_graph = _build_for_mode(
        "coding",
        str(tmp_path),
        "auto",
        lambda *_args: False,
        llm=llm,
        graph_available=True,
    )

    base_names = [schema["name"] for schema in base._tools.schemas()]
    graph_names = [schema["name"] for schema in with_graph._tools.schemas()]
    assert "graph_query" not in base_names
    assert "graph_query" in graph_names
    assert "graph_query" in with_graph.history[0].content
