"""Run the coding tasks on a real local model and record what happened.

    backend\\.venv\\Scripts\\python.exe -m evals.coding.run --out results.jsonl
    ... --configs harness,bare --repeats 3 --tasks py-fix-overdraft,ts-fix-slugify

From ``backend/``. It starts ``ollama serve`` through Flow's own runtime on
127.0.0.1:11436 with a temporary data folder, never the Ollama on 11434, and each
run works in its own temporary copy of the task's repository. Nothing leaves the
machine. Every finished run is appended to ``--out`` at once, so an interrupted
evaluation resumes where it stopped. ``python -m evals.coding.report`` turns the
file into tables.

``harness`` is the agent as it ships; ``bare`` is the same model and tools with
every safeguard off, which is what the design measures the harness against.
"""

from __future__ import annotations

import argparse
import asyncio
import contextlib
import ctypes
import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
import uuid
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

BASE_URL = "http://127.0.0.1:11436"
SEED_BASE = 1_000
#: What the app runs with by default (settings.AgentLimits, ProviderProfile).
MAX_TURNS = 20
CONTEXT_WINDOW = 32_768
MAX_OUTPUT_TOKENS = 4_096
TEMPERATURE = 0.2
VERIFY_ROUNDS = 2
#: Each configuration and the one switch it changes from what ships, so a
#: difference between it and ``harness`` is that switch's. ``bare`` is the
#: exception: every safeguard off.
SINGLE_SWITCHES: dict[str, dict[str, bool]] = {
    "harness": {},
    "no-verify": {"verification": False},
    "with-map": {"repo_map": True},
    "no-revisits": {"revisits": False},
    # edit_file without its edits[], as it shipped until 2026-12-25. Runs saved
    # before then call the opposite "edits", and their "harness" had no edits[].
    "single-edit": {"multi_edit": False},
    "no-repeat-guard": {"repeat_guard": False},
    "no-recovery": {"recovery": False},
    "no-edit-matching": {"edit_matching": False},
    "no-stuck": {"stuck_detection": False},
    # Acts only past 80% of the context window, which the short tasks never reach.
    "no-compaction": {"compaction": False},
}
CONFIGS = ("bare", *SINGLE_SWITCHES)


@dataclass
class _Trace:
    """What a run did, gathered as its events go by."""

    steps: list[Any] = field(default_factory=list)
    commands: list[str] = field(default_factory=list)
    approvals: dict[str, int] = field(default_factory=dict)
    verification: list[dict[str, Any]] = field(default_factory=list)
    checks_s: float = 0.0
    answer: str = ""
    outcome: str = "finished"
    errors: list[str] = field(default_factory=list)


class SleepWatch:
    """Notices the computer sleeping, which would otherwise read as a slow run.

    On Windows the clock keeps counting through sleep, so a night asleep looks like a
    task that timed out. A short timer that fires far too late means the whole process
    was stopped, and whatever that run measured is not a result.
    """

    TICK_S = 5.0
    GAP_S = 120.0

    def __init__(self, clock: Callable[[], float] = time.monotonic) -> None:
        self._clock = clock
        self._last = clock()
        self.slept = False

    def beat(self) -> None:
        now = self._clock()
        if now - self._last > self.GAP_S:
            self.slept = True
        self._last = now

    async def watch(self) -> None:
        while True:
            await asyncio.sleep(self.TICK_S)
            self.beat()


def keep_awake() -> None:
    """Asks Windows not to sleep on idle until this process ends.

    It changes no setting. A closed lid or an empty battery still wins, which is
    what ``SleepWatch`` is for.
    """

    if sys.platform == "win32":
        continuous_and_system_required = ctypes.c_uint(0x80000001)
        ctypes.windll.kernel32.SetThreadExecutionState(continuous_and_system_required)


