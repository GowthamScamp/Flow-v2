"""One agent turn as it really runs: the model's work, then the project's checks.

The app drives this from its WebSocket connection and the coding evals drive it
directly, so what is measured is what ships. It knows nothing about sockets or
storage: what it has to say goes through ``report``, and what it has to ask goes
through ``approve``.
"""

from __future__ import annotations

import asyncio
from collections.abc import AsyncIterator, Awaitable, Callable
from dataclasses import dataclass, replace
from pathlib import Path
from typing import TYPE_CHECKING, Any

from ..sandbox.base import Sandbox
from ..tools.base import ApprovalCallback, ApprovalRequest
from ..tools.code.policy import command_allowlisted
from .cancel import CancelToken
from .content import ContentPart
from .events import AgentEvent
from .loop import AgentLoop
from .verify import (
    BASELINE_TIMEOUT_S,
    Check,
    CheckResult,
    compared_with,
    detect_checks,
    feedback_message,
    run_checks,
)

if TYPE_CHECKING:
    from ..codegraph.runtime import CodeGraphRuntime

#: How long a coding session's first turn waits for its code graph to finish
#: building before going ahead without a repository map.
REPO_MAP_WAIT_S = 2.5

#: Receives each verification update: running, passed, failed or skipped.
VerificationReport = Callable[[dict[str, Any]], Awaitable[None]]


#: A verification round with fewer model steps left than this is not started:
#: it could read the failure but not fix it.
_MIN_ROUND_STEPS = 3


@dataclass(frozen=True)
class VerifySetup:
    """What automatic verification needs for one coding conversation."""

    sandbox: Sandbox
    workspace: str
    #: The code_execution decision: allow, ask or deny.
    decision: str
    rounds: int
    overrides: list[str] | None
    #: Command prefixes that run without asking in this mode.
    allowed_commands: tuple[str, ...] = ()


