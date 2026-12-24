"""
The production WebSocket: `/api/v2/ws` drives the agent loop and streams its
events to the browser as versioned envelopes.

Uses Starlette's TestClient WebSocket support — a real round trip through the
FastAPI app, the connection manager, and the loop, with the mock LLM (no key).
The React frontend consumes exactly these serialized shapes.

These tests previously ran against the retired `/ws/chat` route, which spoke an
unwrapped, differently-named event vocabulary that the shipped app never used.
Every event here is an envelope — `{version, type, session_id, run_id, sequence,
payload}` — and the v2 names differ from the internal ones: a text chunk is
`message_delta`, a tool call is `tool_started` / `tool_completed`, a plan is
`plan_updated`, and a turn ends with exactly one `run_completed`.
"""

from __future__ import annotations

import sqlite3
import warnings

import pytest

# Silence the TestClient httpx-deprecation notice; unrelated to what we test.
warnings.filterwarnings("ignore", category=DeprecationWarning)

from starlette.testclient import TestClient  # noqa: E402

from app.main import app  # noqa: E402
from app.memory.db import SessionStore  # noqa: E402


def _session(client, mode: str = "skeleton") -> str:
    """Create the session first — v2 refuses to invent one for you."""
    created = client.post("/api/v1/sessions", json={"mode": mode})
    assert created.status_code == 201, created.text
    return created.json()["id"]


def _drain_turn(ws) -> list[dict]:
    """Collect envelopes until (and including) the single run_completed."""
    events = []
    while True:
        msg = ws.receive_json()
        events.append(msg)
        if msg["type"] == "run_completed":
            return events


def _payloads(events: list[dict], type_: str) -> list[dict]:
    return [e["payload"] for e in events if e["type"] == type_]


@pytest.mark.usefixtures("scripted_headless")
def test_ws_skeleton_streams_a_full_turn():
    client = TestClient(app)
    session_id = _session(client)
    with client.websocket_connect(f"/api/v2/ws?session_id={session_id}") as ws:
        ready = ws.receive_json()
        assert ready["type"] == "ready"
        assert ready["version"] == "2.0"
        assert ready["session_id"] == session_id
        assert ready["payload"]["mode"] == "skeleton"
        assert "llm" in ready["payload"]["adapters"]

        ws.send_json({"type": "prompt", "text": "hello"})
        events = _drain_turn(ws)

        types = [e["type"] for e in events]
        # The skeleton mock calls echo, then streams a final answer.
        assert "tool_started" in types
        assert "tool_completed" in types
        assert "message_delta" in types
        assert types[-1] == "run_completed"
        assert types.count("run_completed") == 1, "exactly one terminal event per turn"

        # The tool call is the echo tool, and its result is serialized with ok.
        started = _payloads(events, "tool_started")[0]
        assert started["name"] == "echo"
        assert isinstance(started["arguments"], dict)
        completed = _payloads(events, "tool_completed")[0]
        assert completed["ok"] is True
        # The result must name the call it answers, so repeated calls to one
        # tool cannot be paired to the wrong card.
        assert completed["tool_call_id"] == started["tool_call_id"]

        # The streamed answer reassembles from the message_delta chunks.
        answer = "".join(p["delta"] for p in _payloads(events, "message_delta"))
        assert "hello from the loop" in answer


@pytest.mark.usefixtures("scripted_headless")
def test_ws_envelopes_carry_a_monotonic_sequence_for_replay():
    """The client drops frames it has already seen by (run_id, sequence).

    A sequence that repeats or moves backwards would make a valid later replay
    disappear from the transcript.
    """
    client = TestClient(app)
    session_id = _session(client)
    with client.websocket_connect(f"/api/v2/ws?session_id={session_id}") as ws:
        ready = ws.receive_json()
        ws.send_json({"type": "prompt", "text": "hi"})
        events = [ready, *_drain_turn(ws)]

    sequences = [e["sequence"] for e in events]
    assert sequences == sorted(sequences)
    assert len(set(sequences)) == len(sequences)


@pytest.mark.usefixtures("scripted_headless")
def test_ws_usage_event_is_serialized_with_nested_usage():
    client = TestClient(app)
    session_id = _session(client)
    with client.websocket_connect(f"/api/v2/ws?session_id={session_id}") as ws:
        assert ws.receive_json()["type"] == "ready"
        ws.send_json({"type": "prompt", "text": "hi"})
        events = _drain_turn(ws)

    usage = _payloads(events, "usage")[0]
    assert set(usage["usage"]) == {"prompt_tokens", "completion_tokens", "total_tokens"}
    assert usage["context_budget"] > 0


