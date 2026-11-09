"""Research under the chat box's web search choice (ADR-057).

Off reads nothing from the web, Ask shows each round of searches before it runs
(one question per round, not per query: a Deep run makes dozens), and Auto runs
as Research always has.
"""

from __future__ import annotations

from dataclasses import replace

import pytest

from app.research.presets import PRESETS
from app.tools.base import ApprovalDecision, ApprovalRequest
from tests.test_research_engine import (
    FakeSearch,
    RoleModel,
    _no_paper_network,  # noqa: F401 - fixture, used by name
    _pipeline,
    _run,
    _scaled,
    _text,
)

pytestmark = pytest.mark.usefixtures("_no_paper_network")


class _Approver:
    def __init__(self, *answers: bool) -> None:
        self.answers = list(answers)
        self.requests: list[ApprovalRequest] = []

    async def __call__(self, request: ApprovalRequest) -> ApprovalDecision:
        self.requests.append(request)
        return ApprovalDecision(approved=self.answers.pop(0) if self.answers else True)


def _with(pipeline, web_search: str, approver: _Approver | None = None):
    pipeline.configure(replace(pipeline.config, web_search=web_search))
    if approver is not None:
        pipeline._conversation.tool_context.approve = approver
    return pipeline


async def test_off_searches_nothing_and_says_the_sources_were_limited():
    search = FakeSearch()
    pipeline, _loop, _notes = _pipeline(
        RoleModel(), search, _scaled(PRESETS["standard"], 0.0125)
    )
    approver = _Approver()
    events = await _run(_with(pipeline, "off", approver))
    assert "Web search is off in the chat box" in _text(events)
    assert search.queries == []
    assert search.extracted == []
    assert approver.requests == []
    assert pipeline.last_report is not None
    assert pipeline.last_report.limited_sources is True


async def test_ask_shows_standards_one_round_with_its_queries_before_searching():
    search = FakeSearch()
    pipeline, _loop, _notes = _pipeline(
        RoleModel(), search, _scaled(PRESETS["standard"], 0.0125)
    )
    approver = _Approver(True)
    events = await _run(_with(pipeline, "ask", approver))
    assert len(approver.requests) == 1
    request = approver.requests[0]
    assert request.kind == "external_apis"
    assert "searches" in request.summary
    assert "kerr metric discovery" in request.detail
    assert search.queries, "an approved round searches"
    assert "[1]" in _text(events)
    assert pipeline.last_report is not None
    assert pipeline.last_report.limited_sources is False


async def test_a_declined_round_reads_nothing_from_the_web_and_is_labelled():
    search = FakeSearch()
    pipeline, _loop, _notes = _pipeline(
        RoleModel(), search, _scaled(PRESETS["standard"], 0.0125)
    )
    approver = _Approver(False)
    events = await _run(_with(pipeline, "ask", approver))
    assert len(approver.requests) == 1
    assert search.queries == []
    assert search.extracted == []
    assert "chose not to search the web" in _text(events)
    assert pipeline.last_report is not None
    assert pipeline.last_report.limited_sources is True


async def test_deep_asks_once_per_round_not_once_per_query():
    search = FakeSearch()
    pipeline, _loop, _notes = _pipeline(
        RoleModel(), search, _scaled(PRESETS["deep"], 0.015), style="detailed"
    )
    approver = _Approver(True, True, True)
    await _run(_with(pipeline, "ask", approver))
    # The plan has three sub-questions; their searches are one round.
    assert len(approver.requests) == 1
    assert len(search.queries) >= 3
    assert "kerr 1963" in approver.requests[0].detail


async def test_auto_never_asks():
    search = FakeSearch()
    pipeline, _loop, _notes = _pipeline(
        RoleModel(), search, _scaled(PRESETS["standard"], 0.0125)
    )
    approver = _Approver()
    await _run(_with(pipeline, "auto", approver))
    assert approver.requests == []
    assert search.queries
