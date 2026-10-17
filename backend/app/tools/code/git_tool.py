"""git — inspect the workspace repository, and branch or commit with approval.

Fixed argument lists, never a shell: the model chooses an action and its
parameters, not a command line. ``status``, ``diff``, ``log`` and ``show`` are
reads (``git_read``); ``branch`` with a name and ``commit`` change the
repository (``git_write``) and ask first unless the workspace allows them.
Nothing here reaches a remote — no fetch, pull or push.
"""

from __future__ import annotations

import asyncio
import re
import shutil
import subprocess
from pathlib import Path
from typing import Any, ClassVar

from ...sandbox.jail import JailError, resolve_in_jail
from ...sandbox.process import scrubbed_environment
from ..base import ApprovalMode, ApprovalRequest, Tool, ToolContext, ToolResult

_MAX_OUTPUT_CHARS = 120_000
_TIMEOUT_SECONDS = 30.0
_BRANCH_NAME = re.compile(r"^(?!-)(?!.*\.\.)(?!.*//)[A-Za-z0-9._/-]{1,120}(?<![./])$")


class GitTool(Tool):
    name = "git"
    description = (
        "Inspect or record work in the workspace's git repository. Actions: status, "
        "diff (optionally staged and/or for one path), log, show (a commit), branch "
        "(list, or create and switch to a new one), commit (stage the given paths, "
        "or everything with add_all, then commit with a message). branch and commit "
        "change the repository and may ask the user first. No remote operations."
    )
    parameters: ClassVar[dict[str, object]] = {
        "type": "object",
        "properties": {
            "action": {
                "type": "string",
                "enum": ["status", "diff", "log", "show", "branch", "commit"],
            },
            "path": {"type": "string", "maxLength": 2_000},
            "staged": {"type": "boolean"},
            "limit": {"type": "integer", "minimum": 1, "maximum": 200},
            "revision": {"type": "string", "maxLength": 200},
            "name": {"type": "string", "maxLength": 120},
            "message": {"type": "string", "minLength": 1, "maxLength": 5_000},
            "paths": {
                "type": "array",
                "items": {"type": "string", "maxLength": 2_000},
                "maxItems": 200,
            },
            "add_all": {"type": "boolean"},
        },
        "required": ["action"],
    }

    async def execute(self, args: dict[str, Any], ctx: ToolContext) -> ToolResult:
        git = shutil.which("git")
        if git is None:
            return ToolResult.failure("git is not installed or not on PATH")
        workspace = await asyncio.to_thread(Path(ctx.workspace_dir or ".").resolve)
        action = str(args["action"])

        def run(argv: list[str]) -> subprocess.CompletedProcess[str]:
            return subprocess.run(
                [git, *argv],
                cwd=workspace,
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
                timeout=_TIMEOUT_SECONDS,
                env={
                    **scrubbed_environment(),
                    "GIT_TERMINAL_PROMPT": "0",
                    "GIT_PAGER": "",
                },
                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
                check=False,
            )

        async def git_run(argv: list[str]) -> ToolResult:
            try:
                done = await asyncio.to_thread(run, argv)
            except subprocess.TimeoutExpired:
                return ToolResult.failure(f"git {argv[0]} timed out after 30 seconds")
            except OSError as exc:
                return ToolResult.failure(f"could not run git: {exc}")
            output = (done.stdout or "") + (
                f"\n{done.stderr}" if done.returncode and done.stderr else ""
            )
            output = output.strip() or "(no output)"
            if len(output) > _MAX_OUTPUT_CHARS:
                output = output[:_MAX_OUTPUT_CHARS] + "\n[output truncated]"
            if done.returncode:
                return ToolResult.failure(f"git {argv[0]} failed: {output}")
            return ToolResult.success(output)

        def jailed(raw: str) -> str:
            return (
                resolve_in_jail(workspace, raw).relative_to(workspace).as_posix() or "."
            )

        try:
            if action == "status":
                return await git_run(["status", "--porcelain=v1", "--branch"])
            if action == "diff":
                argv = ["diff", "--no-color", "--no-ext-diff"]
                if args.get("staged"):
                    argv.append("--staged")
                if args.get("path"):
                    argv += ["--", jailed(str(args["path"]))]
                return await git_run(argv)
            if action == "log":
                limit = int(args.get("limit") or 20)
                argv = [
                    "log",
                    "--no-color",
                    f"-n{limit}",
                    "--format=%h %ad %an %s",
                    "--date=short",
                ]
                if args.get("path"):
                    argv += ["--", jailed(str(args["path"]))]
                return await git_run(argv)
            if action == "show":
                revision = str(args.get("revision") or "HEAD")
                if revision.startswith("-") or not re.fullmatch(
                    r"[\w./~^@{}-]{1,200}", revision
                ):
                    return ToolResult.failure(
                        "revision must be a commit, branch or tag name"
                    )
                return await git_run(
                    ["show", "--no-color", "--stat", "--patch", revision]
                )
            if action == "branch":
                name = args.get("name")
                if not name:
                    return await git_run(["branch", "--list", "--no-color"])
                if not _BRANCH_NAME.fullmatch(str(name)):
                    return ToolResult.failure(f"invalid branch name: {name}")
                refused = await _gate_git_write(
                    ctx, f"Create and switch to branch {name}", f"git switch -c {name}"
                )
                if refused is not None:
                    return refused
                return await git_run(["switch", "-c", str(name)])
            if action == "commit":
                message = str(args.get("message") or "").strip()
                if not message:
                    return ToolResult.failure("commit needs a message")
                paths = [jailed(str(item)) for item in args.get("paths") or []]
                if not paths and not args.get("add_all"):
                    return ToolResult.failure(
                        "commit needs paths to stage, or add_all: true"
                    )
                staged = "everything" if args.get("add_all") else ", ".join(paths)
                refused = await _gate_git_write(
                    ctx,
                    f"Commit {staged}",
                    f"git add {'-A' if args.get('add_all') else ' '.join(paths)}\n"
                    f"git commit -m {message!r}",
                )
                if refused is not None:
                    return refused
                added = await git_run(
                    ["add", "-A"] if args.get("add_all") else ["add", "--", *paths]
                )
                if not added.ok:
                    return added
                return await git_run(["commit", "-m", message])
        except JailError as exc:
            return ToolResult.failure(str(exc))
        return ToolResult.failure(f"unknown git action: {action}")


async def _gate_git_write(
    ctx: ToolContext, summary: str, detail: str
) -> ToolResult | None:
    decision = ctx.permission("git_write")
    if decision == "deny" or (
        decision is None and ctx.approval_mode == ApprovalMode.READ_ONLY
    ):
        ctx.current_decision = "denied"
        return ToolResult.failure(
            f"refused: changing the repository is not allowed here ({summary})"
        )
    if decision == "allow" or (
        decision is None and ctx.approval_mode == ApprovalMode.FULL
    ):
        return None
    answer = await ctx.approve(
        ApprovalRequest(
            kind="git_write",
            summary=summary,
            detail=detail,
            tool_call_id=ctx.current_tool_call_id,
        )
    )
    if not answer.approved:
        return ToolResult.failure(f"not approved by the user: {summary}")
    return None
