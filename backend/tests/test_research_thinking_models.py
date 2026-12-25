"""Research on a model that thinks before each answer.

Every stage has a small output limit, and thinking counts against it: the model
spent all of it and wrote nothing, so the user was told "The model did not write
an answer". The scripted OpenRouter model here thinks 1,000 tokens first,
whatever it is asked, as such models do.
"""

from __future__ import annotations

import json
from dataclasses import replace
from decimal import Decimal
from typing import Any, cast

import httpx
import pytest

from app.agent.events import ChatMessage
from app.llm.base import CompletionRequest
from app.llm.controls import ReasoningOptions
from app.llm.model_controls import LEAST_THINKING_ROOM, thinking_for
from app.llm.ollama_client import OllamaClient
from app.llm.openai_compatible_client import _model_capabilities
from app.llm.openrouter_client import OpenRouterClient
from app.research import scholarly
from app.research.pipeline import ResearchPipeline
from app.research.presets import PRESETS
from app.settings.models import ProviderCapabilities
from app.usage import CallModel, ModelCallRecord, PriceRates
from tests.test_research_engine import (
    FakeSearch,
    RoleModel,
    _pipeline,
    _run,
    _scaled,
    _text,
)

THINKS = 1_000
#: A model's entry in OpenRouter's list, but for what it says about thinking.
CATALOGUE: dict[str, Any] = {
    "id": "a/thinker",
    "supported_parameters": ["reasoning", "tools", "max_tokens", "temperature"],
}
EFFORTS = ProviderCapabilities(
    reasoning=True, reasoning_efforts=["low", "medium", "high"]
)


@pytest.fixture(autouse=True)
def _no_papers(monkeypatch: pytest.MonkeyPatch) -> None:
    async def papers(query: str, limit: int, since: object) -> list[Any]:
        return []

    for source in ("openalex", "arxiv"):
        monkeypatch.setitem(scholarly.PAPER_SOURCES, source, papers)


