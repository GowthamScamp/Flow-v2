"""Web search: Off, Ask each time or Auto, one choice for every mode (ADR-057).

The owner's review of 2026-11-08: a control to turn web search on and off, where
"manual" asks before every search and "auto" never asks, the same in Chat,
Research and Code.
"""

from __future__ import annotations

import pytest
from pydantic import ValidationError

from app.agent.factory import build_coding_loop, build_general_loop
from app.realtime.schemas import PromptMessage
from app.search.base import SearchFilters, SearchResult
from app.settings.models import ResearchSettings
from app.tools.base import ApprovalDecision, ApprovalRequest

WEB = {"web_search", "fetch_page"}


class _Search:
    name = "stub"

    def __init__(self) -> None:
        self.queries: list[str] = []

    async def search(
        self, query: str, *, max_results: int = 5, filters: SearchFilters | None = None
    ) -> list[SearchResult]:
        del max_results, filters
        self.queries.append(query)
        return [SearchResult(title="Result", url="https://example.org/a", snippet="x")]


class _Approver:
    def __init__(self, answer: bool = True) -> None:
        self.answer = answer
        self.requests: list[ApprovalRequest] = []

    async def __call__(self, request: ApprovalRequest) -> ApprovalDecision:
        self.requests.append(request)
        return ApprovalDecision(approved=self.answer)


def _names(loop) -> set[str]:
    return {schema["name"] for schema in loop._tools.schemas()}


def test_the_choice_is_a_setting_and_new_installs_ask_each_time():
    assert ResearchSettings().web_search == "ask"
    for value in ("off", "ask", "auto"):
        assert ResearchSettings(web_search=value).web_search == value
    with pytest.raises(ValidationError):
        ResearchSettings(web_search="sometimes")


def test_every_prompt_can_carry_the_choice():
    assert PromptMessage(type="prompt", text="hi").web_search is None
    assert PromptMessage(type="prompt", text="hi", web_search="off").web_search == "off"
    with pytest.raises(ValidationError):
        PromptMessage(type="prompt", text="hi", web_search="never")


@pytest.mark.usefixtures("scripted_headless")
def test_off_hides_the_web_tools_from_the_model_and_on_shows_them():
    loop = build_general_loop(search_provider=_Search())
    assert _names(loop) >= WEB
    loop.set_web_search("off")
    assert not (WEB & _names(loop))
    loop.set_web_search("auto")
    assert _names(loop) >= WEB


@pytest.mark.usefixtures("scripted_headless")
async def test_off_refuses_a_web_call_made_anyway_and_says_how_to_turn_it_on():
    search = _Search()
    loop = build_general_loop(search_provider=search)
    loop.set_web_search("off")
    result = await loop._tools.dispatch("web_search", '{"query": "flow"}')
    assert not result.ok
    assert "Web search is off" in (result.error or "")
    assert search.queries == []


@pytest.mark.usefixtures("scripted_headless")
async def test_ask_asks_before_every_search_even_where_the_policy_allows():
    approver = _Approver()
    search = _Search()
    loop = build_general_loop(
        search_provider=search,
        approve=approver,
        permission_policy={"external_apis": "allow"},
    )
    loop.set_web_search("ask")
    for query in ("one", "two"):
        result = await loop._tools.dispatch("web_search", f'{{"query": "{query}"}}')
        assert result.ok, result.error
    assert len(approver.requests) == 2
    assert search.queries == ["one", "two"]
    assert not loop._tools.runs_alongside("web_search", '{"query": "x"}')


@pytest.mark.usefixtures("scripted_headless")
async def test_a_refused_search_does_not_run():
    search = _Search()
    loop = build_general_loop(search_provider=search, approve=_Approver(answer=False))
    loop.set_web_search("ask")
    result = await loop._tools.dispatch("web_search", '{"query": "flow"}')
    assert not result.ok
    assert search.queries == []


@pytest.mark.usefixtures("scripted_headless")
async def test_auto_never_asks_even_where_the_policy_would():
    approver = _Approver()
    search = _Search()
    loop = build_general_loop(
        search_provider=search,
        approve=approver,
        permission_policy={"external_apis": "ask"},
    )
    loop.set_web_search("auto")
    result = await loop._tools.dispatch("web_search", '{"query": "flow"}')
    assert result.ok, result.error
    assert approver.requests == []
    assert loop._tools.runs_alongside("web_search", '{"query": "x"}')


@pytest.mark.usefixtures("scripted_headless")
async def test_a_tool_set_to_deny_in_settings_stays_denied_under_auto():
    search = _Search()
    loop = build_general_loop(search_provider=search)
    loop._tools.configure_runtime(
        session_id=None, tool_permissions={"web_search": "deny"}
    )
    loop.set_web_search("auto")
    result = await loop._tools.dispatch("web_search", '{"query": "flow"}')
    assert not result.ok
    assert search.queries == []


@pytest.mark.usefixtures("scripted_headless")
def test_the_choice_reaches_only_web_tools():
    loop = build_coding_loop(search_provider=_Search())
    before = _names(loop) - WEB
    loop.set_web_search("off")
    assert _names(loop) == before


@pytest.mark.usefixtures("scripted_headless")
def test_the_coding_agent_can_search_when_a_search_service_exists(tmp_path):
    with_search = build_coding_loop(workspace_dir=tmp_path, search_provider=_Search())
    without = build_coding_loop(workspace_dir=tmp_path)
    assert _names(with_search) >= WEB
    assert not (WEB & _names(without))
    # Nothing about the web in the prompt of an agent that cannot use it, so
    # the evals and every run without a search service keep today's prompt.
    assert "web_search" not in str(without._history[0].content)
    assert "web_search" in str(with_search._history[0].content)
