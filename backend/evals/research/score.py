"""Score research mode on a fixed question set (spec 7.1 / 7.10).

For each question the script runs research headlessly with a configured
provider profile, then scores:

- **correctness**: the share of expected key facts the answer states (each
  fact lists acceptable spellings);
- **citation accuracy**: of the report's cited claims, the share whose cited
  source excerpts support them (the same check the pipeline uses, so a
  judge model is used when ``--judge`` is given);
- **source quality**: whether any known-good source domain was cited.

Usage (from ``backend/``, with the app's data directory holding the
settings and the provider profile -- keys stay in the credential store):

    python -m evals.research.score --profile <provider-profile-id> \\
        [--preset standard|deep] [--limit 5] [--legacy] [--out results.json]

``--preset`` is one of the two modes (ADR-058): Standard does moderate
research within a 240 s ceiling, Deep researches in depth within 600 s. ``--legacy``
runs the single research loop that preceded the staged engine, for the
before/after comparison. Spend is bounded by the mode's cost cap per
question; keep runs small.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import statistics
import sys
import time
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from app.research.pipeline import PipelineConfig

HERE = Path(__file__).resolve().parent


@dataclass
class QuestionScore:
    id: str
    correctness: float
    citations: int
    supported: int
    citation_accuracy: float | None
    good_source_cited: bool
    seconds: float
    cost_usd: float
    error: str | None = None
    missing_facts: list[str] = field(default_factory=list)


def load_questions(path: Path = HERE / "questions.jsonl") -> list[dict[str, Any]]:
    return [
        json.loads(line)
        for line in path.read_text(encoding="utf-8").splitlines()
        if line.strip()
    ]


def score_correctness(answer: str, facts: list[list[str]]) -> tuple[float, list[str]]:
    text = " ".join(answer.lower().replace(",", "").split())
    missing = []
    for alternatives in facts:
        if not any(
            " ".join(option.lower().replace(",", "").split()) in text
            for option in alternatives
        ):
            missing.append(alternatives[0])
    found = len(facts) - len(missing)
    return (found / len(facts) if facts else 0.0), missing


def cited_good_source(urls: list[str], good: list[str]) -> bool:
    return any(domain in url for url in urls for domain in good)


def pipeline_config(preset: str, *, search_available: bool) -> PipelineConfig:
    """A run as the app makes it: Standard answers in the chat, Deep writes a
    detailed report. The DuckDuckGo fallback is a web search too; only no
    search at all limits a run to the key-free sources."""

    from app.research.pipeline import PipelineConfig
    from app.research.presets import resolve

    return PipelineConfig(
        preset=resolve(preset),
        limited_sources=not search_available,
        web_search_available=search_available,
        style="chat" if preset == "standard" else "detailed",
    )


async def _run_one(question: dict[str, Any], args: argparse.Namespace) -> QuestionScore:
    from app.agent.cancel import CancelToken
    from app.agent.loop import AgentLoop
    from app.llm.factory import build_provider_client
    from app.prompts.research import research_system_prompt
    from app.research.pipeline import ResearchPipeline
    from app.research.verify import lexical_support, split_claims
    from app.search.select import wrap_with_fallback
    from app.services import get_settings_service
    from app.tools.base import ToolContext
    from app.tools.registry import ToolRegistry
    from app.tools.research.all import research_tools, worker_registry
    from app.tools.research.notes import NotesStore
    from app.usage import ModelCallRecord
    from app.ws import _call_model

    service = get_settings_service()
    profile = service.get_provider_profile(args.profile)
    settings = service.get_settings()
    client = build_provider_client(
        profile,
        secrets=service.secrets,
        context_limit=settings.agent.context_window,
    )
    search = None
    if args.search_profile:
        from app.search.select import build_persisted_search_provider

        search = build_persisted_search_provider(service, args.search_profile)
    search = wrap_with_fallback(search, settings.research)
    notes = NotesStore()
    notes.begin_run()
    cost = 0.0

    async def record(call: ModelCallRecord) -> None:
        nonlocal cost
        if call.cost_usd:
            cost += float(call.cost_usd)

    # The same price resolution the app uses for its usage ledger.
    model = _call_model(profile, service, settings)
    ctx = ToolContext(
        search_provider=search,
        notes=notes,
        permission_policy={"external_apis": "allow"},
    )
    started = time.monotonic()
    answer = ""
    error = None
    try:
        if args.legacy:
            registry = ToolRegistry(ctx)
            for tool in research_tools():
                registry.register(tool)
            loop = AgentLoop(client, registry, research_system_prompt())
            loop.configure_accounting(model, None, record)
            async for _event in loop.run_turn(question["question"]):
                pass
            answer = next(
                (
                    str(message.content)
                    for message in reversed(loop.history)
                    if message.role == "assistant" and message.content
                ),
                "",
            )
        else:
            conversation = AgentLoop(
                client, ToolRegistry(ctx), research_system_prompt()
            )
            pipeline = ResearchPipeline(
                orchestrator=client,
                worker=client,
                orchestrator_model=model,
                worker_model=model,
                record_call=record,
                conversation=conversation,
                notes=notes,
                worker_tools=worker_registry,
                config=pipeline_config(
                    args.preset, search_available=search is not None
                ),
            )
            async for _event in pipeline.run_turn(
                question["question"], cancel=CancelToken()
            ):
                pass
            answer = pipeline.last_report.markdown if pipeline.last_report else ""
    except Exception as exc:  # one failed question must not stop the eval
        error = f"{type(exc).__name__}: {exc}"[:500]
    finally:
        closer = getattr(client, "aclose", None)
        if closer is not None:
            await closer()
    correctness, missing = score_correctness(answer, question["facts"])
    # Citation accuracy against the excerpts actually stored for each source.
    sources = notes.run_unique_sources()
    claims = split_claims(answer)
    checked = supported = 0
    for claim in claims:
        for number in claim.citations:
            if not 1 <= number <= len(sources):
                checked += 1
                continue
            excerpts = [
                note.excerpt or ""
                for note in notes.run_notes()
                if note.source == sources[number - 1]
            ]
            checked += 1
            supported += lexical_support(claim.text, excerpts) >= 0.45
    return QuestionScore(
        id=question["id"],
        correctness=round(correctness, 3),
        citations=checked,
        supported=supported,
        citation_accuracy=round(supported / checked, 3) if checked else None,
        good_source_cited=cited_good_source(sources, question["good_sources"]),
        seconds=round(time.monotonic() - started, 1),
        cost_usd=round(cost, 4),
        error=error,
        missing_facts=missing,
    )


def summarise(scores: list[QuestionScore]) -> dict[str, Any]:
    accuracies = [
        s.citation_accuracy for s in scores if s.citation_accuracy is not None
    ]
    return {
        "questions": len(scores),
        "mean_correctness": round(statistics.fmean(s.correctness for s in scores), 3)
        if scores
        else 0.0,
        "mean_citation_accuracy": round(statistics.fmean(accuracies), 3)
        if accuracies
        else None,
        "good_source_rate": round(
            sum(s.good_source_cited for s in scores) / len(scores), 3
        )
        if scores
        else 0.0,
        "errors": sum(s.error is not None for s in scores),
        "total_cost_usd": round(sum(s.cost_usd for s in scores), 4),
        "total_seconds": round(sum(s.seconds for s in scores), 1),
    }


def parser() -> argparse.ArgumentParser:
    built = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    built.add_argument("--profile", required=True, help="provider profile id")
    built.add_argument("--search-profile", default=None)
    built.add_argument("--preset", default="standard", choices=["standard", "deep"])
    built.add_argument("--limit", type=int, default=None)
    built.add_argument("--legacy", action="store_true")
    built.add_argument("--out", type=Path, default=None)
    return built


def main(argv: list[str] | None = None) -> int:
    args = parser().parse_args(argv)
    questions = load_questions()[: args.limit]
    scores = []
    for question in questions:
        score = asyncio.run(_run_one(question, args))
        scores.append(score)
        print(json.dumps(asdict(score)), flush=True)
    summary = summarise(scores)
    print(json.dumps({"summary": summary}, indent=2))
    if args.out:
        args.out.write_text(
            json.dumps(
                {
                    "mode": "legacy" if args.legacy else "pipeline",
                    "preset": args.preset,
                    "summary": summary,
                    "questions": [asdict(s) for s in scores],
                },
                indent=2,
            ),
            encoding="utf-8",
        )
    return 0


if __name__ == "__main__":
    sys.exit(main())
