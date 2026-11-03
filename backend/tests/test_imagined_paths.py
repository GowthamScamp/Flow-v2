"""Paths a model imagines: /workspace/util.py, and the wrong folder for a real file."""

from __future__ import annotations

from pathlib import Path

import pytest

from app.sandbox.jail import JailError, resolve_in_jail
from app.tools.base import ApprovalDecision, ApprovalMode, ApprovalRequest, ToolContext
from app.tools.code.edit_file import EditFileTool
from app.tools.code.read_file import ReadFileTool
from app.tools.code.workspace_files import not_found_message, similar_paths
from app.tools.registry import ToolRegistry


@pytest.mark.parametrize(
    "requested",
    ["/workspace/util.py", "workspace/util.py", "\\workspace\\util.py", "util.py"],
)
def test_the_imagined_root_is_the_workspace(tmp_path: Path, requested: str) -> None:
    (tmp_path / "util.py").write_text("x", encoding="utf-8")
    assert resolve_in_jail(tmp_path, requested).name == "util.py"
    assert resolve_in_jail(tmp_path, requested).parent == resolve_in_jail(tmp_path, ".")


def test_the_root_itself_is_the_workspace(tmp_path: Path) -> None:
    assert resolve_in_jail(tmp_path, "/workspace") == resolve_in_jail(tmp_path, ".")


def test_a_real_folder_of_that_name_stays_itself(tmp_path: Path) -> None:
    (tmp_path / "workspace").mkdir()
    (tmp_path / "workspace" / "a.py").write_text("x", encoding="utf-8")
    resolved = resolve_in_jail(tmp_path, "workspace/a.py")
    assert resolved.parent.name == "workspace"


@pytest.mark.parametrize(
    "requested", ["/workspace/../../outside.txt", "workspace/../../outside.txt"]
)
def test_it_gives_no_way_out(tmp_path: Path, requested: str) -> None:
    with pytest.raises(JailError):
        resolve_in_jail(tmp_path, requested)


def _registry(tmp_path: Path) -> ToolRegistry:
    registry = ToolRegistry(
        ToolContext(workspace_dir=str(tmp_path), approval_mode=ApprovalMode.FULL)
    )
    registry.register(ReadFileTool())
    registry.register(EditFileTool())
    return registry


@pytest.mark.asyncio
async def test_a_read_and_an_edit_at_the_imagined_root_land(tmp_path: Path) -> None:
    (tmp_path / "util.py").write_text("a = 1\n", encoding="utf-8")
    registry = _registry(tmp_path)

    read = await registry.dispatch("read_file", '{"file_path": "/workspace/util.py"}')
    assert read.ok, read.error
    edit = await registry.dispatch(
        "edit_file",
        '{"file_path": "/workspace/util.py", "old_string": "a = 1", '
        '"new_string": "a = 2"}',
    )
    assert edit.ok, edit.error
    assert (tmp_path / "util.py").read_text(encoding="utf-8") == "a = 2\n"


def test_the_same_name_elsewhere_is_suggested(tmp_path: Path) -> None:
    (tmp_path / "src").mkdir()
    (tmp_path / "src" / "bank.py").write_text("x", encoding="utf-8")
    assert similar_paths(tmp_path, "lib/bank.py") == ["src/bank.py"]


def test_a_close_name_is_suggested(tmp_path: Path) -> None:
    (tmp_path / "src").mkdir()
    (tmp_path / "src" / "banking.py").write_text("x", encoding="utf-8")
    assert similar_paths(tmp_path, "src/bankin.py") == ["src/banking.py"]


def test_nothing_alike_suggests_nothing(tmp_path: Path) -> None:
    (tmp_path / "other.py").write_text("x", encoding="utf-8")
    assert similar_paths(tmp_path, "completely_different.txt") == []
    assert not_found_message("file", "z.txt", tmp_path) == "file not found: z.txt."


@pytest.mark.asyncio
async def test_two_files_of_that_name_are_a_question(tmp_path: Path) -> None:
    for folder in ("one", "two"):
        (tmp_path / folder).mkdir()
        (tmp_path / folder / "bank.py").write_text("x", encoding="utf-8")
    registry = _registry(tmp_path)

    for name in ("read_file", "edit_file"):
        arguments = '{"file_path": "bank.py", "old_string": "x", "new_string": "y"}'
        if name == "read_file":
            arguments = '{"file_path": "bank.py"}'
        result = await registry.dispatch(name, arguments)
        assert not result.ok
        assert "Did you mean one/bank.py, two/bank.py?" in (result.error or "")
    assert (tmp_path / "one" / "bank.py").read_text(encoding="utf-8") == "x"


@pytest.mark.asyncio
async def test_a_read_in_the_wrong_folder_finds_the_only_such_file(
    tmp_path: Path,
) -> None:
    (tmp_path / "stats.py").write_text("a = 1\n", encoding="utf-8")

    result = await _registry(tmp_path).dispatch(
        "read_file", '{"file_path": "src/stats.py"}'
    )

    assert result.ok, result.error
    assert "src/stats.py does not exist. This is stats.py" in (result.output or "")
    assert "1\ta = 1" in (result.output or "")


@pytest.mark.asyncio
async def test_an_edit_in_the_wrong_folder_lands_and_says_where(tmp_path: Path) -> None:
    (tmp_path / "stats.py").write_text("a = 1\n", encoding="utf-8")

    result = await _registry(tmp_path).dispatch(
        "edit_file",
        '{"file_path": "src/stats.py", "old_string": "a = 1", "new_string": "a = 2"}',
    )

    assert result.ok, result.error
    assert "Edited stats.py" in (result.output or "")
    assert (tmp_path / "stats.py").read_text(encoding="utf-8") == "a = 2\n"
    assert not (tmp_path / "src").exists()


@pytest.mark.asyncio
async def test_a_similar_name_is_only_ever_suggested(tmp_path: Path) -> None:
    (tmp_path / "banking.py").write_text("x", encoding="utf-8")

    result = await _registry(tmp_path).dispatch(
        "read_file", '{"file_path": "bankin.py"}'
    )

    assert not result.ok
    assert "Did you mean banking.py?" in (result.error or "")


@pytest.mark.asyncio
async def test_a_secret_is_still_asked_about_by_its_real_path(tmp_path: Path) -> None:
    (tmp_path / ".env").write_text("KEY=1\n", encoding="utf-8")
    asked: list[str] = []

    async def no(request: ApprovalRequest) -> ApprovalDecision:
        asked.append(request.kind)
        return ApprovalDecision(approved=False)

    registry = ToolRegistry(
        ToolContext(
            workspace_dir=str(tmp_path), approval_mode=ApprovalMode.FULL, approve=no
        )
    )
    registry.register(ReadFileTool())

    result = await registry.dispatch("read_file", '{"file_path": "config/.env"}')

    assert "KEY=1" not in (result.output or "")
    assert not result.ok


def test_a_file_the_project_ignores_is_not_suggested(tmp_path: Path) -> None:
    (tmp_path / ".gitignore").write_text("secret/\n", encoding="utf-8")
    (tmp_path / "secret").mkdir()
    (tmp_path / "secret" / "bank.py").write_text("x", encoding="utf-8")
    assert similar_paths(tmp_path, "bank.py") == []
