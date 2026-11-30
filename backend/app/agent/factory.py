"""
Assembles a ready-to-run loop for a given mode: the LLM client, the registered
tools and the system prompt.

Work and Code are agent profiles on the one loop (agent/profiles, Flow 3.0
Phase 2); ``build_general_loop`` and ``build_coding_loop`` build them with the
arguments their callers already pass, and choose the model client. Research
keeps its own loop until it runs inside Work. The skeleton loop exercises the
loop with the echo tool.
"""

from __future__ import annotations

import os
from typing import TYPE_CHECKING

from ..llm.base import LLMClient
from ..llm.select import build_llm_client
from ..prompts.coding import ASK_MODE, PLAN_MODE
from ..prompts.research import research_system_prompt
from ..sandbox.base import Sandbox
from ..search.base import SearchProvider
from ..search.select import build_search_provider
from ..tools.base import (
    ApprovalCallback,
    ApprovalMode,
    PageFetcher,
    PersistNoteCallback,
    PersistSourceCallback,
    ToolContext,
    _deny_all,
)
from ..tools.echo import EchoTool
from ..tools.plan import PlanTool
from ..tools.registry import ToolRegistry
from ..tools.research.all import research_tools
from ..tools.research.notes import NotesStore
from .budget import Budget
from .events import ChatMessage
from .flags import HarnessFlags
from .loop import AgentLoop
from .plan import PlanStore
from .profiles import CODE, WORK, ProfileEnv, build_profile_loop

if TYPE_CHECKING:
    from ..access.grants import Grants
    from ..access.taint import Taint
    from ..browser.session import BrowserSession
    from ..computer.desktop import Desktop
    from ..mcp.manager import McpManager
    from ..memory.vector import VectorStore
    from ..rag.service import LibraryService
    from ..skills.library import SkillLibrary

_SKELETON_PROMPT = (
    "You are a minimal agent used to exercise the loop. When asked to do "
    "something, call the echo tool, then report what it returned."
)


def build_loop(
    *,
    llm: LLMClient | None = None,
    budget: Budget | None = None,
    temperature: float | None = None,
    max_tokens: int | None = None,
    initial_history: list[ChatMessage] | None = None,
) -> AgentLoop:
    """Build the skeleton loop: echo tool + the auto-selected LLM client.

    ``llm`` overrides selection (tests pass a scripted mock); otherwise the client
    is chosen by the explicit headless configuration; missing configuration
    fails explicitly. Demo clients are supplied by the demo harness.
    """
    registry = ToolRegistry(ToolContext())
    registry.register(EchoTool())
    return AgentLoop(
        llm=llm or build_llm_client(),
        tools=registry,
        system_prompt=_SKELETON_PROMPT,
        budget=budget,
        temperature=temperature,
        max_tokens=max_tokens,
        initial_history=initial_history,
    )


def build_general_loop(
    *,
    llm: LLMClient | None = None,
    budget: Budget | None = None,
    temperature: float | None = None,
    max_tokens: int | None = None,
    initial_history: list[ChatMessage] | None = None,
    library: LibraryService | None = None,
    memory: VectorStore | None = None,
    session_id: str | None = None,
    search_provider: SearchProvider | None = None,
    permission_policy: dict[str, str] | None = None,
    approve: ApprovalCallback = _deny_all,
    mcp: McpManager | None = None,
    grants: Grants | None = None,
    taint: Taint | None = None,
    desktop: Desktop | None = None,
    browser: BrowserSession | None = None,
    skills: SkillLibrary | None = None,
) -> AgentLoop:
    """The Work profile's loop (agent/profiles/work.py).

    ``library`` and ``memory`` are offered as tools only when supplied: a tool
    the model can see but that can never succeed is worse than none.
    ``search_provider`` adds read-only web search and page reading (4.10), under
    the same ``external_apis`` approval research uses. ``mcp``, ``grants``,
    ``taint``, ``desktop`` and ``browser`` are Work's apps (3.0), and
    ``skills`` the user's installed skills; each group is offered only when its
    service is given.
    """

    return build_profile_loop(
        WORK,
        ProfileEnv(
            budget=budget,
            temperature=temperature,
            max_tokens=max_tokens,
            initial_history=initial_history,
            library=library,
            memory=memory,
            session_id=session_id,
            search_provider=search_provider,
            permission_policy=permission_policy,
            approve=approve,
            mcp=mcp,
            grants=grants,
            taint=taint,
            desktop=desktop,
            browser=browser,
            skills=skills,
        ),
        llm=llm or build_llm_client(),
    )


