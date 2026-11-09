"""Research modes: Standard does moderate research, Deep does it in depth.

Depth is set by the work each mode does -- how many searches, sources, pages
read in full and rounds of filling gaps (ADR-058) -- and a stage ends as soon
as its work is done. The clock is only a ceiling (the owner, 2026-11-08):
Standard at most about four minutes, Deep about ten, on a slow local model.
``ends`` gives the second each stage must end by; past ``hard_stop_s``
nothing new starts and the best answer so far is delivered. No time is shown
to the user. A run also keeps to a spending cap on API models and to a
number of Tavily credits.
"""

from __future__ import annotations

from dataclasses import dataclass, field, replace
from typing import Literal

PresetName = Literal["standard", "deep"]


@dataclass(frozen=True)
class Preset:
    name: PresetName
    label: str
    #: The answer is due by then.
    budget_s: float
    #: Nothing new starts past this; the best answer so far is delivered.
    hard_stop_s: float
    #: The second each stage ends by, on the run's clock.
    ends: dict[str, float] = field(default_factory=dict)
    #: Sources kept by the gate for evidence.
    keep: int = 8
    #: Tavily credits one run may spend (searches 1-2 each, extract 1 per 5).
    tavily_credits: int = 6
    #: US$ one run may spend on an API model.
    max_cost_usd: float = 0.50
    #: Web pages read in full, beyond their search snippets.
    read_full: int = 4
    #: Rounds of finding gaps in the evidence and searching again.
    gap_rounds: int = 0

    @property
    def max_minutes(self) -> float:
        return self.budget_s / 60


#: Ceilings, not a schedule: each stage ends when its work is done, and
#: by these seconds at the latest (a 2B local model is the slow case).
STANDARD_ENDS: dict[str, float] = {
    "route": 10,
    "search": 40,
    "gate": 50,
    "evidence": 110,
    "write": 195,
    "verify": 205,
    "deliver": 215,
}
DEEP_ENDS: dict[str, float] = {
    "route": 12,
    "plan": 60,
    "search": 110,
    "triage": 130,
    "lanes": 200,
    "read": 260,
    #: The gap rounds share read -> wave2; "reflect" is the first one's.
    "reflect": 285,
    "wave2": 390,
    "write": 535,
    "verify": 560,
    "deliver": 575,
}

PRESETS: dict[str, Preset] = {
    "standard": Preset(
        name="standard",
        label="Standard",
        budget_s=240,
        hard_stop_s=228,
        ends=STANDARD_ENDS,
        keep=10,
        tavily_credits=6,
        max_cost_usd=0.50,
        read_full=4,
        gap_rounds=0,
    ),
    "deep": Preset(
        name="deep",
        label="Deep",
        budget_s=600,
        hard_stop_s=588,
        ends=DEEP_ENDS,
        keep=25,
        tavily_credits=40,
        max_cost_usd=2.00,
        read_full=12,
        gap_rounds=3,
    ),
}


def resolve(name: str | None, *, max_cost_usd: float | None = None) -> Preset:
    """A mode, with the user's spending cap applied; the cap only tightens.
    "quick" -- a mode that no longer exists -- is Standard."""

    preset = PRESETS.get(name or "standard", PRESETS["standard"])
    if max_cost_usd is not None and max_cost_usd >= 0:
        preset = replace(preset, max_cost_usd=min(preset.max_cost_usd, max_cost_usd))
    return preset


__all__ = ["DEEP_ENDS", "PRESETS", "STANDARD_ENDS", "Preset", "PresetName", "resolve"]
