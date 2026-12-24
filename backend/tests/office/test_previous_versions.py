"""A document Flow writes over is copied first: it is the user's only one."""

from __future__ import annotations

import os
import time
from pathlib import Path

import pytest

from app import config as config_module
from app.tools.office import previous
from app.tools.office import tools as office
from app.tools.office.tools import OfficeEditTool, OfficeWriteTool

from .helpers import context, make_docx


@pytest.fixture
def kept(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """Where the copies go, in a data folder of this test's own."""

    data = tmp_path / "data"
    monkeypatch.setattr(
        config_module,
        "config",
        config_module.config.model_copy(update={"data_dir": data}),
    )
    return data / "previous-versions"


def _copies(kept: Path) -> list[Path]:
    return sorted(kept.glob("*/*"))


@pytest.mark.parametrize("tool", ["edit", "write"])
async def test_the_version_before_is_kept_and_named(
    tmp_path: Path, kept: Path, tool: str
) -> None:
    folder = tmp_path / "docs"
    folder.mkdir()
    file = make_docx(folder / "plan.docx")
    before = file.read_bytes()
    ctx, _ = context(folder, "edit")

    if tool == "edit":
        args = {"path": str(file), "find": "We ship", "replace": "We send"}
        result = await OfficeEditTool().execute(args, ctx)
    else:
        args = {"path": str(file), "content": "# New", "replace": True}
        result = await OfficeWriteTool().execute(args, ctx)

    assert result.ok, result.error
    assert file.read_bytes() != before
    [copy] = _copies(kept)
    assert copy.read_bytes() == before
    assert copy.name.startswith("plan (") and copy.suffix == ".docx"
    assert str(copy) in result.output


async def test_a_new_file_has_no_version_before(tmp_path: Path, kept: Path) -> None:
    ctx, _ = context(tmp_path, "edit")
    result = await OfficeWriteTool().execute(
        {"path": str(tmp_path / "new.docx"), "content": "# New"}, ctx
    )
    assert result.ok, result.error
    assert "version before" not in result.output
    assert _copies(kept) == []


async def test_without_a_copy_the_document_is_left_alone(
    tmp_path: Path, kept: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    file = make_docx(tmp_path / "plan.docx")
    before = file.read_bytes()

    def full(path: Path) -> tuple[Path, str]:
        raise OSError(28, "No space left on device")

    monkeypatch.setattr(office, "keep_previous", full)
    ctx, _ = context(tmp_path, "edit")
    result = await OfficeEditTool().execute(
        {"path": str(file), "find": "We ship", "replace": "We send"}, ctx
    )

    assert not result.ok
    assert "was not changed" in (result.error or "")
    assert "No space left" in (result.error or "")
    assert file.read_bytes() == before


async def test_a_file_saved_meanwhile_is_not_written_over(
    tmp_path: Path, kept: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    file = make_docx(tmp_path / "plan.docx")
    real = previous.keep_previous

    def saved_in_word(path: Path) -> tuple[Path, str]:
        path.write_bytes(b"saved by the user a moment ago")
        return real(path)

    monkeypatch.setattr(office, "keep_previous", saved_in_word)
    ctx, _ = context(tmp_path, "edit")
    result = await OfficeEditTool().execute(
        {"path": str(file), "find": "We ship", "replace": "We send"}, ctx
    )

    assert not result.ok and "changed while Flow was writing" in (result.error or "")
    assert file.read_bytes() == b"saved by the user a moment ago"
    assert _copies(kept) == []


@pytest.mark.parametrize("error", [PermissionError("open in Word"), OSError("disk")])
async def test_a_save_that_fails_leaves_no_copy(
    tmp_path: Path, kept: Path, monkeypatch: pytest.MonkeyPatch, error: OSError
) -> None:
    """Tries with a file open in Word used up the space real versions need."""

    file = make_docx(tmp_path / "plan.docx")
    before = file.read_bytes()

    def refuse(*args: object, **options: object) -> str:
        raise error

    monkeypatch.setattr(office, "atomic_write_bytes", refuse)
    ctx, _ = context(tmp_path, "edit")
    result = await OfficeEditTool().execute(
        {"path": str(file), "find": "We ship", "replace": "We send"}, ctx
    )

    assert not result.ok and "could not be written" in (result.error or "")
    assert file.read_bytes() == before
    assert _copies(kept) == []


def test_old_copies_go_by_age_then_by_size_and_the_newest_stays(
    tmp_path: Path, kept: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    source = tmp_path / "a.docx"
    source.write_bytes(b"x" * 100)
    days = 86_400
    made = []
    for age in (31, 20, 10):
        copy, _ = previous.keep_previous(source)
        stamp = time.time() - age * days
        os.utime(copy, (stamp, stamp))
        made.append(copy)

    monkeypatch.setattr(previous, "MAX_BYTES", 250)
    newest, _ = previous.keep_previous(source)

    assert _copies(kept) == sorted([made[2], newest])
    monkeypatch.setattr(previous, "MAX_BYTES", 10)
    last, _ = previous.keep_previous(source)
    assert _copies(kept) == [last]
