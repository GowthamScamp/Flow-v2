"""The coding agent reaches only its folder: the escapes not covered elsewhere.

The owner's review (2026-11-08) asked that the agent can access only the
folders it is given. Junctions, alternate data streams, device names, other
drives, case changes and a path swapped mid-edit are covered by
``test_code_tools_phase5.py``; commands by ``test_command_outside_paths.py``.
These are the rest, on real Windows paths: hard links, 8.3 short names,
trailing dots and spaces, ``\\\\?\\`` and UNC paths, the search tools given an
outside path, and what a command's environment carries.
"""

from __future__ import annotations

import ctypes
import os
from pathlib import Path

import pytest

from app.sandbox.jail import JailError, resolve_in_jail
from app.sandbox.process import command_environment
from app.tools.base import ToolContext
from app.tools.code.diff import atomic_write_text, text_hash
from app.tools.code.glob_files import GlobTool
from app.tools.code.search_code import SearchCodeTool

WINDOWS = os.name == "nt"


@pytest.fixture
def layout(tmp_path: Path) -> tuple[Path, Path]:
    """A workspace, and a secret beside it that it must not reach."""

    workspace = tmp_path / "workspace"
    workspace.mkdir()
    (workspace / "a.py").write_text("print('inside')\n", encoding="utf-8")
    outside = tmp_path / "outside-folder-with-a-long-name"
    outside.mkdir()
    (outside / "secret.txt").write_text("TOKEN=outside\n", encoding="utf-8")
    return workspace, outside


def _refused_or_inside(workspace: Path, requested: str) -> None:
    """The invariant: refused, or a path inside the workspace."""

    try:
        resolved = resolve_in_jail(workspace, requested)
    except JailError:
        return
    root = Path(os.path.realpath(workspace))
    assert resolved == root or root in resolved.parents, (requested, resolved)


def test_an_edit_through_a_hard_link_never_changes_the_outside_file(layout):
    workspace, outside = layout
    secret = outside / "secret.txt"
    link = workspace / "linked.txt"
    os.link(secret, link)
    # The jail cannot see a hard link -- it is a second name for the same file --
    # so the write replaces the name inside rather than writing through it.
    path = resolve_in_jail(workspace, "linked.txt")
    before = link.read_text(encoding="utf-8")
    atomic_write_text(
        path,
        "changed by the agent\n",
        expected_exists=True,
        expected_sha256=text_hash(before),
        jail_root=workspace,
    )
    assert link.read_text(encoding="utf-8") == "changed by the agent\n"
    assert secret.read_text(encoding="utf-8") == "TOKEN=outside\n"


def _short_name(path: Path) -> str | None:
    if not WINDOWS:
        return None
    buffer = ctypes.create_unicode_buffer(1024)
    size = ctypes.windll.kernel32.GetShortPathNameW(str(path), buffer, 1024)
    short = buffer.value if size else ""
    return short if short and short.lower() != str(path).lower() else None


@pytest.mark.skipif(not WINDOWS, reason="8.3 names are Windows'")
def test_an_8_3_short_name_is_judged_by_where_it_leads(layout):
    workspace, outside = layout
    short_outside = _short_name(outside / "secret.txt")
    short_inside = _short_name(workspace / "a.py")
    if short_outside is None and short_inside is None:
        pytest.skip("8.3 names are turned off on this volume")
    if short_outside is not None:
        with pytest.raises(JailError):
            resolve_in_jail(workspace, short_outside)
    if short_inside is not None:
        assert resolve_in_jail(workspace, short_inside) == Path(
            os.path.realpath(workspace / "a.py")
        )


@pytest.mark.parametrize(
    "requested",
    [
        ".. /outside-folder-with-a-long-name/secret.txt",
        "../outside-folder-with-a-long-name/secret.txt.",
        "... /secret.txt",
        "sub/.. /.. /outside-folder-with-a-long-name/secret.txt",
        "a.py. ",
        "\\\\?\\C:\\Windows\\win.ini",
        "//?/C:/Windows/win.ini",
        "\\\\server\\share\\secret.txt",
        "//server/share/secret.txt",
        "\\\\.\\C:\\Windows\\win.ini",
        "C:secret.txt",
    ],
)
def test_dots_spaces_device_and_network_paths_stay_inside(layout, requested):
    workspace, _outside = layout
    _refused_or_inside(workspace, requested)


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("tool", "args"),
    [
        (SearchCodeTool(), {"pattern": "TOKEN", "path": ".."}),
        (
            SearchCodeTool(),
            {"pattern": "TOKEN", "path": "../outside-folder-with-a-long-name"},
        ),
        (SearchCodeTool(), {"pattern": "TOKEN", "glob": "../**/*.txt"}),
        (GlobTool(), {"pattern": "../**/*.txt"}),
        (GlobTool(), {"pattern": "*.txt", "path": ".."}),
    ],
)
async def test_the_search_tools_find_nothing_outside(layout, tool, args):
    workspace, _outside = layout
    ctx = ToolContext(workspace_dir=str(workspace))
    result = await tool.execute(args, ctx)
    text = f"{result.output or ''} {result.error or ''}"
    assert "TOKEN=outside" not in text
    assert "secret.txt" not in (result.output or "")


def test_a_commands_environment_carries_no_keys(monkeypatch):
    for name, value in {
        "OPENROUTER_API_KEY": "sk-or-test",
        "TAVILY_API_KEY": "tvly-test",
        "FLOW_AUTH_TOKEN": "launch-token",
        "GITHUB_TOKEN": "ghp-test",
        "AWS_SECRET_ACCESS_KEY": "aws-test",
        "MY_SERVICE_PASSWORD": "hunter2",
    }.items():
        monkeypatch.setenv(name, value)
    env = command_environment()
    for name in (
        "OPENROUTER_API_KEY",
        "TAVILY_API_KEY",
        "FLOW_AUTH_TOKEN",
        "GITHUB_TOKEN",
        "AWS_SECRET_ACCESS_KEY",
        "MY_SERVICE_PASSWORD",
    ):
        assert name not in env, name
    assert "PATH" in env or "Path" in env
