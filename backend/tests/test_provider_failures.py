"""What a user meets when a model provider misbehaves.

Each of these once ended in lost work or in advice that could not help: two tool
calls merged into one, a task that could never be continued, "re-enter your key"
for a key that was accepted.
"""

from __future__ import annotations

import asyncio
import json
from collections.abc import AsyncIterator

import httpx
import pytest

from app.agent.events import ChatMessage, ToolCall
from app.harness.core import failure_code
from app.llm.base import CompletionRequest, CompletionResult, StreamEvent
from app.llm.errors import ProviderConnectionError
from app.llm.http_utils import ToolCallAccumulator, to_openai_messages
from app.llm.ollama_client import OllamaClient
from app.llm.openrouter_client import OpenRouterClient
from app.llm.provider_service import ProviderRuntimeService
from app.settings import (
    MemorySecretStore,
    ProviderProfileCreate,
    SettingsService,
    SettingsStore,
)

HELLO = CompletionRequest(messages=[ChatMessage(role="user", content="hello")])


async def _result(stream: AsyncIterator[StreamEvent]) -> CompletionResult:
    async for event in stream:
        if event.type == "done":
            return event.result
    raise AssertionError("the stream did not end")


async def _openrouter(response: httpx.Response) -> CompletionResult:
    async def handler(_request: httpx.Request) -> httpx.Response:
        return response

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as http:
        client = OpenRouterClient(
            api_key="secret-key", model="vendor/model", client=http, max_retries=0
        )
        return await _result(client.stream(HELLO))


# -- several tool calls in one answer ---------------------------------------------


def test_whole_calls_that_share_an_index_stay_separate_calls():
    # Ollama sends each call whole, and some of its models' calls all say
    # index 0. The second used to overwrite the first's arguments.
    calls = ToolCallAccumulator(id_prefix="ollama_call")
    calls.add([{"function": {"name": "read_file", "arguments": {"file_path": "a"}}}])
    calls.add([{"function": {"name": "read_file", "arguments": {"file_path": "b"}}}])
    calls.add([{"function": {"index": 0, "name": "list_dir", "arguments": {}}}])

    done = calls.finish()

    assert [(call.name, json.loads(call.arguments)) for call in done] == [
        ("read_file", {"file_path": "a"}),
        ("read_file", {"file_path": "b"}),
        ("list_dir", {}),
    ]
    assert len({call.id for call in done}) == 3
    # The next reply's first call is another call: outputs are kept by id (B-318).
    after = ToolCallAccumulator(id_prefix="ollama_call")
    after.add([{"function": {"name": "read_file", "arguments": {}}}])
    assert after.finish()[0].id not in {call.id for call in done}


def test_fragments_with_ids_of_their_own_at_one_index_stay_separate_calls():
    calls = ToolCallAccumulator()
    calls.add([{"index": 0, "id": "x", "function": {"name": "grep"}}])
    calls.add([{"index": 0, "function": {"arguments": '{"pattern":'}}])
    calls.add([{"index": 0, "function": {"arguments": '"one"}'}}])
    calls.add([{"index": 0, "id": "y", "function": {"name": "grep"}}])
    calls.add([{"index": 0, "function": {"arguments": '{"pattern":"two"}'}}])

    assert [(call.id, call.arguments) for call in calls.finish()] == [
        ("x", '{"pattern":"one"}'),
        ("y", '{"pattern":"two"}'),
    ]


def test_a_call_whose_id_and_name_repeat_with_every_fragment_is_one_call():
    calls = ToolCallAccumulator()
    for part in ('{"a"', ":1}"):
        calls.add(
            [{"index": 0, "id": "x", "function": {"name": "t", "arguments": part}}]
        )

    assert [(call.name, call.arguments) for call in calls.finish()] == [
        ("t", '{"a":1}')
    ]


# -- a history that can always be sent again ----------------------------------------


@pytest.mark.parametrize("broken", ['{"path": "a.py", "content": "half', "[1]", ""])
def test_a_cut_off_tool_call_does_not_make_the_task_unsendable(broken: str):
    history = [
        ChatMessage(
            role="assistant",
            tool_calls=[ToolCall(id="c1", name="write_file", arguments=broken)],
        ),
        ChatMessage(role="tool", tool_call_id="c1", content="ERROR: not JSON"),
    ]

    sent = to_openai_messages(history)[0]["tool_calls"][0]["function"]["arguments"]

    assert json.loads(sent) == {}


