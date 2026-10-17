"""What the agent loop asks of a model beyond the conversation itself."""

from __future__ import annotations

from collections.abc import AsyncIterator

from app.agent.loop import AgentLoop
from app.llm.base import CompletionRequest, StreamEvent
from app.llm.mock_client import MockLLMClient, MockTurn
from app.tools.registry import ToolRegistry


class _Recording(MockLLMClient):
    """Remembers every request it was sent."""

    def __init__(self, turns: list[MockTurn]) -> None:
        super().__init__(turns)
        self.requests: list[CompletionRequest] = []

    async def stream(self, request: CompletionRequest) -> AsyncIterator[StreamEvent]:
        self.requests.append(request)
        async for event in super().stream(request):
            yield event


async def test_a_title_request_leaves_room_for_a_model_that_thinks_first() -> None:
    # B-072. A title was asked for in 24 tokens. A model that thinks before it
    # answers spent all of them thinking, so no title was ever written.
    model = _Recording([MockTurn(text="Greeting the user")])
    loop = AgentLoop(model, ToolRegistry(), "You are helpful.")

    title = await loop.suggest_title("Say hello", "Hello!")

    assert title == "Greeting the user"
    assert model.requests[0].max_tokens == 1_024
