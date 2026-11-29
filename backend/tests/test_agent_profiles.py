"""Agent profiles: what a mode offers, and the safeguards it adds (3.0, P2.0).

That Work and Code build exactly what the factories did is
tests/test_profiles_parity.py; these cover what profiles add.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from app.agent.events import AgentEvent
from app.agent.loop import AgentLoop
from app.agent.profiles import (
    CODE,
    PROFILES,
    WORK,
    AgentProfile,
    ProfileEnv,
    Setup,
    ToolGroup,
    build_profile_loop,
    offered,
)
from app.agent.profiles.code import CODING_WEB_PROMPT
from app.harness.core import Extension, TurnState
from app.llm.mock_client import MockLLMClient, MockTurn
from app.sandbox.local_sandbox import LocalSandbox
from app.search.mock import MockSearchProvider
from app.tools.base import Tool, ToolContext
from app.tools.echo import EchoTool
from app.tools.registry import ToolRegistry


def _tools(count: int) -> list[Tool]:
    return [EchoTool() for _ in range(count)]


def _group(name: str, count: int, priority: int) -> ToolGroup:
    return ToolGroup(name, lambda setup: _tools(count), priority=priority)


def _profile(*groups: ToolGroup, max_tools: int = 20) -> AgentProfile:
    return AgentProfile(
        id="work",
        prepare=lambda env: Setup(env=env, context=ToolContext()),
        base_prompt=lambda setup: "base",
        groups=groups,
        max_tools=max_tools,
        small_model_max_tools=4,
    )


def _names(profile: AgentProfile, env: ProfileEnv) -> list[str]:
    return [group.name for group, _ in offered(profile, profile.prepare(env))]


def test_the_two_modes_are_work_and_code() -> None:
    assert PROFILES == {"work": WORK, "code": CODE}


def test_every_group_that_applies_is_offered_in_the_profiles_order() -> None:
    profile = _profile(_group("a", 2, 30), _group("b", 2, 10), _group("c", 2, 20))

    assert _names(profile, ProfileEnv()) == ["a", "b", "c"]


def test_a_group_that_does_not_apply_is_left_out() -> None:
    hidden = ToolGroup("hidden", lambda setup: _tools(1), applies=lambda setup: False)
    profile = _profile(_group("a", 1, 0), hidden)

    assert _names(profile, ProfileEnv()) == ["a"]


def test_over_the_limit_the_least_important_groups_go_first_and_whole() -> None:
    profile = _profile(
        _group("files", 3, 0), _group("web", 2, 90), _group("plan", 1, 10)
    )

    # A small model sees 4 tools at most: web (2) goes, plan (1) stays.
    assert _names(profile, ProfileEnv(small_model=True)) == ["files", "plan"]
    assert _names(profile, ProfileEnv()) == ["files", "web", "plan"]


def test_the_most_important_group_stays_even_alone_over_the_limit() -> None:
    profile = _profile(_group("files", 6, 0), _group("plan", 1, 10))

    assert _names(profile, ProfileEnv(small_model=True)) == ["files"]


def test_a_small_model_in_code_keeps_the_coding_tools_and_loses_the_web(
    tmp_path: Path,
) -> None:
    env = ProfileEnv(
        workspace_dir=tmp_path,
        sandbox=LocalSandbox(tmp_path),
        search_provider=MockSearchProvider(),
        small_model=True,
    )
    loop = build_profile_loop(CODE, env, llm=MockLLMClient())

    names = [schema["name"] for schema in loop._tools.schemas()]
    assert "web_search" not in names and "fetch_page" not in names
    assert {"read_file", "edit_file", "run_command", "plan"} <= set(names)
    assert len(names) <= 12
    # The section that names the web tools goes with them.
    assert CODING_WEB_PROMPT not in str(loop.history[0].content)


class _Counting(Extension):
    made = 0

    def __init__(self) -> None:
        _Counting.made += 1
        self.turns = 0

    def start_turn(self, state: TurnState) -> None:
        self.turns += 1
        assert self.turns == 1, "a safeguard is made afresh for each turn"


@pytest.mark.asyncio
async def test_a_profiles_own_safeguards_are_made_afresh_for_each_turn() -> None:
    _Counting.made = 0
    loop = AgentLoop(
        MockLLMClient([MockTurn(text="one"), MockTurn(text="two")]),
        ToolRegistry(ToolContext()),
        "You are helpful.",
        extensions=(_Counting,),
    )

    for message in ("first", "second"):
        events: list[AgentEvent] = [event async for event in loop.run_turn(message)]
        assert events

    assert _Counting.made == 2
