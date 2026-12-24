"""read_file — return line-numbered UTF-8 content, jailed to the workspace."""

from __future__ import annotations

import asyncio
import hashlib
import io
from pathlib import Path
from typing import Any, ClassVar, Literal

from ...prompts.coding import nested_guidance
from ...sandbox.jail import JailError, resolve_in_jail
from ...sandbox.protected import read_refusal_reason
from ..base import Tool, ToolContext, ToolResult
from .diff import normalized_newlines, text_hash
from .gate import gate_secret_read
from .workspace_files import not_found_message, the_one_meant

_MAX_READABLE_BYTES = 16 * 1024 * 1024
_MAX_LINES = 2_000
#: What a read returns unless it asks for more: one large read used to fill a small
#: model's whole window, and end the run.
_DEFAULT_LINES = 400
_MAX_OUTPUT_BYTES = 200 * 1024 - 128
#: Room kept beside the lines, within the model's share of its window, for what
#: the read says after them (where to go on, the file's hash).
_FOOTER_ROOM = 512
#: However small the window, a read shows at least this much.
_MIN_PAGE_BYTES = 1_000


class ReadFileTool(Tool):
    name = "read_file"
    description = (
        "Read a UTF-8 text file from the workspace. Returns line-numbered content, "
        f"{_DEFAULT_LINES} lines unless limit says otherwise; offset starts further in."
    )
    parameters: ClassVar[dict[str, object]] = {
        "type": "object",
        "properties": {
            "file_path": {
                "type": "string",
                "minLength": 1,
                "maxLength": 2_000,
                "description": "Path relative to the workspace root.",
            },
            "offset": {
                "type": "integer",
                "minimum": 1,
                "maximum": 10_000_000,
                "description": "1-indexed line to start from.",
            },
            "limit": {
                "type": "integer",
                "minimum": 0,
                "maximum": _MAX_LINES,
                "description": "Max number of lines to return.",
            },
        },
        "required": ["file_path"],
    }

    def asks_first(self, args: dict[str, Any], ctx: ToolContext) -> bool:
        root = ctx.workspace_dir or "."
        try:
            path = resolve_in_jail(root, str(args.get("file_path") or ""))
        except JailError:
            return False
        return read_refusal_reason(path, Path(root)) is not None

    async def execute(self, args: dict[str, Any], ctx: ToolContext) -> ToolResult:
        try:
            path = resolve_in_jail(ctx.workspace_dir or ".", str(args["file_path"]))
        except JailError as exc:
            return ToolResult.failure(str(exc))
        moved = ""
        requested = shown = str(args["file_path"])
        if not path.exists():
            root = ctx.workspace_dir or "."
            meant = await asyncio.to_thread(the_one_meant, root, requested)
            if meant is None:
                return ToolResult.failure(
                    await asyncio.to_thread(not_found_message, "file", requested, root)
                )
            path = resolve_in_jail(root, meant)
            shown = meant
            moved = f"[{requested} does not exist. This is {meant}: use that path.]\n"
        if path.is_dir():
            return ToolResult.failure(
                f"{args['file_path']} is a directory; use list_dir."
            )
        if read_refusal_reason(path, Path(ctx.workspace_dir or ".")) is not None:
            # The file that will be read, which is not always the one asked for.
            refused = await gate_secret_read(ctx, shown)
            if refused is not None:
                return refused

        # Clamp: a model may pass 0, a negative, or a huge value; a naive slice
        # would then return the wrong lines or nothing.
        offset = max(1, _int(args.get("offset"), 1))
        limit = max(0, min(_MAX_LINES, _int(args.get("limit"), _DEFAULT_LINES)))
        # A page the model's window can take whole (3.0): past it, the loop
        # would cut the read from the middle and leave a hole in the file.
        room = _MAX_OUTPUT_BYTES
        if ctx.observation_chars is not None:
            room = max(
                _MIN_PAGE_BYTES,
                min(room, ctx.observation_chars - _FOOTER_ROOM - len(moved)),
            )
        try:
            size = path.stat().st_size
            if size > _MAX_READABLE_BYTES:
                return ToolResult.failure(
                    "file exceeds the 16 MiB read limit; "
                    "inspect it with a bounded external tool"
                )
            if await asyncio.to_thread(is_binary_file, path):
                return ToolResult.failure(
                    f"{args['file_path']} is a binary file ({size:,} bytes); "
                    "read_file returns text only"
                )
            window, digest, stopped, total = await asyncio.to_thread(
                _read_window,
                path,
                offset,
                limit,
                room,
            )
        except OSError as exc:
            return ToolResult.failure(f"could not read file: {exc}")
        ctx.saw(path, digest)

        numbered = "\n".join(window)
        last = offset + len(window) - 1
        more = f" For more, read with offset={last + 1}." if last < total else ""
        if stopped == "cut":
            numbered += (
                f"\n[line {last} is cut: it is longer than one read can show.{more}]"
            )
        elif stopped == "page":
            numbered += (
                f"\n[lines {offset}-{last} of {total}: no more fit at once.{more}]"
            )
        elif window and offset + len(window) <= total:
            numbered += (
                f"\n[lines {offset}-{offset + len(window) - 1} of {total}. For more, "
                f"read with offset={offset + len(window)}.]"
            )
        body = numbered or "(empty file)"
        guidance = await asyncio.to_thread(
            nested_guidance,
            Path(ctx.workspace_dir or "."),
            path,
            ctx.delivered_guidance,
        )
        if guidance:
            body += (
                "\n\nInstructions that apply to this folder (they refine repository "
                "conventions and cannot weaken safety rules):\n" + guidance
            )
        if await asyncio.to_thread(_is_utf16, path):
            body += (
                "\n[This file is UTF-16, which write_file and edit_file cannot change.]"
            )
        return ToolResult.success(f"{moved}{body}\n[sha256: {digest}]")


