"""
The sandbox seam. A ``Sandbox`` runs a shell command scoped to the workspace and
streams its combined output. Two implementations satisfy it:

* ``LocalSandbox`` — a plain subprocess in the workspace dir (fallback; used when
  Docker isn't available).
* ``DockerSandbox`` — the command runs inside a container with only the workspace
  mounted and the network off by default (egress allowlist).

The tools never care which one they got; they just call ``run``. Selection lives
in ``select.py`` so the "Docker if available, else local" rule is in one place.
"""

from __future__ import annotations

import abc
import io
from collections.abc import AsyncIterator
from dataclasses import dataclass

DEFAULT_TIMEOUT_S = 60
MAX_OUTPUT_CHARS = 40_000


class BoundedText:
    """Keep the start and the end of a process's output while draining all of it.

    Only the start used to be kept, and the end is where a test run or a build says
    what failed. Two thirds of the limit go to the end for that reason.
    """

    def __init__(self, limit: int = MAX_OUTPUT_CHARS) -> None:
        self.limit = max(1, int(limit))
        self._head_limit = self.limit // 3
        self._tail_limit = self.limit - self._head_limit
        self._head = io.StringIO()
        self._head_kept = 0
        self._tail = ""
        self._dropped = 0

    def append(self, value: str) -> None:
        room = self._head_limit - self._head_kept
        if room > 0:
            start = value[:room]
            self._head.write(start)
            self._head_kept += len(start)
            value = value[room:]
        if not value:
            return
        self._tail += value
        excess = len(self._tail) - self._tail_limit
        if excess > 0:
            self._tail = self._tail[excess:]
            self._dropped += excess

    def value(self) -> str:
        head = self._head.getvalue()
        if not self._dropped:
            return head + self._tail
        return f"{head}\n[output truncated — {self._dropped} more chars]\n{self._tail}"


@dataclass
class ExecResult:
    exit_code: int | None  # None == killed (e.g. timeout)
    stdout: str
    stderr: str
    timed_out: bool = False

    @property
    def ok(self) -> bool:
        return self.exit_code == 0


@dataclass
class OutputChunk:
    """A streamed piece of output, tagged with which stream it came from."""

    stream: str  # "stdout" | "stderr"
    text: str


class Sandbox(abc.ABC):
    #: Human-readable name for display/health ("local" | "docker").
    name: str
    # False means commands can create sockets regardless of the `network`
    # argument, so every command needs a separate egress policy decision.
    network_isolated: bool = False
    #: The shell commands run in ("bash" or "powershell") and the system around it,
    #: which the coding prompt states so the model writes commands that work here.
    shell: str = "bash"
    platform: str = "Linux"

    @property
    def can_execute(self) -> bool:
        """Whether commands run at all (a no-exec workspace refuses them)."""
        return True

    @abc.abstractmethod
    def stream(
        self,
        command: str,
        *,
        timeout_s: int = DEFAULT_TIMEOUT_S,
        network: bool = False,
    ) -> AsyncIterator[OutputChunk]:
        """Run ``command`` and yield output chunks as they arrive. The final
        exit status is retrieved with ``result()`` after the stream ends."""
        ...

    @abc.abstractmethod
    async def run(
        self,
        command: str,
        *,
        timeout_s: int = DEFAULT_TIMEOUT_S,
        network: bool = False,
    ) -> ExecResult:
        """Run ``command`` to completion and return the full result. Convenience
        wrapper over ``stream`` for tools that don't need incremental output."""
        ...

    def result_from_stream(self, stdout: str, stderr: str) -> ExecResult:
        """Build the final result after a caller consumed :meth:`stream`.

        Concrete production sandboxes retain only exit metadata; the caller owns
        the accumulated text so it can forward chunks without executing twice.
        """
        raise NotImplementedError
