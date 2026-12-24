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
from dataclasses import dataclass
from pathlib import Path
from typing import Any, ClassVar

from ...sandbox.git_reading import IGNORE_SUBMODULE_CONTENT, reading_environment
from ...sandbox.jail import JailError, resolve_in_jail
from ...sandbox.job import contain
from ...sandbox.process import (
    end_command,
    scrubbed_environment,
    subprocess_group_options,
)
from ..base import ApprovalMode, ApprovalRequest, Tool, ToolContext, ToolResult

_MAX_OUTPUT_CHARS = 120_000
_TIMEOUT_SECONDS = 30.0
#: A commit runs the project's own hooks, which lint and test: well past 30 s in
#: many projects, and one stopped halfway leaves the repository locked.
_COMMIT_TIMEOUT_SECONDS = 300.0
#: Once git has exited, how long to wait for output still on its way. What it left
#: running in the background (its own clean-up, a hook's server) may hold it open.
_AFTER_EXIT_SECONDS = 1.0
#: Names as they are: quoted and escaped, one with an accent named no file. And no
#: program of the repository's own choosing runs just to look at it.
_SETTINGS = (
    "-c",
    "core.quotePath=false",
    "-c",
    "core.fsmonitor=false",
    "-c",
    "color.status=false",
    "-c",
    "status.relativePaths=true",
)
#: What only looks, and so runs nothing the repository names (git_reading.py).
_READS = frozenset({"status", "diff", "log", "show", "branch", "rev-parse"})
_BRANCH_NAME = re.compile(r"^(?!-)(?!.*\.\.)(?!.*//)[A-Za-z0-9._/-]{1,120}(?<![./])$")


@dataclass(frozen=True)
class _Done:
    returncode: int | None
    stdout: str
    stderr: str
    timed_out: bool = False


async def _run_git(git: str, workspace: Path, argv: list[str], limit: float) -> _Done:
    """Run git, and end it with everything it started: stopping the turn or the
    time limit used to leave a commit's hooks running."""

    env = {
        **scrubbed_environment(),
        "GIT_TERMINAL_PROMPT": "0",
        "GIT_PAGER": "",
        # Looking must not take the lock the user's own git needs.
        "GIT_OPTIONAL_LOCKS": "0",
    }
    if argv[0] in _READS:
        try:
            env = await asyncio.to_thread(reading_environment, git, workspace, env)
        except subprocess.SubprocessError as exc:
            raise OSError(f"its settings could not be read ({exc})") from exc
    options = subprocess_group_options()
    if "creationflags" in options:
        options["creationflags"] |= getattr(subprocess, "CREATE_NO_WINDOW", 0)
    process = await asyncio.create_subprocess_exec(
        git,
        *_SETTINGS,
        *argv,
        cwd=workspace,
        stdin=asyncio.subprocess.DEVNULL,
        stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.PIPE,
        env=env,
        **options,
    )
    job = contain(process.pid)
    kept = (bytearray(), bytearray())

    async def read(reader: asyncio.StreamReader | None, into: bytearray) -> None:
        while reader is not None and (chunk := await reader.read(65_536)):
            # Four bytes is the longest character: enough for the text shown.
            into += chunk[: max(0, _MAX_OUTPUT_CHARS * 4 + 4 - len(into))]

    reading = asyncio.gather(
        read(process.stdout, kept[0]), read(process.stderr, kept[1])
    )
    clock = asyncio.get_running_loop().time
    deadline, timed_out = clock() + limit, False
    after_exit: float | None = None
    try:
        while not reading.done():
            if process.returncode is not None:
                after_exit = after_exit or clock() + _AFTER_EXIT_SECONDS
                if clock() >= after_exit:
                    break
            elif clock() >= deadline:
                timed_out = True
                break
            await asyncio.wait({reading}, timeout=0.1)
        if not timed_out and process.returncode is None:
            await asyncio.wait_for(process.wait(), timeout=_AFTER_EXIT_SECONDS)
    except TimeoutError:
        timed_out = True
    finally:
        reading.cancel()
        await asyncio.gather(reading, return_exceptions=True)
        await end_command(process, job)
    out, err = (bytes(part).decode("utf-8", errors="replace") for part in kept)
    return _Done(process.returncode, out, err, timed_out)


class GitTool(Tool):
    name = "git"
    description = (
        "Inspect or record work in the git repository: status, diff, log, show, branch "
        "(list, or create and switch), commit (the given paths or add_all, with a "
        "message). No remote operations."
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

    def time_limit(self, args: dict[str, Any]) -> float | None:
        return _COMMIT_TIMEOUT_SECONDS if args.get("action") == "commit" else None

    async def execute(self, args: dict[str, Any], ctx: ToolContext) -> ToolResult:
        git = shutil.which("git")
        if git is None:
            return ToolResult.failure("git is not installed or not on PATH")
        workspace = await asyncio.to_thread(Path(ctx.workspace_dir or ".").resolve)
        action = str(args["action"])

        async def git_run(argv: list[str]) -> ToolResult:
            limit = _COMMIT_TIMEOUT_SECONDS if argv[0] == "commit" else _TIMEOUT_SECONDS
            try:
                done = await _run_git(git, workspace, argv, limit)
            except OSError as exc:
                return ToolResult.failure(f"could not run git: {exc}")
            if done.timed_out:
                return ToolResult.failure(
                    f"git {argv[0]} timed out after {limit:g} seconds"
                    + (
                        ". Its hooks may be slow or waiting for something. If git now "
                        "says index.lock exists, ask the user to delete that file."
                        if argv[0] == "commit"
                        else ""
                    )
                )
            output = done.stdout + (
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
                # The workspace may be one folder of a larger repository: what is
                # in it, named from it, as every other tool names files.
                return await git_run(
                    [
                        "status",
                        "--short",
                        "--branch",
                        IGNORE_SUBMODULE_CONTENT,
                        "--",
                        ".",
                    ]
                )
            if action == "diff":
                argv = ["diff", "--no-color", "--no-ext-diff", "--no-textconv"]
                argv += ["--relative", IGNORE_SUBMODULE_CONTENT]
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
                    [
                        "show",
                        "--no-color",
                        "--no-ext-diff",
                        "--no-textconv",
                        "--stat",
                        "--patch",
                        revision,
                    ]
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
                staged = ", ".join(paths)
                # Only what was asked for: a plain commit also takes whatever the
                # user had staged. A whole repository needs no list, and git takes
                # none while a merge is being finished.
                only = ["--", *paths]
                if args.get("add_all"):
                    prefix = await git_run(["rev-parse", "--show-prefix"])
                    whole = prefix.ok and prefix.output == "(no output)"
                    staged = "everything" if whole else "everything in this folder"
                    paths, only = ["."], [] if whole else ["--", "."]
                refused = await _gate_git_write(
                    ctx,
                    f"Commit {staged}",
                    f"git add {'-A' if args.get('add_all') else ' '.join(paths)}\n"
                    f"git commit -m {message!r}",
                )
                if refused is not None:
                    return refused
                added = await git_run(
                    ["add", *(["-A"] if args.get("add_all") else []), "--", *paths]
                )
                if not added.ok:
                    return added
                return await git_run(["commit", "-m", message, *only])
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
