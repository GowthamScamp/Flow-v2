"""Settings promises that what Flow sees on the screen stays on this device.

"Send screenshots to a cloud model" is off until the user agrees, and nothing
read it: every picture computer use and the browser took went to whichever
model the task used. These run a real task over its socket and look at what
the model was sent.
"""

from __future__ import annotations

import base64
import io
import json
import threading
from collections.abc import Iterator
from dataclasses import replace
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any, ClassVar

import pytest
from fastapi.testclient import TestClient
from PIL import Image

from app import config as config_module
from app import services
from app import ws as ws_module
from app.agent.content import ImagePart, content_text
from app.agent.events import ChatMessage, ToolCall
from app.agent.loop import AgentLoop
from app.attachments import AttachmentService
from app.harness.core import tool_content
from app.llm.base import CompletionRequest, CompletionResult, StreamDone
from app.llm.locality import runs_on_this_device
from app.main import app
from app.memory.db import SessionStore
from app.settings import MemorySecretStore, ProviderKind, ProviderProfile
from app.tools.base import Tool, ToolContext, ToolResult
from app.tools.registry import ToolRegistry


def _png(shade: int) -> bytes:
    out = io.BytesIO()
    Image.new("RGB", (4, 4), (shade, 20, 30)).save(out, format="PNG")
    return out.getvalue()


SCREEN = base64.b64encode(_png(10)).decode()
PHOTO = base64.b64encode(_png(200)).decode()


class _Look(Tool):
    name = "computer_look"
    description = "Look."
    parameters: ClassVar[dict[str, object]] = {"type": "object", "properties": {}}

    async def execute(self, args: dict[str, Any], ctx: ToolContext) -> ToolResult:
        del args
        assert ctx.store_image is not None
        kept = await ctx.store_image(base64.b64decode(SCREEN), "image/png")
        return replace(ToolResult.success("A window."), images=(kept,))


class _Model:
    """Looks at the screen when asked to, and keeps every request it was sent."""

    def __init__(self) -> None:
        self.requests: list[CompletionRequest] = []

    async def aclose(self) -> None:
        return None

    async def stream(self, request: CompletionRequest):
        self.requests.append(request)
        newest = request.messages[-1]
        looks = newest.role == "user" and content_text(newest.content).startswith(
            "look"
        )
        yield StreamDone(
            CompletionResult(
                message=ChatMessage(
                    role="assistant",
                    content=None if looks else "Done.",
                    tool_calls=[
                        ToolCall(
                            id=f"c{len(self.requests)}", name=_Look.name, arguments="{}"
                        )
                    ]
                    if looks
                    else [],
                ),
                stop_reason="tool_calls" if looks else "end_turn",
            )
        )

    def pictures(self, start: int = 0) -> list[str]:
        return [
            part.data
            for request in self.requests[start:]
            for message in request.messages
            if isinstance(message.content, list)
            for part in message.content
            if isinstance(part, ImagePart) and part.data
        ]

    def text(self) -> str:
        return "\n".join(
            content_text(message.content) for message in self.requests[-1].messages
        )


class _Ollama:
    """An Ollama that knows one model, on a port of its own."""

    def __init__(self) -> None:
        self.shown: dict[str, Any] = {"capabilities": ["completion", "vision"]}
        self.asked: list[str] = []
        owner = self

        class Handler(BaseHTTPRequestHandler):
            def do_POST(self) -> None:
                body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
                owner.asked.append(f"{self.path} {body.get('model')}")
                payload = json.dumps(owner.shown).encode()
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(payload)))
                self.end_headers()
                self.wfile.write(payload)

            def log_message(self, format: str, *args: object) -> None:
                del format, args

        self._server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.url = f"http://127.0.0.1:{self._server.server_address[1]}"
        self._thread = threading.Thread(target=self._server.serve_forever, daemon=True)
        self._thread.start()

    def close(self) -> None:
        self._server.shutdown()
        self._server.server_close()
        self._thread.join(timeout=5)


@pytest.fixture
def ollama() -> Iterator[_Ollama]:
    server = _Ollama()
    yield server
    server.close()


