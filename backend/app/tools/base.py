"""
The uniform tool contract. Every tool — coding or research, dummy or real — is
the same shape: a name, a description, a JSON-schema for its input, and an async
executor. Modes differ only in *which* tools are registered, never in how a tool
is defined or dispatched.

A tool never raises to signal a normal failure: it returns ``ToolResult(ok=False,
error=...)`` so the loop can feed the error back to the model for self-correction
instead of crashing the turn.
"""

from __future__ import annotations

import abc
import time
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from enum import Enum, StrEnum
from typing import TYPE_CHECKING, Any, ClassVar, Literal, Protocol, runtime_checkable

from .background import BackgroundCommands

if TYPE_CHECKING:
    from ..access.grants import Grants
    from ..access.limits import ActionBudget
    from ..access.taint import Taint
    from ..agent.plan import PlanStore
    from ..browser.session import BrowserSession
    from ..computer.desktop import Desktop
    from ..mcp.manager import McpManager
    from ..memory.vector import VectorStore
    from ..rag.service import LibraryService
    from ..research.sources import SourcePolicy
    from ..sandbox.base import Sandbox
    from ..search.base import SearchFilters, SearchProvider
    from .research.notes import Note, NotesStore, Source

    #: The session's own past conversations, for the `recall_memory` tool.
    MemoryRecall = VectorStore


ToolDecision = Literal[
    "policy_allow", "approved", "approved_session", "rejected", "timed_out", "denied"
]


@dataclass(frozen=True)
class FileWritten:
    """A file a call left changed, and what it now holds (B-207)."""

    #: The resolved path, case-folded where the file system ignores case: the same
    #: file has one key however the model wrote its path.
    key: str
    #: The path as the call named it, for messages.
    path: str
    sha256: str


@dataclass
class ToolResult:
    ok: bool
    # Present when ok: the observation handed back to the model.
    output: str | None = None
    # Present when not ok: a message describing what went wrong.
    error: str | None = None
    duration_ms: int = 0
    decision: ToolDecision = "policy_allow"
    decided_by: Literal["policy", "user", "session", "timeout"] = "policy"
    # Not ok, but the tool did its job: what it ran reported a failure, like a test
    # run with failing tests. That is news for the model, not a call to correct.
    ran: bool = False
    # The files the call wrote: how the loop tells a file put back exactly as it
    # was (agent/stuck.py).
    wrote: tuple[FileWritten, ...] = ()
    # For the window only (a diff, a table, a log): never sent to the model, which
    # reads `output` or `error` (3.0, after Pi's tool results).
    details: dict[str, Any] | None = None
    # End the turn after this round without asking the model again. Only when
    # every call in the round says so, and not while the user has typed something
    # for the model to read (Pi's `terminate`).
    terminate: bool = False
    # Images the call produced (a screenshot), as attachment ids from
    # ToolContext.store_image. They follow the text in the tool's message; a
    # model that cannot see images is told one was left out instead.
    images: tuple[str, ...] = ()

    @classmethod
    def success(cls, output: str) -> ToolResult:
        return cls(ok=True, output=output)

    @classmethod
    def failure(cls, error: str) -> ToolResult:
        return cls(ok=False, error=error)

    @classmethod
    def reported(cls, output: str, exit_code: int | None) -> ToolResult:
        """A command that ran and exited non-zero. 126 and 127 mean it never ran:
        the shell could not start it, which is a call to correct."""

        return cls(ok=False, error=output, ran=exit_code not in (126, 127))


@dataclass
class WebBudget:
    """How long one chat reply may spend searching and reading the web.

    The clock starts with the turn's first web call. Once it has run out, web
    tools answer that time is up instead of running, a call still in flight
    is cut off at the deadline, and the loop asks the model for its answer
    (AgentLoop). Reading is capped as well: a page budget keeps one question
    from turning into a crawl.
    """

    seconds: float = 45.0
    max_pages: int = 4
    clock: Callable[[], float] = time.monotonic
    started_at: float | None = None
    pages: int = 0

    def reset(self) -> None:
        self.started_at = None
        self.pages = 0

    def start(self) -> None:
        if self.started_at is None:
            self.started_at = self.clock()

    def remaining(self) -> float:
        if self.started_at is None:
            return self.seconds
        return max(0.0, self.seconds - (self.clock() - self.started_at))

    @property
    def spent(self) -> bool:
        return self.started_at is not None and self.remaining() <= 0.0


class ApprovalMode(StrEnum):
    __str__ = Enum.__str__
    """How much the tools may do without asking.

    * ``read_only`` — no command may execute and no file may be written; those
      tools ask for approval regardless.
    * ``auto`` — ordinary commands/writes run without asking; only *destructive*
      commands (per the policy) require confirmation.
    * ``full`` — everything runs without asking (still denylist-blocked).
    """

    READ_ONLY = "read_only"
    AUTO = "auto"
    FULL = "full"


