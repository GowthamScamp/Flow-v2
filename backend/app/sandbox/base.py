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
    """Incrementally retain a bounded prefix while still draining a process."""

    def __init__(self, limit: int = MAX_OUTPUT_CHARS) -> None:
        self.limit = max(1, int(limit))
        self._buffer = io.StringIO()
        self._kept = 0
        self._dropped = 0

    def append(self, value: str) -> None:
        remaining = self.limit - self._kept
        retained = value[: max(0, remaining)]
        if retained:
            self._buffer.write(retained)
            self._kept += len(retained)
        self._dropped += len(value) - len(retained)

    def value(self) -> str:
        text = self._buffer.getvalue()
        if self._dropped:
            text += f"\n[output truncated — {self._dropped} more chars]"
        return text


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
