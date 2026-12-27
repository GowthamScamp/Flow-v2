"""Hash-checked exact-string and line-hunk workspace editing."""

from __future__ import annotations

import asyncio
from pathlib import Path
from typing import Any, ClassVar

from ...sandbox.jail import JailError, resolve_in_jail
from ...sandbox.protected import read_refusal_reason, write_rule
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
from .edits import NOT_QUOTED, apply_edits
from .gate import gate_write
from .match import Found, locate, region_after, several_places
from .workspace_files import (
    cannot_replace,
    not_found_message,
    not_utf8,
    the_one_meant,
)

_PROPERTIES: dict[str, object] = {
    "file_path": {"type": "string", "description": "Workspace-relative path."},
    "old_string": {"type": "string", "description": "Text to replace."},
    "new_string": {"type": "string", "description": "Replacement text."},
    "replace_all": {
        "type": "boolean",
        "description": "Replace all exact matches.",
    },
    "start_line": {
        "type": "integer",
        "description": "First 1-based hunk line.",
    },
    "end_line": {
        "type": "integer",
        "description": "Last 1-based hunk line, inclusive.",
    },
    "expected_sha256": {
        "type": "string",
        "description": "Refuse if the file's SHA-256 differs.",
    },
}


#: The window looks for this: an edit's own numbers are not what landed then.
USERS_VERSION = "The user changed this edit before approving it."


