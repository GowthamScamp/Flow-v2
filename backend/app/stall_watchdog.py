"""Event-loop stall watchdog.

One synchronous call stuck on the event loop freezes every session at once: no
model stream, timer, timeout or log line moves until it returns.

A daemon thread pings the loop. When a ping goes unanswered for ``threshold``
seconds it writes every thread's stack to ``logs/stall-<time>.log`` -- straight
to the file, so a stall inside logging itself cannot block the dump. When the
loop answers again it logs how long the stall lasted, with those stacks, so
the cause also reaches ``backend.log`` and the diagnostics export.

A computer asleep looks the same from inside, because on Windows the clock keeps
counting through sleep. Every freeze this watchdog was built to explain turned out
to be that (B-059), so a pause this thread shared is not reported as a stall.
"""

from __future__ import annotations

import asyncio
import contextlib
import faulthandler
import logging
import threading
import time
from collections.abc import Callable
from datetime import UTC, datetime
from pathlib import Path

from .file_security import ensure_private_directory, ensure_private_file

_log = logging.getLogger(__name__)

#: Long enough that a slow but legitimate step (a big tokenizer load, a cold
#: grammar) never trips it; short enough to catch a freeze while it happens.
DEFAULT_THRESHOLD_S = 30.0
#: Stacks quoted into the log, from the end (the stuck frames are last).
_QUOTED_STACK_CHARS = 20_000


class LoopWatchdog:
    def __init__(
        self,
        loop: asyncio.AbstractEventLoop,
        directory: Path,
        *,
        threshold: float = DEFAULT_THRESHOLD_S,
        interval: float = 1.0,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self._loop = loop
        self._directory = directory
        self._threshold = threshold
        self._interval = interval
        self._clock = clock
        self._last = clock()
        self._stop = threading.Event()
        self._thread = threading.Thread(
            target=self._run, name="flow-loop-watchdog", daemon=True
        )

    def start(self) -> None:
        self._thread.start()

    def stop(self) -> None:
        self._stop.set()
        if self._thread.is_alive():
            self._thread.join(timeout=5)

    def _beat(self) -> None:
        self._last = self._clock()

    def _run(self) -> None:
        stalled = False
        stalled_since = 0.0
        dump: Path | None = None
        tick = self._clock()
        while not self._stop.wait(self._interval):
            try:
                self._loop.call_soon_threadsafe(self._beat)
            except RuntimeError:
                return  # the loop has closed
            now = self._clock()
            paused = now - tick
            tick = now
            # This thread does not need the loop. If it went unheard too, the loop
            # did not stall: nothing here was running, and its stacks would say
            # nothing about why.
            if paused >= self._threshold:
                self._last = now
                _log.info(
                    "Nothing in this process ran for %.0f s: the computer slept, "
                    "or something held the interpreter.",
                    paused,
                )
                continue
            silent = now - self._last
            if not stalled and silent >= self._threshold:
                stalled, stalled_since = True, self._last
                dump = self._dump(silent)
            elif stalled and silent < self._threshold:
                self._report(dump, self._last - stalled_since)
                stalled, dump = False, None

    def _dump(self, silent: float) -> Path | None:
        stamp = datetime.now(UTC).strftime("%Y%m%dT%H%M%SZ")
        try:
            path = ensure_private_directory(self._directory) / f"stall-{stamp}.log"
            with path.open("w", encoding="utf-8") as handle:
                handle.write(
                    f"The event loop has not responded for {silent:.0f} s. "
                    "Stacks of every thread:\n\n"
                )
                handle.flush()
                faulthandler.dump_traceback(file=handle, all_threads=True)
            ensure_private_file(path)
        except OSError:
            _log.warning("Could not write the event-loop stall dump", exc_info=True)
            return None
        return path

    def _report(self, dump: Path | None, blocked: float) -> None:
        stacks = ""
        if dump is not None:
            with contextlib.suppress(OSError):
                stacks = dump.read_text(encoding="utf-8")[-_QUOTED_STACK_CHARS:]
        _log.warning(
            "The event loop was blocked for %.0f s, freezing every session. "
            "Thread stacks from the stall (%s):\n%s",
            blocked,
            dump.name if dump is not None else "not saved",
            stacks or "(not captured)",
        )


__all__ = ["DEFAULT_THRESHOLD_S", "LoopWatchdog"]
