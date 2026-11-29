"""Stop everything Flow is doing on the user's behalf, at once.

The desktop stop key and the indicator's Stop button land here. Agent runs
are cancelled through the run registry; anything else that acts on the user's
machine -- computer use, a driven browser, an MCP server mid-call -- registers
a stop hook so that one press reaches it too.

Stopping must never be the thing that fails, so ``stop_all`` contains every
hook's failure, gives each asynchronous hook only a short time, and always
clears the "using an app" state that keeps the indicator on screen.

This module also holds whether the desktop shell has confirmed that the
indicator is actually visible. Computer-use code must check
``indicator_visible()`` before each action and refuse when it is false, so a
crashed or hidden indicator stops computer use instead of hiding it.
"""

from __future__ import annotations

import asyncio
import inspect
import logging
import time
from collections.abc import Awaitable, Callable

from .run_registry import activity_snapshot, cancel_all_session_runs, set_using_app

logger = logging.getLogger(__name__)

#: A hook takes no arguments and returns nothing or something to await.
StopHook = Callable[[], object]

#: How long an asynchronous hook may take before it is left behind.
HOOK_TIMEOUT_S = 2.0

_HOOKS: dict[object, tuple[str, StopHook]] = {}
# Hooks that outlived their timeout keep a reference here until they finish,
# so the event loop does not lose them and their errors are still logged.
_LINGERING: set[asyncio.Future[object]] = set()
_INDICATOR_VISIBLE = False


def _describe(callback: StopHook) -> str:
    name = getattr(callback, "__qualname__", None) or type(callback).__name__
    return str(name)


def register_stop_hook(
    callback: StopHook, *, name: str | None = None
) -> Callable[[], None]:
    """Run ``callback`` on every stop; returns a function that unregisters it.

    A synchronous hook runs on the event loop and must not block: kill a
    process or set a flag. Anything slower belongs in an async hook, which is
    given ``HOOK_TIMEOUT_S``. Hooks should be idempotent -- the stop key can be
    pressed again while an earlier stop is still finishing.
    """

    key = object()
    _HOOKS[key] = (name or _describe(callback), callback)

    def unregister() -> None:
        _HOOKS.pop(key, None)

    return unregister


def _forget(future: asyncio.Future[object]) -> None:
    _LINGERING.discard(future)
    if not future.cancelled() and future.exception() is not None:
        logger.warning(
            "stop hook failed after its timeout", exc_info=future.exception()
        )


async def stop_all(*, hook_timeout_s: float = HOOK_TIMEOUT_S) -> dict[str, object]:
    """Cancel every run, run every stop hook, and clear the app in use.

    Never raises. Returns a summary the desktop shell logs.
    """

    started = time.monotonic()
    failed: list[str] = []
    timed_out: list[str] = []
    pending: dict[asyncio.Future[object], str] = {}
    cancelled_runs = 0
    cleared_app: str | None = None
    hooks = list(_HOOKS.values())
    try:
        try:
            cancelled_runs = cancel_all_session_runs()
        except Exception:
            logger.exception("stop-all could not cancel the agent runs")
        # Every hook is started before any is awaited, so a slow one never
        # delays the others; they then share one timeout window.
        for name, hook in hooks:
            try:
                result = hook()
                if inspect.isawaitable(result):
                    pending[asyncio.ensure_future(_awaited(result))] = name
            except Exception:
                logger.exception("stop hook %s failed", name)
                failed.append(name)
        if pending:
            done, still_running = await asyncio.wait(
                pending, timeout=max(0.0, hook_timeout_s)
            )
            for future in done:
                if future.cancelled() or future.exception() is not None:
                    logger.warning(
                        "stop hook %s failed",
                        pending[future],
                        exc_info=None if future.cancelled() else future.exception(),
                    )
                    failed.append(pending[future])
            for future in still_running:
                logger.warning(
                    "stop hook %s did not finish in %.1f s",
                    pending[future],
                    hook_timeout_s,
                )
                timed_out.append(pending[future])
    finally:
        for future in pending:
            if not future.done():
                future.cancel()
                _LINGERING.add(future)
                future.add_done_callback(_forget)
        try:
            cleared_app = activity_snapshot().using_app
            set_using_app(None)
        except Exception:
            logger.exception("stop-all could not clear the app in use")
    summary: dict[str, object] = {
        "cancelled_runs": cancelled_runs,
        "hooks": len(hooks),
        "hooks_failed": sorted(failed),
        "hooks_timed_out": sorted(timed_out),
        "cleared_app": cleared_app,
        "elapsed_ms": round((time.monotonic() - started) * 1000),
    }
    logger.info(
        "stop-all: %d run(s) cancelled, %d hook(s), %d failed, %d timed out",
        cancelled_runs,
        len(hooks),
        len(failed),
        len(timed_out),
    )
    return summary


async def _awaited(result: Awaitable[object]) -> object:
    return await result


def set_indicator_visible(visible: bool) -> None:
    """Record whether the desktop shell confirms the indicator is on screen."""

    global _INDICATOR_VISIBLE
    _INDICATOR_VISIBLE = bool(visible)


def indicator_visible() -> bool:
    """Whether computer use may act: false until the shell confirms the indicator."""

    return _INDICATOR_VISIBLE


__all__ = [
    "HOOK_TIMEOUT_S",
    "StopHook",
    "indicator_visible",
    "register_stop_hook",
    "set_indicator_visible",
    "stop_all",
]
