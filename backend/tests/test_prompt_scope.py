from __future__ import annotations

import pytest

from app.agent.events import ChatMessage
from app.agent.factory import build_coding_loop, build_research_loop
from app.llm.base import (
    CompletionRequest,
    CompletionResult,
    StreamDone,
    StreamTextDelta,
)
from app.prompts.coding import coding_system_prompt
from app.prompts.research import research_system_prompt
from app.sandbox.local_sandbox import LocalSandbox


class _DirectAnswerClient:
    def __init__(self, answer: str) -> None:
        self.answer = answer
        self.requests: list[CompletionRequest] = []

    async def stream(self, request: CompletionRequest):
        self.requests.append(request)
        yield StreamTextDelta(delta=self.answer)
        yield StreamDone(
            result=CompletionResult(
                message=ChatMessage(role="assistant", content=self.answer),
                stop_reason="end_turn",
            )
        )


@pytest.mark.parametrize(
    "prompt",
    [
        coding_system_prompt(),
        research_system_prompt(),
    ],
)
def test_every_mode_accepts_general_questions(prompt: str) -> None:
    normalized = " ".join(prompt.split())

    assert "general-purpose AI assistant" in normalized
    assert "does not limit which topics you may discuss" in normalized
    assert "Do not refuse a request merely because it is unrelated" in normalized
    assert "science" in normalized
    assert "mathematics" in normalized
    assert "programming concepts" in normalized
    assert "without creating a plan or forcing a tool call" in normalized


def test_coding_prompt_limits_workspace_actions_not_conversation() -> None:
    prompt = " ".join(coding_system_prompt().split())

    assert "For a non-trivial workspace implementation task" in prompt
    assert "This workspace boundary does not restrict informational answers" in prompt
    assert (
        "These restrictions apply to tool actions, not conversational topics" in prompt
    )
    assert (
        "You are a coding agent working inside a sandboxed project workspace"
        not in prompt
    )


def test_research_prompt_only_requires_citations_for_sourced_research() -> None:
    prompt = " ".join(research_system_prompt().split())

    assert "When the user requests sourced research" in prompt
    assert "timeless educational requests may be answered directly" in prompt
    assert "never invent citations" in prompt
    assert "You are a research agent" not in prompt


@pytest.mark.asyncio
async def test_coding_loop_can_answer_general_question_without_tools(tmp_path) -> None:
    client = _DirectAnswerClient(
        "Quantum mechanics describes nature at microscopic scales."
    )
    loop = build_coding_loop(
        workspace_dir=tmp_path,
        sandbox=LocalSandbox(tmp_path, allow_host_execution=False),
        llm=client,
    )

    events = [
        event async for event in loop.run_turn("Explain quantum mechanics in detail")
    ]

    assert not any(event.type in {"tool_call", "tool_result"} for event in events)
    assert loop.history[-1].content == client.answer
    assert "general-purpose AI assistant" in (
        client.requests[0].messages[0].content or ""
    )


@pytest.mark.asyncio
async def test_research_loop_can_answer_educational_question_without_tools() -> None:
    client = _DirectAnswerClient("An async Python function is declared with async def.")
    loop = build_research_loop(llm=client)

    events = [
        event async for event in loop.run_turn("Explain async functions in Python")
    ]

    assert not any(event.type in {"tool_call", "tool_result"} for event in events)
    assert loop.history[-1].content == client.answer
    assert "timeless educational requests" in (
        client.requests[0].messages[0].content or ""
    )
