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
