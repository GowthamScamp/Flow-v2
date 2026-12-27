"""Which of the harness's safeguards are on.

The defaults are what the app ships. The coding evals change them to measure what
each one earns (the design's "bare loop" baseline and its on/off comparisons):
a safeguard that moves nothing is complexity to remove.
"""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class HarnessFlags:
    #: The repository map in the instructions (ADR-033). Off, as it is in the app's
    #: settings: measured, it costs more than it gives (ADR-054).
    repo_map: bool = False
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
    #: Part of that: a check failing the same way again after the files it ran on
    #: were changed and put back exactly as they were (B-207, ADR-061).
    revisits: bool = True
    #: edit_file also takes edits[], several replacements each matched against
    #: the file as it was (3.0, after Pi's edit tool). On since 2026-12-25, the
    #: owner's decision. It passed the same 23 of 36 tasks, with one more false
    #: finish. The 16% less time and 21% fewer tokens first reported came from
    #: one task: without it there is no saving
    #: (docs/evals/2026-12-12-phase1-engine.md).
    multi_edit: bool = True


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
    revisits=False,
    multi_edit=False,
)

__all__ = ["BARE_LOOP", "HarnessFlags"]