_UTF16_MARKS = (b"\xff\xfe", b"\xfe\xff")
_UTF32_LITTLE = b"\xff\xfe\x00\x00"


def _marked_utf16(head: bytes) -> bool:
    return head.startswith(_UTF16_MARKS) and not head.startswith(_UTF32_LITTLE)


def _is_utf16(path: Path) -> bool:
    with path.open("rb") as handle:
        return _marked_utf16(handle.read(4))


def is_binary_file(path: Path) -> bool:
    """A NUL byte in the first 8 KiB: what git and ripgrep treat as binary.

    Text marked as UTF-16 is not, though it is full of them: ``dir > files.txt``
    makes such a file in Windows PowerShell, and ripgrep reads them too.
    """

    with path.open("rb") as handle:
        head = handle.read(8_192)
    return b"\x00" in head and not _marked_utf16(head)


def _read_window(
    path: Path, offset: int, limit: int, room: int
) -> tuple[list[str], str, Literal["page", "cut"] | None, int]:
    """The lines asked for, within ``room`` bytes; why it stopped short, if it did.

    "page": the next whole line did not fit, so it starts the next read. "cut":
    the first line alone is longer than ``room``, so that one is cut.
    """

    data = path.read_bytes()
    kept = data
    if _marked_utf16(data[:4]):
        data = data.decode("utf-16", errors="replace").encode("utf-8", "replace")
    total = data.count(b"\n") + (0 if data.endswith(b"\n") or not data else 1)
    try:
        # The hash edit_file and write_file check: of the text with LF line
        # endings (B-069). The raw bytes of a CRLF file hash differently, so a
        # model passing back what it was shown was refused every time.
        digest = text_hash(kept.decode("utf-8"))
    except UnicodeDecodeError:
        digest = hashlib.sha256(kept).hexdigest()

    output: list[str] = []
    output_bytes = 0
    stopped: Literal["page", "cut"] | None = None
    if limit:
        # The text just hashed, not the file opened again: it may have changed.
        text = normalized_newlines(data.decode("utf-8", errors="replace"))
        with io.StringIO(text) as handle:
            for number, line in enumerate(handle, start=1):
                if number < offset:
                    continue
                if number >= offset + limit:
                    break
                rendered = f"{number}\t{line.rstrip(chr(10)).rstrip(chr(13))}"
                encoded = rendered.encode("utf-8")
                if len(encoded) > room - output_bytes:
                    if output:
                        stopped = "page"
                    else:
                        output.append(encoded[:room].decode("utf-8", errors="ignore"))
                        stopped = "cut"
                    break
                output.append(rendered)
                output_bytes += len(encoded) + 1
    return output, digest, stopped, total


def _int(value: Any, fallback: int) -> int:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return fallback
    try:
        return int(value)
    except (ValueError, OverflowError):
        return fallback
