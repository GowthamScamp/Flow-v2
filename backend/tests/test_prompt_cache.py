"""What keeps a local model's prompt cache: the wait a CPU feels most.

Ollama reuses what a request shares with the one before it, up to the first difference.
Anything that changes earlier text makes it read all the rest again.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from app.agent.events import ToolCall
from app.agent.factory import build_coding_loop
from app.llm.base import CompletionRequest
from app.llm.mock_client import MockLLMClient, MockTurn
from app.llm.ollama_client import OllamaClient
from app.prompts.coding import coding_system_prompt
from app.sandbox.local_sandbox import LocalSandbox
from app.tools.code.all import coding_tools
from app.ws import _summarizer_for


class _Recording(MockLLMClient):
    def __init__(self, turns: list[MockTurn]) -> None:
        super().__init__(turns)
        self.requests: list[CompletionRequest] = []

    async def stream(self, request: CompletionRequest):
        self.requests.append(request)
        async for event in super().stream(request):
            yield event


def _plan_call(call_id: str, status: str) -> MockTurn:
    arguments = '{"steps": [{"text": "fix it", "status": "' + status + '"}]}'
    return MockTurn(tool_calls=[ToolCall(id=call_id, name="plan", arguments=arguments)])


@pytest.mark.asyncio
async def test_a_plan_update_leaves_everything_before_it_as_it_was(
    tmp_path: Path,
) -> None:
    llm = _Recording(
        [
            _plan_call("one", "active"),
            _plan_call("two", "done"),
            MockTurn(text="finished"),
        ]
    )
    loop = build_coding_loop(
        workspace_dir=tmp_path, llm=llm, sandbox=LocalSandbox(tmp_path)
    )

    async for _ in loop.run_turn("go"):
        pass

    # Each request starts with exactly what the one before it sent.
    assert len(llm.requests) == 3
    for earlier, later in zip(llm.requests, llm.requests[1:], strict=False):
        sent_before = [(m.role, str(m.content)) for m in earlier.messages]
        sent_after = [(m.role, str(m.content)) for m in later.messages]
        assert sent_after[: len(sent_before)] == sent_before


@pytest.mark.asyncio
async def test_the_plan_tool_says_what_the_plan_now_is(tmp_path: Path) -> None:
    llm = _Recording([_plan_call("one", "active"), MockTurn(text="finished")])
    loop = build_coding_loop(
        workspace_dir=tmp_path, llm=llm, sandbox=LocalSandbox(tmp_path)
    )

    async for _ in loop.run_turn("go"):
        pass

    reply = next(m for m in llm.requests[1].messages if m.role == "tool")
    assert "- [active] fix it" in str(reply.content)


@pytest.mark.asyncio
async def test_the_next_message_carries_the_plan_as_it_stands(tmp_path: Path) -> None:
    llm = _Recording(
        [
            _plan_call("one", "active"),
            MockTurn(text="first"),
            MockTurn(text="second"),
        ]
    )
    loop = build_coding_loop(
        workspace_dir=tmp_path, llm=llm, sandbox=LocalSandbox(tmp_path)
    )

    async for _ in loop.run_turn("go"):
        pass
    async for _ in loop.run_turn("and then"):
        pass

    newest = [m for m in llm.requests[-1].messages if m.role == "user"][-1]
    assert "- [active] fix it" in str(newest.content)


def test_a_local_model_does_not_summarize_over_its_own_cache() -> None:
    local = OllamaClient.__new__(OllamaClient)
    assert _summarizer_for(local, demo=False) is None


def test_a_cloud_model_still_writes_its_own_summary() -> None:
    client = MockLLMClient()
    assert _summarizer_for(client, demo=False) is client
    assert _summarizer_for(client, demo=True) is None


def test_the_coding_prompt_stays_small() -> None:
    """Every word is read on each cold start: 40 seconds at 3,060 tokens on a CPU."""

    prompt = coding_system_prompt(
        graph_available=True, shell="bash", platform="Windows"
    )
    assert len(prompt) < 2_600


def test_tool_descriptions_stay_small() -> None:
    import json

    size = sum(
        len(json.dumps({"n": t.name, "d": t.description, "p": t.parameters}))
        for t in coding_tools(include_graph=True)
    )
    assert size < 6_500
