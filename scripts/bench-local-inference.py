"""Measure local inference the way Flow runs it (ADR-036).

Starts `ollama serve` through Flow's own OllamaRuntime on 127.0.0.1:11436 with
a temporary data folder -- never the Ollama you run yourself on 11434 -- loads
the model, and times the requests Flow sends: each mode's real system prompt
and tools, asked a first question (the prompt prefix cold) and then a second
one (the prefix in Ollama's cache). The numbers are Ollama's own:
prompt_eval_count/duration and eval_count/duration.

    backend\\.venv\\Scripts\\python.exe scripts\\bench-local-inference.py
    backend\\.venv\\Scripts\\python.exe scripts\\bench-local-inference.py --device cpu

`--device gpu` lets an integrated GPU be used (Flow's default); `cpu` starts
the server without it, which on a machine whose only GPU is integrated is a
CPU-only run. Nothing is installed and nothing leaves the machine.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import sys
import tempfile
import time
from dataclasses import replace
from pathlib import Path
from typing import Any

import httpx

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend"))

from app.agent.events import ChatMessage
from app.agent.factory import build_coding_loop, build_general_loop
from app.agent.loop import AgentLoop
from app.llm.ollama_client import OllamaClient
from app.llm.ollama_runtime import LocalOptions, OllamaRuntime
from app.sandbox.local_sandbox import LocalSandbox
from app.settings import ProviderProfile

BASE = "http://127.0.0.1:11436"
QUESTIONS = (
    "In one sentence, what is this assistant for?",
    "Name one thing you can help with, in one sentence.",
)


def _loop(mode: str, client: OllamaClient) -> AgentLoop:
    if mode == "coding":
        return build_coding_loop(
            workspace_dir=ROOT,
            llm=client,
            sandbox=LocalSandbox(ROOT),
            graph_available=True,
        )
    return build_general_loop(llm=client)


async def _timed(
    client: OllamaClient, loop: AgentLoop, question: str
) -> dict[str, Any]:
    prefill = await loop.prefill_request()
    assert prefill is not None
    request = replace(
        prefill,
        messages=[*prefill.messages[:-1], ChatMessage(role="user", content=question)],
        max_tokens=48,
    )
    body = client._chat_payload(request)
    body["stream"] = False
    started = time.monotonic()
    async with httpx.AsyncClient(timeout=600) as http:
        response = await http.post(f"{BASE}/api/chat", json=body)
        response.raise_for_status()
        data = response.json()
    wall = time.monotonic() - started
    prompt_s = data.get("prompt_eval_duration", 0) / 1e9
    eval_s = data.get("eval_duration", 0) / 1e9
    return {
        "wall_s": round(wall, 2),
        "prompt_tokens_evaluated": data.get("prompt_eval_count"),
        "prompt_s": round(prompt_s, 2),
        "prompt_tok_per_s": round(data.get("prompt_eval_count", 0) / prompt_s, 1)
        if prompt_s
        else None,
        "output_tokens": data.get("eval_count"),
        "output_tok_per_s": round(data.get("eval_count", 0) / eval_s, 1)
        if eval_s
        else None,
        "load_s": round(data.get("load_duration", 0) / 1e9, 2),
    }


async def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--model", default="qwen3.5:2b")
    parser.add_argument("--device", choices=("gpu", "cpu"), default="gpu")
    parser.add_argument("--num-ctx", type=int, default=32_768)
    args = parser.parse_args()

    data = Path(tempfile.mkdtemp(prefix="flow-bench-"))
    profile = ProviderProfile(
        id="bench", name="Ollama", kind="ollama", base_url=BASE, model=args.model
    )
    runtime = OllamaRuntime(data)
    options = LocalOptions(
        num_ctx=args.num_ctx,
        keep_alive=-1,
        start_server=True,
        integrated_gpu=args.device == "gpu",
    )
    client = OllamaClient(
        base_url=BASE,
        model=args.model,
        context_window=args.num_ctx,
        keep_alive=-1,
        temperature=0,
        supports_reasoning=True,
    )
    results: dict[str, Any] = {"device": args.device, "num_ctx": args.num_ctx}
    try:
        started = time.monotonic()
        await runtime.ensure_loaded(profile, options, reason="user")
        results["ready_s"] = round(time.monotonic() - started, 1)
        status = await runtime.status(profile)
        results["size_gb"] = round((status.size_bytes or 0) / 1e9, 2)
        results["vram_gb"] = round((status.vram_bytes or 0) / 1e9, 2)
        for mode in ("chat", "coding"):
            loop = _loop(mode, client)
            results[f"{mode}_cold"] = await _timed(client, loop, QUESTIONS[0])
            results[f"{mode}_warm"] = await _timed(client, loop, QUESTIONS[1])
    finally:
        await client.aclose()
        await runtime.shutdown(unload=True)
    print(json.dumps(results, indent=2))


if __name__ == "__main__":
    asyncio.run(main())
