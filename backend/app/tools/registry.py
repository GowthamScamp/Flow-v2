"""
The tool registry: holds the tools available in the current mode, advertises
their schemas to the model, and dispatches a tool call by name.

Dispatch is the single choke point where a model's raw tool call meets a real
executor, so it does the defensive work in one place: parse the JSON arguments
without throwing, validate them against the tool's schema, and turn any problem
into a ``ToolResult.failure`` the loop can hand back to the model. A malformed or
hallucinated call therefore becomes a correctable observation, never a crash.
"""

from __future__ import annotations

import asyncio
import contextlib
import difflib
import hashlib
import json
import re
import time
from collections.abc import AsyncIterator, Awaitable, Callable
from contextvars import ContextVar
from dataclasses import replace
from typing import Any, Literal

from ..text_safety import well_formed
from .base import (
    ApprovalDecision,
    ApprovalRequest,
    CiteDocumentCallback,
    FileChangeCallback,
    PersistSourceCallback,
    Tool,
    ToolContext,
    ToolOutputCallback,
    ToolResult,
    TurnScoped,
)
from .validate import validate_against_schema

_MAX_RAW_ARGUMENT_BYTES = 2 * 1024 * 1024
#: Added to a tool's own limit, so it reports its timeout itself and has the time
#: to end what it started before the registry gives up on it.
STOP_MARGIN_S = 15.0

#: The tool call executing in this task. Concurrent research workers each run
#: in their own task, so a callback a tool invokes (announcing a source, say)
#: can name its own call even while others are in flight.
CURRENT_TOOL_CALL: ContextVar[str | None] = ContextVar(
    "current_tool_call", default=None
)


@contextlib.asynccontextmanager
async def _time_limit_paused(
    scope: asyncio.Timeout, limit: float
) -> AsyncIterator[None]:
    """Time spent here is not the tool's: a person answering, or a snapshot."""

    deadline = scope.when()
    clock = asyncio.get_running_loop().time
    remaining = max(0.0, deadline - clock()) if deadline else limit
    scope.reschedule(None)
    try:
        yield
    finally:
        scope.reschedule(clock() + remaining)


