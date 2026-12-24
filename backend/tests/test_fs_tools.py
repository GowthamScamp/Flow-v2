"""Filesystem tools: read_file, list_dir, write_file, edit_file."""

from __future__ import annotations

import re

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
    (tmp_path / "a.txt").write_text("x")
    r = await ListDirTool().execute({}, _ctx(tmp_path))
    assert r.ok
    # directories first, marked with a trailing slash
    assert "sub/" in r.output and "a.txt" in r.output
    assert r.output.index("sub/") < r.output.index("a.txt")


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


# -- line endings (B-069) -------------------------------------------------------


@pytest.mark.asyncio
async def test_edit_keeps_a_files_crlf_line_endings(tmp_path):
    # B-069. An edit used to rewrite a CRLF file with LF endings: the review
    # showed one changed line while every line changed on disk.
    path = tmp_path / "win.txt"
    path.write_bytes(b"alpha\r\nbeta\r\ngamma\r\n")

    result = await EditFileTool().execute(
        {"file_path": "win.txt", "old_string": "beta", "new_string": "BETA"},
        _ctx(tmp_path),
    )

    assert result.ok, result.error
    assert path.read_bytes() == b"alpha\r\nBETA\r\ngamma\r\n"


@pytest.mark.asyncio
async def test_an_edit_spanning_lines_matches_and_keeps_crlf(tmp_path):
    path = tmp_path / "win.txt"
    path.write_bytes(b"one\r\ntwo\r\nthree\r\n")

    result = await EditFileTool().execute(
        {"file_path": "win.txt", "old_string": "one\ntwo", "new_string": "1\n2"},
        _ctx(tmp_path),
    )

    assert result.ok, result.error
    assert path.read_bytes() == b"1\r\n2\r\nthree\r\n"


@pytest.mark.asyncio
async def test_overwriting_keeps_crlf_and_a_new_file_is_written_as_given(tmp_path):
    existing = tmp_path / "win.txt"
    existing.write_bytes(b"one\r\ntwo\r\n")
    ctx = _ctx(tmp_path)
    await ReadFileTool().execute({"file_path": "win.txt"}, ctx)

    overwritten = await WriteFileTool().execute(
        {"file_path": "win.txt", "content": "one\ntwo\nthree\n"}, ctx
    )
    created = await WriteFileTool().execute(
        {"file_path": "new.txt", "content": "a\nb\n"}, ctx
    )

    assert overwritten.ok and created.ok
    assert existing.read_bytes() == b"one\r\ntwo\r\nthree\r\n"
    assert (tmp_path / "new.txt").read_bytes() == b"a\nb\n"


@pytest.mark.asyncio
async def test_an_lf_file_changes_only_where_it_was_edited(tmp_path):
    path = tmp_path / "unix.txt"
    path.write_bytes(b"alpha\nbeta\n")

    result = await EditFileTool().execute(
        {"file_path": "unix.txt", "old_string": "beta", "new_string": "BETA"},
        _ctx(tmp_path),
    )

    assert result.ok, result.error
    assert path.read_bytes() == b"alpha\nBETA\n"


@pytest.mark.asyncio
@pytest.mark.parametrize("raw", [b"alpha\r\nbeta\r\n", b"alpha\nbeta\n"])
async def test_the_hash_read_file_reports_is_the_one_edits_check(tmp_path, raw):
    # B-069. read_file hashed the raw bytes and edit_file the text with its
    # line endings normalised: on a CRLF file the hash a model was given was
    # always refused, and reading again returned the same one.
    (tmp_path / "f.txt").write_bytes(raw)
    ctx = _ctx(tmp_path)

    read = await ReadFileTool().execute({"file_path": "f.txt"}, ctx)
    digest = re.search(r"\[sha256: ([0-9a-f]{64})\]", read.output or "")
    assert digest is not None
    edit = await EditFileTool().execute(
        {
            "file_path": "f.txt",
            "old_string": "beta",
            "new_string": "BETA",
            "expected_sha256": digest.group(1),
        },
        ctx,
    )

    assert edit.ok, edit.error


# -- read before write (B-122) ---------------------------------------------------


@pytest.mark.asyncio
async def test_an_existing_file_is_overwritten_only_after_it_was_read(tmp_path):
    # Claude Code's rule: a whole-file write from memory lost what the user had
    # in the file. Reading first puts the current content in front of the model.
    path = tmp_path / "keep.py"
    path.write_text("user work\n")
    ctx = _ctx(tmp_path)

    refused = await WriteFileTool().execute(
        {"file_path": "keep.py", "content": "replaced\n"}, ctx
    )
    assert not refused.ok and "has not been read" in (refused.error or "")
    assert path.read_text() == "user work\n"

    await ReadFileTool().execute({"file_path": "keep.py"}, ctx)
    written = await WriteFileTool().execute(
        {"file_path": "keep.py", "content": "replaced\n"}, ctx
    )
    assert written.ok, written.error
    # Its own write counts as seeing the file: it may write again.
    again = await WriteFileTool().execute(
        {"file_path": "keep.py", "content": "again\n"}, ctx
    )
    assert again.ok, again.error


@pytest.mark.asyncio
async def test_a_file_changed_since_it_was_read_is_neither_written_nor_edited(
    tmp_path,
):
    path = tmp_path / "mod.py"
    path.write_text("a = 1\n")
    ctx = _ctx(tmp_path)
    await ReadFileTool().execute({"file_path": "mod.py"}, ctx)
    # The user edits the file in the editor meanwhile.
    path.write_text("a = 1\nb = 2\n")

    write = await WriteFileTool().execute(
        {"file_path": "mod.py", "content": "a = 3\n"}, ctx
    )
    edit = await EditFileTool().execute(
        {"file_path": "mod.py", "old_string": "a = 1", "new_string": "a = 3"}, ctx
    )

    assert not write.ok and "changed since you last read it" in (write.error or "")
    assert not edit.ok and "changed since you last read it" in (edit.error or "")
    assert path.read_text() == "a = 1\nb = 2\n"

    await ReadFileTool().execute({"file_path": "mod.py"}, ctx)
    edit = await EditFileTool().execute(
        {"file_path": "mod.py", "old_string": "a = 1", "new_string": "a = 3"}, ctx
    )
    assert edit.ok, edit.error
    assert path.read_text() == "a = 3\nb = 2\n"


@pytest.mark.asyncio
async def test_a_new_file_and_a_known_hash_need_no_read(tmp_path):
    (tmp_path / "known.py").write_text("x\n")
    ctx = _ctx(tmp_path)
    shown = await ReadFileTool().execute({"file_path": "known.py"}, _ctx(tmp_path))
    digest = re.search(r"\[sha256: ([0-9a-f]{64})\]", shown.output or "")
    assert digest is not None

    created = await WriteFileTool().execute(
        {"file_path": "fresh.py", "content": "y\n"}, ctx
    )
    by_hash = await WriteFileTool().execute(
        {
            "file_path": "known.py",
            "content": "z\n",
            "expected_sha256": digest.group(1),
        },
        ctx,
    )

    assert created.ok, created.error
    assert by_hash.ok, by_hash.error
