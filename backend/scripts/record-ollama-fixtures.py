"""Capture bounded live Ollama streams using public prompts and safe tools.

Run from backend: .venv/Scripts/python.exe scripts/record-ollama-fixtures.py
--model qwen3.5:2b. No model downloads, commands or workspace writes are offered
to the model. The only file is a temporary fixture created by this harness.
"""

from __future__ import annotations

import argparse
import asyncio
import sys
import tempfile
from pathlib import Path

BACKEND = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(BACKEND))

SCENARIOS = {
    "plain": "Reply with exactly: fixture ready.",
    "reasoning": "What is 17 times 23? Think briefly and give the answer.",
    "code": (
        "Call read_file for sample.py before answering. What does add(1, 2) return? "
        "Use the tool once, then answer briefly."
    ),
    "research": (
        "Call web_search for 'who painted the Mona Lisa' once. After seeing the "
        "result, answer in one sentence based on the snippet. These are canned "
        "fixture sources; label the answer as Limited sources."
    ),
    "error": "Reply with OK.",
}


async def capture(args: argparse.Namespace) -> None:
    from app.agent.budget import Budget
    from app.agent.loop import AgentLoop
    from app.llm.mock_client import RecordingLLMClient
    from app.llm.ollama_client import OllamaClient
    from app.search.corpus import CorpusSearchProvider, mona_lisa_corpus
    from app.tools.base import ToolContext
    from app.tools.code.read_file import ReadFileTool
    from app.tools.registry import ToolRegistry
    from app.tools.research.web_search import WebSearchTool

    for scenario in args.scenarios:
        model = (
            "codechat-intentionally-missing-fixture-model"
            if scenario == "error"
            else args.model
        )
        client = OllamaClient(
            model=model,
            base_url=args.base_url,
            temperature=0,
            supports_reasoning=scenario == "reasoning",
            supports_tools=True,
            default_max_tokens=384,
            max_retries=0,
            timeout=90,
        )
        path = args.output / f"ollama-{scenario}.json"
        recorder = RecordingLLMClient(
            client, path, provider="ollama", model=model, origin="live"
        )
        try:
            with tempfile.TemporaryDirectory(prefix="codechat-recording-") as temporary:
                workspace = Path(temporary)
                (workspace / "sample.py").write_text(
                    "def add(a, b):\n    return a + b\n", encoding="utf-8"
                )
                registry = ToolRegistry(
                    ToolContext(
                        workspace_dir=workspace,
                        search_provider=CorpusSearchProvider(mona_lisa_corpus())
                        if scenario == "research"
                        else None,
                    )
                )
                if scenario == "code":
                    registry.register(ReadFileTool())
                elif scenario == "research":
                    registry.register(WebSearchTool())
                loop = AgentLoop(
                    recorder,
                    registry,
                    "You are a fixture test assistant. "
                    "Follow the user's tool instructions.",
                    budget=Budget(max_turns=3),
                    max_tokens=384,
                    temperature=0,
                )
                async with asyncio.timeout(240):
                    events = [
                        event async for event in loop.run_turn(SCENARIOS[scenario])
                    ]
                if scenario != "error" and any(
                    event.type == "error" for event in events
                ):
                    raise RuntimeError(f"{scenario}: provider failed; inspect fixture")
                if scenario in {"code", "research"} and not any(
                    event.type == "tool_call" for event in events
                ):
                    raise RuntimeError(
                        f"{scenario}: model did not call the required tool"
                    )
                if scenario == "reasoning" and not any(
                    event.type == "reasoning_delta" for event in events
                ):
                    raise RuntimeError("reasoning: model did not emit reasoning")
                if scenario == "error" and not any(
                    event.type == "error" for event in events
                ):
                    raise RuntimeError("error: missing model did not fail")
                print(f"Captured live Ollama {scenario}: {path.name}", flush=True)
        finally:
            await client.aclose()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--model", required=True)
    parser.add_argument("--base-url", default="http://127.0.0.1:11434")
    parser.add_argument("--output", type=Path, default=BACKEND / "tests/fixtures/llm")
    parser.add_argument(
        "--scenarios", nargs="+", choices=SCENARIOS, default=list(SCENARIOS)
    )
    asyncio.run(capture(parser.parse_args()))