class ToolRegistry:
    def __init__(self, ctx: ToolContext | None = None) -> None:
        self._tools: dict[str, Tool] = {}
        self._aliases: dict[str, str] = {}
        self._ctx = ctx or ToolContext()
        self._remembered: set[tuple[str, str, str, str]] = set()
        self._dispatch_lock = asyncio.Lock()

    def configure_runtime(
        self,
        *,
        session_id: str | None,
        tool_permissions: dict[str, str],
        timeout_seconds: float = 60.0,
        approval_timeout_seconds: float = 600.0,
        command_allowlist: tuple[str, ...] = (),
        allowed_commands: tuple[str, ...] = (),
    ) -> None:
        if (
            self._ctx.session_id != session_id
            or self._ctx.tool_permissions != tool_permissions
        ):
            self._remembered.clear()
        self._ctx.session_id = session_id
        self._ctx.tool_permissions = dict(tool_permissions)
        self._ctx.tool_timeout_seconds = timeout_seconds
        self._ctx.approval_timeout_seconds = approval_timeout_seconds
        self._ctx.command_allowlist = tuple(command_allowlist)
        self._ctx.allowed_commands = tuple(allowed_commands)

    @property
    def context(self) -> ToolContext:
        """The context tools run with (research workers start from a copy)."""
        return self._ctx

    def register(self, tool: Tool) -> None:
        if tool.name in self._tools or tool.name in self._aliases:
            raise ValueError(f"tool already registered: {tool.name}")
        self._tools[tool.name] = tool
        for alias in tool.aliases:
            if alias in self._tools:
                raise ValueError(f"alias collides with a tool: {alias}")
            self._aliases[alias] = tool.name

    def unregister(self, *names: str) -> None:
        """Stop offering these tools, and refuse them as unknown if called anyway."""

        for name in names:
            tool = self._tools.pop(name, None)
            if tool is not None:
                for alias in tool.aliases:
                    self._aliases.pop(alias, None)

    def resolve_name(self, name: str) -> str:
        """The registered name a (possibly former) tool name dispatches to."""
        return self._aliases.get(name, name)

    def get(self, name: str) -> Tool | None:
        return self._tools.get(self.resolve_name(name))

    def _time_limit(self, name: str, raw_arguments: str, ctx: ToolContext) -> float:
        """How long a call may take.

        The user's timeout, or for a tool with a limit of its own that limit: every
        tool used to stop at the 60-second default, so a test suite over a minute
        was killed although run_tests offers 300 s.
        """

        tool = self._tools.get(name)
        parsed = _parse_arguments(raw_arguments)
        own = tool.time_limit(parsed.value) if tool is not None and parsed.ok else None
        if own is None:
            return ctx.tool_timeout_seconds
        return max(ctx.tool_timeout_seconds, own + STOP_MARGIN_S)

    def schemas(self) -> list[dict[str, Any]]:
        """Advertised signatures for every registered tool, for the model.

        With web search off for the turn (ADR-057) the web tools are not
        offered at all: no schema in the prompt, no turn spent finding out.
        """
        off = self._ctx.web_search == "off"
        return [
            t.schema()
            for name, t in self._tools.items()
            if not (off and _TOOL_CAPABILITIES.get(name) == _WEB)
        ]

    def set_web_search(self, choice: Literal["off", "ask", "auto"] | None) -> None:
        """The chat box's web search choice, for the turns from now on."""
        self._ctx.web_search = choice

    def start_turn(self) -> None:
        """Tell the tools that keep per-turn state that a new turn has begun."""
        for tool in self._tools.values():
            if isinstance(tool, TurnScoped):
                tool.start_turn()
        if self._ctx.web_budget is not None:
            self._ctx.web_budget.reset()

    @property
    def web_budget_spent(self) -> bool:
        """True once this turn's time on the web has run out (chat)."""
        budget = self._ctx.web_budget
        return budget is not None and budget.spent

    def set_output_callback(self, callback: ToolOutputCallback | None) -> None:
        self._ctx.emit_output = callback

    def set_retained_output_callback(self, callback: ToolOutputCallback | None) -> None:
        self._ctx.retain_output = callback

    def set_file_change_callback(self, callback: FileChangeCallback | None) -> None:
        self._ctx.record_file_change = callback

    def set_remember_command_callback(
        self, callback: Callable[[str], Awaitable[None]] | None
    ) -> None:
        self._ctx.remember_command = callback

    def set_before_change_callback(
        self, callback: Callable[[str | None], Awaitable[None]] | None
    ) -> None:
        self._ctx.before_change = callback

    def set_persist_source_callback(
        self, callback: PersistSourceCallback | None
    ) -> None:
        self._ctx.persist_source = callback

    def set_cite_document_callback(self, callback: CiteDocumentCallback | None) -> None:
        self._ctx.cite_document = callback

    @property
    def current_tool_call_id(self) -> str | None:
        """The model tool invocation currently executing, if any."""
        return self._ctx.current_tool_call_id

    async def dispatch(
        self, name: str, raw_arguments: str, *, tool_call_id: str | None = None
    ) -> ToolResult:
        # A former name (search_code) runs, is approved and is permissioned as
        # the tool it now belongs to.
        name = self.resolve_name(name)
        # Context fields belong to exactly one invocation. Serialize even if a
        # future worker tries to dispatch concurrently through this registry.
        async with self._dispatch_lock:
            started = time.monotonic()
            ctx = self._ctx
            original_approve = ctx.approve
            original_before_change = ctx.before_change
            previous_call_id, previous_name = (
                ctx.current_tool_call_id,
                ctx.current_tool_name,
            )
            ctx.current_tool_call_id, ctx.current_tool_name = tool_call_id, name
            ctx.current_decision, ctx.current_decided_by = "policy_allow", "policy"
            limit = self._time_limit(name, raw_arguments, ctx)
            timeout = asyncio.timeout(limit)
            refusal_note: str | None = None

            async def approve(request: ApprovalRequest) -> ApprovalDecision:
                nonlocal refusal_note
                # Exact JSON command arguments are the command pattern: changing
                # cwd, timeout, flags or command invalidates the remembered grant.
                command_scope = name in {"run_command", "run_tests"}
                # Allowing .env for the session says nothing about another secret.
                exact = command_scope or request.kind in _ASKED_EVERY_TIME
                scope = (
                    hashlib.sha256(raw_arguments.encode()).hexdigest()
                    if exact
                    else "tool"
                )
                key = (ctx.session_id or "", name, request.kind, scope)
                # A step in an app, a page or a connected app is judged one by
                # one, and lasts longer only through the grant its card offers.
                # Kept by tool name, one "yes" would answer for every later one.
                one_by_one = bool(
                    request.target_app or request.risk_tags or request.offers
                )
                if ctx.session_id and not one_by_one and key in self._remembered:
                    ctx.current_decision, ctx.current_decided_by = (
                        "approved_session",
                        "session",
                    )
                    return ApprovalDecision(approved=True)
                request.tool_name = name
                request.timeout_seconds = ctx.approval_timeout_seconds
                request.scope_description = (
                    "This exact command and its arguments"
                    if command_scope
                    else _ASKED_EVERY_TIME.get(request.kind, f"{name} requests")
                )
                async with _time_limit_paused(timeout, limit):
                    try:
                        async with asyncio.timeout(ctx.approval_timeout_seconds + 1.0):
                            answer = await original_approve(request)
                    except TimeoutError:
                        answer = ApprovalDecision(approved=False, timed_out=True)
                ctx.current_decision = (
                    "timed_out"
                    if answer.timed_out
                    else "approved"
                    if answer.approved
                    else "rejected"
                )
                ctx.current_decided_by = "timeout" if answer.timed_out else "user"
                if (
                    answer.approved
                    and answer.remember_session
                    and answer.edited_content is None
                    and ctx.session_id
                    and not one_by_one
                ):
                    self._remembered.add(key)
                if not answer.approved and answer.note:
                    refusal_note = answer.note.strip() or None
                prefix = request.allow_prefix
                if answer.approved and answer.always_allow and prefix:
                    if prefix not in ctx.allowed_commands:
                        ctx.allowed_commands = (*ctx.allowed_commands, prefix)
                    if ctx.remember_command is not None:
                        await ctx.remember_command(prefix)
                return answer

            async def before_change(path: str | None) -> None:
                if original_before_change is not None:
                    async with _time_limit_paused(timeout, limit):
                        await original_before_change(path)

            ctx.approve = approve
            if original_before_change is not None:
                ctx.before_change = before_change
            try:
                async with timeout:
                    result = await self._dispatch(
                        name, raw_arguments, tool_call_id=tool_call_id
                    )
            except TimeoutError:
                ctx.current_decision, ctx.current_decided_by = "timed_out", "timeout"
                result = ToolResult.failure(
                    f"{name} exceeded its {limit:g}-second execution timeout"
                )
            finally:
                ctx.approve = original_approve
                ctx.before_change = original_before_change
                ctx.current_tool_call_id, ctx.current_tool_name = (
                    previous_call_id,
                    previous_name,
                )
            if refusal_note and not result.ok:
                result.error = f'{result.error} The user said: "{refusal_note}"'
            result.duration_ms = round((time.monotonic() - started) * 1000)
            result.decision, result.decided_by = (
                ctx.current_decision,
                ctx.current_decided_by,
            )
            return result

    def runs_alongside(self, name: str, raw_arguments: str = "{}") -> bool:
        """Whether a call to ``name`` may run at the same time as others.

        Only reads (the web, the user's documents, the workspace) qualify, and
        only when nothing has to be asked first: an approval is a dialog the
        user answers one at a time.
        """

        name = self.resolve_name(name)
        tool = self._tools.get(name)
        if tool is None or name not in _PARALLEL_SAFE:
            return False
        parsed = _parse_arguments(raw_arguments)
        if not parsed.ok or tool.asks_first(parsed.value, self._ctx):
            return False
        capability = _TOOL_CAPABILITIES.get(name)
        decision = (
            self._ctx.permission_policy.get(capability)
            if capability and self._ctx.permission_policy
            else None
        )
        override = self._ctx.tool_permissions.get(name)
        if override is None:
            override = next(
                (
                    self._ctx.tool_permissions[alias]
                    for alias in tool.aliases
                    if alias in self._ctx.tool_permissions
                ),
                None,
            )
        choice = _web_choice(capability, self._ctx, override or decision)
        if choice is not None:
            return choice == "allow"
        return (override or decision) != "ask"

    async def dispatch_alongside(
        self, name: str, raw_arguments: str, *, tool_call_id: str | None = None
    ) -> ToolResult:
        """``dispatch`` for a call ``runs_alongside`` admits, run concurrently
        with others: it gets its own copy of the per-call context fields, so it
        does not wait for the registry's lock."""

        name = self.resolve_name(name)
        started = time.monotonic()
        ctx = replace(
            self._ctx,
            current_tool_call_id=tool_call_id,
            current_tool_name=name,
            current_decision="policy_allow",
            current_decided_by="policy",
        )
        limit = self._time_limit(name, raw_arguments, ctx)
        try:
            async with asyncio.timeout(limit):
                result = await self._dispatch(
                    name, raw_arguments, tool_call_id=tool_call_id, context=ctx
                )
        except TimeoutError:
            ctx.current_decision, ctx.current_decided_by = "timed_out", "timeout"
            result = ToolResult.failure(
                f"{name} exceeded its {limit:g}-second execution timeout"
            )
        result.duration_ms = round((time.monotonic() - started) * 1000)
        result.decision = ctx.current_decision
        result.decided_by = ctx.current_decided_by
        return result

    async def _dispatch(
        self,
        name: str,
        raw_arguments: str,
        *,
        tool_call_id: str | None = None,
        context: ToolContext | None = None,
    ) -> ToolResult:
        """Run the named tool with raw (string) JSON arguments.

        Never raises for a bad call — the failure is returned so the loop feeds
        it back to the model. ``context`` is the context the call runs with: the
        registry's own, or a copy for a call run alongside others.
        """
        ctx = self._ctx if context is None else context
        tool = self._tools.get(name)
        if tool is None:
            available = ", ".join(self._tools) or "(none)"
            close = difflib.get_close_matches(name, list(self._tools), n=1, cutoff=0.6)
            suggestion = f" Did you mean {close[0]}?" if close else ""
            return ToolResult.failure(
                f"unknown tool '{name}'.{suggestion} Available tools: {available}."
            )

        if len((raw_arguments or "").encode("utf-8")) > _MAX_RAW_ARGUMENT_BYTES:
            return ToolResult.failure("tool arguments exceeded the 2 MiB limit")
        parsed = _parse_arguments(raw_arguments)
        if not parsed.ok:
            return ToolResult.failure(parsed.error or "invalid tool arguments")

        errors = validate_against_schema(tool.schema()["parameters"], parsed.value)
        if errors:
            detail = "; ".join(f"{e.path}: {e.message}" for e in errors)
            return ToolResult.failure(
                f"arguments did not match {name}'s schema — {detail}. "
                "Fix the arguments and call the tool again."
            )

        capability = _TOOL_CAPABILITIES.get(name)
        decision = (
            ctx.permission_policy.get(capability)
            if capability and ctx.permission_policy
            else None
        )
        override = ctx.tool_permissions.get(name)
        if override is None:
            # A permission saved under a tool's former name still governs it.
            override = next(
                (
                    ctx.tool_permissions[alias]
                    for alias in tool.aliases
                    if alias in ctx.tool_permissions
                ),
                None,
            )
        if decision == "deny" or override == "deny":
            ctx.current_decision = "denied"
            return ToolResult.failure(
                f"{name} refused: the '{capability}' capability is denied for "
                "this workspace."
                if decision == "deny"
                else f"{name} refused: this tool is set to Deny in Settings → "
                "Permissions & sandbox."
            )
        choice = _web_choice(capability, ctx, override or decision)
        if choice == "off":
            ctx.current_decision = "denied"
            return ToolResult.failure(
                f"{name} refused: Web search is off for this task. Answer "
                "without the web, and say the user can turn it on under Web in "
                "the + menu of the message box."
            )
        # Mutating/executing tools perform their contextual approval in the
        # shared gates, where diffs and command details are available. Reads and
        # integrations without a later gate are confirmed here.
        decision = choice or override or decision
        if decision == "ask" and name not in _GATED_TOOLS:
            summary, detail = _approval_text(name, capability, parsed.value)
            approval = await ctx.approve(
                ApprovalRequest(
                    kind=capability or "tool",
                    summary=summary,
                    detail=detail,
                    tool_call_id=tool_call_id,
                )
            )
            if not approval.approved:
                return ToolResult.failure(
                    f"{name} approval timed out."
                    if approval.timed_out
                    else f"{name} was not approved."
                )

        previous_call_id = ctx.current_tool_call_id
        previous_name = ctx.current_tool_name
        ctx.current_tool_call_id = tool_call_id
        ctx.current_tool_name = name
        token = CURRENT_TOOL_CALL.set(tool_call_id)
        try:
            result = await tool.execute(parsed.value, ctx)
            # A connected app, a page or a file name can hold half a character
            # pair, which can be neither sent to the model nor stored.
            if result.output is not None:
                result.output = well_formed(result.output)
            if result.error is not None:
                result.error = well_formed(result.error)
            return result
        except Exception as exc:  # a tool bug shouldn't kill the turn
            return ToolResult.failure(f"{name} raised an unexpected error: {exc}")
        finally:
            CURRENT_TOOL_CALL.reset(token)
            ctx.current_tool_call_id = previous_call_id
            ctx.current_tool_name = previous_name


