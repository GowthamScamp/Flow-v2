"""A local model reads as little as possible before it answers (ADR-036).

On a CPU, reading the prompt is most of the wait. These cover what keeps that
reading short: a stable prompt prefix Ollama's cache can reuse, a prepared
conversation, thinking only when asked, and no side request evicting the cache.
"""

from __future__ import annotations

import pytest

from app.agent.content import TextPart, content_text
from app.agent.events import ChatMessage, PlanStep
from app.agent.factory import build_loop
from app.agent.loop import AgentLoop
from app.agent.plan import PlanStore
from app.llm.ollama_client import OllamaClient
from app.llm.ollama_runtime import OllamaRuntime
from app.llm.provider_service import ProviderRuntimeService
from app.memory.db import SessionStore
from app.settings import (
    ConversationSettings,
    MemorySecretStore,
    ProviderCapabilities,
    ProviderProfile,
    SettingsService,
    SettingsStore,
)
from app.tools.base import ToolContext
from app.tools.echo import EchoTool
from app.tools.registry import ToolRegistry
from app.ws import _Connection, _conversation_reasoning
from tests.ollama_fakes import FakeOllama

PROFILE = ProviderProfile(
    id="local",
    name="Ollama",
    kind="ollama",
    base_url="http://127.0.0.1:11434",
    model="m",
)


class _Recorder:
    """An LLM client that records each request and answers at once."""

    name = "recorder"

    def __init__(self) -> None:
        self.requests = []

    async def stream(self, request):
        from app.llm.base import CompletionResult, StreamDone

        self.requests.append(request)
        yield StreamDone(
            CompletionResult(
                message=ChatMessage(role="assistant", content="ok"),
                stop_reason="end_turn",
            )
        )


# -- a stable prefix ----------------------------------------------------------------


@pytest.mark.asyncio
async def test_recollections_and_the_plan_ride_on_the_newest_message():
    client = _Recorder()
    plan = PlanStore()
    tools = ToolRegistry(ToolContext())
    tools.register(EchoTool())
    loop = AgentLoop(client, tools, "You are a test agent.", plan=plan)
    plan.set([PlanStep(text="Read the code")])
    loop.set_recollections(["The user prefers short answers."])

    [_ async for _ in loop.run_turn("first question")]

    [request] = client.requests
    system = [m for m in request.messages if m.role == "system"]
    # Only the mode's own prompt is a system message: Ollama folds every system
    # message into the top one, so a changing insert re-read everything.
    assert len(system) == 1
    assert "short answers" not in content_text(system[0].content)
    newest = request.messages[-1]
    assert newest.role == "user"
    text = content_text(newest.content)
    assert text.startswith("first question\n\n<context>\n")
    assert "The user prefers short answers." in text
    assert "- [pending] Read the code" in text
    assert text.endswith("</context>")
    # The durable history keeps the message as the user wrote it.
    assert loop.history[1].content == "first question"


@pytest.mark.asyncio
async def test_an_earlier_message_keeps_the_context_it_was_sent_with():
    client = _Recorder()
    loop = build_loop(llm=client)
    loop.set_recollections(["First recollection."])
    [_ async for _ in loop.run_turn("one")]
    loop.set_recollections(["Second recollection."])
    [_ async for _ in loop.run_turn("two")]

    first, second = client.requests
    # Everything the first request sent is, word for word, the start of the
    # second: the prefix Ollama's cache holds is reused, not re-read.
    assert second.messages[: len(first.messages)] == first.messages
    assert "Second recollection." in content_text(second.messages[-1].content)
    assert "Second recollection." not in content_text(second.messages[1].content)


@pytest.mark.asyncio
async def test_context_on_a_message_with_attachments_is_a_text_part():
    client = _Recorder()
    loop = build_loop(llm=client)
    loop.set_recollections(["A recollection."])

    [_ async for _ in loop.run_turn([TextPart(text="look at this")])]

    content = client.requests[0].messages[-1].content
    assert isinstance(content, list)
    assert content[0] == TextPart(text="look at this")
    assert content[-1].text.startswith("<context>")


