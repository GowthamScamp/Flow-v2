"""The coding agent's repository map: what it holds, and when it is added.

The map comes from the code graph and is added to the agent's instructions
once, before a session's first turn, when the graph is ready by then.
"""

from __future__ import annotations

import sqlite3
from pathlib import Path

from app.agent.coding_run import repository_map_hook
from app.agent.content import content_text
from app.agent.loop import AgentLoop
from app.codegraph.runtime import CodeGraphRuntime
from app.llm.mock_client import MockLLMClient, MockTurn
from app.settings.models import CodeGraphSettings, DesktopSettings
from app.settings.store import SettingsStore
from app.tools.registry import ToolRegistry
from tests.test_codegraph import _workspace


def _loop() -> AgentLoop:
    return AgentLoop(MockLLMClient([MockTurn(text="ok")]), ToolRegistry(), "You code.")


def _system(loop: AgentLoop) -> str:
    return content_text(loop.history[0].content)


async def test_the_map_is_added_once_the_graph_is_ready(tmp_path: Path) -> None:
    workspace = _workspace(tmp_path / "ws")
    runtime = CodeGraphRuntime(tmp_path / "data")
    try:
        assert await runtime.graph(workspace, wait=30.0) is not None
        loop = _loop()
        await repository_map_hook(runtime, str(workspace), loop)()
    finally:
        await runtime.shutdown()

    system = _system(loop)
    assert system.startswith("You code.")
    assert "Repository map (from the code graph" in system
    assert "pkg/core.py" in system and "def helper(" in system
    # Tests are not what an agent needs to orient itself.
    assert "tests/test_core.py" not in system


async def test_a_graph_still_building_leaves_the_prompt_alone(
    tmp_path: Path, monkeypatch
) -> None:
    import app.agent.coding_run as coding_run

    workspace = _workspace(tmp_path / "ws")
    runtime = CodeGraphRuntime(tmp_path / "data")
    monkeypatch.setattr(coding_run, "REPO_MAP_WAIT_S", 0.0)

    async def never_ready(root: object, *, wait: float = 0.0) -> None:
        del root, wait

    monkeypatch.setattr(runtime, "graph", never_ready)
    loop = _loop()
    await repository_map_hook(runtime, str(workspace), loop)()
    assert _system(loop) == "You code."


def test_the_settings_default_to_no_map_and_to_notifications() -> None:
    assert CodeGraphSettings().repo_map is False
    assert CodeGraphSettings.model_validate({"repo_map": True}).repo_map is True
    assert DesktopSettings().notify_when_done is True


def _store_before_the_new_default(path: Path, *, repo_map: bool) -> None:
    """A settings database as version 14 left it, with the whole payload saved."""

    store = SettingsStore(path)
    settings = store.get_settings()
    store.save_settings(
        settings.model_copy(
            update={
                "code_graph": CodeGraphSettings(enabled=False, repo_map=repo_map),
            }
        )
    )
    connection = sqlite3.connect(path)
    with connection:
        connection.execute("DELETE FROM settings_migrations WHERE version = 15")
        connection.execute("PRAGMA user_version = 14")
    connection.close()


def test_an_existing_install_gets_the_new_default(tmp_path: Path) -> None:
    path = tmp_path / "settings.db"
    _store_before_the_new_default(path, repo_map=True)

    upgraded = SettingsStore(path)

    graph = upgraded.get_settings().code_graph
    assert graph.repo_map is False
    # Nothing else in the settings moves with it.
    assert graph.enabled is False


def test_switching_the_map_on_afterwards_stays_on(tmp_path: Path) -> None:
    path = tmp_path / "settings.db"
    _store_before_the_new_default(path, repo_map=True)
    upgraded = SettingsStore(path)
    settings = upgraded.get_settings()
    upgraded.save_settings(
        settings.model_copy(update={"code_graph": CodeGraphSettings(repo_map=True)})
    )

    assert SettingsStore(path).get_settings().code_graph.repo_map is True