@dataclass
class ApprovalRequest:
    kind: str  # "command" | "write" | "destructive_command"
    summary: str  # one-line human description of what will happen
    detail: str = ""  # e.g. the command, or a unified diff preview
    # For write/edit requests: the proposed file content. When the user chooses
    # "Edit" in the UI, the decision comes back with a replacement for this.
    proposed_content: str | None = None
    # For write/edit requests: the file as it is now ("" for a new file), so the
    # review can show each change against it and accept or reject it alone.
    original_content: str | None = None
    # Correlates the approval with the exact model tool invocation. This is
    # populated by the registry at dispatch time and is never model-controlled.
    tool_call_id: str | None = None
    tool_name: str | None = None
    scope_description: str | None = None
    timeout_seconds: float = 600.0
    # The command prefix "Always allow" would add, worked out by the policy from the
    # command itself. None means this request cannot be allowed for good.
    allow_prefix: str | None = None
    # Computer use, the browser and apps (3.0, access/policy.py): why this asks
    # (risk tags), the app or server it is for, a screenshot of the element as
    # an attachment id, where the request came from, and the grants the card
    # may offer with its answer ("act_task", "act_always", "take_over", ...).
    risk_tags: tuple[str, ...] = ()
    target_app: str | None = None
    preview_attachment_id: str | None = None
    source: str | None = None
    offers: tuple[str, ...] = ()


@dataclass
class ApprovalDecision:
    """The user's answer to an ApprovalRequest.

    * ``approved=True``  — proceed. If ``edited_content`` is set (write/edit only),
      apply *that* instead of the tool's proposed content (the "Edit" path).
    * ``approved=False`` — reject; the tool returns a not-approved observation, with
      ``note`` if the user said why.
    """

    approved: bool
    edited_content: str | None = None
    remember_session: bool = False
    timed_out: bool = False
    #: Also allow the request's ``allow_prefix`` in this workspace from now on.
    always_allow: bool = False
    #: What the user told the agent when rejecting.
    note: str | None = None
    #: Which of the request's ``offers`` the user chose with their answer.
    grant: str | None = None
    #: The user chose to do this step themselves ("Take over").
    take_over: bool = False

    @classmethod
    def approve(cls, edited_content: str | None = None) -> ApprovalDecision:
        return cls(approved=True, edited_content=edited_content)

    @classmethod
    def reject(cls) -> ApprovalDecision:
        return cls(approved=False)


# An approval request handed to the UI/harness. Returns the user's decision.
ApprovalCallback = Callable[["ApprovalRequest"], Awaitable["ApprovalDecision"]]
ToolOutputCallback = Callable[[str, str, str, str], Awaitable[None]]
PersistSourceCallback = Callable[["Source", str], Awaitable[Any]]
PersistNoteCallback = Callable[["Note"], Awaitable[Any]]
FileChangeCallback = Callable[[dict[str, Any]], Awaitable[None]]
# Announce that a library document was cited: (document_id, title).
# Deliberately not routed through ``PersistSourceCallback``: a research source
# is a URL that gets persisted into the session's source table, and a library
# document is neither -- it already has a durable row of its own, and pushing
# one through that path would invent a URL and pollute the Sources tab.
CiteDocumentCallback = Callable[[str, str], Awaitable[None]]

# An offline page fetcher: given a URL, return (body_text, content_type). Lets
# fetch_page read from a canned corpus instead of the network in tests/demos.
PageFetcher = Callable[[str], Awaitable["tuple[str, str]"]]


async def _deny_all(_req: ApprovalRequest) -> ApprovalDecision:
    """Default gate: refuse anything that needs approval. Safe by construction —
    a caller that wants things to run must supply a real callback."""
    return ApprovalDecision.reject()


