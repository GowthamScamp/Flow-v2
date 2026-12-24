"""Diff rendering and optimistic, atomic file replacement helpers."""

from __future__ import annotations

import asyncio
import contextlib
import difflib
import hashlib
import logging
import os
import stat
import tempfile
import time
import uuid
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING

from ...sandbox.jail import ensure_still_in_jail

if TYPE_CHECKING:
    from ..base import FileWritten, ToolContext

_MAX_DIFF_LINES = 400
_BYTE_ORDER_MARK = "\ufeff"


def _new_file_mode() -> int:
    mask = os.umask(0o022)
    os.umask(mask)
    return 0o666 & ~mask


#: What a new file may be, as the user's own programs make them. Read once, at
#: import: asking for the mask changes it for a moment.
_NEW_FILE_MODE = _new_file_mode()


class WriteConflictError(Exception):
    """The target changed after the proposed diff was calculated."""


@dataclass(frozen=True)
class FileSnapshot:
    exists: bool
    #: The text with its line endings normalised to LF, as tools and diffs see it.
    content: str
    sha256: str | None
    #: The line ending the file is written with on disk.
    newline: str = "\n"


def content_hash(content: str) -> str:
    return hashlib.sha256(content.encode("utf-8")).hexdigest()


def file_written(path: Path, rel: str, sha256: str) -> FileWritten:
    """What a write tool reports it left in ``path`` (B-207): one key per file,
    however its path was spelled."""

    from ..base import FileWritten

    return FileWritten(key=os.path.normcase(str(path)), path=rel, sha256=sha256)


def normalized_newlines(text: str) -> str:
    """``text`` with every line ending as LF: the form all file hashes cover."""

    return text.replace("\r\n", "\n").replace("\r", "\n")


def text_hash(raw: str) -> str:
    """The hash the file tools report and check, whatever the line endings."""

    return content_hash(normalized_newlines(raw))


def keep_byte_order_mark(before: str, after: str) -> str:
    """``after`` with the byte order mark ``before`` starts with.

    The mark is invisible to the model, so it writes the file back without one,
    and Windows PowerShell then reads every accented letter in it wrongly.
    """

    if (
        after
        and before.startswith(_BYTE_ORDER_MARK)
        and not after.startswith(_BYTE_ORDER_MARK)
    ):
        return _BYTE_ORDER_MARK + after
    return after


def settle_mode(temporary: Path, target: Path) -> None:
    """Give a temporary file the permissions the file it becomes should have.

    ``mkstemp`` makes one only its owner can read, which is right for a temporary
    file and wrong for a project's.
    """

    with contextlib.suppress(OSError):
        mode = (
            stat.S_IMODE(target.stat().st_mode) if target.exists() else _NEW_FILE_MODE
        )
        os.chmod(temporary, mode)


def discard_temporary(temporary: Path) -> None:
    """Remove a temporary file that was not needed, a read-only one too: Windows
    refuses to delete one until it can be written."""

    try:
        temporary.unlink(missing_ok=True)
    except PermissionError:
        with contextlib.suppress(OSError):
            os.chmod(temporary, stat.S_IREAD | stat.S_IWRITE)
            temporary.unlink(missing_ok=True)
    except OSError:
        logging.getLogger(__name__).debug("Could not remove %s", temporary.name)


#: How long to wait before trying again to replace a file something has open.
_HELD_WAITS = (0.05, 0.1, 0.2)


def replace_checked(
    temporary: Path, target: Path, still_right: Callable[[], None]
) -> None:
    """Put ``temporary`` in the place of ``target``, if ``still_right`` agrees.

    Windows refuses while any program has the file open, and a virus scanner or an
    indexer opens a new one for an instant. So it is tried a few times, asking
    ``still_right`` (which raises) before each: the program may have been saving.
    """

    for wait in (*_HELD_WAITS, None):
        try:
            still_right()
            os.replace(temporary, target)
            return
        except PermissionError:
            if wait is None or (target.exists() and not os.access(target, os.W_OK)):
                raise
            time.sleep(wait)


def _line_ending(raw: str) -> str:
    """CRLF when most of the file's line breaks are CRLF, otherwise LF."""

    crlf = raw.count("\r\n")
    return "\r\n" if crlf and crlf * 2 >= raw.count("\n") else "\n"


def read_snapshot(path: Path) -> FileSnapshot:
    if not path.exists():
        return FileSnapshot(exists=False, content="", sha256=None)
    if path.is_dir():
        raise OSError("target is a directory")
    raw = path.read_bytes().decode("utf-8")
    content = normalized_newlines(raw)
    return FileSnapshot(
        exists=True,
        content=content,
        sha256=content_hash(content),
        newline=_line_ending(raw),
    )