@pytest.mark.asyncio
async def test_the_prefill_request_is_the_next_turns_prefix():
    client = _Recorder()
    loop = build_loop(llm=client)
    [_ async for _ in loop.run_turn("one")]

    prepared = await loop.prefill_request()
    [_ async for _ in loop.run_turn("two")]

    assert prepared is not None
    turn = client.requests[-1]
    assert prepared.messages[:-1] == turn.messages[:-1]
    assert prepared.messages[-1] == ChatMessage(role="user", content=".")
    assert prepared.tools == turn.tools
    assert prepared.max_tokens == 1


# -- prefill ------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_prefill_sends_the_turns_payload_and_generates_one_token():
    fake = FakeOllama()
    async with fake.client() as http:
        client = OllamaClient(
            model="m",
            client=http,
            context_window=32_768,
            keep_alive=-1,
            supports_reasoning=True,
            supports_tools=True,
        )
        loop = build_loop(llm=client)
        [_ async for _ in loop.run_turn("hello")]
        prepared = await loop.prefill_request()
        assert prepared is not None
        tokens = await client.prefill(prepared)

    turn, prefill = fake.bodies("/api/chat")
    assert tokens == 42
    assert prefill["stream"] is False
    assert prefill["options"]["num_predict"] == 1
    for key in ("model", "tools", "think", "keep_alive"):
        assert prefill.get(key) == turn.get(key), key
    assert prefill["options"]["num_ctx"] == turn["options"]["num_ctx"] == 32_768
    assert prefill["messages"][: len(turn["messages"])] == turn["messages"]


# -- the Think toggle -----------------------------------------------------------------

THINKER = PROFILE.model_copy(
    update={"capabilities": ProviderCapabilities(reasoning=True)}
)


def test_the_think_toggle_turns_local_thinking_on_and_off():
    on = _conversation_reasoning(ConversationSettings(thinking=True), THINKER)
    off = _conversation_reasoning(ConversationSettings(thinking=False), THINKER)
    unset = _conversation_reasoning(ConversationSettings(), THINKER)

    assert on is not None and on.effort is None
    assert off is not None and off.effort == "none"
    # No preference: the client's default, off unless the user wants it everywhere.
    assert unset is None


def test_the_toggle_never_asks_a_model_that_must_think_to_stop():
    mandatory = PROFILE.model_copy(
        update={
            "capabilities": ProviderCapabilities(
                reasoning=True, reasoning_mandatory=True
            )
        }
    )

    assert (
        _conversation_reasoning(ConversationSettings(thinking=False), mandatory) is None
    )


def test_a_conversation_effort_still_applies_without_the_toggle():
    chosen = _conversation_reasoning(ConversationSettings(effort="high"), THINKER)

    assert chosen is not None and chosen.effort == "high"


# -- the connection ------------------------------------------------------------------


class _Socket:
    def __init__(self) -> None:
        self.events: list[dict[str, object]] = []

    async def send_json(self, value: dict[str, object]) -> None:
        self.events.append(value)


def _service(tmp_path, fake: FakeOllama) -> ProviderRuntimeService:
    settings = SettingsService(
        SettingsStore(tmp_path / "settings.db"), MemorySecretStore()
    )
    service = ProviderRuntimeService(settings, manage_local_models=True)
    service.ollama = OllamaRuntime(tmp_path, http=fake.client(), locate=lambda: None)
    return service