class CodingRun:
    """Runs a user's turn, then any automatic verification rounds after it."""

    def __init__(self, loop: AgentLoop) -> None:
        self._loop = loop
        self._verify: VerifySetup | None = None
        self._approve: ApprovalCallback | None = None
        self._report: VerificationReport | None = None
        self._files_changed = 0
        self._remembered = False
        #: Every file this turn changed, for finding which projects to check.
        self._changed_paths: list[str] = []
        #: How each check stood before this turn's first change to its project.
        self._before: dict[Check, CheckResult] = {}
        self._cancel: CancelToken | None = None
        #: How the last checks of this turn came out, for its report.
        self.last_checks: str | None = None
        #: Whether a message typed now would still be read.
        self._listening = False
        self._unread: list[str] = []

    def steer(self, text: str) -> bool:
        """Hand the agent something typed while it works. False once it is too late."""
        if not self._listening:
            return False
        self._loop.steer(text)
        return True

    def unread(self) -> list[str]:
        """What was typed but never read, because the run was stopped first."""
        taken, self._unread = self._unread, []
        return taken

    def configure_verification(
        self,
        setup: VerifySetup | None,
        *,
        approve: ApprovalCallback | None = None,
        report: VerificationReport | None = None,
    ) -> None:
        self._verify = setup
        self._approve = approve
        self._report = report

    def allow_command(self, prefix: str) -> None:
        """Checks in this conversation stop asking about a newly allowed prefix."""
        if self._verify is not None:
            self._verify = replace(
                self._verify,
                allowed_commands=(*self._verify.allowed_commands, prefix),
            )

    def note_file_change(self, path: str = "") -> None:
        """A file landed: this turn's work will need checking."""
        self._files_changed += 1
        if path and path not in self._changed_paths:
            self._changed_paths.append(path)

    def _may_run_unasked(self, setup: VerifySetup, commands: list[str]) -> bool:
        if setup.decision == "allow" or self._remembered:
            return True
        return setup.decision == "ask" and all(
            command_allowlisted(
                command, setup.allowed_commands, workspace=Path(setup.workspace)
            )
            for command in commands
        )

    async def before_change(self, path: str | None) -> None:
        """Note how the checks stand before the first change to a project this turn.

        So that what was already failing is not the agent's to chase: it used to spend
        its rounds on failures it did not cause. It only runs what may run without
        asking, since this question would make no sense to the person, and it has to
        be quick, since the agent's change is waiting on it.
        """

        setup = self._verify
        # A command names no file, and is usually the tests themselves: running them
        # first as well would only do it twice.
        if (
            path is None
            or setup is None
            or not setup.sandbox.can_execute
            or setup.decision == "deny"
        ):
            return
        checks = await asyncio.to_thread(
            detect_checks, Path(setup.workspace), setup.overrides, (path,)
        )
        pending = [check for check in checks if check not in self._before]
        if not pending:
            return
        if not self._may_run_unasked(setup, [check.command for check in pending]):
            return
        loop = asyncio.get_running_loop()
        deadline = loop.time() + BASELINE_TIMEOUT_S
        for check in pending:
            left = int(deadline - loop.time())
            if left < 1:
                return
            for result in await run_checks(
                setup.sandbox, [check], cancel=self._cancel, timeout_s=left
            ):
                self._before[result.check] = result

    async def _send(self, payload: dict[str, Any]) -> None:
        status = payload.get("status")
        if status != "running" and isinstance(status, str):
            self.last_checks = status
        if self._report is not None:
            await self._report(payload)

    async def verification(
        self, attempt: int, cancel: CancelToken | None = None
    ) -> list[CheckResult] | None:
        """Run the project's checks; None when they cannot, may not or did not."""

        setup = self._verify
        if setup is None:
            return None
        checks = await asyncio.to_thread(
            detect_checks,
            Path(setup.workspace),
            setup.overrides,
            tuple(self._changed_paths),
        )
        if not checks:
            return None
        commands = [check.command for check in checks]

        async def skipped(reason: str) -> None:
            await self._send(
                {
                    "status": "skipped",
                    "round": attempt,
                    "reason": reason,
                    "checks": [{"name": c.name, "command": c.command} for c in checks],
                }
            )

        if not setup.sandbox.can_execute:
            await skipped(
                "Command execution is off for this workspace, so its checks did not "
                "run. Choose an execution profile in Settings > Workspaces."
            )
            return None
        if setup.decision == "deny":
            await skipped("This permission mode does not run commands.")
            return None
        if not self._may_run_unasked(setup, commands):
            if self._approve is None:
                await skipped("Checks were not approved.")
                return None
            answer = await self._approve(
                ApprovalRequest(
                    kind="verify",
                    summary="Run the project's checks on the agent's edits",
                    detail="\n".join(commands),
                )
            )
            if not answer.approved:
                await skipped("Checks were not approved.")
                return None
            if answer.remember_session:
                self._remembered = True
        await self._send(
            {
                "status": "running",
                "round": attempt,
                "checks": [{"name": c.name, "command": c.command} for c in checks],
            }
        )
        results = [
            compared_with(result, self._before.get(result.check))
            for result in await run_checks(setup.sandbox, checks, cancel=cancel)
        ]
        if cancel is not None and cancel.cancelled:
            await skipped("Stopped before the checks finished.")
            return None
        await self._send(
            {
                "status": (
                    "passed"
                    if all(r.ok for r in results)
                    else "failed"
                    if any(r.needs_fixing for r in results)
                    else "already_failing"
                ),
                "round": attempt,
                "checks": [result.wire() for result in results],
            }
        )
        return results

    async def turns(
        self,
        prompt: str | list[ContentPart],
        *,
        cancel: CancelToken | None = None,
    ) -> AsyncIterator[AgentEvent]:
        """The user's turn, its checks, and anything typed before they finished."""

        self._changed_paths = []
        self._before = {}
        self._cancel = cancel
        self._listening = True
        self.last_checks = None
        message = prompt
        try:
            while True:
                async for event in self._turn_and_checks(message, cancel):
                    yield event
                typed = self._loop.take_steering()
                if not typed or (cancel is not None and cancel.cancelled):
                    self._unread.extend(typed)
                    return
                message = "\n\n".join(typed)
        finally:
            # With nothing awaited since the last look, nothing can slip in between.
            self._listening = False
            self._unread.extend(self._loop.take_steering())

    async def _turn_and_checks(
        self,
        prompt: str | list[ContentPart],
        cancel: CancelToken | None,
    ) -> AsyncIterator[AgentEvent]:
        """The user's turn, then any automatic verification rounds after it."""

        self._files_changed = 0
        healthy = True
        # One budget of model steps for the turn and its verification rounds.
        total = self._loop.max_turns
        used = 0

        async def one(message: str | list[ContentPart]) -> AsyncIterator[AgentEvent]:
            nonlocal healthy, used
            async for event in self._loop.run_turn(
                message, cancel=cancel, max_turns=total - used
            ):
                if event.type == "error" or (
                    event.type == "turn_end" and event.stopped
                ):
                    healthy = False
                yield event
            used += self._loop.steps_taken

        async for event in one(prompt):
            yield event
        setup = self._verify
        if setup is None:
            return
        attempt = 0
        while (
            healthy
            and self._files_changed
            and not (cancel is not None and cancel.cancelled)
        ):
            self._files_changed = 0
            attempt += 1
            results = await self.verification(attempt, cancel)
            if results is None or all(result.ok for result in results):
                return
            if attempt > setup.rounds or total - used < _MIN_ROUND_STEPS:
                return
            async for event in one(feedback_message(results, attempt, setup.rounds)):
                yield event


def repository_map_hook(
    runtime: CodeGraphRuntime, workspace: str, loop: AgentLoop
) -> Callable[[], Awaitable[None]]:
    """Add the repository map to ``loop``'s instructions once the graph is ready.

    Run before the first turn: the agent starts out knowing the codebase's
    layout instead of spending its first tool calls finding it. A graph still
    building after a short wait means this conversation goes without; the
    graph_query tool still answers.
    """

    async def add() -> None:
        from ..codegraph import services as codegraph_services

        graph = await runtime.graph(workspace, wait=REPO_MAP_WAIT_S)
        if graph is None:
            return
        text = await asyncio.to_thread(codegraph_services.repo_map, graph)
        if text:
            loop.extend_system_prompt(text)

    return add


__all__ = [
    "REPO_MAP_WAIT_S",
    "CodingRun",
    "VerificationReport",
    "VerifySetup",
    "repository_map_hook",
]