def atomic_write_text(
    path: Path,
    content: str,
    *,
    expected_exists: bool,
    expected_sha256: str | None,
    jail_root: str | os.PathLike[str] | None = None,
) -> str:
    """Atomically replace ``path`` iff it still matches the reviewed snapshot.

    An existing file keeps its own line endings (B-069): ``content`` arrives
    with LF endings, as every tool and the editor see a file, and writing it
    as given turned one changed line of a CRLF file into a change to every
    line. A new file is written exactly as given. Returns the hash of the
    written text in the form ``read_snapshot`` reports.

    With ``jail_root``, the path is re-confirmed inside the workspace just
    before the rename, closing the window between resolving it and writing.
    """
    current = read_snapshot(path)
    if current.exists != expected_exists or current.sha256 != expected_sha256:
        raise WriteConflictError("file changed after the edit was prepared")
    data = (
        normalized_newlines(content).replace("\n", current.newline)
        if current.exists
        else content
    )

    path.parent.mkdir(parents=True, exist_ok=True)
    fd, temp_name = tempfile.mkstemp(prefix=f".{path.name}.flow-", dir=path.parent)
    temp_path = Path(temp_name)
    try:
        with os.fdopen(fd, "w", encoding="utf-8", newline="") as handle:
            handle.write(data)
            handle.flush()
            os.fsync(handle.fileno())
        settle_mode(temp_path, path)

        def still_right() -> None:
            # Re-check immediately before replace. This catches changes made while
            # an approval dialog was open and prevents stale diffs from landing.
            now = read_snapshot(path)
            if now.exists != expected_exists or now.sha256 != expected_sha256:
                raise WriteConflictError("file changed after the edit was prepared")
            if jail_root is not None:
                ensure_still_in_jail(jail_root, path)

        replace_checked(temp_path, path, still_right)
        return text_hash(content)
    finally:
        discard_temporary(temp_path)


def atomic_delete_text(path: Path, *, expected_sha256: str) -> None:
    """Remove a text file without ever deleting an unverified replacement.

    The target is first renamed to a unique sibling. We hash the object that was
    actually moved, closing the read-then-unlink race. On a mismatch, the moved
    file is restored when possible or retained under the recovery name.
    """

    current = read_snapshot(path)
    if not current.exists or current.sha256 != expected_sha256:
        raise WriteConflictError("file changed after the delete was prepared")

    # STORAGE ANCHOR (small one). Unlike the temp prefix above, a recovery file
    # outlives the process: it is what a user is told to look for after a failed
    # delete. Renaming the prefix would leave any file written by an earlier
    # build unfindable by the name the docs give, so it keeps the legacy name.
    recovery = path.with_name(f".{path.name}.code-chat-recovery-{uuid.uuid4().hex}")
    os.replace(path, recovery)
    try:
        moved = read_snapshot(recovery)
        if not moved.exists or moved.sha256 != expected_sha256:
            # Hard-linking refuses an existing destination on every supported
            # platform, so it cannot overwrite a new file created concurrently.
            try:
                os.link(recovery, path)
                recovery.unlink()
            except OSError:
                logging.getLogger(__name__).debug(
                    "Handled failure in atomic_delete_text", exc_info=True
                )
            raise WriteConflictError(
                "file changed during delete; conflicting content was preserved "
                f"as {recovery.name}"
            )
        recovery.unlink()
    except Exception:
        if recovery.exists() and not path.exists():
            try:
                os.link(recovery, path)
                recovery.unlink()
            except OSError:
                logging.getLogger(__name__).debug(
                    "Handled failure in atomic_delete_text", exc_info=True
                )
        raise


def unified_diff(path: str, before: str, after: str) -> str:
    if before == after:
        return ""
    lines = list(
        difflib.unified_diff(
            before.splitlines(keepends=False),
            after.splitlines(keepends=False),
            fromfile=f"a/{path}",
            tofile=f"b/{path}",
            lineterm="",
        )
    )
    if len(lines) > _MAX_DIFF_LINES:
        kept = lines[:_MAX_DIFF_LINES]
        kept.append(f"... (diff truncated, {len(lines) - _MAX_DIFF_LINES} more lines)")
        lines = kept
    return "\n".join(lines)


async def record_file_checkpoint(
    ctx: ToolContext,
    *,
    path: str,
    before: FileSnapshot,
    after_content: str,
    after_sha256: str,
) -> str | None:
    """Best-effort checkpoint reporting after a successful atomic mutation."""

    record = ctx.record_file_change
    if record is None:
        return None
    tool_call_id = ctx.current_tool_call_id

    async def keep() -> None:
        await record(
            {
                "tool_call_id": tool_call_id,
                "path": path,
                "before_exists": before.exists,
                "before_content": before.content,
                "before_sha256": before.sha256,
                "after_content": after_content,
                "after_sha256": after_sha256,
                "diff": await asyncio.to_thread(
                    unified_diff, path, before.content, after_content
                ),
            }
        )

    try:
        checkpoint_task = asyncio.ensure_future(keep())
        try:
            await asyncio.shield(checkpoint_task)
        except asyncio.CancelledError:
            # Once a file has landed, cancellation must not interrupt its
            # accountability record. Finish the small durable write, then
            # propagate cancellation to the agent loop.
            try:
                await checkpoint_task
            finally:
                raise
        return None
    except Exception:
        # The file has already landed atomically. A persistence fault should be
        # visible to the model/user, but must not turn the successful write into
        # a retry that could duplicate or overwrite work.
        return "checkpoint could not be persisted"
