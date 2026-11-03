"""Which of the harness's safeguards are on.

Everything is on in the app. The coding evals switch them off to measure what
each one earns (the design's "bare loop" baseline and its on/off comparisons):
a safeguard that moves nothing is complexity to remove.
"""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class HarnessFlags:
    #: The repository map in the instructions (ADR-033).
    repo_map: bool = True
    #: The project's checks after a turn that edited files, with failures sent
    #: back to the model.
    verification: bool = True
    #: Refusing a third identical tool call (B-123).
    repeat_guard: bool = True
    #: Summarizing older context and shortening old tool outputs.
    compaction: bool = True
    #: Continuing an answer the output limit cut off, and asking again after an
    #: empty one (B-124, B-125).
    recovery: bool = True
    #: Finding what an edit means when it is not exactly what the file says.
    edit_matching: bool = True
    #: Noticing a run going round in circles, then telling it, then stopping it.
    stuck_detection: bool = True


#: The same model and tools with no safeguards: what every claim is measured
#: against.
BARE_LOOP = HarnessFlags(
    repo_map=False,
    verification=False,
    repeat_guard=False,
    compaction=False,
    recovery=False,
    edit_matching=False,
    stuck_detection=False,
)

__all__ = ["BARE_LOOP", "HarnessFlags"]
