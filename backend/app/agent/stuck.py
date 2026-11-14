"""Noticing a run that is going round in circles.

Small models loop: the same call again, the same failure in a new form, step after
step of reading with nothing changing, or files changed back and forth between
versions that fail the same way. Each costs the whole context again on a CPU, so
the run is told once, with what it is doing, and stopped if that does not help.

A failing test is not a loop: that is the work going as it should, and it is what the
model needs to see. Running it again with nothing changed is what the repeat guard is
for, and that does count here. So does a check failing the same way again after the
files it ran on were changed and then put back exactly as they were (B-207): every
edit in between landed, so nothing else here sees it, and the model learns nothing
from a version it has already seen fail.
"""

from __future__ import annotations

import re
from collections.abc import Sequence
from typing import TYPE_CHECKING

from .verify import failure_names

if TYPE_CHECKING:
    from ..tools.base import FileWritten

#: The same failure this many times, in any words around it, is a loop.
SAME_FAILURE_LIMIT = 3
#: Rounds without anything changing. Half a default run: long enough to explore.
ROUNDS_WITHOUT_CHANGE_LIMIT = 10

REPLAN_NUDGE = (
    "You are going round in circles: {problem}. Trying the same thing again will not "
    "help. Say in one line what you have learned, then take a different approach, or "
    "tell the user what is blocking you. If you already have what you need, answer now."
)
#: How the run's stop begins, so a reader of its events (the coding evals) can tell
#: it from a run that finished.
STOPPED_GOING_ROUND = "I stopped because I was going round in circles"

#: Timings and counts, which differ between two runs of the same failing check.
_VARYING = re.compile(r"\d+(?:\.\d+)?")


def how_it_failed(output: str | None) -> frozenset[str] | str:
    """A failed check, apart from its timings and counts: the failures it names,
    or, where none can be read, its whole output with the numbers taken out."""

    text = output or ""
    names = failure_names(text)
    return names if names else _VARYING.sub("#", text).strip()


#: The files as this turn's edits left them: (key, sha256) pairs.
_Files = frozenset[tuple[str, str]]


class StuckDetector:
    """One turn's record of its calls. ``end_round`` says what looks wrong, if any."""

    def __init__(self, *, can_change: bool = True, revisits: bool = True) -> None:
        #: The run has been told once; the next time it is stopped.
        self.told_once = False
        #: Whether it has tools that change anything. Where it has none, as in chat,
        #: research, Ask and Plan, reading is all there is to do, and no sign of a loop.
        self._can_change = can_change
        #: Whether files put back as they were count (HarnessFlags.revisits).
        self._revisits = revisits
        self._failures: dict[tuple[str, str], int] = {}
        self._rounds_without_change = 0
        self._changed = False
        self._problem: str | None = None
        #: What each file this turn wrote holds now, and the edit that last wrote it.
        self._contents: dict[str, str] = {}
        self._written_at: dict[str, int] = {}
        self._names: dict[str, str] = {}
        #: Edits that have landed this turn.
        self._edits = 0
        #: How each check failed, by the check and the files it ran on, and the
        #: number of edits that had landed when it did.
        self._failed_checks: dict[
            tuple[str, _Files], tuple[frozenset[str] | str, int]
        ] = {}

    def note_call(
        self,
        name: str,
        *,
        repeated: bool,
        ok: bool,
        ran: bool,
        error: str | None,
        changes_state: bool,
        check: str | None = None,
        wrote: Sequence[FileWritten] = (),
        opaque: bool = False,
    ) -> None:
        """One call and how it went.

        ``check`` names a call that tests the work (the tool and its arguments);
        ``wrote`` is what a write left in each file; ``opaque`` marks a call that may
        have changed files without saying which, such as a shell command.
        """

        if opaque:
            # Whatever ran may have changed any file, so the files can no longer be
            # known to match how they were at an earlier failure.
            self._failed_checks.clear()
        if ok and wrote:
            self._edits += 1
            for item in wrote:
                self._contents[item.key] = item.sha256
                self._written_at[item.key] = self._edits
                self._names[item.key] = item.path
        if ok and changes_state:
            self._changed = True
            self._failures.clear()
        if repeated:
            self._problem = f"calling {name} again with the same arguments"
            return
        if ran and not ok and check is not None and self._revisits:
            self._check_failed(name, check, error)
        if ok or ran:
            return
        first_line = (error or "").split("\n", 1)[0].strip()
        key = (name, first_line)
        self._failures[key] = self._failures.get(key, 0) + 1
        if self._failures[key] >= SAME_FAILURE_LIMIT:
            self._problem = f"{name} keeps failing the same way ({first_line[:120]})"

    def _check_failed(self, name: str, check: str, error: str | None) -> None:
        """A check failed: a loop if it failed this way before on these same files,
        and they were changed and put back since."""

        files: _Files = frozenset(self._contents.items())
        how = how_it_failed(error)
        earlier = self._failed_checks.get((check, files))
        if earlier is not None and earlier[0] == how and earlier[1] < self._edits:
            # Only what was written since then went away and came back.
            back = sorted(
                self._names[key]
                for key, edit in self._written_at.items()
                if edit > earlier[1]
            )
            shown = ", ".join(back[:3]) + (" and others" if len(back) > 3 else "")
            held = "it" if len(back) == 1 else "they"
            self._problem = (
                f"changing {shown} back to what {held} held when {name} last failed, "
                "and seeing it fail the same way again"
            )
        self._failed_checks[(check, files)] = (how, self._edits)

    def end_round(self) -> str | None:
        """What is going wrong after this round of calls, or None."""

        self._rounds_without_change = (
            0 if self._changed else self._rounds_without_change + 1
        )
        self._changed = False
        if self._problem is None:
            if (
                not self._can_change
                or self._rounds_without_change < ROUNDS_WITHOUT_CHANGE_LIMIT
            ):
                return None
            self._problem = (
                f"{self._rounds_without_change} steps have gone by with nothing changed"
            )
        problem, self._problem = self._problem, None
        self._failures.clear()
        self._rounds_without_change = 0
        return problem


__all__ = [
    "REPLAN_NUDGE",
    "ROUNDS_WITHOUT_CHANGE_LIMIT",
    "SAME_FAILURE_LIMIT",
    "STOPPED_GOING_ROUND",
    "StuckDetector",
    "how_it_failed",
]