def _approval_text(
    name: str, capability: str | None, args: dict[str, Any]
) -> tuple[str, str]:
    """What an ungated approval asks, in terms of what will actually happen.

    "Allow web_search for this action" asked the user to approve a request they
    could not see. A network call is the one ask where the exact query or URL is
    the thing being decided on.
    """

    if name == "web_search":
        query = str(args.get("query", "")).strip()[:500]
        return (
            f"Search the web for “{query}”" if query else "Search the web",
            "The query is sent to the configured search service.",
        )
    if name == "fetch_page":
        url = str(args.get("url", "")).strip()[:2_000]
        return (
            f"Read {url}" if url else "Read a web page",
            "Flow fetches this page from its site.",
        )
    if name in {"search_papers", "search_wikipedia"}:
        query = str(args.get("query", "")).strip()[:500]
        service = (
            "Wikipedia"
            if name == "search_wikipedia"
            else str(args.get("source") or "OpenAlex").replace("_", " ").title()
        )
        return (
            f"Search {service} for “{query}”" if query else f"Search {service}",
            f"The query is sent to {service}.",
        )
    return (
        f"Allow {name} for this action",
        f"This tool requires the '{capability}' capability."
        if capability
        else "This tool is set to Ask in Settings → Permissions & sandbox.",
    )


