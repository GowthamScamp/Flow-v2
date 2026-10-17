"""Phase 5 code tools: confinement, guidance, glob/grep, git, aliases."""

from __future__ import annotations

import os
import shutil
import subprocess
from pathlib import Path

import pytest

from app.prompts.coding import coding_system_prompt, nested_guidance
from app.sandbox.jail import JailError, ensure_still_in_jail, resolve_in_jail
from app.tools.base import (
    ApprovalDecision,
    ApprovalMode,
    ApprovalRequest,
    ToolContext,
)
from app.tools.code.all import coding_tools
from app.tools.code.git_tool import GitTool
from app.tools.code.glob_files import GlobTool
from app.tools.code.read_file import ReadFileTool
from app.tools.code.search_code import SearchCodeTool
from app.tools.code.workspace_files import iter_workspace_files, ripgrep_binary
from app.tools.plan import PlanTool
from app.tools.registry import ToolRegistry
from tests.links import directory_link

WINDOWS = os.name == "nt"


# -- confinement ---------------------------------------------------------------


@pytest.mark.skipif(not WINDOWS, reason="Windows path rules")
@pytest.mark.parametrize(
    "requested",
    ["notes.txt:hidden", "CON", "sub/nul.txt", "COM1.log", "D:/elsewhere.txt"],
)
def test_windows_escape_hatches_are_refused(tmp_path: Path, requested: str) -> None:
    with pytest.raises(JailError):
        resolve_in_jail(tmp_path, requested)


@pytest.mark.skipif(not WINDOWS, reason="case-insensitive filesystem")
def test_case_differences_stay_inside_the_jail(tmp_path: Path) -> None:
    (tmp_path / "Src").mkdir()
    resolved = resolve_in_jail(str(tmp_path).upper(), "src/app.py")
    assert resolved.name == "app.py"


@pytest.mark.skipif(not WINDOWS, reason="NTFS junctions")
def test_a_junction_out_of_the_workspace_is_refused(tmp_path: Path) -> None:
    workspace = tmp_path / "ws"
    outside = tmp_path / "outside"
    workspace.mkdir()
    outside.mkdir()
    made = subprocess.run(
        ["cmd", "/c", "mklink", "/J", str(workspace / "link"), str(outside)],
        capture_output=True,
        check=False,
    )
    if made.returncode != 0:
        pytest.skip("could not create a junction")
    with pytest.raises(JailError):
        resolve_in_jail(workspace, "link/secret.txt")


def test_a_path_that_moved_outside_after_resolution_is_caught(tmp_path: Path) -> None:
    workspace = tmp_path / "ws"
    workspace.mkdir()
    target = resolve_in_jail(workspace, "file.txt")
    ensure_still_in_jail(workspace, target)
    with pytest.raises(JailError):
        ensure_still_in_jail(workspace, tmp_path / "elsewhere" / "file.txt")


def test_an_absolute_path_inside_the_workspace_resolves(tmp_path: Path) -> None:
    # B-071. Test output and tracebacks hand the model absolute paths, and
    # every drive path was refused as "on another drive", even one inside the
    # workspace on the same drive.
    (tmp_path / "src").mkdir()
    (tmp_path / "src" / "a.py").write_text("x = 1\n", encoding="utf-8")

    resolved = resolve_in_jail(tmp_path, str(tmp_path / "src" / "a.py"))

    assert resolved == (tmp_path / "src" / "a.py").resolve()


def test_a_rooted_path_still_means_the_workspace_root(tmp_path: Path) -> None:
    resolved = resolve_in_jail(tmp_path, "/src/a.py")
    assert resolved == (tmp_path / "src" / "a.py").resolve()


@pytest.mark.skipif(not WINDOWS, reason="Windows drive paths")
def test_an_absolute_path_outside_the_workspace_is_refused(tmp_path: Path) -> None:
    workspace = tmp_path / "ws"
    workspace.mkdir()
    with pytest.raises(JailError, match="outside the workspace"):
        resolve_in_jail(workspace, str(tmp_path / "elsewhere.txt"))
    with pytest.raises(JailError):
        resolve_in_jail(workspace, str(workspace / "notes.txt") + ":hidden")


def test_spaces_and_long_names_resolve(tmp_path: Path) -> None:
    folder = "a folder with spaces/" + "n" * 120
    resolved = resolve_in_jail(tmp_path, f"{folder}/file name.txt")
    assert resolved.name == "file name.txt"


