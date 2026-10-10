"""Depth presets: how much a research run may read, spend and take.

A preset sets the shape of a run (how many sub-questions, how many reflect
rounds, how long each worker may search) and its budgets. The user can lower
the budgets for one run; the pipeline stops launching work when any is spent
and goes on to write up what it has.
"""

from __future__ import annotations

from dataclasses import dataclass, replace
from typing import Literal

PresetName = Literal["quick", "standard", "deep"]


@dataclass(frozen=True)
class Preset:
    name: PresetName
    label: str
    sub_questions: int
    reflect_rounds: int
    worker_turns: int
    max_sources: int
    max_minutes: float
    max_cost_usd: float
    #: Rough tokens per stage, for the estimate shown before a run.
    orchestrator_tokens: int
    worker_tokens: int
    #: Ask clarifying questions / wait for the plan to be approved.
    clarify: bool
    review_plan: bool


PRESETS: dict[str, Preset] = {
    "quick": Preset(
        name="quick",
        label="Quick",
        sub_questions=3,
        reflect_rounds=0,
        worker_turns=6,
        max_sources=8,
        max_minutes=4,
        max_cost_usd=0.10,
        orchestrator_tokens=12_000,
        worker_tokens=25_000,
        clarify=False,
        review_plan=False,
    ),
    "standard": Preset(
        name="standard",
        label="Standard",
        sub_questions=4,
        reflect_rounds=1,
        worker_turns=8,
        max_sources=20,
        max_minutes=10,
        max_cost_usd=0.50,
        orchestrator_tokens=30_000,
        worker_tokens=40_000,
        clarify=True,
        review_plan=True,
    ),
    "deep": Preset(
        name="deep",
        label="Deep",
        sub_questions=6,
        reflect_rounds=2,
        worker_turns=12,
        max_sources=40,
        max_minutes=25,
        max_cost_usd=2.00,
        orchestrator_tokens=60_000,
        worker_tokens=60_000,
        clarify=True,
        review_plan=True,
    ),
}


def resolve(
    name: str | None,
    *,
    max_sources: int | None = None,
    max_minutes: float | None = None,
    max_cost_usd: float | None = None,
    review_plan: bool | None = None,
    clarify: bool | None = None,
) -> Preset:
    """A preset with the user's per-run limits applied; limits only tighten."""

    preset = PRESETS.get(name or "standard", PRESETS["standard"])
    return replace(
        preset,
        max_sources=min(preset.max_sources, max_sources)
        if max_sources
        else preset.max_sources,
        max_minutes=min(preset.max_minutes, max_minutes)
        if max_minutes
        else preset.max_minutes,
        max_cost_usd=(
            min(preset.max_cost_usd, max_cost_usd)
            if max_cost_usd is not None
            else preset.max_cost_usd
        ),
        # The settings can switch these off; they never add a pause to a preset
        # (Quick) that is meant to start at once.
        review_plan=preset.review_plan and review_plan is not False,
        clarify=preset.clarify and clarify is not False,
    )


def estimate_cost(
    preset: Preset,
    *,
    orchestrator_price: tuple[float, float] | None,
    worker_price: tuple[float, float] | None,
) -> float | None:
    """Expected US$ for a full run, from per-million (input, output) prices.

    ``None`` when a price is unknown -- the UI then says so rather than
    showing $0.00 for a model it cannot price.
    """

    if orchestrator_price is None or worker_price is None:
        return None
    rounds = 1 + preset.reflect_rounds
    workers = preset.sub_questions * rounds
    orchestrator = preset.orchestrator_tokens * (1 + rounds)
    worker = preset.worker_tokens * workers

    def cost(tokens: int, price: tuple[float, float]) -> float:
        # Mostly input (pages read), a fifth output.
        return (tokens * 0.8 * price[0] + tokens * 0.2 * price[1]) / 1_000_000

    return round(cost(orchestrator, orchestrator_price) + cost(worker, worker_price), 4)