class _Parsed:
    __slots__ = ("error", "ok", "value")

    def __init__(self, ok: bool, value: dict[str, Any], error: str | None) -> None:
        self.ok = ok
        self.value = value
        self.error = error


_FENCE = re.compile(r"^```[a-zA-Z]*\s*\n?(.*?)\n?```$", re.DOTALL)
#: A whole string, or a comma with nothing after it. Strings are matched so they
#: can be left alone: the code in a write_file call has trailing commas of its own.
#: One that was cut off runs to the end, or each quote in it would start over.
_TRAILING_COMMA = re.compile(r'"(?:[^"\\]|\\.)*"?|,\s*([}\]])', re.DOTALL)


def _parse_arguments(raw: str) -> _Parsed:
    """Parse a model-emitted JSON argument string into a dict, tolerantly.

    An empty string means "no arguments" ({}). Small local models get the
    wrapping wrong in a few predictable ways (B-126), and each is undone before
    the arguments are judged: a Markdown code fence around them, a trailing
    comma, and the whole object sent again as a JSON string. Anything still
    not a JSON object is an error the model can correct -- and the schema
    check after this is as strict as ever.
    """
    if raw is None or not raw.strip():
        return _Parsed(True, {}, None)
    text = raw.strip()
    fenced = _FENCE.match(text)
    if fenced:
        text = fenced.group(1).strip()
    try:
        value = json.loads(text)
    except (json.JSONDecodeError, RecursionError) as exc:
        try:
            value = json.loads(
                _TRAILING_COMMA.sub(lambda found: found[1] or found[0], text)
            )
        except (json.JSONDecodeError, RecursionError):
            return _Parsed(
                False,
                {},
                f"tool arguments were not valid JSON: {exc}. If they were long "
                "-- a whole file, say -- the output limit may have cut them "
                "off: make smaller changes, one edit_file call at a time.",
            )
    if isinstance(value, str):
        # Double-encoded: the object, sent as a string of JSON.
        try:
            inner = json.loads(value)
        except (json.JSONDecodeError, RecursionError):
            inner = None
        if isinstance(inner, dict):
            value = inner
    if not isinstance(value, dict):
        return _Parsed(False, {}, "tool arguments must be a JSON object")
    return _Parsed(True, value, None)