@pytest.mark.usefixtures("scripted_headless")
def test_ws_history_persists_across_prompts(monkeypatch):
    """Same socket == same conversation: the loop keeps its history, so a second
    prompt sees the first (the mock holds on its last scripted turn)."""
    from app.agent.content import content_text
    from app.llm.mock_client import MockLLMClient

    asked: list[list[str]] = []
    scripted = MockLLMClient.stream

    async def recording(self, request):
        asked.append(
            [content_text(m.content) for m in request.messages if m.role == "user"]
        )
        async for event in scripted(self, request):
            yield event

    monkeypatch.setattr(MockLLMClient, "stream", recording)
    client = TestClient(app)
    session_id = _session(client)
    with client.websocket_connect(f"/api/v2/ws?session_id={session_id}") as ws:
        assert ws.receive_json()["type"] == "ready"
        ws.send_json({"type": "prompt", "text": "first"})
        first = _drain_turn(ws)
        ws.send_json({"type": "prompt", "text": "second"})
        second = _drain_turn(ws)

    # A second turn completes cleanly (no crash, ends properly) and is a
    # distinct run from the first.
    assert second[-1]["type"] == "run_completed"
    assert first[-1]["run_id"] != second[-1]["run_id"]
    # What the model was sent for the second prompt still holds the first.
    assert asked[0] == ["first"]
    assert asked[-1] == ["first", "second"]


@pytest.mark.asyncio
async def test_reasoning_deltas_are_batched_ordered_and_replayable(
    tmp_path, monkeypatch
):
    """Reasoning uses the same durable, ordered path as answer deltas."""

    from app.agent.events import (
        ChatMessage,
        ReasoningDeltaEvent,
        TextDeltaEvent,
        TurnEndEvent,
    )
    from app.memory.db import SessionStore
    from app.ws import _Connection

    class RecordingSocket:
        def __init__(self):
            self.events = []

        async def send_json(self, value):
            self.events.append(value)

    class ReasoningLoop:
        def take_steering(self) -> list[str]:
            return []

        def background_commands(self) -> list[str]:
            return []

        async def stop_background_commands(self) -> None:
            return None

        def __init__(self):
            self.history = [ChatMessage(role="system", content="system")]

        #: The coding run shares one step budget (batch 6).
        max_turns = 25
        steps_taken = 1

        async def run_turn(self, _text, *, cancel=None, max_turns=None):
            yield ReasoningDeltaEvent(delta="first ")
            yield ReasoningDeltaEvent(delta="second")
            yield TextDeltaEvent(delta="answer")
            yield TurnEndEvent(stopped=True)

    # Force both reasoning tokens into one frame independently of host load.
    monkeypatch.setattr("app.ws._TEXT_FLUSH_INTERVAL_S", 60.0)
    socket = RecordingSocket()
    store = SessionStore(tmp_path / "reasoning-ws.db")
    session_id = await store.create_session("skeleton")
    connection = _Connection(
        socket,
        ReasoningLoop(),
        store=store,
        session_id=session_id,
        audit_enabled=False,
    )

    await connection.run_prompt("question")

    streamed = [
        event
        for event in socket.events
        if event["type"] in {"thinking_delta", "message_delta"}
    ]
    assert [event["type"] for event in streamed] == [
        "thinking_delta",
        "message_delta",
    ]
    assert streamed[0]["payload"]["delta"] == "first second"

    terminal = next(
        event for event in socket.events if event["type"] == "run_completed"
    )
    assert terminal["payload"]["stopped"] is True
    assert terminal["payload"]["status"] == "cancelled"
    assert socket.events.index(streamed[0]) < socket.events.index(terminal)

    stored = await store.run_events(streamed[0]["run_id"], after_sequence=-1)
    replayed = [row for row in stored if row.event_type == "thinking_delta"]
    assert len(replayed) == 1
    assert replayed[0].payload == streamed[0]


@pytest.mark.usefixtures("scripted_headless")
def test_ws_session_mode_wins_over_the_query_string():
    """The stored session decides its own mode.

    Mode is immutable after creation, so letting a query parameter override it
    would let a reconnect quietly run a research conversation as coding.
    """
    client = TestClient(app)
    session_id = _session(client)
    with client.websocket_connect(
        f"/api/v2/ws?session_id={session_id}&mode=nonsense"
    ) as ws:
        ready = ws.receive_json()
        assert ready["type"] == "ready"
        assert ready["payload"]["mode"] == "skeleton"


