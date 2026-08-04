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

from ..config import config as default_config
from .base import Sandbox
from .docker_sandbox import DockerSandbox, docker_available
from .local_sandbox import LocalSandbox


def build_sandbox(workspace_dir: str | os.PathLike[str] | None = None) -> Sandbox:
    ws = Path(workspace_dir) if workspace_dir else default_config.workspace_dir
    forced = (os.getenv("SANDBOX") or "").strip().lower()
    if forced == "local":
        # Explicitly forcing local is an operator trust decision (and preserves
        # the existing test/development contract). Automatic production fallback
        # is disabled unless the workspace was explicitly marked trusted.
        return LocalSandbox(ws, allow_host_execution=True)
    if forced == "docker" or docker_available():
        return DockerSandbox(ws)
    trusted = (os.getenv("ALLOW_HOST_EXECUTION") or "").strip().lower() in {
        "1", "true", "yes", "on"
    }
    return LocalSandbox(ws, allow_host_execution=trusted)


def active_sandbox_name(workspace_dir: str | os.PathLike[str] | None = None) -> str:
    forced = (os.getenv("SANDBOX") or "").strip().lower()
    if forced == "local":
        return "local"
    if forced == "docker" or docker_available():
        return "docker"
    return "local"