_TOOL_CAPABILITIES = {
    "list_dir": "filesystem_read",
    "read_file": "filesystem_read",
    "grep": "filesystem_read",
    "glob": "filesystem_read",
    # Kept for the former name, so saved permissions still resolve.
    "search_code": "filesystem_read",
    # status/diff/log read; branch and commit write (and ask by default).
    "git": "git_read",
    # Answers from the local index in app data — read-only, never shell or code
    # execution. The former name is kept so saved permissions still resolve.
    "graph_query": "filesystem_read",
    "code_graph": "filesystem_read",
    "write_file": "filesystem_write",
    "edit_file": "filesystem_write",
    "run_command": "shell_commands",
    "run_tests": "code_execution",
    "web_search": "external_apis",
    "fetch_page": "external_apis",
    "search_papers": "external_apis",
    "search_wikipedia": "external_apis",
    # Chat-mode retrieval. Both read only what the user themselves put into the
    # app -- their own documents and their own past turns -- and neither touches
    # the workspace or the network, so they sit with the other reads.
    "search_documents": "filesystem_read",
    "recall_memory": "filesystem_read",
    # Work's apps (3.0). No mode allows these by itself: Ask and Plan deny them
    # here, and in every other mode each tool asks in context (the browser's
    # risk tags and Take over, a connected app's Sending and permissions).
    "browser_open": "browser_automation",
    "browser_look": "browser_automation",
    "browser_act": "browser_automation",
    "find_tools": "mcp_servers",
    "use_tool": "mcp_servers",
    # Computer use: app grants, risk classes and the indicator are the gate.
    "computer_apps": "computer_use",
    "computer_look": "computer_use",
    "computer_act": "computer_use",
    # Work's Office tools: the folder grants they check are their own gate.
    "office_read": "filesystem_read",
    "office_write": "filesystem_write",
    "office_edit": "filesystem_write",
}

