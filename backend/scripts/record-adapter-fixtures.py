"""Capture deterministic OpenRouter adapter fixtures from synthetic SSE bodies.

These exercise the real adapter and agent loop, but are explicitly marked
adapter_fixture. They are never evidence that a live OpenRouter call passed.
"""

from __future__ import annotations

import asyncio
import json
import sys
import tempfile
from pathlib import Path

import httpx

BACKEND = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(BACKEND))


async def capture() -> None:
    from app.agent.budget import Budget
    from app.agent.loop import AgentLoop
    from app.llm.mock_client import RecordingLLMClient
    from app.llm.openrouter_client import OpenRouterClient
    from app.tools.base import ToolContext
    from app.tools.code.read_file import ReadFileTool
    from app.tools.registry import ToolRegistry
    from app.tools.research.web_search import WebSearchTool

    for scenario in ("plain", "reasoning", "code", "research", "error"):
        calls = 0

        def handler(request: httpx.Request, scenario: str = scenario) -> httpx.Response:
            nonlocal calls
            calls += 1
            if scenario == "error":
                return httpx.Response(503, json={"error": {"message": "fixture busy"}})
            if calls == 1 and scenario in {"code", "research"}:
                name = "read_file" if scenario == "code" else "web_search"
                arguments = (
                    {"file_path": "sample.py"}
                    if scenario == "code"
                    else {"query": "fixture research question"}
                )
                delta = {
                    "tool_calls": [
                        {
                            "index": 0,
                            "id": "fixture_call_1",
                            "type": "function",
                            "function": {
                                "name": name,
                                "arguments": json.dumps(arguments),
                            },
                        }
                    ]
                }
                reason = "tool_calls"
            else:
                delta = {
                    "content": "Limited sources: no search provider configured."
                    if scenario == "research"
                    else "fixture ready."
                }
                if scenario == "reasoning":
                    delta["reasoning"] = "fixture reasoning"
                reason = "stop"
            chunk = {
                "choices": [{"index": 0, "delta": delta, "finish_reason": reason}],
                "usage": {
                    "prompt_tokens": 11,
                    "completion_tokens": 7,
                    "total_tokens": 18,
                },
            }
            return httpx.Response(
                200, content=f"data: {json.dumps(chunk)}\n\ndata: [DONE]\n\n"
            )

        with tempfile.TemporaryDirectory(prefix="codechat-adapter-fixture-") as tmp:
            workspace = Path(tmp)
            (workspace / "sample.py").write_text(
                "def add(a, b):\n    return a + b\n", encoding="utf-8"
            )
            registry = ToolRegistry(ToolContext(workspace_dir=workspace))
            if scenario == "code":
                registry.register(ReadFileTool())
            elif scenario == "research":
                registry.register(WebSearchTool())
            async with httpx.AsyncClient(
                transport=httpx.MockTransport(handler)
            ) as http:
                client = OpenRouterClient(
                    api_key="fixture-only",
                    model="fixture-model",
                    client=http,
                    max_retries=0,
                )
                recorder = RecordingLLMClient(
                    client,
                    BACKEND / f"tests/fixtures/llm/openrouter-{scenario}.json",
                    provider="openrouter",
                    model="fixture-model",
                    origin="adapter_fixture",
                    secrets=["fixture-only"],
                )
                loop = AgentLoop(
                    recorder,
                    registry,
                    "You are a fixture test assistant.",
                    budget=Budget(max_turns=3),
                )
                _ = [
                    event async for event in loop.run_turn("Run the fixture scenario.")
                ]
                print(f"Captured synthetic OpenRouter adapter {scenario}")


if __name__ == "__main__":
    asyncio.run(capture())