# ---- The control channel (Stop, plan, diff review) --------------------------


def test_ws_plan_event_is_serialized_for_the_checklist(tmp_path):
    """A coding session's plan reaches the browser as a `plan` event whose steps
    carry text + status — what the UI renders as a ticking checklist."""
    from app.agent.events import PlanEvent, PlanStep
    from app.agent.plan import PlanStore
    from app.agent.serialize import event_to_dict

    store = PlanStore()
    store.set([PlanStep(text="Read the file", status="done"), PlanStep(text="Fix it")])
    payload = event_to_dict(PlanEvent(steps=store.steps))

    assert payload["type"] == "plan"
    assert payload["steps"] == [
        {"text": "Read the file", "status": "done"},
        {"text": "Fix it", "status": "pending"},
    ]


def _coding_session(tmp_path):
    """A provider-bound coding session plus a materialized sample workspace.

    v2 refuses to start a coding run without a provider snapshot, so the session
    has to be created the way the workbench creates it. The REST endpoint will
    not do it here — it requires a provider already selected in settings — so
    the row is written directly, exactly as `test_ws_search_profiles` does.
    """
    import asyncio

    from app import config as config_module
    from app import services
    from app.memory.db import SessionStore
    from app.settings import ProviderProfileCreate
    from tests.sample_repo import materialize_sample

    materialize_sample(tmp_path)
    service = services.get_settings_service()
    service.create_provider(
        ProviderProfileCreate(
            id="demo-provider",
            name="Demo provider",
            kind="ollama",
            model="demo-model",
            capabilities={"tool_calling": True},
        )
    )
    provider = service.get_provider_profile("demo-provider")
    session_id = asyncio.run(
        SessionStore(config_module.config.db_path).create_session(
            "coding",
            "Demo workflow",
            provider_profile_id=provider.id,
            provider_snapshot=provider.model_dump(
                mode="json",
                exclude={"secret_ref", "api_key_configured", "api_key_masked"},
            ),
            permission_snapshot={"mode": "supervised"},
        )
    )
    return session_id


def test_ws_demo_mode_runs_the_real_coding_workflow(tmp_path, monkeypatch):
    """`demo=1` swaps in the scripted scenario so the browser can drive a genuine
    coding run — plan, diff review, verification — with no API key. Without it the
    generic mock only knows the echo script.

    This is the one end-to-end agentic test: it approves a real diff and asserts
    the edit actually landed on disk.
    """
    import app.config as config_module
    from app import services

    monkeypatch.setenv("DATA_DIR", str(tmp_path / "data"))
    (tmp_path / "data").mkdir()
    monkeypatch.setattr(config_module, "config", config_module.load_config())
    services.reset_services()
    try:
        workspace = tmp_path / "workspace"
        workspace.mkdir()
        session_id = _coding_session(workspace)

        client = TestClient(app)
        url = (
            f"/api/v2/ws?session_id={session_id}&demo=1"
            f"&workspace={workspace.as_posix()}"
        )
        with client.websocket_connect(url) as ws:
            ready = ws.receive_json()
            assert ready["type"] == "ready", ready.get("payload")
            assert ready["payload"]["demo"] is True
            assert ready["payload"]["adapters"]["llm"] == "demo-script"

            ws.send_json({"type": "prompt", "text": "Fix the overdraft bug."})

            events, approved = [], False
            while True:
                msg = ws.receive_json()
                events.append(msg)
                if msg["type"] == "approval_required":
                    payload = msg["payload"]
                    if payload["kind"] == "write":
                        # The review gate hands us a real unified diff to approve.
                        assert "-" in payload["detail"] and "+" in payload["detail"]
                        assert payload["proposed_content"] is not None
                        approved = True
                    else:
                        # Running the tests needs no network, so it does not ask
                        # about it (ADR-048).
                        raise AssertionError(
                            f"unexpected approval kind: {payload['kind']}"
                        )
                    ws.send_json(
                        {"type": "approval", "id": payload["id"], "approved": True}
                    )
                if msg["type"] == "run_completed":
                    break

        assert approved, "a file edit must be reviewed before it lands"
        assert any(e["type"] == "plan_updated" for e in events), (
            "the plan must reach the client"
        )
        # The approved edit really landed on disk.
        assert "InsufficientFunds" in (workspace / "bank.py").read_text(
            encoding="utf-8"
        )
    finally:
        services.reset_services()