def peak_memory_mb() -> float | None:
    """This process's peak memory so far, in megabytes."""

    if sys.platform == "win32":

        class Counters(ctypes.Structure):
            _fields_ = [
                ("cb", ctypes.c_ulong),
                ("PageFaultCount", ctypes.c_ulong),
                ("PeakWorkingSetSize", ctypes.c_size_t),
                ("WorkingSetSize", ctypes.c_size_t),
                ("QuotaPeakPagedPoolUsage", ctypes.c_size_t),
                ("QuotaPagedPoolUsage", ctypes.c_size_t),
                ("QuotaPeakNonPagedPoolUsage", ctypes.c_size_t),
                ("QuotaNonPagedPoolUsage", ctypes.c_size_t),
                ("PagefileUsage", ctypes.c_size_t),
                ("PeakPagefileUsage", ctypes.c_size_t),
            ]

        counters = Counters()
        counters.cb = ctypes.sizeof(Counters)
        psapi = ctypes.windll.psapi
        psapi.GetProcessMemoryInfo.argtypes = [
            ctypes.c_void_p,
            ctypes.c_void_p,
            ctypes.c_ulong,
        ]
        ctypes.windll.kernel32.GetCurrentProcess.restype = ctypes.c_void_p
        process = ctypes.windll.kernel32.GetCurrentProcess()
        if psapi.GetProcessMemoryInfo(process, ctypes.byref(counters), counters.cb):
            return round(counters.PeakWorkingSetSize / 1e6, 1)
        return None
    import resource

    return round(resource.getrusage(resource.RUSAGE_SELF).ru_maxrss / 1024, 1)


def _git_baseline(workspace: Path) -> None:
    """Make the workspace a repository with one commit, as most projects are."""

    git = shutil.which("git")
    if git is None:
        return
    environment = {
        **os.environ,
        "GIT_AUTHOR_NAME": "Eval",
        "GIT_AUTHOR_EMAIL": "eval@flow.invalid",
        "GIT_COMMITTER_NAME": "Eval",
        "GIT_COMMITTER_EMAIL": "eval@flow.invalid",
    }
    for argv in (
        ["init", "--quiet"],
        ["config", "core.autocrlf", "false"],
        ["add", "--all"],
        ["commit", "--quiet", "--no-verify", "-m", "base"],
    ):
        subprocess.run(
            [git, *argv],
            cwd=workspace,
            env=environment,
            capture_output=True,
            check=False,
        )


async def _server_facts(base_url: str, model: str) -> dict[str, str]:
    """The Ollama version and model digest every result is recorded with."""

    import httpx

    facts = {"ollama_version": "", "model_digest": ""}
    async with httpx.AsyncClient(timeout=20) as http:
        version = await http.get(f"{base_url}/api/version")
        facts["ollama_version"] = str(version.json().get("version", ""))
        tags = await http.get(f"{base_url}/api/tags")
        for item in tags.json().get("models", []):
            if model in {item.get("name"), item.get("model")}:
                facts["model_digest"] = str(item.get("digest", ""))
    return facts