async def test_file_listings_do_not_follow_a_link_out_of_the_workspace(
    tmp_path: Path,
) -> None:
    # B-068. os.walk walks into a Windows junction even with followlinks=False,
    # so glob listed files that live outside the workspace.
    workspace = tmp_path / "ws"
    workspace.mkdir()
    (workspace / "app.py").write_text("x = 1\n", encoding="utf-8")
    outside = tmp_path / "outside"
    outside.mkdir()
    (outside / "secret.py").write_text("token = 'x'\n", encoding="utf-8")
    directory_link(outside, workspace / "link")

    walked = [
        path.relative_to(workspace).as_posix()
        for path in iter_workspace_files(workspace, workspace)
    ]
    listed = await GlobTool().execute(
        {"pattern": "**/*.py"}, ToolContext(workspace_dir=str(workspace))
    )

    assert walked == ["app.py"]
    assert listed.output == "app.py"


# -- guidance ----------------------------------------------------------------------


def test_nested_instructions_arrive_once_nearest_first(tmp_path: Path) -> None:
    (tmp_path / "AGENTS.md").write_text("root rules", encoding="utf-8")
    pkg = tmp_path / "pkg" / "sub"
    pkg.mkdir(parents=True)
    (tmp_path / "pkg" / "AGENTS.md").write_text("package rules", encoding="utf-8")
    (pkg / "CLAUDE.md").write_text("sub rules", encoding="utf-8")
    delivered: set[str] = set()

    first = nested_guidance(tmp_path, pkg / "mod.py", delivered)
    assert first.index("sub rules") < first.index("package rules")
    assert "root rules" not in first  # already in the system prompt
    assert nested_guidance(tmp_path, pkg / "other.py", delivered) == ""


def test_root_guidance_is_capped(tmp_path: Path) -> None:
    (tmp_path / "AGENTS.md").write_text("x" * 50_000, encoding="utf-8")
    prompt = coding_system_prompt(tmp_path)
    assert prompt.count("x") < 17_000


async def test_reading_a_file_brings_its_folder_instructions(tmp_path: Path) -> None:
    folder = tmp_path / "service"
    folder.mkdir()
    (folder / "AGENTS.md").write_text("use structured logging", encoding="utf-8")
    (folder / "main.py").write_text("print('hi')\n", encoding="utf-8")
    ctx = ToolContext(workspace_dir=str(tmp_path))

    first = await ReadFileTool().execute({"file_path": "service/main.py"}, ctx)
    second = await ReadFileTool().execute({"file_path": "service/main.py"}, ctx)
    assert "use structured logging" in first.output
    assert "use structured logging" not in second.output


async def test_binary_files_are_not_returned_as_text(tmp_path: Path) -> None:
    (tmp_path / "image.bin").write_bytes(b"\x89PNG\x00\x00binary")
    result = await ReadFileTool().execute(
        {"file_path": "image.bin"}, ToolContext(workspace_dir=str(tmp_path))
    )
    assert not result.ok and "binary" in result.error


# -- glob / grep ---------------------------------------------------------------------


def _tree(root: Path) -> None:
    (root / ".gitignore").write_text("build-output/\n*.log\n", encoding="utf-8")
    (root / "src").mkdir()
    (root / "src" / "app.py").write_text("TARGET = 1\n", encoding="utf-8")
    (root / "src" / ".gitignore").write_text("generated.py\n", encoding="utf-8")
    (root / "src" / "generated.py").write_text("TARGET = 2\n", encoding="utf-8")
    (root / "build-output").mkdir()
    (root / "build-output" / "x.py").write_text("TARGET = 3\n", encoding="utf-8")
    (root / "debug.log").write_text("TARGET\n", encoding="utf-8")
    (root / "node_modules").mkdir()
    (root / "node_modules" / "dep.py").write_text("TARGET\n", encoding="utf-8")
    (root / "blob.bin").write_bytes(b"TARGET\x00\x00")


def test_the_python_walk_honours_nested_gitignore_files(tmp_path: Path) -> None:
    _tree(tmp_path)
    found = {
        path.relative_to(tmp_path).as_posix()
        for path in iter_workspace_files(tmp_path, tmp_path)
    }
    assert "src/app.py" in found
    assert not {"src/generated.py", "build-output/x.py", "debug.log"} & found
    assert not any(item.startswith("node_modules") for item in found)


async def test_glob_lists_matching_files(tmp_path: Path) -> None:
    _tree(tmp_path)
    result = await GlobTool().execute(
        {"pattern": "**/*.py"}, ToolContext(workspace_dir=str(tmp_path))
    )
    assert result.ok and result.output.strip() == "src/app.py"