@dataclass
class ToolContext:
    """What a tool is allowed to touch: the workspace, the execution sandbox, the
    approval mode, and a callback to request user confirmation."""

    # The directory sandboxed/filesystem tools operate within (the jail root).
    workspace_dir: str | None = None
    # The execution sandbox for command-running tools. None until wired.
    sandbox: Sandbox | None = None
    # Current approval posture.
    approval_mode: ApprovalMode = ApprovalMode.AUTO
    # Called when a tool needs the user to confirm. Defaults to deny-all.
    approve: ApprovalCallback = _deny_all
    # When True (and mode is auto), every file write/edit is shown to the user as a
    # diff to approve/reject before it lands — the Phase 8 human-in-the-loop review
    # flow. Off by default so headless/scripted runs (demos, tests) aren't gated.
    confirm_writes: bool = False
    # Resolved, immutable capability policy captured when the session starts.
    # Keys use PermissionCapability values and values are allow/ask/deny.
    permission_policy: dict[str, str] | None = None
    tool_permissions: dict[str, str] = field(default_factory=dict)
    tool_timeout_seconds: float = 60.0
    approval_timeout_seconds: float = 600.0
    current_decision: ToolDecision = "policy_allow"
    current_decided_by: Literal["policy", "user", "session", "timeout"] = "policy"
    # Research mode: the web-search provider and the shared notes store.
    search_provider: SearchProvider | None = None
    notes: NotesStore | None = None
    # Optional offline page fetcher for fetch_page: async url -> (body, content_type).
    # When None, fetch_page uses the real network (httpx). A research corpus supplies
    # one so the whole workflow runs offline; the real path stays untouched.
    page_fetcher: PageFetcher | None = None
    # The shared working plan the `plan` tool writes to. Both modes get one so the
    # UI can render a live checklist; None means no plan tool is registered.
    plan: PlanStore | None = None
    # Set only while a tool is executing. Approval gates copy this into their
    # request so repeated calls to the same tool remain independently auditable.
    current_tool_call_id: str | None = None
    current_tool_name: str | None = None
    # Live process output bridge: (tool_call_id, tool_name, stream, text).
    # It is installed by the WebSocket connection and absent in headless tests.
    emit_output: ToolOutputCallback | None = None
    retain_output: ToolOutputCallback | None = None
    persist_source: PersistSourceCallback | None = None
    persist_note: PersistNoteCallback | None = None
    # Coding mode: persist a durable, session-owned pre-change checkpoint after
    # an approved atomic write has landed.
    record_file_change: FileChangeCallback | None = None
    # Called just before the first thing that may change the workspace, so a
    # checkpoint is only taken by a turn that needs one. Plain questions never do.
    # It is told which file, or None for a command, whose effects nobody can name.
    before_change: Callable[[str | None], Awaitable[None]] | None = None
    # Commands started with background=true, which stop with the conversation.
    background: BackgroundCommands = field(default_factory=BackgroundCommands)
    # The bare-loop baseline: an edit's old_string must match exactly (HarnessFlags).
    exact_edits_only: bool = False
    # How much of one tool's output the model is shown, in characters, for its
    # context window (agent.context.observation_chars). A read pages to fit it
    # instead of being cut in the middle. None: no window is known.
    observation_chars: int | None = None
    # Keeps a command prefix the user chose to always allow in this workspace. Without
    # it, nothing can be allowed for good and the dialog does not offer it.
    remember_command: Callable[[str], Awaitable[None]] | None = None
    # Keeps an image a tool made (its bytes and mime type, e.g. a screenshot) as
    # an attachment of this conversation and returns the attachment id for
    # ToolResult.images. None when nothing stores images (headless runs): a tool
    # then answers in text alone.
    store_image: Callable[[bytes, str], Awaitable[str]] | None = None
    # Work's apps (3.0): MCP connections, the user's grants and the chat's taint,
    # the desktop (computer use) and Flow's browser. None where the mode has none.
    mcp: McpManager | None = None
    grants: Grants | None = None
    taint: Taint | None = None
    desktop: Desktop | None = None
    browser: BrowserSession | None = None
    # One task's runaway limits on the desktop and in the browser
    # (access/limits.py); made with the task's first action.
    action_budget: ActionBudget | None = None
    # The user's own words in this turn, so typing them is known to be the
    # user's (R2 in access/risk.py). Set by the loop at the start of each turn.
    user_text: str = ""
    # Per-run research limits from persisted application settings.
    max_sources: int | None = None
    fetch_timeout_seconds: float | None = None
    #: A research run's site and date rules (research/sources.py).
    source_policy: SourcePolicy | None = None
    #: How searches should be run where the engine lets us choose (depth,
    #: content chunks), merged into each web_search's filters.
    search_hints: SearchFilters | None = None
    #: Chat only: the time and pages one reply may spend on the web.
    web_budget: WebBudget | None = None
    #: The chat box's web search choice for this turn (ADR-057): "off" hides
    #: and refuses the web tools, "ask" asks before each call, "auto" never
    #: asks. None leaves the capability policy to decide, as before.
    web_search: Literal["off", "ask", "auto"] | None = None
    #: Pages the user asked for by URL: their choice, not held to the rules.
    user_source_urls: frozenset[str] = field(default_factory=frozenset)
    # Research workers: the sub-question this context's notes answer.
    question: str | None = None
    # Chat mode: the document library and the session's own past conversations.
    # None when semantic memory is switched off, which is what keeps the tools
    # unregistered rather than registered-and-always-empty.
    library: LibraryService | None = None
    recall_memory: MemoryRecall | None = None
    session_id: str | None = None
    # Announce a cited library document so the transcript can show which of the
    # user's own files an answer rests on. Absent in headless runs.
    cite_document: CiteDocumentCallback | None = None
    # Nested AGENTS.md/CLAUDE.md files already handed to the model, by path
    # relative to the workspace, so each folder's instructions arrive once.
    delivered_guidance: set[str] = field(default_factory=set)
    # Full-auto command prefixes; when non-empty, other commands ask first.
    command_allowlist: tuple[str, ...] = ()
    # Command prefixes that run without asking, in a mode where others ask. Auto
    # starts from policy.DEFAULT_SAFE_COMMANDS.
    allowed_commands: tuple[str, ...] = ()
    # What the agent last saw of each file, by resolved path: the SHA-256 that
    # read_file reported or a write left. write_file never overwrites a file
    # the agent has not read, or that changed since it did, and edit_file never
    # edits from a stale view (B-122).
    file_reads: dict[str, str] = field(default_factory=dict)

    def saw(self, path: object, sha256: str | None) -> None:
        """Record that the agent has seen ``path`` with this content hash."""
        if sha256:
            self.file_reads[str(path)] = sha256

    def stale_view(self, path: object, current: str | None, rel: str) -> str | None:
        """Why the agent's view of ``path`` is out of date, or None if it is not.

        A file the agent never read is not stale: there is nothing to be wrong
        about. A file it read that has changed since -- an edit in the editor, a
        formatter, a checkout -- is.
        """
        seen = self.file_reads.get(str(path))
        if seen is None or current is None or seen == current:
            return None
        return (
            f"{rel} has changed since you last read it. Read it again with "
            "read_file, then make the change against what it holds now."
        )

    def permission(self, capability: str) -> str | None:
        """Tool overrides can restrict a capability, never revive a denied one."""
        base = (
            self.permission_policy.get(capability) if self.permission_policy else None
        )
        if base == "deny":
            self.current_decision = "denied"
            return base
        # A command's secondary capabilities (network, packages, Git) retain
        # their independent gates even when the command tool is allowed.
        primary = {
            "write_file": "filesystem_write",
            "edit_file": "filesystem_write",
            "run_command": "shell_commands",
            "run_tests": "code_execution",
        }.get(self.current_tool_name or "")
        if capability == primary:
            return self.tool_permissions.get(self.current_tool_name or "", base)
        return base