@pytest.mark.asyncio
async def test_a_turn_loads_the_model_first_and_says_so(tmp_path):
    fake = FakeOllama()
    store = SessionStore(tmp_path / "sessions.db")
    session = await store.create_session("chat")
    socket = _Socket()
    async with fake.client() as http:
        client = OllamaClient(
            model="m", client=http, context_window=32_768, supports_tools=True
        )
        connection = _Connection(
            socket,
            build_loop(llm=client),
            store=store,
            session_id=session,
            mode="chat",
            audit_enabled=False,
        )
        connection.configure_local_model(
            PROFILE, _service(tmp_path, fake), client, prepare=False
        )
        await connection.run_prompt("hello")

    statuses = [
        (event["payload"]["state"], event["payload"]["model"])
        for event in socket.events
        if event["type"] == "model_status"
    ]
    assert statuses == [("loading", "m"), ("ready", "m")]
    # Loaded before the chat request, with the context the chat request uses
    # (a different num_ctx would reload it), and one warm-up token.
    assert fake.paths("POST") == ["/api/generate", "/api/chat"]
    assert fake.bodies("/api/generate")[0]["options"] == {
        "num_ctx": 32_768,
        "num_predict": 1,
    }


@pytest.mark.asyncio
async def test_opening_a_conversation_reads_it_into_the_cache(tmp_path, monkeypatch):
    monkeypatch.setattr("app.ws.PREPARE_DELAY_S", 0.0)
    fake = FakeOllama()
    store = SessionStore(tmp_path / "sessions.db")
    session = await store.create_session("chat")
    async with fake.client() as http:
        client = OllamaClient(
            model="m", client=http, context_window=32_768, supports_tools=True
        )
        connection = _Connection(
            _Socket(),
            build_loop(llm=client),
            store=store,
            session_id=session,
            mode="chat",
            audit_enabled=False,
        )
        connection.configure_local_model(
            PROFILE, _service(tmp_path, fake), client, prepare=True
        )
        connection.start_preparing()
        task = connection._prepare_task
        assert task is not None
        await task

    [prefill] = fake.bodies("/api/chat")
    assert prefill["stream"] is False
    assert prefill["options"]["num_predict"] == 1
    assert prefill["messages"][-1] == {"role": "user", "content": "."}


@pytest.mark.asyncio
async def test_research_is_not_prepared(tmp_path):
    fake = FakeOllama()
    async with fake.client() as http:
        client = OllamaClient(model="m", client=http)
        connection = _Connection(_Socket(), build_loop(llm=client), mode="research")
        connection.configure_local_model(
            PROFILE, _service(tmp_path, fake), client, prepare=True
        )
        connection.start_preparing()

    assert connection._prepare_task is None


@pytest.mark.asyncio
async def test_a_failed_repository_map_fails_no_turn(tmp_path):
    """The map is optional; a failure kept in the shared setup failed every
    later turn of the conversation (B-106)."""

    store = SessionStore(tmp_path / "sessions.db")
    session = await store.create_session("coding")
    client = _Recorder()
    connection = _Connection(
        _Socket(),
        build_loop(llm=client),
        store=store,
        session_id=session,
        mode="coding",
        audit_enabled=False,
    )
    calls = 0

    async def broken_map() -> None:
        nonlocal calls
        calls += 1
        raise RuntimeError("the graph could not be read")

    connection.set_before_first_turn(broken_map)

    await connection.run_prompt("first")
    await connection.run_prompt("second")

    assert calls == 1
    assert len(client.requests) == 2


@pytest.mark.asyncio
async def test_a_local_model_writes_no_title(tmp_path):
    store = SessionStore(tmp_path / "sessions.db")
    session = await store.create_session("chat", "hello")
    client = _Recorder()
    settings = SettingsService(
        SettingsStore(tmp_path / "settings.db"), MemorySecretStore()
    )
    connection = _Connection(
        _Socket(),
        build_loop(llm=client),
        store=store,
        session_id=session,
        mode="chat",
        audit_enabled=False,
        settings_service=settings,
    )
    connection.disable_model_titles()

    await connection.suggest_title("hello")

    assert client.requests == []
    assert (await store.get_session(session)).title == "hello"
