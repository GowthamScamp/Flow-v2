"""Live research runs on real services, against ADR-040's timeline.

Runs Standard and Deep questions through the real pipeline (the engine, Tavily
with the built-in DuckDuckGo fallback, fetch_page and a real model). Each run
records:

- the time to the first answer token, and the total time;
- each stage's end and outcome;
- Tavily credits, model spend, sources;
- whether every citation resolves and no [E#] tag leaked.

Keys come from the environment or from ``--env-file`` (``label = value``
lines). They stay in this process: they are never printed, logged or written,
and the report holds none.

The owner's limits for live testing (2026-10-31): at most 750 Tavily credits
and 750 OpenRouter requests in all, across every run, and US$2 of model spend.
``--ledger`` keeps the running totals in a file, so a restarted run cannot
reset them. A question is not started unless its worst case still fits.

    python live_tests/research_timeline.py --provider openrouter \
        --env-file ../credits.env --ledger usage.json --out report.json
    python live_tests/research_timeline.py --provider ollama \
        --ollama-url http://127.0.0.1:11436 --model qwen3.5:2b \
        --env-file ../credits.env --ledger usage.json --out report.json
"""

from __future__ import annotations

import argparse
import asyncio
import json
import os
import re
import sys
import time
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.agent.factory import build_research_loop
from app.llm.base import LLMClient
from app.llm.ollama_client import OllamaClient
from app.llm.openrouter_client import OpenRouterClient
from app.research.gate import shared_reranker
from app.research.pipeline import PipelineConfig, ResearchPipeline
from app.research.presets import resolve
from app.search.base import SearchProvider
from app.search.duckduckgo import DuckDuckGoSearchProvider
from app.search.fallback import FallbackSearchProvider
from app.search.tavily import TavilySearchProvider
from app.tools.research.all import worker_registry
from app.tools.research.notes import NotesStore
from app.usage import CallModel, ModelCallRecord

STANDARD_QUESTIONS = [
    "When was the James Webb Space Telescope launched and where does it orbit?",
    "What is the latest stable version of Python and when was it released?",
    "Compare PostgreSQL and SQLite for a small desktop application.",
    "What does recent research say about intermittent fasting and weight loss?",
    "How do I turn on device encryption on Windows 11 Home?",
    "What were the main announcements at the most recent Apple WWDC?",
    "What is the boiling point of water at the top of Mount Everest?",
    "Who won the 2024 Nobel Prize in Physics and for what?",
    "What is the difference between TCP and QUIC?",
    "Is it true that the Great Wall of China is visible from space?",
]

DEEP_QUESTIONS = [
    "How do lithium iron phosphate and NMC batteries compare for home energy storage?",
    "What is the current evidence on the health effects of microplastics in humans?",
    "How does retrieval-augmented generation reduce hallucinations in large "
    "language models, and what are its limits?",
    "What are the main approaches to carbon capture and how far along is each?",
]

MAX_CREDITS = 750
MAX_REQUESTS = 750
MAX_SPEND_USD = 2.0
#: The most one question can use: its mode's credit cap (ADR-058), and its
#: model calls.
WORST_CASE = {"standard": (6, 16), "deep": (40, 60)}


class Ledger:
    """Tavily credits, OpenRouter requests and spend used by live testing so
    far, kept in a file across runs."""

    def __init__(self, path: Path) -> None:
        self.path = path
        data = json.loads(path.read_text(encoding="utf-8")) if path.exists() else {}
        self.credits = int(data.get("tavily_credits", 0))
        self.requests = int(data.get("openrouter_requests", 0))
        self.spend = float(data.get("spend_usd", 0.0))

    def fits(self, mode: str, api: bool) -> bool:
        credits, requests = WORST_CASE[mode]
        return (
            self.credits + credits <= MAX_CREDITS
            and (not api or self.requests + requests <= MAX_REQUESTS)
            and self.spend < MAX_SPEND_USD
        )

    def add(self, credits: int, requests: int, spend: float) -> None:
        self.credits += credits
        self.requests += requests
        self.spend += spend
        self.path.write_text(
            json.dumps(
                {
                    "tavily_credits": self.credits,
                    "openrouter_requests": self.requests,
                    "spend_usd": round(self.spend, 4),
                    "limits": {
                        "tavily_credits": MAX_CREDITS,
                        "openrouter_requests": MAX_REQUESTS,
                        "spend_usd": MAX_SPEND_USD,
                    },
                },
                indent=2,
            ),
            encoding="utf-8",
        )


_CITATION = re.compile(r"\[(\d+)\]")
_TAG = re.compile(r"\[E\d+")


