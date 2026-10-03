"""Filesystem tools: read_file, list_dir, write_file, edit_file."""

from __future__ import annotations

import pytest

from app.tools.base import ApprovalMode, ToolContext
from app.tools.code.edit_file import EditFileTool
from app.tools.code.list_dir import ListDirTool
from app.tools.code.read_file import ReadFileTool
from app.tools.code.write_file import WriteFileTool


def _ctx(tmp_path, mode=ApprovalMode.AUTO):
    return ToolContext(workspace_dir=str(tmp_path), approval_mode=mode)


@pytest.mark.asyncio
async def test_write_then_read(tmp_path):
    ctx = _ctx(tmp_path)
    w = await WriteFileTool().execute(
        {"file_path": "a.txt", "content": "line1\nline2"}, ctx
    )
    assert w.ok and (tmp_path / "a.txt").read_text() == "line1\nline2"

    r = await ReadFileTool().execute({"file_path": "a.txt"}, ctx)
    assert r.ok
    assert "1\tline1" in r.output and "2\tline2" in r.output


@pytest.mark.asyncio
async def test_read_missing_file(tmp_path):
    r = await ReadFileTool().execute({"file_path": "nope.txt"}, _ctx(tmp_path))
    assert not r.ok and "not found" in r.error


@pytest.mark.asyncio
async def test_read_clamps_bad_offset(tmp_path):
    (tmp_path / "f.txt").write_text("a\nb\nc")
    # offset 0 must not become slice(-1); it clamps to line 1.
    r = await ReadFileTool().execute(
        {"file_path": "f.txt", "offset": 0}, _ctx(tmp_path)
    )
    assert r.ok and r.output.startswith("1\ta")


@pytest.mark.asyncio
async def test_read_rejects_oversized_files_without_loading_them(tmp_path):
    path = tmp_path / "huge.log"
    with path.open("wb") as handle:
        handle.truncate(16 * 1024 * 1024 + 1)

    result = await ReadFileTool().execute({"file_path": "huge.log"}, _ctx(tmp_path))

    assert not result.ok
    assert "16 MiB" in result.error


@pytest.mark.asyncio
async def test_list_dir(tmp_path):
    (tmp_path / "sub").mkdir()
    (tmp_path / "z.txt").write_text("x")
    r = await ListDirTool().execute({}, _ctx(tmp_path))
    assert r.ok
    # directories first, marked with a trailing slash
    assert "sub/" in r.output and "z.txt" in r.output


@pytest.mark.asyncio
async def test_write_refused_in_read_only(tmp_path):
    ctx = _ctx(tmp_path, ApprovalMode.READ_ONLY)
    r = await WriteFileTool().execute({"file_path": "a.txt", "content": "x"}, ctx)
    assert not r.ok and "read-only" in r.error
    assert not (tmp_path / "a.txt").exists()


@pytest.mark.asyncio
async def test_write_refuses_escape(tmp_path):
    ctx = _ctx(tmp_path)
    r = await WriteFileTool().execute(
        {"file_path": "../escape.txt", "content": "x"}, ctx
    )
    assert not r.ok and "outside the workspace" in r.error


@pytest.mark.asyncio
async def test_edit_exact_string(tmp_path):
    (tmp_path / "c.py").write_text("x = 1\ny = 2\n")
    ctx = _ctx(tmp_path)
    r = await EditFileTool().execute(
        {"file_path": "c.py", "old_string": "y = 2", "new_string": "y = 3"}, ctx
    )
    assert r.ok
    assert (tmp_path / "c.py").read_text() == "x = 1\ny = 3\n"


@pytest.mark.asyncio
async def test_edit_missing_string(tmp_path):
    (tmp_path / "c.py").write_text("x = 1\n")
    r = await EditFileTool().execute(
        {"file_path": "c.py", "old_string": "nope", "new_string": "y"}, _ctx(tmp_path)
    )
    assert not r.ok and "not found" in r.error


@pytest.mark.asyncio
async def test_edit_ambiguous_requires_unique(tmp_path):
    (tmp_path / "c.py").write_text("a\na\n")
    r = await EditFileTool().execute(
        {"file_path": "c.py", "old_string": "a", "new_string": "b"}, _ctx(tmp_path)
    )
    assert not r.ok and "unique" in r.error
    # replace_all makes it explicit
    r2 = await EditFileTool().execute(
        {
            "file_path": "c.py",
            "old_string": "a",
            "new_string": "b",
            "replace_all": True,
        },
        _ctx(tmp_path),
    )
    assert r2.ok and (tmp_path / "c.py").read_text() == "b\nb\n"