# -- naming the failure -------------------------------------------------------------


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "error",
    [
        {
            "code": 400,
            "message": "This endpoint's maximum context length is 131072 tokens. "
            "However, you requested about 150000 tokens.",
        },
        {
            "code": 400,
            "message": "Provider returned error",
            "metadata": {
                "raw": '{"error":{"message":"prompt is too long: 205000 tokens"}}'
            },
        },
    ],
)
async def test_a_request_too_long_for_the_model_is_named_as_that(error):
    result = await _openrouter(httpx.Response(400, json={"error": error}))

    assert failure_code(result) == "provider_context_length"
    assert "larger context" in (result.error or "")
    # The upstream's own body can repeat the prompt, so it is never shown.
    assert "205000" not in (result.error or "")


@pytest.mark.asyncio
async def test_a_token_rate_limit_is_not_mistaken_for_a_long_request():
    result = await _openrouter(
        httpx.Response(
            429,
            json={"error": {"code": 429, "message": "Too many tokens per minute"}},
        )
    )

    assert failure_code(result) == "provider_rate_limited"


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("message", "metadata", "code"),
    [
        (
            "Your chosen model requires moderation and your input was flagged",
            {},
            "provider_refused",
        ),
        ("Key limit exceeded (total limit)", {}, "provider_payment_required"),
        # OpenRouter's typed fields decide where it sends them, whatever words
        # come with them.
        (
            "Workspace budget exceeded",
            {"limit_source": "openrouter_workspace_budget"},
            "provider_payment_required",
        ),
        (
            "Blocked by your organisation",
            {"error_type": "content_policy_violation"},
            "provider_refused",
        ),
        (
            "This key is not allowed to use this model",
            {"error_type": "permission_denied"},
            "provider_refused",
        ),
        (
            "Not permitted",
            {
                "error_type": "permission_denied",
                "limit_source": "openrouter_key_limit",
            },
            "provider_payment_required",
        ),
        (
            "Over the limit of what may be asked",
            {"error_type": "content_policy_violation"},
            "provider_refused",
        ),
    ],
)
async def test_a_403_with_an_accepted_key_does_not_blame_the_key(
    message, metadata, code
):
    result = await _openrouter(
        httpx.Response(
            403,
            json={"error": {"code": 403, "message": message, "metadata": metadata}},
        )
    )

    assert failure_code(result) == code
    assert message in (result.error or "")
    assert "rejected the API key" not in (result.error or "")


@pytest.mark.asyncio
async def test_ollama_names_a_request_that_does_not_fit():
    async def handler(_request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            400, json={"error": "the input length exceeds the context length"}
        )

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as http:
        client = OllamaClient(model="local:latest", client=http, max_retries=0)
        result = await _result(client.stream(HELLO))

    assert failure_code(result) == "provider_context_length"


# -- a connection that drops --------------------------------------------------------


@pytest.mark.asyncio
async def test_an_answer_cut_off_by_the_connection_says_what_to_do():
    async def handler(request: httpx.Request) -> httpx.Response:
        raise httpx.ReadError("", request=request)

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as http:
        local = await _result(
            OllamaClient(model="m", client=http, max_retries=0).stream(HELLO)
        )
        cloud = await _result(
            OpenRouterClient(api_key="k", model="m", client=http, max_retries=0).stream(
                HELLO
            )
        )

    assert "smaller model" in (local.error or "")
    assert "dropped before it finished" in (cloud.error or "")
    assert "internet connection" in (cloud.error or "")


# -- a local Ollama ------------------------------------------------------------------


class _LocalOllama:
    """A real server on this computer, as an Ollama the client connects to."""

    def __init__(self) -> None:
        self.base_url = ""
        self._server: asyncio.Server | None = None

    async def __aenter__(self) -> _LocalOllama:
        self._server = await asyncio.start_server(self._answer, "127.0.0.1", 0)
        port = self._server.sockets[0].getsockname()[1]
        self.base_url = f"http://127.0.0.1:{port}"
        return self

    async def __aexit__(self, *_exc: object) -> None:
        assert self._server is not None
        self._server.close()
        await self._server.wait_closed()

    @staticmethod
    async def _answer(
        reader: asyncio.StreamReader, writer: asyncio.StreamWriter
    ) -> None:
        await reader.readuntil(b"\r\n\r\n")
        body = b'{"models":[{"name":"local:latest"}]}'
        writer.write(
            b"HTTP/1.1 200 OK\r\nContent-Type: application/json\r\n"
            b"Connection: close\r\nContent-Length: %d\r\n\r\n" % len(body)
        )
        writer.write(body)
        await writer.drain()
        writer.close()


