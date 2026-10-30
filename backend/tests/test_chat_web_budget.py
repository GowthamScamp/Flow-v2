"""Chat on the web: one reply spends at most 45 seconds searching and reading,
reads run together, and pages with no text are not fetched.

The owner watched a chat reply alternate thinking and fetching for minutes,
YouTube included. These replay that through a scripted model and a clock the
test moves by hand.
"""

from __future__ import annotations

import asyncio
import json
from typing import Any, ClassVar

import httpx
import pytest

from app.agent.content import content_text
from app.agent.events import ChatMessage, ToolCall
from app.agent.loop import AgentLoop
from app.llm.base import CompletionRequest, CompletionResult, StreamDone
from app.search.base import SearchFilters, SearchResult
from app.search.tavily import TavilySearchProvider
from app.tools.base import Tool, ToolContext, ToolResult, WebBudget
from app.tools.registry import ToolRegistry
from app.tools.research.fetch_page import FetchPageTool
from app.tools.research.web_search import WebSearchTool


class _Clock:
    def __init__(self) -> None:
        self.now = 1_000.0

    def __call__(self) -> float:
        return self.now


class _Scripted:
    name = "scripted"

    def __init__(self, results: list[CompletionResult]) -> None:
        self.results = list(results)
        self.requests: list[CompletionRequest] = []

    async def stream(self, request: CompletionRequest):
        self.requests.append(request)
        yield StreamDone(self.results.pop(0))


def _search_call(call_id: str, query: str) -> CompletionResult:
    return CompletionResult(
        message=ChatMessage(
            role="assistant",
            tool_calls=[ToolCall(call_id, "web_search", json.dumps({"query": query}))],
        ),
        stop_reason="tool_calls",
    )


def _answer(text: str) -> CompletionResult:
    return CompletionResult(
        message=ChatMessage(role="assistant", content=text), stop_reason="end_turn"
    )


class _SlowSearch:
    """A search engine that takes ``seconds`` of the test clock per query."""

    name = "slow"

    def __init__(self, clock: _Clock, seconds: float) -> None:
        self.clock = clock
        self.seconds = seconds
        self.queries: list[str] = []
        self.filters: list[SearchFilters | None] = []

    async def search(
        self,
        query: str,
        *,
        max_results: int = 5,
        filters: SearchFilters | None = None,
    ) -> list[SearchResult]:
        self.queries.append(query)
        self.filters.append(filters)
        self.clock.now += self.seconds
        return [SearchResult("A page", f"https://example.org/{len(self.queries)}", "x")]


def _chat_loop(model: _Scripted, engine: _SlowSearch, clock: _Clock) -> AgentLoop:
    ctx = ToolContext(
        search_provider=engine,
        web_budget=WebBudget(clock=clock),
        search_hints=SearchFilters(depth="fast", chunks_per_source=3),
    )
    registry = ToolRegistry(ctx)
    registry.register(WebSearchTool())
    registry.register(FetchPageTool())
    return AgentLoop(model, registry, "You are a test agent.")


@pytest.mark.asyncio
async def test_a_reply_that_keeps_searching_is_asked_to_answer_after_45_seconds():
    clock = _Clock()
    engine = _SlowSearch(clock, seconds=20)
    model = _Scripted(
        [
            _search_call("1", "black hole equations"),
            _search_call("2", "kerr metric"),
            _search_call("3", "hawking radiation"),
            _answer("Here is what I found."),
        ]
    )

    events = [event async for event in _chat_loop(model, engine, clock).run_turn("q")]

    # 20 s + 20 s + 20 s: the third search finishes past 45 s, so the next
    # model call has no tools and is told to answer.
    assert len(engine.queries) == 3
    final = model.requests[-1]
    assert final.tools == []
    assert all(not message.tool_calls for message in final.messages)
    assert all(message.role != "tool" for message in final.messages)
    assert "time for searching the web in this reply is up" in content_text(
        final.messages[-1].content
    )
    # The results are still in front of the model, written out as text.
    assert any(
        "Result of web_search" in content_text(message.content)
        for message in final.messages
    )
    assert [e.type for e in events][-1] == "turn_end"
    assert not any(e.type == "error" for e in events)


@pytest.mark.asyncio
async def test_a_web_call_after_the_time_is_up_does_not_run():
    clock = _Clock()
    engine = _SlowSearch(clock, seconds=0)
    budget = WebBudget(clock=clock)
    registry = ToolRegistry(ToolContext(search_provider=engine, web_budget=budget))
    registry.register(WebSearchTool())
    budget.start()
    clock.now += 46

    result = await registry.dispatch("web_search", '{"query": "anything"}')

    assert result.ok
    assert "Search time (45 s) is up" in (result.output or "")
    assert engine.queries == []


@pytest.mark.asyncio
async def test_the_time_and_page_budget_start_again_with_each_turn():
    clock = _Clock()
    budget = WebBudget(clock=clock)
    registry = ToolRegistry(ToolContext(web_budget=budget))
    budget.start()
    budget.pages = 4
    clock.now += 60
    assert registry.web_budget_spent

    registry.start_turn()

    assert not registry.web_budget_spent
    assert budget.pages == 0
    assert budget.remaining() == 45


