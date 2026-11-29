"""Agent profiles: the one loop's two modes, Work and Code (Flow 3.0, Phase 2)."""

from __future__ import annotations

from .base import (
    MAX_TOOLS,
    SMALL_MODEL_MAX_TOOLS,
    AgentProfile,
    ProfileEnv,
    ProfileId,
    Setup,
    ToolGroup,
    build_profile_loop,
    offered,
)
from .code import CODE
from .work import WORK

PROFILES: dict[ProfileId, AgentProfile] = {"work": WORK, "code": CODE}

__all__ = [
    "CODE",
    "MAX_TOOLS",
    "PROFILES",
    "SMALL_MODEL_MAX_TOOLS",
    "WORK",
    "AgentProfile",
    "ProfileEnv",
    "ProfileId",
    "Setup",
    "ToolGroup",
    "build_profile_loop",
    "offered",
]
