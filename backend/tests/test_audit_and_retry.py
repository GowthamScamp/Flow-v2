"""
Phase 10 exit criteria: safety, audit, and surfaced failures.

* **A full run writes an audit trail** — every tool call, result, approval, and
  turn boundary lands in the JSONL log.
* **An induced failure retries, then surfaces** — a transient provider error is
  retried with backoff and *announced* to the UI; a permanent one ends the turn
  with a visible error instead of a silent stall.
"""

from __future__ import annotations

import json
import warnings
from collections.abc import AsyncIterator

import pytest

warnings.filterwarnings("ignore", category=DeprecationWarning)

from starlette.testclient import TestClient  # noqa: E402

from app.agent.events import ChatMessage, Usage  # noqa: E402
from app.agent.factory import build_loop  # noqa: E402
from app.audit import AuditLog, reset_audit_log  # noqa: E402
from app.llm.base import (  # noqa: E402
    CompletionRequest,
    CompletionResult,
    StreamDone,
    StreamEvent,
    StreamRetry,
    StreamTextDelta,
)


@pytest.fixture
def isolated_data(tmp_path, monkeypatch):
    """Point storage + audit at a temp dir, and drop the cached audit instance."""
    import app.config as config_module

    monkeypatch.setenv("DATA_DIR", str(tmp_path))
    monkeypatch.setattr(config_module, "config", config_module.load_config())
    reset_audit_log()
    yield tmp_path
    reset_audit_log()


# ---- The audit log ----------------------------------------------------------


@pytest.mark.asyncio
async def test_audit_log_appends_jsonl(tmp_path):
    log = AuditLog(tmp_path / "audit.log")
    await log.tool_call("s1", "read_file", {"file_path": "a.py"})
    await log.tool_result("s1", "read_file", True, "contents")
    await log.approval("s1", "write", "edit bank.py", approved=True, edited=False)

    lines = (tmp_path / "audit.log").read_text(encoding="utf-8").strip().splitlines()
    assert len(lines) == 3
    records = [json.loads(line) for line in lines]
    assert [r["event"] for r in records] == ["tool_call", "tool_result", "approval"]
    assert records[0]["tool"] == "read_file"
    assert records[2]["approved"] is True
    assert all(r["session_id"] == "s1" for r in records)
    assert all(isinstance(r["ts"], float) for r in records)


@pytest.mark.asyncio
async def test_audit_truncates_huge_payloads(tmp_path):
    """The log records what happened, not a second copy of the workspace."""
    log = AuditLog(tmp_path / "audit.log")
    await log.tool_result("s1", "read_file", True, "x" * 50_000)

    record = json.loads((tmp_path / "audit.log").read_text(encoding="utf-8").strip())
    assert len(record["summary"]) < 3000
    assert "more chars" in record["summary"] or "…" in record["summary"]


@pytest.mark.asyncio
async def test_audit_write_failure_is_counted_not_raised(tmp_path, monkeypatch):
    """Losing an audit line is bad; crashing a live run over it is worse."""
    log = AuditLog(tmp_path / "audit.log")

    def _boom(_record):
        raise OSError("disk full")

    monkeypatch.setattr(log, "_write_sync", _boom)
    await log.record("tool_call", "s1", tool="x")  # must not raise

    assert log.dropped == 1, "the loss is counted, so it isn't silent"


def test_audit_tail_skips_malformed_lines(tmp_path):
    path = tmp_path / "audit.log"
    path.write_text(
        json.dumps({"event": "a"})
        + "\n"
        + "{ not json\n"
        + json.dumps({"event": "b"})
        + "\n",
        encoding="utf-8",
    )
    entries = AuditLog(path).tail()
    assert [e["event"] for e in entries] == ["a", "b"], (
        "a torn line can't break reading"
    )


def test_audit_tail_of_a_missing_file_is_empty(tmp_path):
    assert AuditLog(tmp_path / "nope.log").tail() == []