@runtime_checkable
class TurnScoped(Protocol):
    """A tool that remembers what the current user turn did -- results the
    model can still see -- and forgets it when the next turn begins."""

    def start_turn(self) -> None: ...


class Tool(abc.ABC):
    """Base class for every tool.

    Subclasses set ``name``/``description``/``parameters`` and implement
    ``execute``. ``parameters`` is a JSON-Schema object describing the input, and
    is what gets advertised to the model as the tool's signature.
    """

    #: Tool identifier the model calls by. Unique within a registry.
    name: str
    #: One-line description the model sees.
    description: str
    #: JSON-Schema (an object schema) for the tool's arguments.
    parameters: ClassVar[dict[str, object]]
    #: Whether this tool must be confirmed by the user before running. Phase 1
    #: tools are all safe; the confirmation gate is wired up in Phase 3.
    requires_approval: bool = False
    #: Former names that still dispatch here (old transcripts, saved per-tool
    #: permissions). Never advertised to the model.
    aliases: ClassVar[tuple[str, ...]] = ()

    @abc.abstractmethod
    async def execute(self, args: dict[str, Any], ctx: ToolContext) -> ToolResult: ...

    def asks_first(self, args: dict[str, Any], ctx: ToolContext) -> bool:
        """Whether this call needs an answer from the user before it can run.

        Such a call does not run alongside others: an approval is a dialog answered
        one at a time.
        """

        return False

    def time_limit(self, args: dict[str, Any]) -> float | None:
        """Seconds this call may run, for a tool that enforces a limit of its own.

        None means it has none, and the user's tool timeout applies.
        """

        return None

    def schema(self) -> dict[str, Any]:
        """The advertised signature: name, description, JSON-Schema parameters."""
        return {
            "name": self.name,
            "description": self.description,
            "parameters": _strict_schema(self.parameters),
        }


def _strict_schema(value: Any) -> Any:
    """Copy a tool schema and close every declared object to unknown fields."""

    if isinstance(value, list):
        return [_strict_schema(item) for item in value]
    if not isinstance(value, dict):
        return value
    output = {key: _strict_schema(item) for key, item in value.items()}
    if output.get("type") == "object":
        output.setdefault("additionalProperties", False)
    return output