@pytest.mark.asyncio
async def test_a_page_that_is_still_loading_at_the_deadline_is_cut_off():
    budget = WebBudget(seconds=0.05)
    ctx = ToolContext(web_budget=budget)

    async def never(url: str) -> tuple[str, str]:
        await asyncio.sleep(5)
        return "late", "text/plain"

    ctx.page_fetcher = never
    registry = ToolRegistry(ctx)
    registry.register(FetchPageTool())

    result = await registry.dispatch("fetch_page", '{"url": "https://example.org/a"}')

    assert not result.ok
    assert "search limit" in (result.error or "")


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "url",
    [
        "https://www.youtube.com/watch?v=63NxCp-m-dM",
        "https://youtu.be/63NxCp",
        "https://x.com/someone/status/1",
    ],
)
async def test_video_and_social_pages_are_skipped_not_fetched(url: str):
    fetched: list[str] = []

    async def fetcher(target: str) -> tuple[str, str]:
        fetched.append(target)
        return "body", "text/plain"

    registry = ToolRegistry(ToolContext(page_fetcher=fetcher))
    registry.register(FetchPageTool())

    result = await registry.dispatch("fetch_page", json.dumps({"url": url}))

    assert result.ok
    assert (result.output or "").startswith("Skipped ")
    assert fetched == []


@pytest.mark.asyncio
async def test_a_reply_reads_at_most_four_pages():
    async def fetcher(target: str) -> tuple[str, str]:
        return f"text of {target}", "text/plain"

    budget = WebBudget()
    registry = ToolRegistry(ToolContext(page_fetcher=fetcher, web_budget=budget))
    registry.register(FetchPageTool())

    outputs = [
        await registry.dispatch(
            "fetch_page", json.dumps({"url": f"https://example.org/{index}"})
        )
        for index in range(5)
    ]

    assert [("text of" in (item.output or "")) for item in outputs] == [
        True,
        True,
        True,
        True,
        False,
    ]
    assert "You have read 4 pages" in (outputs[4].output or "")


@pytest.mark.asyncio
async def test_chat_searches_ask_for_fast_results_with_passages():
    clock = _Clock()
    engine = _SlowSearch(clock, seconds=0)
    model = _Scripted([_search_call("1", "kerr metric"), _answer("Done.")])

    [event async for event in _chat_loop(model, engine, clock).run_turn("q")]

    sent = engine.filters[0]
    assert sent is not None
    assert (sent.depth, sent.chunks_per_source) == ("fast", 3)
    assert sent.empty  # hints narrow nothing


class _Gate(Tool):
    """A read that waits until every call of the batch has started."""

    name = "read_file"
    description = "Read."
    parameters: ClassVar[dict[str, object]] = {
        "type": "object",
        "properties": {"path": {"type": "string"}},
        "required": ["path"],
    }

    def __init__(self, expected: int) -> None:
        self.started = 0
        self.expected = expected
        self.all_started = asyncio.Event()

    async def execute(self, args: dict[str, Any], ctx: ToolContext) -> ToolResult:
        self.started += 1
        if self.started == self.expected:
            self.all_started.set()
        await asyncio.wait_for(self.all_started.wait(), timeout=2)
        return ToolResult.success(f"{args['path']} (call {ctx.current_tool_call_id})")


@pytest.mark.asyncio
async def test_reads_asked_for_together_run_together_and_answer_in_order():
    gate = _Gate(expected=3)
    registry = ToolRegistry(ToolContext())
    registry.register(gate)
    calls = [
        ToolCall(str(index), "read_file", json.dumps({"path": f"f{index}.py"}))
        for index in range(3)
    ]
    model = _Scripted(
        [
            CompletionResult(
                message=ChatMessage(role="assistant", tool_calls=calls),
                stop_reason="tool_calls",
            ),
            _answer("Read them."),
        ]
    )

    loop = AgentLoop(model, registry, "You are a test agent.")
    events = [event async for event in loop.run_turn("read three files")]

    # Run one at a time, the first call would wait for the other two forever.
    results = [e for e in events if e.type == "tool_result"]
    assert [r.ok for r in results] == [True, True, True]
    assert [r.tool_call_id for r in results] == ["0", "1", "2"]
    # Each call saw its own id, not the last one started.
    assert [r.summary for r in results] == [
        "f0.py (call 0)",
        "f1.py (call 1)",
        "f2.py (call 2)",
    ]
    announced = [e.tool_call_id for e in events if e.type == "tool_call"]
    assert announced == ["0", "1", "2"]
    tool_messages = [m.tool_call_id for m in loop.history if m.role == "tool"]
    assert tool_messages == ["0", "1", "2"]


@pytest.mark.asyncio
async def test_a_read_that_must_be_approved_is_not_run_alongside_others():
    registry = ToolRegistry(ToolContext(permission_policy={"external_apis": "ask"}))
    registry.register(WebSearchTool())
    registry.register(_Gate(expected=1))

    assert not registry.runs_alongside("web_search")
    assert registry.runs_alongside("read_file")


def _tavily_payload(filters: SearchFilters | None) -> dict[str, object]:
    sent: dict[str, object] = {}

    async def handler(request: httpx.Request) -> httpx.Response:
        sent.update(json.loads(request.content))
        return httpx.Response(200, json={"results": []})

    transport = httpx.MockTransport(handler)
    original = httpx.AsyncClient

    def client(*args: Any, **kwargs: Any) -> httpx.AsyncClient:
        kwargs["transport"] = transport
        return original(*args, **kwargs)

    provider = TavilySearchProvider("tvly-test-key")
    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(httpx, "AsyncClient", client)
        asyncio.run(provider.search("q", max_results=5, filters=filters))
    return sent


def test_tavily_receives_the_depth_and_passages_asked_for():
    payload = _tavily_payload(
        SearchFilters(depth="fast", chunks_per_source=3, topic="news")
    )

    assert payload["search_depth"] == "fast"
    assert payload["chunks_per_source"] == 3
    assert payload["topic"] == "news"
    # Hints alone do not turn on the date and domain parameters.
    assert "include_domains" not in payload


def test_tavily_keeps_its_default_search_without_hints():
    payload = _tavily_payload(None)

    assert payload["search_depth"] == "basic"
    assert "chunks_per_source" not in payload