@pytest.mark.usefixtures("scripted_headless")
def test_full_run_writes_an_audit_trail(isolated_data):
    """The Phase 10 headline: a complete run is fully audited end-to-end."""
    from app.main import app

    client = TestClient(app)
    session_id = client.post(
        "/api/v1/sessions", json={"mode": "skeleton", "title": "Audit"}
    ).json()["id"]
    with client.websocket_connect(f"/api/v2/ws?session_id={session_id}") as ws:
        assert ws.receive_json()["type"] == "ready"
        ws.send_json({"type": "prompt", "text": "audit me"})
        while ws.receive_json()["type"] != "run_completed":
            pass

    body = client.get("/api/v1/audit").json()
    events = [e["event"] for e in body["entries"]]

    assert "turn_start" in events
    assert "tool_call" in events
    assert "tool_result" in events
    assert "turn_end" in events
    assert body["dropped"] == 0
    assert all(
        e["session_id"] == session_id for e in body["entries"] if e.get("session_id")
    ), "every entry is attributable to its session"

    call = next(e for e in body["entries"] if e["event"] == "tool_call")
    assert call["tool"] == "echo"


# ---- Retry: surfaced, never swallowed ---------------------------------------


class _FlakyClient:
    """Fails ``fail_times`` times with a retry announcement, then succeeds."""

    def __init__(self, fail_times: int) -> None:
        self._left = fail_times

    async def stream(self, request: CompletionRequest) -> AsyncIterator[StreamEvent]:
        while self._left > 0:
            self._left -= 1
            yield StreamRetry(
                attempt=1,
                max_attempts=3,
                delay_s=0.0,
                reason="APIConnectionError: boom",
            )
        yield StreamTextDelta(delta="recovered")
        yield StreamDone(
            result=CompletionResult(
                message=ChatMessage(role="assistant", content="recovered"),
                stop_reason="end_turn",
                usage=Usage(1, 1, 2),
            )
        )


class _AlwaysFailsClient:
    """A permanent failure: no retry left, an error result."""

    async def stream(self, request: CompletionRequest) -> AsyncIterator[StreamEvent]:
        yield StreamDone(
            result=CompletionResult(
                message=ChatMessage(role="assistant"),
                stop_reason="error",
                error="Anthropic request failed after 3 retries: connection refused",
            )
        )


@pytest.mark.asyncio
async def test_retry_is_surfaced_to_the_ui_then_recovers():
    """A transient failure appears as a retry event — the run is visibly retrying,
    not frozen — and the turn still completes."""
    loop = build_loop(llm=_FlakyClient(fail_times=2))
    events = [e async for e in loop.run_turn("hello")]

    retries = [e for e in events if e.type == "retry"]
    assert len(retries) == 2
    assert retries[0].max_attempts == 3
    assert "APIConnectionError" in retries[0].reason

    answer = "".join(e.delta for e in events if e.type == "text_delta")
    assert "recovered" in answer
    assert events[-1].type == "turn_end"
    assert events[-1].stopped is False


@pytest.mark.asyncio
async def test_permanent_failure_ends_the_turn_with_a_visible_error():
    loop = build_loop(llm=_AlwaysFailsClient())
    events = [e async for e in loop.run_turn("hello")]

    error = next(e for e in events if e.type == "error")
    assert "failed after 3 retries" in error.message
    assert events[-1].type == "turn_end", "a failed turn still terminates cleanly"


def test_retry_event_serializes_for_the_wire():
    from app.agent.events import RetryEvent
    from app.agent.serialize import event_to_dict

    payload = event_to_dict(
        RetryEvent(
            attempt=2, max_attempts=3, delay_s=1.5, reason="RateLimitError: slow down"
        )
    )
    assert payload == {
        "type": "retry",
        "attempt": 2,
        "max_attempts": 3,
        "delay_s": 1.5,
        "reason": "RateLimitError: slow down",
    }
