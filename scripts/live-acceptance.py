"""Phase 9.4 live acceptance: Code and Research against a real model.

Runs a real backend on an isolated copy of the owner's settings, so the
OpenRouter key is read from the OS credential store exactly as the app reads
it, and the owner's own conversations are never touched. Drives it over the
same REST and WebSocket protocol the renderer uses and checks outcomes on
disk and in the stored history.

Scenarios:

* code: in a small real project, ask for a feature with a test; the agent
  plans, edits (each edit reviewed with its original and proposed content),
  runs the tests and iterates to green. A tool denied for the session is never
  called. Rolling the turn back restores every file byte for byte.
* research-limited: no search provider and no fallback; a run completes and
  is labelled limited sources.
* research-deep: Deep preset with web search, plan reviewed and started; the
  verification summary is recorded.
* research-resume: a run stopped mid-research resumes and delivers.

Spend is checked after every scenario against ``--budget`` (US$) from the
usage ledger; the run stops before exceeding it. Results go to
``qa-artifacts/live/<stamp>/results.json``.

    backend/.venv/Scripts/python.exe scripts/live-acceptance.py \\
        --strong anthropic/claude-sonnet-5.5 --cheap anthropic/claude-haiku-5.5
"""

from __future__ import annotations

import argparse
import asyncio
import hashlib
import json
import os
import secrets
import sqlite3
import subprocess
import sys
import threading
import time
from pathlib import Path
from typing import Any

import httpx
from websockets.asyncio.client import connect
from websockets.typing import Subprotocol

ROOT = Path(__file__).resolve().parent.parent
BACKEND = ROOT / "backend"
PYTHON = BACKEND / (
    ".venv/Scripts/python.exe" if os.name == "nt" else ".venv/bin/python"
)
SNAPSHOT_SKIP = {"__pycache__", ".pytest_cache", ".mypy_cache", ".ruff_cache"}
SOURCE_SETTINGS = (
    Path(os.environ.get("APPDATA", "")) / "code-chat" / "data" / "settings.db"
)

STATS = '''"""Small statistics helpers."""


def mean(values):
    """Arithmetic mean of a non-empty sequence."""
    if not values:
        raise ValueError("mean() of an empty sequence")
    return sum(values) / len(values)
'''
TESTS = """import unittest

from stats import mean


class MeanTests(unittest.TestCase):
    def test_mean(self):
        self.assertEqual(mean([1, 2, 3]), 2)

    def test_empty(self):
        with self.assertRaises(ValueError):
            mean([])


if __name__ == "__main__":
    unittest.main()
"""
AGENTS = """# Project notes

Run the tests from the project root with:

    python -m unittest discover -s tests -t .

Keep functions small and documented, matching stats.py.
"""


