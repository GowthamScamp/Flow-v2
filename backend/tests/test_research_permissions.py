"""Research web access under the permission policy every preset applies.

Every preset sets ``external_apis`` to ``ask``, and web_search / fetch_page are
``external_apis`` tools. The research loop was built without an approval
callback, so the context's default deny-all answered every ask: with default
settings, research refused each search and page read without the user ever
seeing a request. These drive the real loop, registry, and tools.
"""

from __future__ import annotations

import json

import pytest

from app.agent.events import ToolCall
from app.agent.factory import build_research_loop
from app.llm.mock_client import MockLLMClient, MockTurn
from app.search.corpus import CorpusSearchProvider, mona_lisa_corpus
from app.tools.base import ApprovalDecision, ApprovalRequest

_ASK = {"external_apis": "ask"}


def _search_then_answer() -> list[MockTurn]:
    return [
        MockTurn(
            tool_calls=[
                ToolCall(
                    id="s1",
                    name="web_search",
                    arguments=json.dumps({"query": "who painted the Mona Lisa"}),
                )
            ]
        ),
        MockTurn(text="Done."),
    ]


async def _results(loop) -> list:
    return [
        event
        async for event in loop.run_turn("research this")
        if event.type == "tool_result"
    ]


@pytest.mark.asyncio
async def test_research_asks_before_searching_and_runs_once_approved():
    asked: list[ApprovalRequest] = []

    async def approve(request: ApprovalRequest) -> ApprovalDecision:
        asked.append(request)
        return ApprovalDecision(approved=True)

    corpus = mona_lisa_corpus()
    loop = build_research_loop(
        llm=MockLLMClient(_search_then_answer()),
        search_provider=CorpusSearchProvider(corpus),
        page_fetcher=corpus.fetch,
        permission_policy=_ASK,
        approve=approve,
    )

    results = await _results(loop)

    assert len(asked) == 1
    assert asked[0].kind == "external_apis"
    # The request names what is actually being sent, not just the tool.
    assert "who painted the Mona Lisa" in asked[0].summary
    assert results and results[0].name == "web_search" and results[0].ok


def test_a_note_may_name_a_fetched_page_by_the_url_that_was_requested():
    # fetch_page registers the normalized `https://example.com/`; the model
    # asked for, and cites, `https://example.com`.
    from app.tools.research.notes import NotesStore

    notes = NotesStore()
    notes.begin_run()
    fetched = notes.register_source("https://example.com/", "Example Domain")

    assert notes.source_for("https://example.com") is fetched
    assert notes.source_for("HTTPS://EXAMPLE.COM/#top") is fetched
    assert notes.source_for("https://example.com/other") is None

    first = notes.add("fact one", "https://example.com", excerpt="Example Domain")
    second = notes.add("fact two", "https://example.com/", excerpt="Example Domain")
    assert first.source == second.source == "https://example.com/"
    assert notes.run_unique_sources() == ["https://example.com/"]


@pytest.mark.asyncio
async def test_research_rejection_reaches_the_model_as_an_observation():
    async def reject(_request: ApprovalRequest) -> ApprovalDecision:
        return ApprovalDecision.reject()

    corpus = mona_lisa_corpus()
    loop = build_research_loop(
        llm=MockLLMClient(_search_then_answer()),
        search_provider=CorpusSearchProvider(corpus),
        page_fetcher=corpus.fetch,
        permission_policy=_ASK,
        approve=reject,
    )

    results = await _results(loop)

    assert results and not results[0].ok
    assert "not approved" in results[0].summary