class EditFileTool(Tool):
    name = "edit_file"
    description = (
        "Edit a workspace file: replace old_string, or an inclusive start_line to "
        "end_line hunk. Returns the changed lines, so there is no need to read them "
        "again. Use write_file for new files."
    )
    requires_approval = True
    parameters: ClassVar[dict[str, object]] = {
        "type": "object",
        "properties": _PROPERTIES,
        "required": ["file_path", "new_string"],
        "anyOf": [
            {"required": ["old_string"]},
            {"required": ["start_line", "end_line"]},
        ],
    }

    async def execute(self, args: dict[str, Any], ctx: ToolContext) -> ToolResult:
        rel = str(args["file_path"])
        new = str(args.get("new_string", ""))
        replace_all = bool(args.get("replace_all", False))
        try:
            path = resolve_in_jail(ctx.workspace_dir or ".", rel)
            if not path.exists():
                meant = await asyncio.to_thread(
                    the_one_meant, ctx.workspace_dir or ".", rel
                )
                if meant is not None:
                    rel = meant
                    path = resolve_in_jail(ctx.workspace_dir or ".", rel)
        except JailError as exc:
            return ToolResult.failure(str(exc))
        rule = write_rule(path, Path(ctx.workspace_dir or "."))
        if rule is not None and rule.refuse:
            ctx.current_decision = "denied"
            return ToolResult.failure(f"editing {rel} refused: {rule.reason}.")
        if not path.exists() or path.is_dir():
            return ToolResult.failure(
                await asyncio.to_thread(
                    not_found_message,
                    "file",
                    rel,
                    ctx.workspace_dir or ".",
                )
            )
        try:
            snapshot = read_snapshot(path)
        except UnicodeError:
            return ToolResult.failure(not_utf8(rel))
        except OSError as exc:
            return ToolResult.failure(f"could not read file: {exc}")

        expected = str(args.get("expected_sha256") or "").strip() or None
        if expected is not None and expected != snapshot.sha256:
            return ToolResult.failure(
                f"edit conflict for {rel}: expected SHA-256 {expected}, "
                f"current is {snapshot.sha256}. Re-read the file first."
            )
        # An edit made from a view of the file that has since changed is an
        # edit to code the agent has not seen (B-122).
        if expected is None:
            stale = ctx.stale_view(path, snapshot.sha256, rel)
            if stale:
                return ToolResult.failure(stale)

        content = snapshot.content
        # Being allowed to change a file is not being allowed to read it: what is
        # quoted below goes to the model, and read_file asks before it does (B-313).
        unseen = read_refusal_reason(path, Path(ctx.workspace_dir or ".")) is not None
        #: Where the new text went, to show it: (start, length) for each change.
        #: None for replace_all.
        changed: list[tuple[int, int]] | None
        if "edits" in args:
            if "old_string" in args or "start_line" in args:
                return ToolResult.failure(
                    "use either edits or old_string, not both (nor a line hunk)."
                )
            edits = args["edits"]
            applied = await asyncio.to_thread(
                apply_edits,
                content,
                edits if isinstance(edits, list) else [],
                exact=ctx.exact_edits_only,
                quote=not unseen,
            )
            if isinstance(applied, str):
                return ToolResult.failure(f"{applied} {rel} was not changed.")
            updated = applied.content
            count = len(applied.regions)
            where = f"{count} edit{'' if count == 1 else 's'}"
            if applied.fuzzy:
                where += f", {applied.fuzzy} matched inexactly,"
            changed = applied.regions
        elif "old_string" in args:
            old = str(args["old_string"])
            if old == new:
                return ToolResult.failure(
                    "old_string and new_string are identical — nothing to change."
                )
            if not old:
                return ToolResult.failure("old_string must not be empty.")
            count = content.count(old)
            if count == 0 and (replace_all or ctx.exact_edits_only):
                return ToolResult.failure(
                    f"old_string not found in {rel}. It must match the current "
                    f"content exactly."
                )
            if count == 0:
                outcome = await asyncio.to_thread(locate, content, old, new)
                if not isinstance(outcome, Found):
                    hint = NOT_QUOTED if unseen else outcome.hint
                    return ToolResult.failure(f"old_string not found in {rel}. {hint}")
                updated = (
                    content[: outcome.start]
                    + outcome.replacement
                    + content[outcome.end :]
                )
                where = f"1 occurrence, matched {outcome.how},"
                changed = [(outcome.start, len(outcome.replacement))]
            else:
                if count > 1 and not replace_all:
                    return ToolResult.failure(
                        f"old_string is not unique in {rel}. "
                        f"{several_places(content, old)} Add lines around it to tell "
                        "them apart, or set replace_all to true."
                    )
                updated = (
                    content.replace(old, new)
                    if replace_all
                    else content.replace(old, new, 1)
                )
                where = f"{count} occurrences" if replace_all else "1 occurrence"
                changed = None if replace_all else [(content.index(old), len(new))]
        else:
            try:
                start = int(args["start_line"])
                end = int(args["end_line"])
            except (KeyError, TypeError, ValueError):
                return ToolResult.failure(
                    "provide old_string, or valid integer "
                    "start_line and end_line values."
                )
            lines = _numbered_lines(content)
            if start < 1 or end < start or end > len(lines):
                return ToolResult.failure(
                    f"invalid line hunk {start}-{end}; {rel} has {len(lines)} lines."
                )
            before = "".join(lines[: start - 1])
            if new and not new.endswith(("\n", "\r")) and lines[end - 1].endswith("\n"):
                # Whole lines were asked for, so the last of the new ones ends
                # too. Left as given, it ran on into the line after the hunk.
                new += "\n"
            updated = before + new + "".join(lines[end:])
            where = f"lines {start}-{end}"
            changed = [(len(before), len(new))]

        updated = keep_byte_order_mark(content, updated)
        # Off the event loop: comparing two large files can take seconds.
        diff = await asyncio.to_thread(unified_diff, rel, content, updated)
        gate = await gate_write(
            ctx,
            summary=f"edit {rel}",
            detail=diff,
            proposed_content=updated,
            original_content=snapshot.content,
            protected_reason=rule.reason if rule is not None else None,
        )
        if isinstance(gate, ToolResult):
            return gate
        theirs = ""
        if isinstance(gate, str):
            # The person's own version: what the agent asked for no longer locates it.
            updated = keep_byte_order_mark(content, gate)
            changed = None
            if updated == content:
                return ToolResult.failure(
                    f"the user kept none of this change: {rel} is as it was. Go on "
                    "without it, or ask what they want instead."
                )
            # Said, or the agent goes on as if every edit it asked for were there.
            theirs = await asyncio.to_thread(unified_diff, rel, content, updated)

        if ctx.before_change is not None:
            await ctx.before_change(rel)
        try:
            new_hash = atomic_write_text(
                path,
                updated,
                expected_exists=True,
                expected_sha256=snapshot.sha256,
                jail_root=ctx.workspace_dir or ".",
            )
        except JailError as exc:
            return ToolResult.failure(str(exc))
        except WriteConflictError as exc:
            return ToolResult.failure(
                f"edit conflict for {rel}: {exc}. Re-read the file and "
                f"prepare a new diff."
            )
        except PermissionError:
            return ToolResult.failure(cannot_replace(rel))
        except OSError as exc:
            return ToolResult.failure(f"could not write file: {exc}")
        ctx.saw(path, new_hash)
        checkpoint_error = await record_file_checkpoint(
            ctx,
            path=rel,
            before=snapshot,
            after_content=updated,
            after_sha256=new_hash,
        )
        suffix = f" Warning: {checkpoint_error}." if checkpoint_error else ""
        region = (
            "\nThose lines now read:\n"
            + "\n\n".join(
                region_after(updated, start, length) for start, length in changed
            )
            if changed and not unseen
            else ""
        )
        summary = f"Edited {rel} ({where} replaced, sha256 {new_hash})."
        if theirs and unseen:
            summary = (
                f"Edited {rel} (sha256 {new_hash}). {USERS_VERSION} It may hold "
                "secrets, so what changed is not shown."
            )
        elif theirs:
            summary = (
                f"Edited {rel} (sha256 {new_hash}). {USERS_VERSION} This is what "
                f"changed, and nothing else did:\n{theirs}"
            )
        return ToolResult(
            ok=True,
            output=f"{summary}{suffix}{region}",
            wrote=(file_written(path, rel, new_hash),),
        )


def _numbered_lines(content: str) -> list[str]:
    """The lines as read_file and grep number them: a line ends at its line break
    and nowhere else. ``splitlines`` also ends one at a form feed, so a hunk in a
    file that has any landed on other lines than the ones named."""

    pieces = content.split("\n")
    lines = [f"{piece}\n" for piece in pieces[:-1]]
    return [*lines, pieces[-1]] if pieces[-1] else lines


class MultiEditFileTool(EditFileTool):
    """edit_file that also takes edits[] (HarnessFlags.multi_edit, after Pi)."""

    parameters: ClassVar[dict[str, object]] = {
        "type": "object",
        "properties": {
            **_PROPERTIES,
            "edits": {
                "type": "array",
                "description": "Each matched in the original file.",
                "items": {
                    "type": "object",
                    "properties": {
                        "old_string": {"type": "string"},
                        "new_string": {"type": "string"},
                    },
                    "required": ["old_string", "new_string"],
                },
            },
        },
        "required": ["file_path"],
        "anyOf": [
            {"required": ["old_string", "new_string"]},
            {"required": ["start_line", "end_line", "new_string"]},
            {"required": ["edits"]},
        ],
    }