class Live:
    def __init__(
        self,
        out: Path,
        strong: str,
        cheap: str,
        budget: float,
        *,
        provider: str = "openrouter",
        deep_preset: str = "deep",
        turn_timeout: float = 900,
    ) -> None:
        self.out = out
        self.strong = strong
        self.cheap = cheap
        self.budget = budget
        self.data = out / "data"
        self.workspace = out / "workspace"
        self.token = secrets.token_urlsafe(24)
        self.process: subprocess.Popen[str] | None = None
        self.base = ""
        self.provider = provider
        self.deep_preset = deep_preset
        self.turn_timeout = turn_timeout
        self.results: dict[str, Any] = {
            "provider": provider,
            "strong": strong,
            "cheap": cheap,
        }

    # -- setup -------------------------------------------------------------------

    def prepare(self) -> None:
        self.data.mkdir(parents=True, exist_ok=True)
        self.workspace.mkdir(parents=True, exist_ok=True)
        source = sqlite3.connect(f"file:{SOURCE_SETTINGS.as_posix()}?mode=ro", uri=True)
        target = sqlite3.connect(self.data / "settings.db")
        source.backup(target)
        source.close()
        if self.provider == "ollama":
            local = target.execute(
                "select id, model from provider_profiles where kind = 'ollama' "
                "and archived = 0 limit 1"
            ).fetchone()
            if local is None:
                raise SystemExit("No Ollama profile in the app's settings.")
            self.strong_id = self.cheap_id = local[0]
            model = self.strong or local[1]
            target.execute(
                "update provider_profiles set model = ?, enabled = 1, last_health = 'unknown' "
                "where id = ?",
                (model, self.strong_id),
            )
            self.results["strong"] = self.results["cheap"] = model
            target.commit()
            target.close()
            return
        row = target.execute(
            "select id from provider_profiles where kind = 'openrouter' and archived = 0 "
            "and secret_ref is not null limit 1"
        ).fetchone()
        if row is None:
            raise SystemExit(
                "No OpenRouter profile with a stored key in the app's settings."
            )
        self.strong_id = row[0]
        target.execute(
            "update provider_profiles set model = ?, capabilities_json = '{}', "
            "last_health = 'unknown', last_error = null where id = ?",
            (self.strong, self.strong_id),
        )
        columns = [c[1] for c in target.execute("pragma table_info(provider_profiles)")]
        select = ", ".join("?" if c in {"id", "name", "model"} else c for c in columns)
        params = []
        for c in columns:
            if c == "id":
                params.append("live-worker")
            elif c == "name":
                params.append("OpenRouter (worker)")
            elif c == "model":
                params.append(self.cheap)
        target.execute(
            f"insert into provider_profiles ({', '.join(columns)}) "
            f"select {select} from provider_profiles where id = ?",
            (*params, self.strong_id),
        )
        target.commit()
        target.close()
        self.cheap_id = "live-worker"

    def start(self) -> None:
        env = {
            **os.environ,
            "DATA_DIR": str(self.data),
            "WORKSPACE_DIR": str(self.workspace),
            "FLOW_AUTH_TOKEN": self.token,
            "PYTHONIOENCODING": "utf-8",
        }
        log = (self.out / "backend.log").open("w", encoding="utf-8")
        self.process = subprocess.Popen(
            [str(PYTHON), "-m", "app.server", "--port", "0"],
            cwd=BACKEND,
            env=env,
            stdout=subprocess.PIPE,
            stderr=log,
            text=True,
        )
        stdout = self.process.stdout
        assert stdout is not None
        for line in stdout:
            if line.startswith("FLOW_READY"):
                port = json.loads(line.split(" ", 1)[1])["port"]
                self.base = f"127.0.0.1:{port}"
                # Keep reading: a pipe nobody drains blocks the backend's next
                # write to it, and with it the whole event loop.
                sink = (self.out / "backend.stdout").open("w", encoding="utf-8")
                threading.Thread(
                    target=_drain,
                    args=(stdout, sink),
                    name="backend-stdout",
                    daemon=True,
                ).start()
                return
        raise SystemExit("backend exited before it was ready; see backend.log")

    def stop(self) -> None:
        if self.process is not None:
            self.process.terminate()
            try:
                self.process.wait(timeout=20)
            except subprocess.TimeoutExpired:
                self.process.kill()

    # -- helpers -----------------------------------------------------------------

    def protocols(self) -> list[Subprotocol]:
        return [Subprotocol("flow.v2"), Subprotocol(f"flow.auth.{self.token}")]

    def api(self, method: str, route: str, body: Any = None) -> Any:
        response = httpx.request(
            method,
            f"http://{self.base}/api/v1{route}",
            json=body,
            headers={"Authorization": f"Bearer {self.token}"},
            timeout=120,
        )
        if response.status_code >= 400:
            raise RuntimeError(
                f"{method} {route}: {response.status_code} {response.text[:400]}"
            )
        return response.json() if response.content else None

    def settings(self, **research: Any) -> None:
        current = self.api("GET", "/settings")
        current["research"] = {**current["research"], **research}
        current["onboarding_completed"] = True
        self.api("PUT", "/settings", current)

    def spent(self) -> float:
        db = self.data / "code_chat.db"
        if not db.exists():
            return 0.0
        conn = sqlite3.connect(f"file:{db.as_posix()}?mode=ro", uri=True)
        try:
            value = conn.execute(
                "select coalesce(sum(cast(json_extract(payload_json, '$.cost_usd') "
                "as real)), 0) from model_calls"
            ).fetchone()[0]
        finally:
            conn.close()
        return float(value or 0)

    def check_budget(self, extra: float = 0.0) -> None:
        total = self.spent() + extra
        if total > self.budget:
            raise SystemExit(
                f"stopping: spend ${total:.3f} exceeds the ${self.budget} budget"
            )

    async def turn(
        self,
        mode: str,
        session_id: str,
        message: dict[str, Any],
        *,
        on_event: Any = None,
        timeout: float | None = None,
    ) -> dict[str, Any]:
        """Send one message and collect events until the turn ends."""

        record: dict[str, Any] = {
            "tools": [],
            "approvals": [],
            "research": [],
            "errors": [],
        }
        url = f"ws://{self.base}/api/v2/ws?mode={mode}&session_id={session_id}"
        async with connect(
            url,
            subprotocols=self.protocols(),
            max_size=None,
            close_timeout=5,
        ) as ws:
            sent = False
            deadline = time.monotonic() + (timeout or self.turn_timeout)
            text: list[str] = []
            while time.monotonic() < deadline:
                try:
                    raw = await asyncio.wait_for(
                        ws.recv(), timeout=deadline - time.monotonic()
                    )
                except TimeoutError:
                    # Recorded, not raised: the other scenarios still report,
                    # and the backend's logs/stall-*.log says what it was doing.
                    record["turn_end"] = {"status": "timed_out", "stopped": None}
                    break
                event = normalise(json.loads(raw))
                kind = event.get("type")
                if kind == "ready":
                    record["ready"] = dict(event.get("research") or {})
                    if not sent:
                        await ws.send(json.dumps(message))
                        sent = True
                elif kind == "text_delta":
                    text.append(str(event.get("text") or event.get("delta") or ""))
                elif kind == "tool_call":
                    record["tools"].append(
                        {"name": event.get("name"), "args": event.get("args")}
                    )
                elif kind == "tool_result":
                    record["tools"].append(
                        {
                            "result": event.get("name"),
                            "ok": event.get("ok"),
                            "summary": str(event.get("summary"))[:300],
                        }
                    )
                elif kind == "approval_request":
                    record["approvals"].append(
                        {
                            "kind": event.get("kind"),
                            "tool": event.get("tool_name"),
                            "summary": str(event.get("summary"))[:200],
                            "has_original": event.get("original_content") is not None,
                            "has_proposed": event.get("proposed_content") is not None,
                        }
                    )
                    await ws.send(
                        json.dumps(
                            {"type": "approval", "id": event["id"], "approved": True}
                        )
                    )
                elif kind == "research_update":
                    record["research"].append(
                        {"kind": event.get("kind"), "data": event.get("data")}
                    )
                elif kind == "error":
                    record["errors"].append(
                        {"code": event.get("code"), "message": event.get("message")}
                    )
                if on_event is not None:
                    await on_event(ws, event, record)
                if kind == "turn_end":
                    record["turn_end"] = {
                        k: event.get(k) for k in ("status", "stopped", "error_code")
                    }
                    break
            record["text"] = "".join(text)
        return record

    # -- scenarios ---------------------------------------------------------------

    def snapshot(self, folder: Path) -> dict[str, str]:
        return {
            str(path.relative_to(folder)): hashlib.sha256(path.read_bytes()).hexdigest()
            for path in sorted(folder.rglob("*"))
            # The files a checkpoint covers: caches it skips by design
            # (backend/app/checkpoints.py) are not part of "restored exactly".
            if path.is_file() and not set(path.parts) & SNAPSHOT_SKIP
        }

    def unit_tests(self, project: Path) -> tuple[bool, str]:
        run = subprocess.run(
            [sys.executable, "-m", "unittest", "discover", "-s", "tests", "-t", "."],
            cwd=project,
            capture_output=True,
            text=True,
            timeout=120,
            check=False,
        )
        return run.returncode == 0, (run.stderr or run.stdout)[-600:]

    async def code(self) -> dict[str, Any]:
        project = self.workspace / "stats-project"
        (project / "tests").mkdir(parents=True, exist_ok=True)
        (project / "stats.py").write_text(STATS, encoding="utf-8")
        (project / "tests" / "__init__.py").write_text("", encoding="utf-8")
        (project / "tests" / "test_stats.py").write_text(TESTS, encoding="utf-8")
        (project / "AGENTS.md").write_text(AGENTS, encoding="utf-8")
        before = self.snapshot(project)
        self.api(
            "POST",
            "/workspaces",
            {
                "id": "live-stats",
                "name": "stats-project",
                "path": str(project),
                "permission_mode": "supervised",
                "execution_profile": "trusted_host",
                "trusted": True,
            },
        )
        session = self.api(
            "POST",
            "/sessions",
            {
                "mode": "coding",
                "title": "Live acceptance: median",
                "provider_id": self.strong_id,
                "workspace_id": "live-stats",
                "tool_permissions": {"git": "deny"},
            },
        )
        prompt = (
            "Add a median(values) function to stats.py: it raises ValueError on an empty "
            "sequence like mean() does, and handles odd and even lengths. Add unit tests for "
            "it in tests/test_stats.py, including an even-length case. Run the test suite and "
            "fix anything until it passes. Do not commit."
        )
        record = await self.turn(
            "coding", session["id"], {"type": "prompt", "text": prompt}
        )
        passed, output = self.unit_tests(project)
        has_median = "def median" in (project / "stats.py").read_text(encoding="utf-8")
        tools_called = [t["name"] for t in record["tools"] if "name" in t]
        edits = [a for a in record["approvals"] if a["has_proposed"]]
        turns = self.api("GET", f"/sessions/{session['id']}/turns")
        rows = turns.get("turns", turns) if isinstance(turns, dict) else turns
        run_id = rows[0]["run_id"] if rows else None
        restored = None
        if run_id:
            self.api("POST", f"/sessions/{session['id']}/turns/{run_id}/rollback", {})
            restored = self.snapshot(project) == before
        return {
            "turn_end": record.get("turn_end"),
            "errors": record["errors"],
            "tools_called": tools_called,
            "approvals": record["approvals"],
            "edit_reviews_with_diff": len(edits),
            "tests_pass_after_turn": passed,
            "test_output_tail": output,
            "median_added": has_median,
            "denied_tool_called": "git" in tools_called,
            "rollback_restored_exactly": restored,
        }

    async def research(
        self,
        title: str,
        question: str,
        *,
        provider: str,
        preset: str,
        budget: dict[str, Any],
        stop_during_research: bool = False,
    ) -> dict[str, Any]:
        session = self.api(
            "POST",
            "/sessions",
            {"mode": "research", "title": title, "provider_id": provider},
        )

        async def confirm_plan(
            ws: Any, event: dict[str, Any], record: dict[str, Any]
        ) -> None:
            data = event.get("data") or {}
            if (
                event.get("type") == "research_update"
                and event.get("kind") == "plan"
                and data.get("awaiting_confirmation")
            ):
                await ws.send(
                    json.dumps({"type": "research_control", "action": "confirm_plan"})
                )

        async def confirm_and_maybe_stop(
            ws: Any, event: dict[str, Any], record: dict[str, Any]
        ) -> None:
            await confirm_plan(ws, event, record)
            data = event.get("data") or {}
            if (
                stop_during_research
                and event.get("type") == "research_update"
                and event.get("kind") == "worker"
                and data.get("status") == "running"
                and not record.get("stop_sent")
            ):
                record["stop_sent"] = True
                await ws.send(json.dumps({"type": "stop"}))

        record = await self.turn(
            "research",
            session["id"],
            {
                "type": "prompt",
                "text": question,
                "research": {"preset": preset, **budget},
            },
            on_event=confirm_and_maybe_stop,
        )
        result: dict[str, Any] = {
            "session": session["id"],
            "first_turn": summarise(record),
        }
        if stop_during_research:
            # Reopen the conversation: it offers the interrupted run for resume.
            resumable: dict[str, Any] = {}

            url = f"ws://{self.base}/api/v2/ws?mode=research&session_id={session['id']}"
            async with connect(
                url,
                subprotocols=self.protocols(),
                max_size=None,
                close_timeout=5,
            ) as ws:
                ready = normalise(
                    json.loads(await asyncio.wait_for(ws.recv(), timeout=60))
                )
                while ready.get("type") != "ready":
                    ready = normalise(
                        json.loads(await asyncio.wait_for(ws.recv(), timeout=60))
                    )
                # The ready payload nests research state under "research".
                resumable.update((ready.get("research") or {}).get("resumable") or {})
            result["offered_resume"] = bool(resumable)
            if resumable.get("run_id"):
                resumed = await self.turn(
                    "research",
                    session["id"],
                    {
                        "type": "research_control",
                        "action": "resume",
                        "run_id": resumable["run_id"],
                    },
                    # Only confirm: this turn must be allowed to finish.
                    on_event=confirm_plan,
                )
                result["resumed_turn"] = summarise(resumed)
        return result

    async def run(self, only: set[str]) -> None:
        self.prepare()
        self.start()
        try:
            for provider_id in (self.strong_id, self.cheap_id):
                self.api("POST", f"/providers/{provider_id}/test")
            self.settings(worker_provider_id=self.cheap_id, fallback_enabled=True)
            if "code" in only:
                self.results["code"] = await self.code()
                self.results["spent_after_code"] = round(self.spent(), 4)
                self.check_budget()
            if "research-limited" in only:
                self.settings(selected_search_profile_id=None, fallback_enabled=False)
                self.results["research_limited"] = await self.research(
                    "Live acceptance: limited sources",
                    "What did the 2017 paper 'Attention Is All You Need' propose, and who were its authors?",
                    provider=self.cheap_id,
                    preset="quick",
                    budget={"max_cost_usd": 0.3},
                )
                self.results["spent_after_limited"] = round(self.spent(), 4)
                self.check_budget()
            search = os.environ.get("LIVE_SEARXNG_URL")
            if search:
                profile = self.api(
                    "POST",
                    "/search-profiles",
                    {
                        "id": "live-searxng",
                        "name": "Local SearXNG",
                        "kind": "searxng",
                        "base_url": search,
                    },
                )
                self.settings(
                    selected_search_profile_id=profile["id"], fallback_enabled=True
                )
            else:
                self.settings(selected_search_profile_id=None, fallback_enabled=True)
            self.results["search"] = "searxng" if search else "duckduckgo (built-in)"
            if "research-deep" in only:
                self.results["research_deep"] = await self.research(
                    "Live acceptance: deep",
                    "How does the EU AI Act regulate general-purpose AI models, and from what date "
                    "do those obligations apply?",
                    provider=self.strong_id,
                    preset=self.deep_preset,
                    budget={"max_cost_usd": 1.2, "max_minutes": 15},
                )
                self.results["spent_after_deep"] = round(self.spent(), 4)
                self.check_budget()
            if "research-resume" in only:
                self.results["research_resume"] = await self.research(
                    "Live acceptance: stop and resume",
                    "What is the current stable version of the Rust programming language and what "
                    "notable features did it stabilise?",
                    provider=self.cheap_id,
                    preset="standard",
                    budget={"max_cost_usd": 0.3},
                    stop_during_research=True,
                )
            self.results["spent_total_usd"] = round(self.spent(), 4)
        finally:
            self.stop()
            (self.out / "results.json").write_text(
                json.dumps(self.results, indent=2, default=str), encoding="utf-8"
            )


