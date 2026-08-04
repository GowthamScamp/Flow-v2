"""
The agent's working plan — shared state between the ``plan`` tool (which the
model writes) and the loop (which publishes it to the UI as a live checklist).

The model calls ``plan`` with the full ordered list of steps and which one is
active; we store it here and stamp a monotonically increasing ``version`` so the
loop can tell when it changed and emit a ``PlanEvent`` only then. Keeping the plan
out of the loop keeps the loop tool-agnostic: it just checks "did the plan version
change this round?" and forwards the current steps.
"""

from __future__ import annotations

from .events import PlanStep


class PlanStore:
    """Holds the current plan and a version that bumps on every update."""

    def __init__(self) -> None:
        self._steps: list[PlanStep] = []
        self._version = 0

    @property
    def version(self) -> int:
        return self._version

    @property
    def steps(self) -> list[PlanStep]:
        # Hand back copies so a consumer can't mutate our stored state.
        return [PlanStep(text=s.text, status=s.status) for s in self._steps]

    def set(self, steps: list[PlanStep]) -> None:
        self._steps = list(steps)
        self._version += 1