class ThinkingServer:
    """An OpenRouter that thinks ``thinks`` tokens, then answers by its role."""

    def __init__(self, thinks: int = THINKS) -> None:
        self.thinks = thinks
        self.payloads: list[dict[str, Any]] = []
        self.role = RoleModel()

    async def handle(self, request: httpx.Request) -> httpx.Response:
        payload = json.loads(request.content)
        self.payloads.append(payload)
        text = ""
        async for event in self.role.stream(
            CompletionRequest(
                messages=[
                    ChatMessage(role=item["role"], content=item["content"])
                    for item in payload["messages"]
                ]
            )
        ):
            if event.type == "text_delta":
                text += event.delta
        words = max(0, min(len(text) // 4 + 1, payload["max_tokens"] - self.thinks))
        thought = min(self.thinks, payload["max_tokens"])
        chunks = [
            {"choices": [{"delta": {"reasoning": "Hm. "}}]},
            {"choices": [{"delta": {"content": text if words else ""}}]},
            {
                "choices": [
                    {"delta": {}, "finish_reason": "stop" if words else "length"}
                ]
            },
            {
                "choices": [],
                "usage": {
                    "prompt_tokens": 100,
                    "completion_tokens": thought + words,
                    "total_tokens": 100 + thought + words,
                    "completion_tokens_details": {"reasoning_tokens": thought},
                },
            },
        ]
        body = "".join(f"data: {json.dumps(chunk)}\n\n" for chunk in chunks)
        return httpx.Response(200, content=(body + "data: [DONE]\n\n").encode())

    def limits(self, words: str) -> list[int]:
        """The output limits of the calls whose instructions contain ``words``."""

        return [
            payload["max_tokens"]
            for payload in self.payloads
            if words in payload["messages"][0]["content"]
        ]


async def _research(
    server: ThinkingServer,
    mode: str = "standard",
    *,
    capabilities: ProviderCapabilities = EFFORTS,
    chosen: ReasoningOptions | None = None,
    records: list[ModelCallRecord] | None = None,
    window: int = 48_000,
) -> tuple[ResearchPipeline, list[Any]]:
    async with httpx.AsyncClient(transport=httpx.MockTransport(server.handle)) as http:
        client = OpenRouterClient(
            api_key="k", model="a/thinker", client=http, capabilities=capabilities
        )
        pipeline, loop, _ = _pipeline(
            cast(Any, client),
            FakeSearch(),
            _scaled(PRESETS[mode], 0.05),
            style="detailed" if mode == "deep" else "chat",
        )
        loop.set_reasoning(chosen)
        pipeline.configure(replace(pipeline.config, context_window=window))
        if records is not None:

            async def record(item: ModelCallRecord) -> None:
                records.append(item)

            pipeline._record_call = record
            pipeline._worker_model = pipeline._orchestrator_model = CallModel(
                provider_id="or",
                model="a/thinker",
                token_kind="openrouter",
                prices=PriceRates(input=Decimal(1), output=Decimal(10)),
                price_source="test",
            )
        return pipeline, await _run(pipeline)


async def test_a_model_that_thinks_first_still_writes_a_cited_answer():
    server = ThinkingServer()
    records: list[ModelCallRecord] = []

    pipeline, events = await _research(server, records=records)

    text = _text(events)
    assert "did not write an answer" not in text
    assert "Roy Kerr in 1963 [1]." in text
    assert pipeline.last_report is not None and pipeline.last_report.grounded
    # The lowest effort it has, and room for thinking on top of each limit:
    # 120 for the route, 600 for the answer.
    assert {payload["reasoning"]["effort"] for payload in server.payloads} == {"low"}
    assert server.limits("route a research question") == [120 + LEAST_THINKING_ROOM]
    [written] = server.limits("write a research answer")
    assert 220 + LEAST_THINKING_ROOM <= written <= 600 + LEAST_THINKING_ROOM

    # Thinking is paid for like any output, and the run's own total says so.
    assert all(item.reasoning_tokens == THINKS for item in records)
    assert all((item.completion_tokens or 0) > THINKS for item in records)
    spent = sum(Decimal(item.cost_usd or "0") for item in records)
    assert spent > 0 and pipeline.spent_usd() == pytest.approx(float(spent))


async def test_a_deep_report_is_written_too():
    server = ThinkingServer()

    pipeline, events = await _research(server, "deep")

    text = _text(events)
    assert "did not write an answer" not in text and "names no source" not in text
    assert "It describes rotating black holes [" in text
    assert pipeline.last_report is not None and pipeline.last_report.grounded


@pytest.mark.parametrize(
    ("chosen", "sent", "room"),
    [
        (ReasoningOptions(effort="high"), {"effort": "high"}, 16_000),
        (ReasoningOptions(thinking_budget=2_000), {"max_tokens": 2_000}, 2_000),
    ],
)
async def test_the_users_own_choice_is_kept_and_the_answer_still_fits(
    chosen, sent, room
):
    server = ThinkingServer()

    await _research(server, "deep", chosen=chosen)

    [plan] = [
        payload
        for payload in server.payloads
        if "plan deep research" in payload["messages"][0]["content"]
    ]
    assert plan["reasoning"] == sent
    assert plan["max_tokens"] == 900 + room
    # An effort can be a share of the whole limit, 80% for high: what is left
    # is still more than the stage's own limit.
    assert plan["max_tokens"] * 0.2 > 900 or "max_tokens" in sent
    # The quick steps in between are not the task's own thinking.
    assert server.limits("route a research question") == [120 + LEAST_THINKING_ROOM]


async def test_a_model_that_does_not_think_is_asked_as_before():
    server = ThinkingServer(thinks=0)

    await _research(server, capabilities=ProviderCapabilities(reasoning=False))

    assert server.limits("route a research question") == [120]
    assert not any("reasoning" in payload for payload in server.payloads)


async def test_room_to_think_never_pushes_the_prompt_out_of_a_small_window():
    server = ThinkingServer()

    _, events = await _research(server, window=4_096)

    assert "safety limit" not in _text(events)
    assert all(payload["max_tokens"] < 0.8 * 4_096 for payload in server.payloads)
    assert all(len(payload["messages"]) == 2 for payload in server.payloads)


@pytest.mark.parametrize(
    "entry",
    [
        {
            "supported_efforts": ["high", "medium", "low"],
            "default_enabled": False,
            "mandatory": False,
        },
        {"default_enabled": False, "supports_max_tokens": True},
        {"supported_efforts": ["high", "low"], "default_effort": "none"},
    ],
)
@pytest.mark.parametrize("mode", ["standard", "deep"])
async def test_a_model_that_thinks_only_when_asked_is_not_asked(mode, entry):
    """Naming an effort, the lowest too, switches its thinking on."""

    server = ThinkingServer(thinks=0)
    capabilities = _model_capabilities(CATALOGUE | {"reasoning": entry})

    await _research(server, mode, capabilities=capabilities)

    assert not any("reasoning" in payload for payload in server.payloads)
    assert server.limits("route a research question") == [120]
    # Flow's note about it is not mistaken for the list of its parameters.
    assert all("temperature" in payload for payload in server.payloads)


async def test_such_a_model_still_thinks_when_the_user_wants_it():
    server = ThinkingServer()
    capabilities = _model_capabilities(
        CATALOGUE | {"reasoning": {"default_enabled": False}}
    )

    await _research(
        server,
        "deep",
        capabilities=capabilities,
        chosen=ReasoningOptions(effort="high"),
    )

    asked = [
        payload["reasoning"] for payload in server.payloads if "reasoning" in payload
    ]
    assert asked and all(item == {"effort": "high"} for item in asked)


@pytest.mark.parametrize(
    ("entry", "asked"),
    [
        ({"default_enabled": True, "default_effort": "medium"}, "low"),
        # It cannot be switched off, whatever its default says.
        ({"default_enabled": False, "mandatory": True}, "low"),
        # Not said: it may think, as most do.
        ({}, "low"),
    ],
)
def test_a_model_that_may_think_by_itself_is_asked_for_the_least(entry, asked):
    entry = {"supported_efforts": ["high", "low"], **entry}
    capabilities = _model_capabilities(CATALOGUE | {"reasoning": entry})

    reasoning, room = thinking_for(capabilities, None)

    assert reasoning == ReasoningOptions(effort=asked) and room == LEAST_THINKING_ROOM


# -- what each kind of model is asked ---------------------------------------------


@pytest.mark.parametrize(
    ("efforts", "effort"),
    [
        (["none", "minimal", "low"], "none"),
        (["high", "medium"], "medium"),
        (None, "low"),
        ([], None),
    ],
)
def test_the_lowest_effort_the_model_supports(efforts, effort):
    reasoning, room = thinking_for(
        ProviderCapabilities(reasoning=True, reasoning_efforts=efforts), None
    )

    assert (reasoning.effort if reasoning else None) == effort
    assert room >= LEAST_THINKING_ROOM


def _local(**options: Any) -> OllamaClient:
    return OllamaClient(model="local", supports_reasoning=True, **options)


THINKING = ProviderCapabilities(reasoning=True)
LEVELS = ProviderCapabilities(reasoning=True, reasoning_efforts=["low", "high"])


@pytest.mark.parametrize(
    ("client", "chosen", "expected"),
    [
        # Told not to think, as before: nothing to make room for.
        (_local(capabilities=THINKING), None, (None, 0)),
        (
            _local(capabilities=THINKING),
            ReasoningOptions(effort="none"),
            (ReasoningOptions(effort="none"), 0),
        ),
        # Think is on, for the task or for every local model.
        (
            _local(capabilities=THINKING),
            ReasoningOptions(),
            (ReasoningOptions(), LEAST_THINKING_ROOM),
        ),
        (
            _local(capabilities=THINKING, think_by_default=True),
            None,
            (None, LEAST_THINKING_ROOM),
        ),
        # A model that cannot stop thinking.
        (
            _local(capabilities=LEVELS),
            None,
            (ReasoningOptions(effort="low"), LEAST_THINKING_ROOM),
        ),
        (
            OllamaClient(model="local", supports_reasoning=False),
            None,
            (None, 0),
        ),
    ],
)
def test_a_local_model_gets_room_only_when_it_thinks(client, chosen, expected):
    assert client.bounded_thinking(chosen) == expected