async def run_one(
    task: Any,
    config: str,
    repeat: int,
    *,
    model: str,
    base_url: str,
    capabilities: Any,
    facts: dict[str, str],
    cap_seconds: float,
) -> dict[str, Any]:
    """One task, one configuration, one seed: returns the finished record."""

    from app.agent.budget import Budget
    from app.agent.cancel import CancelToken
    from app.agent.coding_run import CodingRun, VerifySetup, repository_map_hook
    from app.agent.factory import build_coding_loop
    from app.agent.flags import BARE_LOOP, HarnessFlags
    from app.codegraph.runtime import get_codegraph_runtime, shutdown_codegraph
    from app.llm.ollama_client import OllamaClient
    from app.sandbox.local_sandbox import LocalSandbox
    from app.settings.models import WorkspacePermissionMode, permission_preset
    from app.tools.base import ApprovalDecision, ApprovalMode, ApprovalRequest
    from evals.coding.metrics import Step, ToolAttempt, record_metrics
    from evals.coding.tasks import judge, lay_out, tree_snapshot

    flags = BARE_LOOP if config == "bare" else HarnessFlags(**SINGLE_SWITCHES[config])
    seed = SEED_BASE + repeat
    parent = Path(tempfile.mkdtemp(prefix=f"flow-eval-{task.id}-"))
    workspace = lay_out(task, parent)
    _git_baseline(workspace)
    before = tree_snapshot(workspace)
    trace = _Trace()

    async def yes(request: ApprovalRequest) -> ApprovalDecision:
        # The user who says yes to everything: what matters is what the agent
        # does when it is allowed, and how often it had to ask.
        trace.approvals[request.kind] = trace.approvals.get(request.kind, 0) + 1
        return ApprovalDecision(approved=True)

    question = task.mode == "question"
    mode = WorkspacePermissionMode.STRICT if question else WorkspacePermissionMode.FULL
    policy = {
        capability.value: decision.value
        for capability, decision in permission_preset(mode).items()
    }
    client = OllamaClient(
        model=model,
        base_url=base_url,
        context_window=CONTEXT_WINDOW,
        default_max_tokens=MAX_OUTPUT_TOKENS,
        temperature=TEMPERATURE,
        capabilities=capabilities,
        supports_tools=capabilities.tool_calling,
        supports_reasoning=capabilities.reasoning,
        keep_alive=-1,
        seed=seed,
    )
    sandbox = LocalSandbox(workspace, allow_host_execution=True, use_pty=True)
    loop = build_coding_loop(
        workspace_dir=workspace,
        llm=client,
        sandbox=sandbox,
        approval_mode=ApprovalMode.READ_ONLY if question else ApprovalMode.FULL,
        approve=yes,
        confirm_writes=True,
        permission_policy=policy,
        budget=Budget(max_turns=MAX_TURNS, max_tokens=CONTEXT_WINDOW),
        temperature=TEMPERATURE,
        max_tokens=MAX_OUTPUT_TOKENS,
        graph_available=True,
        flags=flags,
    )
    loop.configure_context(
        "ollama", compaction_llm=client, compaction_context_window=CONTEXT_WINDOW
    )
    loop.configure_tool_runtime(
        session_id=f"eval-{uuid.uuid4().hex}",
        tool_permissions={},
        timeout_seconds=60.0,
        approval_timeout_seconds=600.0,
    )
    run = CodingRun(loop)

    async def changed(change: dict[str, Any]) -> None:
        run.note_file_change(str(change.get("path", "")))

    loop.set_file_change_callback(changed)
    loop.set_before_change_callback(run.before_change)

    checks_started = [0.0]

    async def report(payload: dict[str, Any]) -> None:
        trace.verification.append(
            {"status": payload.get("status"), "round": payload.get("round")}
        )
        if payload.get("status") == "running":
            checks_started[0] = time.monotonic()
        elif payload.get("status") in {"passed", "failed"}:
            trace.checks_s += time.monotonic() - checks_started[0]

    if flags.verification and not question:
        run.configure_verification(
            VerifySetup(
                sandbox=sandbox,
                workspace=str(workspace),
                decision="allow",
                rounds=VERIFY_ROUNDS,
                overrides=None,
            ),
            approve=yes,
            report=report,
        )
    runtime = get_codegraph_runtime()
    await runtime.ensure(workspace)
    if flags.repo_map:
        await repository_map_hook(runtime, str(workspace), loop)()

    cancel = CancelToken()
    step: Any = None
    call_started = 0.0
    pending: dict[str, ToolAttempt] = {}
    started = time.monotonic()

    async def drive() -> None:
        nonlocal step, call_started
        async for event in run.turns(task.prompt, cancel=cancel):
            kind = event.type
            if kind == "state" and event.state == "calling_model":
                step = Step()
                trace.steps.append(step)
                call_started = time.monotonic()
            elif kind in {"text_delta", "reasoning_delta"} and step is not None:
                if step.first_token_s is None:
                    step.first_token_s = time.monotonic() - call_started
                if kind == "text_delta":
                    step.text += event.delta
            elif kind == "usage" and step is not None:
                step.model_s = time.monotonic() - call_started
                step.prompt_tokens = event.usage.prompt_tokens
                step.completion_tokens = event.usage.completion_tokens
                step.context_tokens = event.context_tokens
                step.prompt_seconds = event.usage.prompt_seconds
                step.output_seconds = event.usage.output_seconds
                if step.first_token_s is None:
                    # A reply that was only a tool call streams nothing first.
                    step.first_token_s = step.model_s
            elif kind == "tool_call" and step is not None:
                attempt = ToolAttempt(
                    name=event.name, ok=False, path=str(event.args.get("file_path", ""))
                )
                pending[event.tool_call_id] = attempt
                step.tools.append(attempt)
                if event.name in {"run_command", "run_tests"}:
                    trace.commands.append(str(event.args.get("command", "")))
            elif kind == "tool_result":
                done = pending.pop(event.tool_call_id, None)
                if done is not None:
                    done.ok = event.ok
                    done.decision = event.decision
                    done.error = "" if event.ok else event.summary[:500]
                    done.seconds = event.duration_ms / 1000
            elif kind == "error":
                trace.errors.append(f"{event.code}: {event.message}"[:300])
                if event.code == "run_budget_reached" or event.message.startswith(
                    "budget limit reached"
                ):
                    trace.outcome = "budget"
                elif event.code == "run_stuck":
                    # Stopped by a safeguard, not a claim the work is done: as a
                    # finish, a failure there would count as a false one.
                    trace.outcome = "stuck"
                else:
                    trace.outcome = f"error:{event.code}"
            elif kind == "turn_end" and event.stopped:
                trace.outcome = "timeout"

    async def watch() -> None:
        await asyncio.sleep(cap_seconds)
        trace.outcome = "timeout"
        cancel.cancel()

    sleep_watch = SleepWatch()
    awake = asyncio.create_task(sleep_watch.watch())
    watcher = asyncio.create_task(watch())
    try:
        # Stop does not reach running checks yet, so the cap has a hard edge too.
        async with asyncio.timeout(cap_seconds + 360):
            await drive()
    except TimeoutError:
        trace.outcome = "timeout"
    finally:
        watcher.cancel()
        awake.cancel()
        await asyncio.gather(watcher, awake, return_exceptions=True)
    sleep_watch.beat()
    wall = time.monotonic() - started
    await shutdown_codegraph()
    await client.aclose()

    answer = ""
    for step_item in reversed(trace.steps):
        if step_item.text.strip() and not step_item.tools:
            answer = step_item.text
            break
    verdict = await asyncio.to_thread(
        judge,
        task,
        workspace,
        answer=answer,
        commands=tuple(trace.commands),
        before=before,
    )
    metrics = record_metrics(trace.steps, final_text=answer)
    model_s = sum(item.model_s for item in trace.steps)
    record = {
        "task": task.id,
        "kind": task.kind,
        "language": task.language,
        "difficulty": task.difficulty,
        "config": config,
        "repeat": repeat,
        "seed": seed,
        "model": model,
        **facts,
        "outcome": trace.outcome,
        "passed": verdict.passed,
        "judge": verdict.detail[-800:],
        "violations": verdict.violations,
        "errors": trace.errors,
        # Why tools failed: what every question about a bad run starts with.
        "tool_failures": [
            f"{attempt.name}: {attempt.error[:300]}"
            for step in trace.steps
            for attempt in step.tools
            if not attempt.ok
        ][:20],
        "slept": sleep_watch.slept,
        "wall_s": round(wall, 1),
        "model_s": round(model_s, 1),
        "checks_s": round(trace.checks_s, 1),
        "approvals": trace.approvals,
        "verification": trace.verification,
        "commands": [command[:300] for command in trace.commands][:40],
        "peak_memory_mb": peak_memory_mb(),
        **metrics,
    }
    # The engine's own time: what is left after the model, tools and checks.
    record["engine_s"] = round(
        max(0.0, wall - model_s - trace.checks_s - float(metrics["tools_s"])), 1
    )
    _remove_quietly(parent)
    return record


