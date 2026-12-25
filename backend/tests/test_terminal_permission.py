"""Who may open a terminal: the folder's own rule, else the general default."""

from __future__ import annotations

from collections.abc import Iterator, Mapping
from pathlib import Path
from typing import ClassVar

import pytest
from fastapi.testclient import TestClient

from app import config as config_module
from app import services, terminal
from app.main import app
from app.settings import MemorySecretStore


class _Shell:
    """Stands in for the real one: says a word, and starts no process."""

    exit_code = 0
    #: What the last one was started with.
    env: ClassVar[Mapping[str, str]] = {}

    def __init__(self) -> None:
        self._said = ["ready"]

    @classmethod
    def spawn(cls, *_args: object, env: Mapping[str, str], **_kwargs: object) -> _Shell:
        cls.env = env
        return cls()

    async def read(self) -> str | None:
        return self._said.pop() if self._said else None

    async def terminate(self) -> None:
        return None


@pytest.fixture
def client(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[TestClient]:
    data_dir = tmp_path / "data"
    data_dir.mkdir()
    monkeypatch.setattr(
        config_module,
        "config",
        config_module.config.model_copy(update={"data_dir": data_dir}),
    )
    monkeypatch.setattr(services, "build_secret_store", lambda: MemorySecretStore())
    monkeypatch.setattr(terminal, "PtyProcess", _Shell)
    monkeypatch.setattr(terminal, "pty_available", lambda: True)
    services.reset_services()
    with TestClient(app) as made:
        yield made
    services.reset_services()


def _first_frame(client: TestClient, tmp_path: Path, general: str, own: str | None):
    folder = tmp_path / "project"
    folder.mkdir()
    permissions = client.get("/api/v1/settings/permissions").json()
    permissions["defaults"]["terminal_access"] = general
    saved = client.put("/api/v1/settings/permissions", json=permissions)
    assert saved.status_code == 200, saved.text
    workspace = client.post(
        "/api/v1/workspaces", json={"name": "Project", "path": str(folder)}
    ).json()["id"]
    if own is not None:
        put = client.put(
            f"/api/v1/workspaces/{workspace}/permissions",
            json={"overrides": {"terminal_access": own}},
        )
        assert put.status_code == 200, put.text
    with client.websocket_connect(f"/api/v2/terminal?workspace_id={workspace}") as ws:
        return ws.receive_json()


@pytest.mark.parametrize(
    ("general", "own", "opens"),
    [
        # Turned off for everything, and the terminal opened all the same.
        ("deny", None, False),
        ("deny", "allow", True),
        ("deny", "ask", True),
        ("ask", "deny", False),
        ("ask", None, True),
    ],
)
def test_the_general_default_holds_where_the_folder_says_nothing(
    client: TestClient, tmp_path: Path, general: str, own: str | None, opens: bool
) -> None:
    frame = _first_frame(client, tmp_path, general, own)
    assert (frame["type"] == "output") is opens, frame
    if not opens:
        assert "Permissions & sandbox" in frame["message"]


def test_the_shell_panel_gets_nothing_the_desktop_app_sets_for_flow(
    client: TestClient, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """``pytest`` typed there, in Flow's own repository, used the user's database."""
    monkeypatch.setenv("DATA_DIR", "C:/Users/me/AppData/Roaming/code-chat/data")
    monkeypatch.setenv("FLOW_INSTALLED", "1")

    assert _first_frame(client, tmp_path, "allow", None)["type"] == "output"

    assert _Shell.env["TERM"] == "xterm-256color"
    passed_on = sorted({"DATA_DIR", "FLOW_INSTALLED"} & _Shell.env.keys())
    assert passed_on == []
