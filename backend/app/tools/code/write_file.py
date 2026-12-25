"""Create or atomically overwrite a workspace file after review."""

from __future__ import annotations

import asyncio
from pathlib import Path
from typing import Any, ClassVar

from ...sandbox.jail import JailError, resolve_in_jail
from ...sandbox.protected import is_secret_path, write_rule
from ..base import Tool, ToolContext, ToolResult
from .diff import (
    WriteConflictError,
    atomic_write_text,
    file_written,
    keep_byte_order_mark,
    read_snapshot,
    record_file_checkpoint,
    unified_diff,
)
from .gate import gate_write
from .secret_reads import forget_secret_files
from .workspace_files import cannot_replace, not_utf8


class WriteFileTool(Tool):
    name = "write_file"
    description = (
        "Create or overwrite a workspace file. Use edit_file for partial edits."
    )
    requires_approval = True
    parameters: ClassVar[dict[str, object]] = {
        "type": "object",
        "properties": {
            "file_path": {"type": "string", "description": "Workspace-relative path."},
            "content": {"type": "string", "description": "Full file content."},
            "expected_sha256": {
                "type": "string",
                "description": "Refuse if the file's SHA-256 differs.",
            },
        },
        "required": ["file_path", "content"],
    }

    async def execute(self, args: dict[str, Any], ctx: ToolContext) -> ToolResult:
        rel = str(args["file_path"])
        content = str(args["content"])
        try:
            path = resolve_in_jail(ctx.workspace_dir or ".", rel)
            rule = write_rule(path, Path(ctx.workspace_dir or "."))
            if rule is not None and rule.refuse:
                ctx.current_decision = "denied"
                return ToolResult.failure(f"writing {rel} refused: {rule.reason}.")
            snapshot = read_snapshot(path)
        except JailError as exc:
            return ToolResult.failure(str(exc))
        except UnicodeError:
            return ToolResult.failure(not_utf8(rel))
        except OSError as exc:
            return ToolResult.failure(f"could not read existing file: {exc}")

        expected = str(args.get("expected_sha256") or "").strip() or None
        if expected is not None and expected != snapshot.sha256:
            return ToolResult.failure(
                f"write conflict for {rel}: expected SHA-256 {expected}, "
                f"current is {snapshot.sha256 or 'missing'}. Re-read the file first."
            )
        # Overwriting replaces everything, so it must be from what the file
        # holds now (B-122). A whole-file write from memory, or from a read the
        # user has since edited past, silently lost their work.
        if snapshot.exists and expected is None:
            if str(path) not in ctx.file_reads:
                return ToolResult.failure(
                    f"{rel} already exists and has not been read in this "
                    "conversation. Read it with read_file first, then write it -- "
                    "or use edit_file to change only part of it."
                )
            stale = ctx.stale_view(path, snapshot.sha256, rel)
            if stale:
                return ToolResult.failure(stale)

        content = keep_byte_order_mark(snapshot.content, content)
        # Off the event loop: comparing two large files can take seconds.
        diff = await asyncio.to_thread(unified_diff, rel, snapshot.content, content)
        gate = await gate_write(
            ctx,
            summary=f"write {rel}",
            detail=diff or content[:400],
            proposed_content=content,
            original_content=snapshot.content if snapshot.exists else "",
            protected_reason=rule.reason if rule is not None else None,
        )
        if isinstance(gate, ToolResult):
            return gate
        if isinstance(gate, str):
            content = keep_byte_order_mark(snapshot.content, gate)

        if ctx.before_change is not None:
            await ctx.before_change(rel)
        try:
            new_hash = atomic_write_text(
                path,
                content,
                expected_exists=snapshot.exists,
                expected_sha256=snapshot.sha256,
                jail_root=ctx.workspace_dir or ".",
            )
        except JailError as exc:
            return ToolResult.failure(str(exc))
        except WriteConflictError as exc:
            return ToolResult.failure(
                f"write conflict for {rel}: {exc}. Re-read the file and "
                f"prepare a new diff."
            )
        except PermissionError:
            return ToolResult.failure(cannot_replace(rel))
        except OSError as exc:
            return ToolResult.failure(f"could not write file: {exc}")

        ctx.saw(path, new_hash)
        if is_secret_path(path.as_posix()):
            forget_secret_files(ctx.workspace_dir)
        verb = "Overwrote" if snapshot.exists else "Created"
        lines = content.count("\n") + (
            1 if content and not content.endswith("\n") else 0
        )
        checkpoint_error = await record_file_checkpoint(
            ctx,
            path=rel,
            before=snapshot,
            after_content=content,
            after_sha256=new_hash,
        )
        suffix = f" Warning: {checkpoint_error}." if checkpoint_error else ""
        return ToolResult(
            ok=True,
            output=f"{verb} {rel} ({lines} lines, sha256 {new_hash}).{suffix}",
            wrote=(file_written(path, rel, new_hash),),
        )
