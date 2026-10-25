"""The Think toggle rides on the prompt; it never reconnects the conversation (B-121).

The toggle used to save the conversation's settings and then reconnect, because
a connection fixed its reasoning when it was built. Reconnecting cleared the
transcript and replayed it, so every click blanked and redrew the chat. The
choice now travels with each prompt and applies to that turn.
"""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient
from pydantic import ValidationError

from app import config as config_module
from app import services
from app import ws as ws_module
from app.agent.content import content_text
from app.agent.events import ChatMessage
from app.llm.base import CompletionRequest, CompletionResult, StreamDone
from app.main import app
from app.settings import MemorySecretStore
from app.ws import _CLIENT_MESSAGE_ADAPTER


class _Recorder:
    """A provider client that answers at once and remembers each request."""

    name = "recorder"

    def __init__(self) -> None:
        self.requests: list[CompletionRequest] = []

    async def stream(self, request: CompletionRequest):
        self.requests.append(request)
        yield StreamDone(
            CompletionResult(
                message=ChatMessage(role="assistant", content="ok"),
                stop_reason="end_turn",
            )
        )

    async def aclose(self) -> None:
        return None


@pytest.fixture
def think_session(tmp_path, monkeypatch):
    """A chat session bound to a local model that can switch its thinking."""

    data_dir = tmp_path / "data"
    data_dir.mkdir()
    monkeypatch.setattr(
        config_module,
        "config",
        config_module.config.model_copy(update={"data_dir": data_dir}),
    )
    monkeypatch.setattr(services, "build_secret_store", lambda: MemorySecretStore())
    monkeypatch.setenv("FLOW_AUTH_TOKEN", "think-token")
    services.reset_services()

    with TestClient(app, headers={"Authorization": "Bearer think-token"}) as client:
        created = client.post(
            "/api/v1/providers",
            json={
                "id": "local",
                "name": "Ollama",
                "kind": "ollama",
                "model": "thinker",
                "capabilities": {"tool_calling": True, "reasoning": True},
            },
        )
        assert created.status_code == 201, created.text
        settings = client.get("/api/v1/settings").json()
        settings["selected_provider_id"] = "local"
        settings["onboarding_completed"] = True
        assert client.put("/api/v1/settings", json=settings).status_code == 200
        session = client.post("/api/v1/sessions", json={"mode": "chat"})
        assert session.status_code == 201, session.text
        yield client, session.json()["id"]

    services.reset_services()


def _drain(ws) -> list[dict]:
    """Envelopes up to the turn's end; a refused prompt fails instead of hanging."""

    events = []
    while True:
        event = ws.receive_json()
        events.append(event)
        if (
            event["type"] == "error"
            and event["payload"].get("code") == "invalid_message"
        ):
            raise AssertionError(f"the prompt was refused: {event['payload']}")
        if event["type"] == "run_completed":
            return events


def _turn_request(recorder: _Recorder, prompt: str) -> CompletionRequest:
    """The conversation request whose newest user message is ``prompt``."""

    for request in recorder.requests:
        users = [m for m in request.messages if m.role == "user"]
        if users and content_text(users[-1].content).startswith(prompt):
            return request
    raise AssertionError(f"no request carried {prompt!r}")


def test_the_prompt_carries_the_toggle_strictly():
    parsed = _CLIENT_MESSAGE_ADAPTER.validate_python(
        {"type": "prompt", "text": "hi", "thinking": True}, strict=True
    )
    assert parsed.thinking is True
    with pytest.raises(ValidationError):
        _CLIENT_MESSAGE_ADAPTER.validate_python(
            {"type": "prompt", "text": "hi", "thinking": "true"}, strict=True
        )


def test_think_applies_to_the_turn_it_is_sent_with(think_session, monkeypatch):
    client, session_id = think_session
    recorder = _Recorder()
    monkeypatch.setattr(ws_module, "build_provider_client", lambda *a, **k: recorder)

    with client.websocket_connect(f"/api/v2/ws?session_id={session_id}") as ws:
        assert ws.receive_json()["type"] == "ready"
        ws.send_json({"type": "prompt", "text": "first", "thinking": True})
        _drain(ws)
        ws.send_json({"type": "prompt", "text": "second", "thinking": False})
        _drain(ws)
        # No flag: the conversation keeps the last choice.
        ws.send_json({"type": "prompt", "text": "third"})
        _drain(ws)
        # One connection served all three turns: nothing reconnected.

    on = _turn_request(recorder, "first").reasoning
    off = _turn_request(recorder, "second").reasoning
    kept = _turn_request(recorder, "third").reasoning
    assert on is not None and on.effort is None
    assert off is not None and off.effort == "none"
    assert kept is not None and kept.effort == "none"