class _Desk:
    def __init__(self, client: TestClient, model: _Model) -> None:
        self.client = client
        self.model = model

    def allow(self, allowed: bool) -> None:
        settings = self.client.get("/api/v1/settings").json()
        settings["apps"]["cloud_screenshots"] = allowed
        assert self.client.put("/api/v1/settings", json=settings).status_code == 200

    def task(self, provider: dict[str, Any]) -> str:
        created = self.client.post(
            "/api/v1/providers",
            json={
                "id": "chosen",
                "name": "Chosen",
                "capabilities": {"tool_calling": True, "vision": True},
                **provider,
            },
        )
        assert created.status_code == 201, created.text
        settings = self.client.get("/api/v1/settings").json()
        settings["selected_provider_id"] = "chosen"
        settings["onboarding_completed"] = True
        settings["chat"]["auto_titles"] = False
        assert self.client.put("/api/v1/settings", json=settings).status_code == 200
        session = self.client.post("/api/v1/sessions", json={"mode": "chat"})
        assert session.status_code == 201, session.text
        return str(session.json()["id"])

    def say(self, session_id: str, text: str, *files: str) -> None:
        with self.client.websocket_connect(f"/api/v2/ws?session_id={session_id}") as ws:
            assert ws.receive_json()["type"] == "ready"
            ws.send_json({"type": "prompt", "text": text, "attachments": list(files)})
            while True:
                event = ws.receive_json()
                assert event["type"] != "error", event["payload"]
                if event["type"] == "run_completed":
                    assert event["payload"]["status"] == "completed"
                    return