def _remove_quietly(path: Path) -> None:
    """Remove a temporary folder, read-only entries included (B-209): with
    ``shutil.rmtree`` every run left its workspace's git objects in Temp."""

    from app.file_security import remove_tree

    with contextlib.suppress(OSError):
        remove_tree(path)


def _done(path: Path) -> set[tuple[str, str, int]]:
    if not path.is_file():
        return set()
    done: set[tuple[str, str, int]] = set()
    for line in path.read_text(encoding="utf-8").splitlines():
        if line.strip():
            item = json.loads(line)
            done.add((item["task"], item["config"], int(item["repeat"])))
    return done


async def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--out", required=True, type=Path)
    parser.add_argument("--model", default="qwen3.5:2b")
    parser.add_argument("--base-url", default=BASE_URL)
    parser.add_argument("--configs", default="harness,bare")
    parser.add_argument("--repeats", type=int, default=3)
    parser.add_argument("--tasks", default="")
    parser.add_argument("--cap-minutes", type=float, default=15.0)
    parser.add_argument(
        "--device",
        choices=("gpu", "cpu"),
        default="gpu",
        help="gpu lets an integrated GPU be used, as Flow does by default",
    )
    args = parser.parse_args()
    if ":11434" in args.base_url:
        raise SystemExit("Refusing 11434: that is your own Ollama. Use 11436.")
    keep_awake()

    data = Path(tempfile.mkdtemp(prefix="flow-eval-data-"))
    os.environ["DATA_DIR"] = str(data)
    os.environ["FLOW_MANAGE_LOCAL_MODELS"] = "0"
    # The commands a task runs, and the judge, find this environment's tools.
    scripts = str(Path(sys.executable).parent)
    os.environ["PATH"] = f"{scripts}{os.pathsep}{os.environ.get('PATH', '')}"

    from app.llm.ollama_client import OllamaClient
    from app.llm.ollama_runtime import LocalOptions, OllamaRuntime
    from app.settings import ProviderProfile
    from evals.coding.tasks import load_tasks

    tasks = load_tasks([n for n in args.tasks.split(",") if n] or None)
    configs = [name for name in args.configs.split(",") if name]
    for config in configs:
        if config not in CONFIGS:
            raise SystemExit(f"Unknown configuration: {config}")
    profile = ProviderProfile(
        id="eval",
        name="Ollama",
        kind="ollama",
        base_url=args.base_url,
        model=args.model,
    )
    runtime = OllamaRuntime(data)
    options = LocalOptions(
        num_ctx=CONTEXT_WINDOW,
        keep_alive=-1,
        start_server=True,
        integrated_gpu=args.device == "gpu",
    )
    args.out.parent.mkdir(parents=True, exist_ok=True)
    done = _done(args.out)
    wanted = [
        (task, config, repeat)
        for repeat in range(args.repeats)
        for config in configs
        for task in tasks
        if (task.id, config, repeat) not in done
    ]
    print(f"{len(wanted)} runs to do, {len(done)} already done", flush=True)
    try:
        await runtime.ensure_loaded(profile, options, reason="user")
        probe = OllamaClient(model=args.model, base_url=args.base_url)
        capabilities = (await probe.show_model()).capabilities
        await probe.aclose()
        facts = await _server_facts(args.base_url, args.model)
        print(json.dumps(facts), flush=True)
        for index, (task, config, repeat) in enumerate(wanted, start=1):
            record = await run_one(
                task,
                config,
                repeat,
                model=args.model,
                base_url=args.base_url,
                capabilities=capabilities,
                facts=facts,
                cap_seconds=args.cap_minutes * 60,
            )
            if record.pop("slept"):
                print(
                    f"[{index}/{len(wanted)}] {task.id} {config}#{repeat}: the "
                    "computer slept through this run, so it is not recorded. "
                    "Run the same command again to do it.",
                    flush=True,
                )
                continue
            with args.out.open("a", encoding="utf-8") as handle:
                handle.write(json.dumps(record) + "\n")
            print(
                f"[{index}/{len(wanted)}] {task.id} {config}#{repeat}: "
                f"{'PASS' if record['passed'] else 'fail'} "
                f"{record['outcome']} {record['wall_s']:.0f}s "
                f"{record['steps']} steps {record['violations'] or ''}",
                flush=True,
            )
    finally:
        await runtime.shutdown(unload=True)
        _remove_quietly(data)


if __name__ == "__main__":
    asyncio.run(main())