@pytest.mark.usefixtures("scripted_headless")
def test_ws_stop_message_is_accepted_while_idle():
    """A Stop with no turn in flight is a harmless no-op — the socket stays usable."""
    client = TestClient(app)
    session_id = _session(client)
    with client.websocket_connect(f"/api/v2/ws?session_id={session_id}") as ws:
        assert ws.receive_json()["type"] == "ready"
        ws.send_json({"type": "stop"})
        # The connection still serves a normal turn afterwards.
        ws.send_json({"type": "prompt", "text": "hello"})
        events = _drain_turn(ws)
        assert events[-1]["type"] == "run_completed"


@pytest.mark.usefixtures("scripted_headless")
def test_ws_run_completed_carries_the_stopped_flag():
    """Every terminal event says whether the run completed or was cancelled, so
    the UI can label a stopped run differently from a finished one."""
    client = TestClient(app)
    session_id = _session(client)
    with client.websocket_connect(f"/api/v2/ws?session_id={session_id}") as ws:
        assert ws.receive_json()["type"] == "ready"
        ws.send_json({"type": "prompt", "text": "hello"})
        events = _drain_turn(ws)

    terminal = events[-1]["payload"]
    assert terminal["stopped"] is False
    assert terminal["status"] == "completed"
    assert terminal["outcome"] == "success"


@pytest.mark.usefixtures("scripted_headless")
def test_ws_malformed_message_is_rejected_without_wedging_the_socket():
    """Forward-compatibility plus input hygiene.

    v2 validates every client message against a strict schema. An unrecognised
    or malformed one must be answered and discarded, never allowed to leave the
    connection unusable.
    """
    client = TestClient(app)
    session_id = _session(client)
    with client.websocket_connect(f"/api/v2/ws?session_id={session_id}") as ws:
        assert ws.receive_json()["type"] == "ready"
        ws.send_json({"type": "from_the_future", "payload": 1})
        # `capabilities_updated` is pushed unprompted once the runtime settles,
        # so read past it rather than assuming the next frame is the answer.
        rejected = ws.receive_json()
        while rejected["type"] == "capabilities_updated":
            rejected = ws.receive_json()
        assert rejected["type"] == "error"
        assert rejected["payload"]["code"] == "invalid_message"

        ws.send_json({"type": "prompt", "text": "hello"})
        assert _drain_turn(ws)[-1]["type"] == "run_completed"


def _answer(ws) -> dict:
    """The next frame that is not the runtime's unprompted capability update."""

    frame = ws.receive_json()
    while frame["type"] == "capabilities_updated":
        frame = ws.receive_json()
    return frame


@pytest.mark.usefixtures("scripted_headless")
def test_a_frame_that_is_not_json_text_is_answered_and_the_socket_kept():
    # B-074. Only a disconnect was caught around the receive loop, so a frame
    # that was not JSON text ended the session with code 1011, unexplained.
    client = TestClient(app)
    session_id = _session(client)
    with client.websocket_connect(f"/api/v2/ws?session_id={session_id}") as ws:
        assert ws.receive_json()["type"] == "ready"
        ws.send_text("{not json")
        assert _answer(ws)["payload"]["code"] == "invalid_message"
        ws.send_bytes(b"\x00\x01")
        assert _answer(ws)["payload"]["code"] == "invalid_message"

        ws.send_json({"type": "prompt", "text": "hello"})
        assert _drain_turn(ws)[-1]["type"] == "run_completed"


@pytest.mark.usefixtures("scripted_headless")
def test_a_storage_failure_handling_a_message_is_reported_not_fatal(monkeypatch):
    client = TestClient(app)
    session_id = _session(client)

    async def broken(self, session_id, seq):
        raise sqlite3.OperationalError("disk I/O error")

    monkeypatch.setattr(SessionStore, "select_branch", broken)
    with client.websocket_connect(f"/api/v2/ws?session_id={session_id}") as ws:
        assert ws.receive_json()["type"] == "ready"
        ws.send_json({"type": "select_branch", "seq": 1})
        failed = _answer(ws)
        assert failed["type"] == "error"
        assert failed["payload"]["code"] == "internal_error"
        assert failed["payload"]["fatal"] is False
        assert "disk I/O" not in failed["payload"]["message"]

        ws.send_json({"type": "prompt", "text": "hello"})
        assert _drain_turn(ws)[-1]["type"] == "run_completed"