@pytest.mark.asyncio
async def test_a_proxy_for_the_internet_is_not_used_for_this_computer(monkeypatch):
    # Nothing listens on the proxy's port: a request sent to it fails at once.
    for name in ("HTTP_PROXY", "http_proxy", "ALL_PROXY", "all_proxy"):
        monkeypatch.setenv(name, "http://127.0.0.1:9")
    monkeypatch.delenv("NO_PROXY", raising=False)
    monkeypatch.delenv("no_proxy", raising=False)

    async with _LocalOllama() as server:
        client = OllamaClient(model="", base_url=server.base_url)
        try:
            models = await client.list_models()
        finally:
            await client.aclose()

    assert [model.name for model in models] == ["local:latest"]


@pytest.mark.asyncio
async def test_a_download_may_be_silent_for_as_long_as_checking_it_takes():
    seen: list[object] = []

    async def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request.extensions["timeout"]["read"])
        return httpx.Response(200, content=b'{"status":"success"}\n')

    async with httpx.AsyncClient(
        transport=httpx.MockTransport(handler), timeout=90.0
    ) as http:
        await OllamaClient(model="", client=http).pull_model("big:70b")

    assert seen == [600.0]


class _Named:
    """An Ollama that has one model, listed under its full name."""

    async def list_models(self):
        from app.settings.models import ModelInfo

        return [ModelInfo(id="llama3.2:latest", name="llama3.2:latest")]

    async def show_model(self, model=None):
        from app.settings.models import ModelInfo, ProviderCapabilities

        return ModelInfo(
            id=model or "",
            name=model or "",
            capabilities=ProviderCapabilities(tool_calling=True, pdf=False),
        )

    async def probe_chat(self) -> None:
        return None

    async def aclose(self) -> None:
        return None


@pytest.mark.asyncio
async def test_a_model_named_without_its_tag_is_found_installed(tmp_path, monkeypatch):
    settings = SettingsService(
        SettingsStore(tmp_path / "settings.db"), MemorySecretStore()
    )
    settings.create_provider(
        ProviderProfileCreate(id="local", name="Local", kind="ollama", model="llama3.2")
    )
    monkeypatch.setattr(
        "app.llm.provider_service.build_provider_client", lambda *_a, **_k: _Named()
    )

    result = await ProviderRuntimeService(settings).test_provider("local")

    assert result.ok, result.message


@pytest.mark.asyncio
async def test_a_missing_model_is_still_reported_missing(tmp_path, monkeypatch):
    settings = SettingsService(
        SettingsStore(tmp_path / "settings.db"), MemorySecretStore()
    )
    settings.create_provider(
        ProviderProfileCreate(
            id="local", name="Local", kind="ollama", model="llama3.2:3b"
        )
    )
    monkeypatch.setattr(
        "app.llm.provider_service.build_provider_client", lambda *_a, **_k: _Named()
    )

    result = await ProviderRuntimeService(settings).test_provider("local")

    assert not result.ok
    assert result.code == "model_missing"


def test_a_connection_error_keeps_its_own_words():
    client = OllamaClient(model="m")
    error = ProviderConnectionError("Ollama says no.", code="ollama_error")

    assert client._friendly_error(error) == "Ollama says no."
    asyncio.run(client.aclose())


# -- not enough memory --------------------------------------------------------------


@pytest.mark.asyncio
@pytest.mark.parametrize("in_stream", [False, True])
@pytest.mark.parametrize(
    "said",
    [
        "model requires more system memory (8.4 GiB) than is available (5.1 GiB)",
        "llama runner process has terminated: cudaMalloc failed: out of memory",
        "llama runner process has terminated: error loading model: unable to "
        "allocate CUDA0 buffer",
        "vk::Device::allocateMemory: ErrorOutOfDeviceMemory",
        "memory layout cannot be allocated",
    ],
)
async def test_ollama_without_enough_memory_is_named_and_not_asked_again(
    said, in_stream
):
    asked = 0

    async def handler(_request: httpx.Request) -> httpx.Response:
        nonlocal asked
        asked += 1
        return httpx.Response(200 if in_stream else 500, json={"error": said})

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as http:
        client = OllamaClient(model="big", client=http, max_retries=3, base_backoff=0)
        result = await _result(client.stream(HELLO))
        with pytest.raises(ProviderConnectionError) as checked:
            await client.probe_chat()

    assert failure_code(result) == "model_out_of_memory"
    assert result.error == said
    assert checked.value.code == "model_out_of_memory"
    assert asked == 2, "once for the message and once for the check"


@pytest.mark.asyncio
async def test_another_ollama_failure_is_still_tried_again():
    asked = 0

    async def handler(_request: httpx.Request) -> httpx.Response:
        nonlocal asked
        asked += 1
        return httpx.Response(500, json={"error": "model runner has stopped"})

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as http:
        client = OllamaClient(model="m", client=http, max_retries=1, base_backoff=0)
        result = await _result(client.stream(HELLO))

    assert asked == 2
    assert failure_code(result) == "provider_server_error"