def build_coding_loop(
    *,
    workspace_dir: str | os.PathLike[str] | None = None,
    llm: LLMClient | None = None,
    sandbox: Sandbox | None = None,
    approval_mode: ApprovalMode = ApprovalMode.AUTO,
    approve: ApprovalCallback = _deny_all,
    confirm_writes: bool = False,
    permission_policy: dict[str, str] | None = None,
    budget: Budget | None = None,
    temperature: float | None = None,
    max_tokens: int | None = None,
    initial_history: list[ChatMessage] | None = None,
    graph_available: bool = False,
    flags: HarnessFlags | None = None,
    search_provider: SearchProvider | None = None,
) -> AgentLoop:
    """The Code profile's loop (agent/profiles/code.py): the coding tools and
    the plan, the coding prompt, a sandbox (Docker if available, else local),
    and the approval gate.

    ``workspace_dir`` defaults to the sandbox's folder. ``llm``/``sandbox`` can
    be injected for tests; otherwise they're auto-selected. ``confirm_writes``
    routes every file edit through the approval callback as a diff (the browser
    review flow); off by default so scripted/headless runs aren't gated.
    ``graph_available`` adds ``graph_query`` and its prompt section when the
    workspace code graph is enabled. ``flags`` turns safeguards off for the
    evals; the app leaves them all on. ``search_provider`` adds web_search and
    fetch_page for documentation and error look-ups (ADR-057); without one the
    tools and the prompt are exactly as before.
    """

    return build_profile_loop(
        CODE,
        ProfileEnv(
            workspace_dir=workspace_dir,
            sandbox=sandbox,
            approval_mode=approval_mode,
            approve=approve,
            confirm_writes=confirm_writes,
            permission_policy=permission_policy,
            budget=budget,
            temperature=temperature,
            max_tokens=max_tokens,
            initial_history=initial_history,
            graph_available=graph_available,
            flags=flags,
            search_provider=search_provider,
        ),
        llm=llm or build_llm_client(),
    )


def apply_reading_mode(loop: AgentLoop, permission_mode: object) -> None:
    """Ask and Plan offer only what they allow, and say so.

    The permission policy already refuses writes and commands in these modes. Not
    offering them also saves their schemas from every prompt, and the steps a small
    model would spend finding out.
    """

    note = {"ask_only": ASK_MODE, "strict": PLAN_MODE}.get(str(permission_mode))
    if note is None:
        return
    loop.remove_tools(
        "write_file", "edit_file", "run_command", "run_tests", "command_status"
    )
    loop.extend_system_prompt(note)


def build_research_loop(
    *,
    llm: LLMClient | None = None,
    search_provider: SearchProvider | None = None,
    notes: NotesStore | None = None,
    page_fetcher: PageFetcher | None = None,
    budget: Budget | None = None,
    temperature: float | None = None,
    max_tokens: int | None = None,
    initial_history: list[ChatMessage] | None = None,
    persist_source: PersistSourceCallback | None = None,
    persist_note: PersistNoteCallback | None = None,
    max_sources: int | None = None,
    fetch_timeout_seconds: float | None = None,
    web_enabled: bool | None = None,
    permission_policy: dict[str, str] | None = None,
    approve: ApprovalCallback = _deny_all,
) -> AgentLoop:
    """Build the research-mode loop: web_search / fetch_page / save_note /
    synthesize, the research system prompt, a search provider (Tavily if a key is
    set, else mock), and a fresh shared notes store.

    ``llm``/``search_provider``/``notes`` can be injected for tests; otherwise
    they're auto-selected/created. ``page_fetcher`` lets fetch_page read from an
    offline corpus instead of the network (used by the research demo/e2e).

    ``approve`` answers the ``external_apis: ask`` that every permission preset
    applies to web_search and fetch_page. Without it the context fell back to
    deny-all, so with default settings every search and page read was refused
    without the user ever being asked.
    """
    # Use explicit None checks, not ``x or default``: an *empty* NotesStore is
    # falsy (it defines __len__), so ``notes or NotesStore()`` would silently
    # discard a caller-supplied empty store and create a fresh one.
    plan = PlanStore()
    selected_search = (
        build_search_provider()
        if search_provider is None and web_enabled is not False
        else search_provider
    )
    ctx = ToolContext(
        search_provider=selected_search,
        notes=NotesStore() if notes is None else notes,
        page_fetcher=page_fetcher,
        plan=plan,
        persist_source=persist_source,
        persist_note=persist_note,
        max_sources=max_sources,
        fetch_timeout_seconds=fetch_timeout_seconds,
        permission_policy=permission_policy,
        approve=approve,
    )
    registry = ToolRegistry(ctx)
    if web_enabled is not False:
        for tool in research_tools():
            registry.register(tool)
    registry.register(PlanTool())
    return AgentLoop(
        llm=llm or build_llm_client(),
        tools=registry,
        system_prompt=research_system_prompt(web_available=web_enabled is not False),
        budget=budget,
        temperature=temperature,
        max_tokens=max_tokens,
        plan=plan,
        initial_history=initial_history,
    )
