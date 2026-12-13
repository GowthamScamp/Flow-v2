"""Agent profiles: one loop, two modes (Flow 3.0, Phase 2, docs/v3/PLAN.md).

A profile is what makes the one loop a mode. It holds the base prompt, the tool
groups the mode may offer, the extra safeguards on the loop's hook points, and
how many tools one model sees at most. Work and Code are the two profiles. Both
run on the same AgentLoop, so a fix to the loop reaches both.

A group is offered only when it applies: a tool the model can see but that can
never succeed costs it a turn each time it tries. When the groups that apply
hold more tools than the model may see, the least important groups are left
out whole, so a group's prompt section never names a tool that is not there.
"""

from __future__ import annotations

import os
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from functools import partial
from typing import TYPE_CHECKING, Literal

from ...harness.core import Extension
from ...llm.base import LLMClient
from ...prompts.sections import compose
from ...sandbox.base import Sandbox
from ...search.base import SearchProvider
from ...tools.base import ApprovalCallback, ApprovalMode, Tool, ToolContext, _deny_all
from ...tools.registry import ToolRegistry
from ..budget import Budget
from ..events import ChatMessage
from ..flags import HarnessFlags
from ..loop import AgentLoop
from ..plan import PlanStore

if TYPE_CHECKING:
    from ...access.grants import Grants
    from ...access.taint import Taint
    from ...browser.session import BrowserSession
    from ...computer.desktop import Desktop
    from ...mcp.manager import McpManager
    from ...memory.vector import VectorStore
    from ...rag.service import LibraryService
    from ...skills.library import SkillLibrary

ProfileId = Literal["work", "code"]

#: How many tools a model sees at most. A small model chooses worse among many
#: tools, and every schema is read on each cold start.
MAX_TOOLS = 20
SMALL_MODEL_MAX_TOOLS = 12


@dataclass(frozen=True)
class ProfileEnv:
    """What a mode is built with: the session's folder, services and limits.

    Every field is optional: a group whose service is missing does not apply.
    The model client is not here: the caller chooses it (agent/factory.py).
    """

    workspace_dir: str | os.PathLike[str] | None = None
    sandbox: Sandbox | None = None
    approval_mode: ApprovalMode = ApprovalMode.AUTO
    approve: ApprovalCallback = _deny_all
    confirm_writes: bool = False
    permission_policy: dict[str, str] | None = None
    budget: Budget | None = None
    temperature: float | None = None
    max_tokens: int | None = None
    initial_history: list[ChatMessage] | None = None
    graph_available: bool = False
    flags: HarnessFlags | None = None
    search_provider: SearchProvider | None = None
    library: LibraryService | None = None
    memory: VectorStore | None = None
    session_id: str | None = None
    #: A small model sees at most SMALL_MODEL_MAX_TOOLS tools.
    small_model: bool = False
    #: Work's apps (3.0): connected MCP servers, the user's grants, the chat's
    #: taint, the desktop driver and Flow's browser. None where not in use.
    mcp: McpManager | None = None
    grants: Grants | None = None
    taint: Taint | None = None
    desktop: Desktop | None = None
    browser: BrowserSession | None = None
    #: The skills the user installed, loaded once for the conversation.
    skills: SkillLibrary | None = None


@dataclass(frozen=True)
class Setup:
    """A profile's environment, resolved: the tools' shared context, and the
    sandbox, folder and plan store when the mode has them."""

    env: ProfileEnv
    context: ToolContext
    plan: PlanStore | None = None
    sandbox: Sandbox | None = None
    folder: str = "."


def _always(setup: Setup) -> bool:
    return True


def _no_prompt(setup: Setup) -> str | None:
    return None


@dataclass(frozen=True)
class ToolGroup:
    """Tools a mode offers together, and the prompt section that explains them.

    ``priority`` orders the groups for leaving out: when the groups that apply
    hold too many tools, the one with the highest number goes first. The order
    of ``AgentProfile.groups`` is the order the tools are offered in.
    """

    name: str
    tools: Callable[[Setup], Sequence[Tool]]
    applies: Callable[[Setup], bool] = _always
    prompt: Callable[[Setup], str | None] = _no_prompt
    priority: int = 50
    #: Its tools return screenshots, so only the newest are sent to the model.
    images: bool = False


@dataclass(frozen=True)
class AgentProfile:
    """One mode of the loop. See the module docstring."""

    id: ProfileId
    #: Resolves the environment: the tools' context, the sandbox, the plan.
    prepare: Callable[[ProfileEnv], Setup]
    base_prompt: Callable[[Setup], str]
    groups: tuple[ToolGroup, ...]
    #: Extra safeguards, made afresh for each turn as the standard ones are.
    extensions: tuple[Callable[[], Extension], ...] = ()
    max_tools: int = MAX_TOOLS
    small_model_max_tools: int = SMALL_MODEL_MAX_TOOLS


def offered(
    profile: AgentProfile, setup: Setup
) -> list[tuple[ToolGroup, Sequence[Tool]]]:
    """The groups that apply and their tools, without the least important
    groups while the tools would be more than the model may see.

    The most important group is always kept, even alone over the limit: a mode
    without its own tools is no mode.
    """

    limit = (
        profile.small_model_max_tools if setup.env.small_model else profile.max_tools
    )
    groups = [
        (group, group.tools(setup)) for group in profile.groups if group.applies(setup)
    ]
    while len(groups) > 1 and sum(len(tools) for _, tools in groups) > limit:
        least = max(groups, key=lambda pair: pair[0].priority)
        groups.remove(least)
    return groups


def build_profile_loop(
    profile: AgentProfile, env: ProfileEnv, *, llm: LLMClient
) -> AgentLoop:
    """The loop for one mode: the groups that apply, their tools in the
    profile's order, and the base prompt followed by the groups' sections."""

    setup = profile.prepare(env)
    registry = ToolRegistry(setup.context)
    sections: list[str] = []
    groups = offered(profile, setup)
    for group, tools in groups:
        for tool in tools:
            registry.register(tool)
        section = group.prompt(setup)
        if section:
            sections.append(section)
    extensions = profile.extensions
    if any(group.images for group, _ in groups):
        extensions = (*extensions, _screenshot_window(env))
    base = profile.base_prompt(setup)
    return AgentLoop(
        llm=llm,
        tools=registry,
        # Unchanged when nothing is added, so a prompt's own layout is kept.
        system_prompt=compose(base, *sections) if sections else base,
        budget=env.budget,
        temperature=env.temperature,
        max_tokens=env.max_tokens,
        plan=setup.plan,
        initial_history=env.initial_history,
        flags=env.flags,
        extensions=extensions,
    )


def _screenshot_window(env: ProfileEnv) -> Callable[[], Extension]:
    """Only the newest screenshots go to the model: one when its context window
    is small, three otherwise. The history keeps them all (B-210)."""

    # Imported here: only Work's app groups return screenshots, and starting the
    # server must not load them (tests/test_light_startup.py).
    from ...harness.images import SMALL_WINDOW_TOKENS, ImageWindow

    window = (env.budget or Budget()).max_tokens
    small = env.small_model or window < SMALL_WINDOW_TOKENS
    return partial(ImageWindow.for_model, small=small)


__all__ = [
    "MAX_TOOLS",
    "SMALL_MODEL_MAX_TOOLS",
    "AgentProfile",
    "ProfileEnv",
    "ProfileId",
    "Setup",
    "ToolGroup",
    "build_profile_loop",
    "offered",
]