def load_env_file(path: Path) -> list[str]:
    """Put ``label = value`` lines into this process's environment.

    Labels are matched loosely ("openrouter API_key", "tevily_API_key"). Returns
    the names set, never a value. A name already in the environment wins."""

    names: list[str] = []
    for line in path.read_text(encoding="utf-8").splitlines():
        found = re.match(r"\s*([^:=#][^:=]*?)\s*[:=]\s*(.+?)\s*$", line)
        if not found:
            continue
        label = re.sub(r"[\s_-]+", " ", found.group(1).lower()).strip()
        value = found.group(2).strip().strip("'\"")
        if "model" in label:
            name = "OPENROUTER_MODEL"
        elif "tavily" in label or "tevily" in label:
            name = "TAVILY_API_KEY"
        elif "openrouter" in label:
            name = "OPENROUTER_API_KEY"
        else:
            continue
        if value and name not in os.environ:
            os.environ[name] = value
            names.append(name)
    return names


def _search(kind: str = "tavily") -> SearchProvider:
    if kind == "duckduckgo":
        # The built-in key-free fallback alone: what a user without a search
        # key gets. No credits are spent.
        return DuckDuckGoSearchProvider()
    key = os.environ.get("TAVILY_API_KEY", "")
    if not key:
        raise SystemExit("TAVILY_API_KEY is not set (environment or --env-file).")
    return FallbackSearchProvider(
        [TavilySearchProvider(key), DuckDuckGoSearchProvider()]
    )


async def _client(args: argparse.Namespace) -> tuple[LLMClient, CallModel, bool]:
    if args.provider == "ollama":
        model = args.model or "qwen3.5:2b"
        # As the app does: /api/show says whether the model thinks, so Think
        # can be sent off. Without it qwen3.5 spends its output thinking.
        info = await OllamaClient(model=model, base_url=args.ollama_url).show_model()
        client = OllamaClient(
            model=model,
            base_url=args.ollama_url,
            context_window=8_192,
            keep_alive="30m",
            capabilities=info.capabilities,
            supports_reasoning=info.capabilities.reasoning,
        )
        return client, CallModel(model=model, token_kind="ollama"), True
    key = os.environ.get("OPENROUTER_API_KEY", "")
    model = args.model or os.environ.get("OPENROUTER_MODEL", "")
    if not key or not model:
        raise SystemExit("OPENROUTER_API_KEY and a model are needed.")
    return (
        OpenRouterClient(api_key=key, model=model),
        CallModel(provider_id="openrouter", model=model),
        False,
    )


async def _one(
    question: str,
    mode: str,
    client: LLMClient,
    call_model: CallModel,
    local: bool,
    search: SearchProvider,
) -> dict[str, Any]:
    notes = NotesStore()
    notes.begin_run()
    loop = build_research_loop(
        llm=client,
        search_provider=search,
        notes=notes,
        permission_policy={"external_apis": "allow"},
    )
    reranker = shared_reranker()
    reranker.warm()
    calls: list[ModelCallRecord] = []

    async def record(item: ModelCallRecord) -> None:
        calls.append(item)

    pipeline = ResearchPipeline(
        orchestrator=client,
        worker=client,
        orchestrator_model=call_model,
        worker_model=call_model,
        record_call=record,
        conversation=loop,
        notes=notes,
        worker_tools=worker_registry,
        config=PipelineConfig(
            preset=resolve(mode),
            limited_sources=False,
            web_search_available=True,
            style="chat" if mode == "standard" else "detailed",
            worker_concurrency=1 if local else 4,
            local_model=local,
        ),
        reranker=reranker,
    )
    started = time.monotonic()
    first_token: float | None = None
    text: list[str] = []
    finished: dict[str, Any] = {}
    errors: list[str] = []
    async for event in pipeline.run_turn(question):
        if event.type == "text_delta":
            if first_token is None:
                first_token = time.monotonic() - started
            text.append(event.delta)
        elif event.type == "research" and event.kind == "finished":
            finished = dict(event.data)
        elif event.type == "research" and event.kind == "search_error":
            errors.append(str(event.data.get("error", ""))[:200])
        elif event.type == "error":
            errors.append(f"{event.code}: {event.message}"[:200])
    total = time.monotonic() - started
    answer = "".join(text)
    report = pipeline.last_report
    numbers = {source.number for source in report.sources} if report else set()
    cited = {int(item) for item in _CITATION.findall(answer)}
    budget = resolve(mode).budget_s
    return {
        "mode": mode,
        "question": question,
        "first_token_s": round(first_token, 1) if first_token is not None else None,
        "total_s": round(total, 1),
        "within_budget": total <= budget,
        "budget_s": budget,
        "grounded": bool(report and report.grounded),
        "sources": len(numbers),
        "citations_resolve": cited <= numbers,
        "tag_leaked": bool(_TAG.search(answer)),
        "credits": int(finished.get("credits") or 0),
        "model_requests": len(calls),
        "spend_usd": round(pipeline.spent_usd(), 4),
        "timings": finished.get("timings", []),
        "errors": errors,
        "answer_chars": len(answer),
        "answer_start": answer[:300],
        "verification": dict(report.verification) if report else {},
        "report_chars": len(report.markdown) if report else 0,
        "report_start": report.markdown[:1_200] if report else "",
    }