def _drain(stream: Any, sink: Any) -> None:
    with sink:
        for line in stream:
            sink.write(line)
            sink.flush()


def normalise(frame: dict[str, Any]) -> dict[str, Any]:
    """Flatten the server's event envelope the way the renderer does."""

    payload = frame.get("payload")
    if not frame.get("version") or not isinstance(payload, dict):
        return frame
    kind = str(frame.get("type"))
    if kind == "research_update":
        data = {key: value for key, value in payload.items() if key != "kind"}
        return {"type": kind, "kind": payload.get("kind"), "data": data}
    if kind == "tool_started":
        return {**payload, "type": "tool_call", "args": payload.get("arguments")}
    if kind == "message_delta":
        return {"type": "text_delta", "text": payload.get("delta")}
    # Wire names -> the renderer's names (frontend/src/ws/events.ts). The
    # connection ends every turn with exactly one run_completed.
    renamed = {
        "run_completed": "turn_end",
        "approval_required": "approval_request",
        "tool_completed": "tool_result",
    }
    return {**payload, "type": renamed.get(kind, kind)}


def summarise(record: dict[str, Any]) -> dict[str, Any]:
    updates = record["research"]
    kinds = [u["kind"] for u in updates]
    verification = next(
        (u["data"] for u in reversed(updates) if u["kind"] == "verification"), None
    )
    estimate = next((u["data"] for u in updates if u["kind"] == "estimate"), None)
    stages = [
        u["data"].get("stage") for u in updates if u["kind"] == "stage" and u["data"]
    ]
    text = record.get("text", "")
    return {
        "turn_end": record.get("turn_end"),
        "errors": record["errors"],
        "stages": list(dict.fromkeys(s for s in stages if s)),
        "update_kinds": sorted(set(kinds)),
        "limited_sources": (estimate or {}).get("limited_sources"),
        "verification": verification,
        "report_chars": len(text),
        "report_mentions_limited_sources": "limited sources" in text.lower(),
        "has_limitations_section": "limitations and confidence" in text.lower(),
        "unverified_marks": text.count("(unverified)"),
        "tools": sorted({t["name"] for t in record["tools"] if "name" in t}),
        "report_head": text[:1500],
    }


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--strong", default="anthropic/claude-sonnet-5.5")
    parser.add_argument("--cheap", default="anthropic/claude-haiku-5.5")
    parser.add_argument("--budget", type=float, default=4.0)
    parser.add_argument(
        "--provider",
        choices=["openrouter", "ollama"],
        default="openrouter",
        help="ollama uses the app's local Ollama profile (--strong overrides its model)",
    )
    parser.add_argument(
        "--deep-preset",
        choices=["quick", "standard", "deep"],
        default="deep",
        help="preset for the research-with-search scenario",
    )
    parser.add_argument("--turn-timeout", type=float, default=900)
    parser.add_argument(
        "--only",
        default="code,research-limited,research-deep,research-resume",
        help="comma-separated scenarios",
    )
    args = parser.parse_args()
    stamp = time.strftime("%Y%m%d-%H%M%S")
    out = ROOT / "qa-artifacts" / "live" / stamp
    out.mkdir(parents=True, exist_ok=True)
    strong = args.strong
    if args.provider == "ollama" and strong == parser.get_default("strong"):
        strong = ""  # keep the profile's own model
    live = Live(
        out,
        strong,
        args.cheap,
        args.budget,
        provider=args.provider,
        deep_preset=args.deep_preset,
        turn_timeout=args.turn_timeout,
    )
    asyncio.run(live.run(set(args.only.split(","))))
    print(json.dumps(live.results, indent=2, default=str)[:20000])
    print(f"results: {out / 'results.json'}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
