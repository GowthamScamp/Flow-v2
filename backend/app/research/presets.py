"""Research modes: Standard answers within a minute, Deep within three.

The owner's architecture (2026-10-30) fixes each mode's stages on the clock,
measured from the user's message; ``ends`` gives the second each stage ends
by. Past ``hard_stop_s`` nothing new starts and the best answer so far is
delivered. A run also keeps to a spending cap on API models and to a number
of Tavily credits.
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
    tavily_credits: int = 4
    #: US$ one run may spend on an API model.
    max_cost_usd: float = 0.50

    @property
    def max_minutes(self) -> float:
        return self.budget_s / 60


STANDARD_ENDS: dict[str, float] = {
    "route": 4,
    "search": 12,
    "gate": 15,
    "evidence": 26,
    "write": 44,
    "verify": 47,
    "deliver": 52,
}
DEEP_ENDS: dict[str, float] = {
    "route": 5,
    "plan": 17,
    "search": 32,
    "triage": 42,
    "lanes": 62,
    "read": 82,
    "reflect": 94,
    "wave2": 110,
    "write": 138,
    "verify": 150,
    "deliver": 158,
}

PRESETS: dict[str, Preset] = {
    "standard": Preset(
        name="standard",
        label="Standard",
        budget_s=60,
        hard_stop_s=57,
        ends=STANDARD_ENDS,
        keep=8,
        tavily_credits=4,
        max_cost_usd=0.50,
    ),
    "deep": Preset(
        name="deep",
        label="Deep",
        budget_s=180,
        hard_stop_s=172,
        ends=DEEP_ENDS,
        keep=15,
        tavily_credits=25,
        max_cost_usd=2.00,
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
