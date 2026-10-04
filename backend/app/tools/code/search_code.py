"""
search_code — find a regex across the workspace. Uses ripgrep (``rg``) when it's
on PATH for speed, and falls back to a pure-Python walk otherwise, so the tool
works on a bare machine. Read-only: no approval needed.
"""

from __future__ import annotations

import asyncio
import re
import shutil
import subprocess
import threading
from collections.abc import Iterator
from pathlib import Path
from typing import Any, ClassVar

from ...logging_security import reported_failure
from ...sandbox.jail import JailError, resolve_in_jail
from ...sandbox.process import scrubbed_environment
from ..base import Tool, ToolContext, ToolResult

_MAX_MATCHES = 200
_MAX_PATTERN_CHARS = 500
_MAX_SEARCH_FILE_BYTES = 2 * 1024 * 1024
_MAX_MATCH_LINE_CHARS = 4_000
# "graphify-out" holds the machine-generated code graph this workspace builds
# for the agent. Both REST tree walkers already skip it; without it here the
# agent greps its own index and spends the match budget on graph internals.
_SKIP_DIRS = {
    ".git",
    "node_modules",
    ".venv",
    "__pycache__",
    "dist",
    "build",
    ".pytest_cache",
    "graphify-out",
}


class SearchCodeTool(Tool):
    name = "search_code"
    description = (
        "Search the workspace for a regular expression and return matching lines "
        "with their file and line number. Read-only."
    )
    parameters: ClassVar[dict[str, object]] = {
        "type": "object",
        "properties": {
            "pattern": {
                "type": "string",
                "minLength": 1,
                "maxLength": _MAX_PATTERN_CHARS,
                "description": "Regular expression to search for.",
            },
            "path": {
                "type": "string",
                "maxLength": 2_000,
                "description": "Subdirectory to limit the search to (optional).",
            },
            "glob": {
                "type": "string",
                "maxLength": 500,
                "description": (
                    "Only search files matching this glob, e.g. '*.py' (optional)."
                ),
            },
        },
        "required": ["pattern"],
    }

    async def execute(self, args: dict[str, Any], ctx: ToolContext) -> ToolResult:
        pattern = str(args["pattern"])
        if not pattern or len(pattern) > _MAX_PATTERN_CHARS:
            return ToolResult.failure("search pattern must contain 1 to 500 characters")
        root_rel = str(args.get("path") or ".")
        glob = args.get("glob")
        if glob is not None and len(str(glob)) > 500:
            return ToolResult.failure("search glob exceeds 500 characters")

        def locate() -> tuple[Path, Path | None]:
            # Jail resolution and the existence check both touch the disk, so
            # they run off the event loop with the search itself.
            found = resolve_in_jail(ctx.workspace_dir or ".", root_rel)
            if not found.exists():
                return found, None
            return found, Path(ctx.workspace_dir or ".").resolve()

        try:
            root, workspace = await asyncio.to_thread(locate)
        except JailError as exc:
            return ToolResult.failure(str(exc))
        if workspace is None:
            return ToolResult.failure(f"path not found: {root_rel}")

        if shutil.which("rg"):
            out = await asyncio.to_thread(_ripgrep, pattern, root, glob)
            if out is not None:
                return out

        return await asyncio.to_thread(_python_search, pattern, root, workspace, glob)


def _ripgrep(pattern: str, root: Path, glob: Any) -> ToolResult | None:
    cmd = [
        "rg",
        "--line-number",
        "--no-heading",
        "--color",
        "never",
        "--max-columns",
        str(_MAX_MATCH_LINE_CHARS),
        "--max-columns-preview",
        "-e",
        pattern,
    ]
    if glob:
        cmd += ["--glob", str(glob)]
    cmd.append(str(root))
    try:
        proc = subprocess.Popen(
            cmd,
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
            text=True,
            encoding="utf-8",
            errors="replace",
            env=scrubbed_environment(),
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
        timed_out = threading.Event()

        def kill_for_timeout() -> None:
            timed_out.set()
            if proc.poll() is None:
                proc.kill()

        timer = threading.Timer(20.0, kill_for_timeout)
        timer.daemon = True
        timer.start()
        assert proc.stdout is not None
        lines: list[str] = []
        try:
            for line in proc.stdout:
                lines.append(line.rstrip("\r\n")[:_MAX_MATCH_LINE_CHARS])
                if len(lines) > _MAX_MATCHES:
                    proc.kill()
                    break
            proc.wait(timeout=5)
        finally:
            timer.cancel()
            close_stdout = getattr(proc.stdout, "close", None)
            if callable(close_stdout):
                close_stdout()
    except Exception:
        if "proc" in locals() and proc.poll() is None:
            proc.kill()
            with reported_failure(
                "ripgrep shutdown", expected=(OSError, subprocess.SubprocessError)
            ):
                proc.wait(timeout=5)
        return None  # fall through to the Python search
    if timed_out.is_set():
        return ToolResult.failure("code search timed out after 20 seconds")
    if proc.returncode not in (0, 1):  # 1 == no matches (not an error)
        if len(lines) > _MAX_MATCHES:
            return ToolResult.success(
                "\n".join(lines[:_MAX_MATCHES]) + "\n[truncated at 200 matches]"
            )
        return None
    if not lines:
        return ToolResult.success("(no matches)")
    capped = lines[:_MAX_MATCHES]
    suffix = (
        ""
        if len(lines) <= _MAX_MATCHES
        else f"\n[{len(lines) - _MAX_MATCHES} more matches]"
    )
    return ToolResult.success("\n".join(capped) + suffix)


def _python_search(pattern: str, root: Path, workspace: Path, glob: Any) -> ToolResult:
    if _looks_pathological(pattern):
        return ToolResult.failure(
            "regular expression is too complex for "
            "the fallback search engine; install "
            "ripgrep or simplify it"
        )
    try:
        rx = re.compile(pattern)
    except re.error as exc:
        return ToolResult.failure(f"invalid regular expression: {exc}")

    import fnmatch

    matches: list[str] = []
    targets = [root] if root.is_file() else _walk_files(root)
    for file in targets:
        if glob and not fnmatch.fnmatch(file.name, str(glob)):
            continue
        try:
            resolved = file.resolve(strict=True)
            resolved.relative_to(workspace)
            if resolved.stat().st_size > _MAX_SEARCH_FILE_BYTES:
                continue
            text = resolved.read_text(encoding="utf-8", errors="ignore")
        except (OSError, ValueError):
            continue
        rel = file.relative_to(workspace)
        for i, line in enumerate(text.splitlines(), start=1):
            if rx.search(line):
                matches.append(f"{rel}:{i}:{line[:_MAX_MATCH_LINE_CHARS]}")
                if len(matches) >= _MAX_MATCHES:
                    return ToolResult.success(
                        "\n".join(matches) + "\n[truncated at 200 matches]"
                    )
    return ToolResult.success("\n".join(matches) if matches else "(no matches)")


def _walk_files(root: Path) -> Iterator[Path]:
    for p in root.rglob("*"):
        if p.is_dir():
            continue
        if any(part in _SKIP_DIRS for part in p.parts):
            continue
        yield p


def _looks_pathological(pattern: str) -> bool:
    """Reject nested quantifiers that can cause catastrophic backtracking."""

    return bool(
        re.search(r"\([^)]*(?:\*|\+|\{\d+(?:,\d*)?\})[^)]*\)(?:\*|\+|\{)", pattern)
    )