async def test_grep_fallback_skips_ignored_and_binary_files(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    import app.tools.code.search_code as module

    monkeypatch.setattr(module, "ripgrep_binary", lambda: None)
    _tree(tmp_path)
    result = await SearchCodeTool().execute(
        {"pattern": "TARGET"}, ToolContext(workspace_dir=str(tmp_path))
    )
    assert result.ok
    assert result.output.strip() == "src/app.py:1:TARGET = 1"


needs_ripgrep = pytest.mark.skipif(
    ripgrep_binary() is None, reason="ripgrep is not installed"
)


@needs_ripgrep
async def test_grep_through_ripgrep_answers_exactly_like_the_fallback(
    tmp_path: Path,
) -> None:
    # B-070. ripgrep was given the absolute workspace path, so it printed
    # absolute paths -- the user's profile folder went to the model, and
    # read_file refused the paths -- and outside a git repository it ignored
    # .gitignore and searched node_modules.
    _tree(tmp_path)
    ctx = ToolContext(workspace_dir=str(tmp_path))

    everywhere = await SearchCodeTool().execute({"pattern": "TARGET"}, ctx)
    in_folder = await SearchCodeTool().execute(
        {"pattern": "TARGET", "path": "src"}, ctx
    )

    assert everywhere.ok and in_folder.ok
    assert everywhere.output.strip() == "src/app.py:1:TARGET = 1"
    assert in_folder.output.strip() == "src/app.py:1:TARGET = 1"


async def test_former_tool_names_still_dispatch(tmp_path: Path) -> None:
    (tmp_path / "a.py").write_text("needle\n", encoding="utf-8")
    registry = ToolRegistry(ToolContext(workspace_dir=str(tmp_path)))
    for tool in coding_tools():
        registry.register(tool)
    registry.register(PlanTool())
    names = [schema["name"] for schema in registry.schemas()]
    assert "grep" in names and "search_code" not in names and "todo" not in names

    result = await registry.dispatch("search_code", '{"pattern": "needle"}')
    assert result.ok and "a.py:1:needle" in result.output
    assert registry.get("todo") is registry.get("plan")


# -- git -------------------------------------------------------------------------------


@pytest.fixture
def repo(tmp_path: Path) -> Path:
    if shutil.which("git") is None:
        pytest.skip("git is not installed")
    for argv in (
        ["init", "-q", "-b", "main"],
        ["config", "user.email", "test@example.invalid"],
        ["config", "user.name", "Test"],
    ):
        subprocess.run(["git", *argv], cwd=tmp_path, check=True)
    (tmp_path / "a.txt").write_text("one\n", encoding="utf-8")
    return tmp_path


async def test_git_reads_without_asking(repo: Path) -> None:
    asked: list[ApprovalRequest] = []

    async def approve(request: ApprovalRequest) -> ApprovalDecision:
        asked.append(request)
        return ApprovalDecision(approved=True)

    ctx = ToolContext(workspace_dir=str(repo), approve=approve)
    status = await GitTool().execute({"action": "status"}, ctx)
    assert status.ok and "a.txt" in status.output
    assert asked == []


async def test_git_commit_asks_and_is_refused_without_approval(repo: Path) -> None:
    async def deny(_request: ApprovalRequest) -> ApprovalDecision:
        return ApprovalDecision(approved=False)

    ctx = ToolContext(workspace_dir=str(repo), approve=deny)
    refused = await GitTool().execute(
        {"action": "commit", "message": "first", "add_all": True}, ctx
    )
    assert not refused.ok and "not approved" in refused.error


async def test_git_commit_and_branch_after_approval(repo: Path) -> None:
    async def allow(_request: ApprovalRequest) -> ApprovalDecision:
        return ApprovalDecision(approved=True)

    ctx = ToolContext(workspace_dir=str(repo), approve=allow)
    committed = await GitTool().execute(
        {"action": "commit", "message": "first", "paths": ["a.txt"]}, ctx
    )
    assert committed.ok, committed.error
    branched = await GitTool().execute({"action": "branch", "name": "feature/x"}, ctx)
    assert branched.ok, branched.error
    log = await GitTool().execute({"action": "log"}, ctx)
    assert "first" in log.output


async def test_git_refuses_option_shaped_input(repo: Path) -> None:
    ctx = ToolContext(workspace_dir=str(repo))
    bad_branch = await GitTool().execute({"action": "branch", "name": "--force"}, ctx)
    bad_revision = await GitTool().execute(
        {"action": "show", "revision": "--output=x"}, ctx
    )
    outside = await GitTool().execute({"action": "diff", "path": "../../etc"}, ctx)
    assert not bad_branch.ok and not bad_revision.ok and not outside.ok


async def test_git_is_read_only_in_plan_mode(repo: Path) -> None:
    ctx = ToolContext(workspace_dir=str(repo), approval_mode=ApprovalMode.READ_ONLY)
    refused = await GitTool().execute(
        {"action": "commit", "message": "x", "add_all": True}, ctx
    )
    assert not refused.ok and "not allowed" in refused.error