@pytest.fixture
def desk(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[_Desk]:
    data_dir = tmp_path / "data"
    data_dir.mkdir()
    monkeypatch.setattr(
        config_module,
        "config",
        config_module.config.model_copy(update={"data_dir": data_dir}),
    )
    monkeypatch.setattr(services, "build_secret_store", lambda: MemorySecretStore())
    monkeypatch.setenv("FLOW_AUTH_TOKEN", "desk-token")
    services.reset_services()
    model = _Model()

    async def no_apps(*_args: object, **_kwargs: object) -> None:
        return None

    def build(*args: Any, **_kwargs: object) -> AgentLoop:
        registry = ToolRegistry(ToolContext(approve=args[3]))
        registry.register(_Look())
        return AgentLoop(
            llm=model, tools=registry, system_prompt="You.", initial_history=args[5]
        )

    monkeypatch.setattr(ws_module, "_work_apps", no_apps)
    monkeypatch.setattr(ws_module, "build_provider_client", lambda *a, **k: model)
    monkeypatch.setattr(ws_module, "_build_for_mode", build)
    with TestClient(app, headers={"Authorization": "Bearer desk-token"}) as client:
        yield _Desk(client, model)
    services.reset_services()


CLOUD = {"kind": "openrouter", "model": "acme/sees", "api_key": "not-a-real-key"}


def test_a_cloud_model_is_not_sent_the_screen(desk: _Desk) -> None:
    session = desk.task(CLOUD)
    desk.say(session, "look at this")
    assert desk.model.pictures() == []
    assert "A window." in desk.model.text(), "what the tool said still goes"
    assert "Settings → Apps" in desk.model.text(), (
        "and the model can say how to allow it"
    )


def test_once_the_user_agrees_it_is(desk: _Desk) -> None:
    session = desk.task(CLOUD)
    desk.allow(True)
    desk.say(session, "look at this")
    assert desk.model.pictures() == [SCREEN]


def test_turning_it_off_covers_what_was_sent_before(desk: _Desk) -> None:
    # An older turn's picture goes along with every later message.
    session = desk.task(CLOUD)
    desk.allow(True)
    with desk.client.websocket_connect(f"/api/v2/ws?session_id={session}") as ws:
        assert ws.receive_json()["type"] == "ready"
        for text, allowed in (("look at this", False), ("and now?", True)):
            sent = len(desk.model.requests)
            ws.send_json({"type": "prompt", "text": text})
            while ws.receive_json()["type"] != "run_completed":
                pass
            if allowed:
                assert desk.model.pictures(sent) == [], "off, on the same connection"
            else:
                assert desk.model.pictures(sent) == [SCREEN]
            desk.allow(allowed)
        # Turned on again above: it goes once more.
        sent = len(desk.model.requests)
        ws.send_json({"type": "prompt", "text": "and again?"})
        while ws.receive_json()["type"] != "run_completed":
            pass
        assert desk.model.pictures(sent) == [SCREEN]


def test_a_picture_the_user_attached_is_theirs_to_send(desk: _Desk) -> None:
    session = desk.task(CLOUD)
    added = desk.client.post(
        "/api/v1/attachments",
        json={
            "filename": "photo.png",
            "media_type": "image/png",
            "content_base64": PHOTO,
            "session_id": session,
        },
    )
    assert added.status_code == 201, added.text
    desk.say(session, "what is this?", added.json()["id"])
    assert desk.model.pictures() == [PHOTO]


def test_a_model_on_this_device_always_sees_it(desk: _Desk, ollama: _Ollama) -> None:
    session = desk.task(
        {"kind": "ollama", "model": "qwen3-vl:4b", "base_url": ollama.url}
    )
    desk.say(session, "look at this")
    assert desk.model.pictures() == [SCREEN]
    assert ollama.asked == ["/api/show qwen3-vl:4b"]


@pytest.mark.parametrize(
    ("model", "shown"),
    [
        ("qwen3-vl:235b-cloud", {}),
        ("kimi-k2.5:cloud", {}),
        # `ollama cp` gives one of them any name at all.
        ("my-own-name", {"remote_host": "https://ollama.com:443"}),
        ("my-own-name", {"remote_model": "qwen3-vl:235b"}),
    ],
)
def test_ollama_can_run_a_model_in_the_cloud_too(
    desk: _Desk, ollama: _Ollama, model: str, shown: dict[str, Any]
) -> None:
    ollama.shown = {**ollama.shown, **shown}
    session = desk.task({"kind": "ollama", "model": model, "base_url": ollama.url})
    desk.say(session, "look at this")
    assert desk.model.pictures() == []


def test_when_it_cannot_be_told_it_counts_as_the_cloud(
    desk: _Desk, ollama: _Ollama
) -> None:
    session = desk.task(
        {"kind": "ollama", "model": "qwen3-vl:4b", "base_url": ollama.url}
    )
    ollama.close()
    desk.say(session, "look at this")
    assert desk.model.pictures() == []


@pytest.mark.asyncio
async def test_an_ollama_on_another_computer_is_not_this_device() -> None:
    # Settings refuses such an address today; this must not depend on that.
    there = ProviderProfile.model_construct(
        kind=ProviderKind.OLLAMA,
        model="qwen3-vl:4b",
        base_url="http://192.168.1.20:11434",
    )
    assert await runs_on_this_device(there) is False
    assert await runs_on_this_device(None) is False


@pytest.mark.asyncio
async def test_reading_a_task_ahead_sends_no_more_than_a_turn_would(
    tmp_path: Path,
) -> None:
    # A local model's prompt cache is filled with a request of its own.
    store = SessionStore(tmp_path / "s.db")
    service = AttachmentService(store, tmp_path / "attachments")
    session = await store.create_session("chat")
    kept = await service.image_store(session)(_png(10), "image/png")
    asked: list[str] = []

    async def no() -> bool:
        asked.append("asked")
        return False

    loop = AgentLoop(
        llm=_Model(),
        tools=ToolRegistry(ToolContext()),
        system_prompt="You.",
        initial_history=[
            ChatMessage(role="user", content="look"),
            ChatMessage(
                role="assistant",
                tool_calls=[ToolCall(id="c1", name="computer_look", arguments="{}")],
            ),
            ChatMessage(
                role="tool",
                content=tool_content("A window.", (kept,)),
                tool_call_id="c1",
                name="computer_look",
            ),
        ],
    )
    loop.set_content_resolver(
        service.resolver(vision=True, pdf=None, may_send_screens=no)
    )

    request = await loop.prefill_request()

    assert request is not None and asked == ["asked"]
    assert not any(
        isinstance(part, ImagePart)
        for message in request.messages
        if isinstance(message.content, list)
        for part in message.content
    )