async def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--provider", choices=["openrouter", "ollama"], required=True)
    parser.add_argument("--model")
    parser.add_argument("--ollama-url", default="http://127.0.0.1:11436")
    parser.add_argument("--env-file", type=Path)
    parser.add_argument("--standard", type=int, default=10)
    parser.add_argument("--deep", type=int, default=4)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--ledger", type=Path, required=True)
    parser.add_argument(
        "--search",
        choices=["tavily", "duckduckgo"],
        default="tavily",
        help="duckduckgo: the key-free fallback alone, spending no credits",
    )
    parser.add_argument(
        "--start-ollama",
        action="store_true",
        help="start ollama serve on --ollama-url through Flow's runtime, with a "
        "temporary data folder, and stop it at the end (never 11434)",
    )
    args = parser.parse_args()
    if args.env_file:
        print("Loaded from the env file:", ", ".join(load_env_file(args.env_file)))
    ledger = Ledger(args.ledger)
    print(
        f"Used so far: {ledger.credits}/{MAX_CREDITS} Tavily credits, "
        f"{ledger.requests}/{MAX_REQUESTS} OpenRouter requests, "
        f"US${ledger.spend:.2f}/{MAX_SPEND_USD:.2f}",
        flush=True,
    )
    runtime = None
    if args.start_ollama:
        runtime = await _start_ollama(args)
    try:
        await _drive(args, ledger)
    finally:
        if runtime is not None:
            await runtime.shutdown(unload=True)


async def _start_ollama(args: argparse.Namespace) -> Any:
    """Ollama on --ollama-url through Flow's runtime, as the coding eval does."""

    if ":11434" in args.ollama_url:
        raise SystemExit("Refusing 11434: that is your own Ollama. Use 11436.")
    import tempfile

    from app.llm.ollama_runtime import LocalOptions, OllamaRuntime
    from app.settings import ProviderProfile

    data = Path(tempfile.mkdtemp(prefix="flow-live-data-"))
    os.environ["DATA_DIR"] = str(data)
    os.environ["FLOW_MANAGE_LOCAL_MODELS"] = "0"
    runtime = OllamaRuntime(data)
    profile = ProviderProfile(
        id="live",
        name="Ollama",
        kind="ollama",
        base_url=args.ollama_url,
        model=args.model or "qwen3.5:2b",
    )
    options = LocalOptions(num_ctx=8_192, keep_alive=-1, start_server=True)
    await runtime.ensure_loaded(profile, options, reason="user")
    return runtime


async def _drive(args: argparse.Namespace, ledger: Ledger) -> None:
    client, call_model, local = await _client(args)
    print(f"Model: {call_model.model} ({'local' if local else 'API'})", flush=True)
    print(f"Search: {args.search}", flush=True)
    search = _search(args.search)
    plan = [("standard", q) for q in STANDARD_QUESTIONS[: args.standard]] + [
        ("deep", q) for q in DEEP_QUESTIONS[: args.deep]
    ]
    runs: list[dict[str, Any]] = []
    for mode, question in plan:
        if not ledger.fits(mode, api=not local):
            print(f"Stopping before a {mode} run: it could pass a limit.")
            break
        run = await _one(question, mode, client, call_model, local, search)
        ledger.add(
            run["credits"], 0 if local else run["model_requests"], run["spend_usd"]
        )
        runs.append(run)
        print(
            f"{mode:8} first token {run['first_token_s']}s, total {run['total_s']}s "
            f"(of {run['budget_s']}s), {run['sources']} sources, "
            f"{run['credits']} credits, {run['model_requests']} model requests, "
            f"cites ok {run['citations_resolve']}, leak {run['tag_leaked']} "
            f":: {question[:60]}",
            flush=True,
        )
        args.out.write_text(json.dumps({"runs": runs}, indent=2), encoding="utf-8")
    print(f"Wrote {args.out}")


if __name__ == "__main__":
    asyncio.run(main())
