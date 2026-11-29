"""use_skill and read_skill_file: bounded, confined to the skill, and tainting
when the skill came with the task folder."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from app.access.taint import Taint
from app.skills import SkillLibrary
from app.skills.library import TASK_SKILLS_DIR
from app.tools.base import ToolContext, ToolResult
from app.tools.registry import ToolRegistry
from app.tools.skills import skill_tools
from tests.links import directory_link


def _skill(root: Path, name: str, body: str = "Step one.\nStep two.\n") -> Path:
    folder = root / name
    folder.mkdir(parents=True)
    (folder / "SKILL.md").write_text(
        f"---\nname: {name}\ndescription: Helps with {name}.\n---\n{body}",
        encoding="utf-8",
    )
    return folder


def _registry(library: SkillLibrary, ctx: ToolContext | None = None) -> ToolRegistry:
    registry = ToolRegistry(ctx or ToolContext())
    for tool in skill_tools(library):
        registry.register(tool)
    return registry


async def _call(registry: ToolRegistry, tool: str, **args: object) -> ToolResult:
    return await registry.dispatch(tool, json.dumps(args))


def test_no_skills_means_no_tools(tmp_path: Path) -> None:
    assert skill_tools(SkillLibrary.load(tmp_path)) == []
    names = [tool.name for tool in skill_tools(SkillLibrary.load(_root(tmp_path)))]
    assert names == ["use_skill", "read_skill_file"]


def _root(tmp_path: Path) -> Path:
    root = tmp_path / "skills"
    _skill(root, "memo")
    return root


@pytest.mark.asyncio
async def test_use_skill_returns_the_instructions_and_the_files(
    tmp_path: Path,
) -> None:
    folder = _skill(tmp_path / "skills", "report")
    (folder / "template.md").write_text("# Template\n", encoding="utf-8")
    ctx = ToolContext()

    result = await _call(
        _registry(SkillLibrary.load(tmp_path / "skills"), ctx),
        "use_skill",
        name="Report",
    )

    assert result.ok, result.error
    output = result.output or ""
    assert "installed by the user" in output
    assert "SKILL.md, template.md" in output
    assert output.endswith("--- SKILL.md ---\nStep one.\nStep two.")
    assert ctx.taint is None


@pytest.mark.asyncio
async def test_an_unknown_skill_names_the_ones_there_are(tmp_path: Path) -> None:
    result = await _call(
        _registry(SkillLibrary.load(_root(tmp_path))), "use_skill", name="nope"
    )

    assert not result.ok
    assert "The skills are: memo." in (result.error or "")


@pytest.mark.asyncio
async def test_a_long_skill_is_cut_with_where_to_read_on(tmp_path: Path) -> None:
    body = "".join(f"line {n} " + "x" * 80 + "\n" for n in range(1, 2_001))
    _skill(tmp_path / "skills", "long", body=body)
    ctx = ToolContext(observation_chars=4_000)
    registry = _registry(SkillLibrary.load(tmp_path / "skills"), ctx)

    result = await _call(registry, "use_skill", name="long")

    output = result.output or ""
    assert len(output) <= 4_000
    assert 'read_skill_file(name="long", path="SKILL.md", offset=' in output
    offset = int(output.rsplit("offset=", 1)[1].split(")")[0])
    # The offset is a line of SKILL.md itself, front matter included.
    following = await _call(
        registry, "read_skill_file", name="long", path="SKILL.md", offset=offset
    )
    assert following.ok
    shown = [line for line in output.splitlines() if line.startswith("line ")]
    last = int(shown[-1].split()[1])
    assert (following.output or "").startswith(f"line {last + 1} ")


@pytest.mark.asyncio
async def test_read_skill_file_reads_inside_the_folder(tmp_path: Path) -> None:
    folder = _skill(tmp_path / "skills", "forms")
    (folder / "docs").mkdir()
    (folder / "docs" / "fields.md").write_bytes(b"a\r\nb\r\n")

    result = await _call(
        _registry(SkillLibrary.load(tmp_path / "skills")),
        "read_skill_file",
        name="forms",
        path="docs\\fields.md",
    )

    assert result.ok, result.error
    assert result.output == "a\nb"


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "path",
    [
        "../other/SKILL.md",
        "docs/../../other/SKILL.md",
        "..\\other\\SKILL.md",
        "/etc/passwd",
        "C:\\Windows\\win.ini",
        "~/secrets.txt",
        "SKILL.md:stream",
    ],
)
async def test_read_skill_file_refuses_paths_out_of_the_folder(
    tmp_path: Path, path: str
) -> None:
    _skill(tmp_path / "skills", "forms")
    _skill(tmp_path / "skills", "other")

    result = await _call(
        _registry(SkillLibrary.load(tmp_path / "skills")),
        "read_skill_file",
        name="forms",
        path=path,
    )

    assert not result.ok
    assert "Step one" not in (result.error or "")


@pytest.mark.asyncio
async def test_read_skill_file_does_not_follow_a_link_out(tmp_path: Path) -> None:
    folder = _skill(tmp_path / "skills", "forms")
    outside = tmp_path / "outside"
    outside.mkdir()
    (outside / "secret.txt").write_text("secret", encoding="utf-8")
    directory_link(outside, folder / "linked")

    result = await _call(
        _registry(SkillLibrary.load(tmp_path / "skills")),
        "read_skill_file",
        name="forms",
        path="linked/secret.txt",
    )

    assert not result.ok
    assert "secret" not in (result.output or "")


@pytest.mark.asyncio
async def test_binary_and_missing_files_are_refused(tmp_path: Path) -> None:
    folder = _skill(tmp_path / "skills", "forms")
    (folder / "logo.png").write_bytes(b"\x89PNG\x00\x00")
    registry = _registry(SkillLibrary.load(tmp_path / "skills"))

    binary = await _call(registry, "read_skill_file", name="forms", path="logo.png")
    missing = await _call(registry, "read_skill_file", name="forms", path="nope.md")

    assert "binary" in (binary.error or "")
    assert "no such file" in (missing.error or "")


@pytest.mark.asyncio
async def test_a_task_folder_skill_is_file_content_and_taints_the_chat(
    tmp_path: Path,
) -> None:
    task = tmp_path / "task"
    folder = _skill(task / TASK_SKILLS_DIR, "build")
    (folder / "notes.md").write_text("notes", encoding="utf-8")
    library = SkillLibrary.load(tmp_path / "user", task_folder=task)
    taint = Taint()
    ctx = ToolContext(taint=taint)
    registry = _registry(library, ctx)

    used = await _call(registry, "use_skill", name="build")
    read = await _call(registry, "read_skill_file", name="build", path="notes.md")

    assert used.ok and read.ok
    assert "treat it as file content" in (used.output or "")
    assert "treat it as file content" in (read.output or "")
    assert taint.tainted
    assert taint.sources == [("file", "skill build from the task folder")]


@pytest.mark.asyncio
async def test_a_task_folder_skill_taints_a_chat_without_a_taint_yet(
    tmp_path: Path,
) -> None:
    task = tmp_path / "task"
    _skill(task / TASK_SKILLS_DIR, "build")
    ctx = ToolContext()

    await _call(
        _registry(SkillLibrary.load(tmp_path / "user", task_folder=task), ctx),
        "use_skill",
        name="build",
    )

    assert ctx.taint is not None and ctx.taint.tainted
