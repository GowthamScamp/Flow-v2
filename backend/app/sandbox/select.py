"""
Sandbox selection: Docker when the daemon is actually reachable, else the local
subprocess fallback. Same pattern as the LLM adapter — a single decision point so
every caller (tools, health check, tests) sees the same rule and the app stays
runnable whether or not Docker is up.

Set ``SANDBOX=local`` in the environment to force the fallback even when Docker
is available (useful for tests and for machines where you'd rather not spawn
containers).
"""

from __future__ import annotations

import os
from pathlib import Path
from typing import Any

from ..config import config as default_config
from ..config import load_config
from .base import Sandbox
from .docker_sandbox import (
    DockerSandbox,
    docker_available,
    docker_image_available,
    docker_last_known,
    look_again_if_down,
    project_runtime_image,
)
from .local_sandbox import LocalSandbox

#: Where the user changes what the messages here are about.
WHERE_COMMANDS_RUN = "Settings → Permissions & sandbox → “Where commands run”"


def build_sandbox(workspace_dir: str | os.PathLike[str] | None = None) -> Sandbox:
    ws = Path(workspace_dir) if workspace_dir else default_config.workspace_dir
    cfg = load_config()
    forced = cfg.sandbox
    if forced == "local":
        # Explicitly forcing local is an operator trust decision (and preserves
        # the existing test/development contract). Automatic production fallback
        # is disabled unless the workspace was explicitly marked trusted.
        return LocalSandbox(ws, allow_host_execution=True)
    if forced == "docker" or docker_available():
        return DockerSandbox(ws)
    return LocalSandbox(ws, allow_host_execution=cfg.allow_host_execution)


def workspace_sandbox(
    workspace: str | None, snapshot: dict[str, Any] | None
) -> tuple[Sandbox | None, str | None]:
    """The sandbox a coding session's workspace profile asks for, or why not.

    One rule for both places that need it: the session socket, which builds the
    sandbox, and session creation, which checks it first. Checking only at the
    socket let a conversation be created, then fail to start ("Docker is not
    running") and stay behind as an empty "(untitled)" entry.

    Returns ``(None, None)`` when there is no workspace. Raises ``ValueError``
    with a message the user can act on.
    """

    if not workspace:
        return None, None
    profile = snapshot or {}
    execution_profile = str(profile.get("execution_profile", "no_exec"))
    if execution_profile == "trusted_host":
        if not bool(profile.get("trusted", False)):
            raise ValueError(
                "This folder is set to run commands on this computer, but is not "
                f"trusted to. In {WHERE_COMMANDS_RUN}, choose “Commands off” and "
                "then “On this computer”."
            )
        return (
            LocalSandbox(workspace, allow_host_execution=True, use_pty=True),
            "trusted-host",
        )
    if execution_profile == "docker":
        look_again_if_down()
        if not docker_available():
            raise ValueError(
                "This folder runs commands in Docker, but Docker is not running. Start "
                f"Docker Desktop, or choose another place in {WHERE_COMMANDS_RUN}."
            )
        image = project_runtime_image(workspace)
        if not docker_image_available(image):
            raise ValueError(
                f"Docker image '{image}' is not installed. Pull and review it "
                f"(docker pull {image}) before use"
            )
        return DockerSandbox(workspace, image=image), f"docker:{image}"
    return LocalSandbox(workspace, allow_host_execution=False), "no-exec"


def active_sandbox_name(workspace_dir: str | os.PathLike[str] | None = None) -> str:
    forced = load_config().sandbox
    if forced == "local":
        return "local"
    if forced == "docker" or docker_available():
        return "docker"
    return "local"


def known_sandbox_name() -> str:
    """``active_sandbox_name`` without waiting for Docker, for showing only."""

    forced = load_config().sandbox
    if forced == "local":
        return "local"
    return "docker" if forced == "docker" or docker_last_known() else "local"