# Tools that ask in their own gate, with the detail the user needs to decide,
# so the registry does not ask a second, vaguer question first.
_GATED_TOOLS = {
    "write_file",
    "edit_file",
    "run_command",
    "run_tests",
    "browser_open",
    "browser_look",
    "browser_act",
    "find_tools",
    "use_tool",
    "computer_apps",
    "computer_look",
    "computer_act",
    "office_read",
    "office_write",
    "office_edit",
}
_WEB = "external_apis"


def _web_choice(
    capability: str | None, ctx: ToolContext, decided: str | None
) -> Literal["off", "ask", "allow"] | None:
    """What the chat box's web search choice makes of a web tool call (ADR-057).

    None for anything that is not a web call, or when no choice was made. Off
    refuses, Ask asks before every call and Auto never asks; a Deny the user
    set in Settings, for the tool or for network tools, still refuses.
    """

    if capability != _WEB or ctx.web_search is None or decided == "deny":
        return None
    if ctx.web_search == "off":
        return "off"
    return "ask" if ctx.web_search == "ask" else "allow"


#: Approvals remembered for one exact call, not for the tool, and how they read.
_ASKED_EVERY_TIME = {
    "secret_read": "This file",
    "protected_write": "This exact change",
}
#: Reads that may run at the same time as one another (``runs_alongside``).
_PARALLEL_SAFE = frozenset(
    {
        "web_search",
        "fetch_page",
        "read_source",
        "search_papers",
        "search_wikipedia",
        "search_documents",
        "recall_memory",
        "read_file",
        "list_dir",
        "glob",
        "grep",
        "graph_query",
    }
)
