"""Direct Ollama adapter for model discovery and NDJSON chat streaming."""

from __future__ import annotations

import asyncio
import inspect
import json
import re
from collections.abc import AsyncGenerator, AsyncIterator, Awaitable, Callable
from contextlib import aclosing
from datetime import datetime
from typing import Any

import httpx

from ..agent.events import ChatMessage, Usage
from ..settings.models import (
    OLLAMA_DEFAULT_BASE_URL,
    ModelInfo,
    ProviderCapabilities,
    ProviderKind,
    normalize_provider_base_url,
)
from .base import (
    CompletionRequest,
    CompletionResult,
    StreamDone,
    StreamEvent,
    StreamReasoningDelta,
    StreamTextDelta,
)
from .controls import ReasoningOptions
from .errors import ProviderConnectionError, ProviderError
from .http_limits import IDENTITY_ENCODING, iter_bounded_utf8_lines, read_bounded_body
from .http_utils import (
    ProviderProtocolError,
    ToolCallAccumulator,
    provider_error_details,
    provider_error_message,
    to_openai_messages,
    to_openai_tools,
    token_count,
)
from .model_controls import LEAST_THINKING_ROOM, prepare_request, thinking_for
from .model_metadata import ollama_capabilities, token_limit
from .reasoning import ReasoningSplitter
from .retry import (
    RetryPolicy,
    failure_kind,
    retry_after_seconds,
    retryable_response,
    stream_with_retry,
)

_MAX_JSON_RESPONSE_BYTES = 5_000_000
_MAX_ERROR_RESPONSE_BYTES = 1_000_000
_MAX_STREAM_LINE_BYTES = 1_000_000
_MAX_STREAM_BYTES = 16_000_000
#: How long a stream may stay silent. Ollama sends nothing while it reads the
#: prompt, and on a CPU a long conversation takes minutes to read; the old 90 s
#: read timeout ended such a turn as a failure, then retried it from scratch.
STREAM_SILENCE_SECONDS = 600.0

#: How Ollama, and the runner it starts, say that a model does not fit in the
#: memory there is, on the processor or a graphics card. Its "may be due to
#: resource limitations or an internal error" is left out: that one is a guess.
_OUT_OF_MEMORY = re.compile(
    r"requires more (?:system |gpu )?memory|out ?of ?(?:device|host)? ?memory|"
    r"(?:unable|failed) to allocate|cannot be allocated|"
    r"(?:insufficient|not enough) memory|bad_alloc|paging file is too small",
    re.IGNORECASE,
)


def ollama_error_code(message: str, status: int | None = None) -> str:
    """The code for a failure Ollama described, from its status and its words."""

    if status == 404:
        return "model_missing"
    if _OUT_OF_MEMORY.search(message):
        return "model_out_of_memory"
    return "ollama_error"


class OllamaClient:
    def __init__(
        self,
        *,
        model: str,
        base_url: str = OLLAMA_DEFAULT_BASE_URL,
        context_window: int | None = None,
        default_max_tokens: int = 4_096,
        temperature: float = 0.2,
        capabilities: ProviderCapabilities | None = None,
        reasoning: ReasoningOptions | None = None,
        supports_tools: bool | None = None,
        supports_reasoning: bool | None = None,
        max_retries: int = 1,
        base_backoff: float = 0.5,
        timeout: float = 90.0,
        client: httpx.AsyncClient | None = None,
        keep_alive: int | str | None = None,
        think_by_default: bool = False,
        stream_timeout: float = STREAM_SILENCE_SECONDS,
        seed: int | None = None,
    ) -> None:
        self._base_url = normalize_provider_base_url(ProviderKind.OLLAMA, base_url)
        self._keep_alive = keep_alive
        # Repeatable runs for the evals; the app leaves sampling alone.
        self._seed = seed
        self._think_by_default = think_by_default
        self._stream_timeout = max(1.0, float(stream_timeout))
        self._model = model.strip()
        self._context_window = context_window
        self._default_max_tokens = default_max_tokens
        self._temperature = temperature
        self._capabilities = capabilities or ProviderCapabilities()
        self._reasoning = reasoning
        self._supports_tools = supports_tools
        self._supports_reasoning = supports_reasoning
        self._retry_policy = RetryPolicy(
            max_retries=max_retries, base_backoff=base_backoff
        )
        self._total_timeout = max(1.0, float(timeout))
        self._owns_client = client is None
        self._client = client or httpx.AsyncClient(
            timeout=httpx.Timeout(timeout, connect=min(timeout, 10.0)),
            follow_redirects=False,
            # Ollama is always on this computer. Windows' proxy setting has no
            # exception for that which httpx can read, so behind a company
            # proxy every request to it went to the proxy and failed.
            trust_env=False,
        )

    async def aclose(self) -> None:
        if self._owns_client:
            await self._client.aclose()

    def bounded_thinking(
        self, chosen: ReasoningOptions | None
    ) -> tuple[ReasoningOptions | None, int]:
        """The reasoning for a call with a small limit, and tokens to add to it.

        A local model is told not to think unless the user wants it to
        (``_chat_payload``), so most calls stay exactly as they were.
        """

        choice = chosen or self._reasoning
        efforts = self._capabilities.reasoning_efforts
        if not self._supports_reasoning or (
            choice is not None and choice.effort == "none"
        ):
            return chosen, 0
        if choice is None and (not efforts or "none" in efforts):
            return None, LEAST_THINKING_ROOM if self._think_by_default else 0
        return thinking_for(self._capabilities, choice)

    async def list_models(self) -> list[ModelInfo]:
        payload = await self._request_json("GET", "/api/tags")
        raw_models = payload.get("models", [])
        if not isinstance(raw_models, list):
            raise ProviderProtocolError(
                "Ollama /api/tags returned an invalid models list"
            )
        models: list[ModelInfo] = []
        for raw in raw_models:
            if not isinstance(raw, dict):
                continue
            name = str(raw.get("name") or raw.get("model") or "").strip()
            if not name:
                continue
            modified_at = _parse_datetime(raw.get("modified_at"))
            models.append(
                ModelInfo(
                    id=str(raw.get("model") or name),
                    name=name,
                    size=_as_int(raw.get("size")),
                    modified_at=modified_at,
                    details=raw.get("details")
                    if isinstance(raw.get("details"), dict)
                    else {},
                )
            )
        return models

    async def show_model(self, model: str | None = None) -> ModelInfo:
        selected = (model or self._model).strip()
        if not selected:
            raise ProviderConnectionError(
                "Select an installed Ollama model before running the agent.",
                code="model_missing",
            )
        payload = await self._request_json(
            "POST", "/api/show", json_body={"model": selected}
        )
        capability_names = payload.get("capabilities", [])
        if not isinstance(capability_names, list):
            capability_names = []
        details = (
            payload.get("details") if isinstance(payload.get("details"), dict) else {}
        )
        return ModelInfo(
            id=selected,
            name=selected,
            context_window=token_limit(
                _find_context_window(payload.get("model_info")), context=True
            ),
            capabilities=ollama_capabilities(payload),
            details=details,
        )

    async def probe_chat(self) -> None:
        """Verify the daemon can actually stream a completion for this model.

        Discovery (/api/tags) proves only that the daemon answers, and /api/show
        proves only that the model is installed -- neither loads weights or runs
        the model. Until this existed, "Test connection" reported success for an
        Ollama profile that could not generate a single token, which is the one
        thing the button is asked to establish.

        Tools are deliberately not exercised here. Ollama rejects a `tools` array
        outright on models that lack the capability, so probing with one would
        turn a healthy text-only model into a failed test. Tool support is
        reported separately from /api/show capabilities.
        """

        request = CompletionRequest(
            messages=[ChatMessage(role="user", content="Reply with OK.")],
            temperature=0.0,
            max_tokens=8,
            reasoning=ReasoningOptions(),
        )
        async for event in self.stream(request):
            if event.type != "done":
                continue
            if event.result.stop_reason == "error":
                raise ProviderConnectionError(
                    event.result.error or "Ollama inference health check failed.",
                    # Memory is something the user can do something about.
                    code="model_out_of_memory"
                    if event.result.error_code == "model_out_of_memory"
                    else "provider_inference_probe_failed",
                )
            return
        raise ProviderConnectionError(
            "Ollama inference health check ended without a completion.",
            code="provider_inference_probe_failed",
        )

    async def prefill(self, request: CompletionRequest) -> int | None:
        """Read ``request``'s prompt into Ollama's cache, generating one token.

        Ollama keeps one prompt cache per loaded model and reuses the longest
        prefix a new request shares with it. Sent with exactly the payload a
        turn would send -- same options, tools and thinking -- a conversation's
        system prompt, tools and history are read before the next message, and
        that message starts from them. Returns how many prompt tokens Ollama
        read, or None when it did not say.
        """

        if not self._model:
            return None
        request = prepare_request(
            request, self._capabilities, self._reasoning, self._default_max_tokens
        )
        if request.tools and self._supports_tools is False:
            return None
        payload = self._chat_payload(request)
        payload["stream"] = False
        payload["options"]["num_predict"] = 1
        body = await self._request_json(
            "POST", "/api/chat", json_body=payload, time_limit=self._stream_timeout
        )
        return token_count(body.get("prompt_eval_count"))

    async def pull_model(
        self,
        model: str,
        on_progress: Callable[[dict[str, Any]], Awaitable[None] | None] | None = None,
    ) -> None:
        """Pull a model through Ollama's NDJSON API.

        Cancelling the surrounding task closes the streaming response, which
        gives the operation manager a reliable stop mechanism.
        """

        selected = model.strip()
        if not selected:
            raise ProviderConnectionError(
                "Enter an Ollama model name.", code="model_missing"
            )
        try:
            async with self._client.stream(
                "POST",
                self._url("/api/pull"),
                json={"model": selected, "stream": True},
                headers=self._headers("application/x-ndjson"),
                # Silent while it checks a finished download, which takes
                # minutes for a large model on a slow disk.
                timeout=httpx.Timeout(self._stream_timeout, connect=10.0),
            ) as response:
                if response.status_code >= 400:
                    body = await _bounded_response_json(response)
                    raise ProviderConnectionError(
                        provider_error_message(
                            body,
                            fallback=f"Ollama returned HTTP {response.status_code}",
                        ),
                        code="ollama_error",
                        kind=failure_kind(response.status_code),
                        retryable=retryable_response(response.status_code),
                        retry_after=retry_after_seconds(response.headers),
                    )
                saw_event = False
                async for line in iter_bounded_utf8_lines(
                    response,
                    max_line_bytes=_MAX_STREAM_LINE_BYTES,
                    line_too_large_message="Ollama pull event exceeded the 1 MB limit",
                    invalid_utf8_message="Ollama pull stream contained invalid UTF-8",
                ):
                    if not line.strip():
                        continue
                    try:
                        chunk = json.loads(line)
                    except json.JSONDecodeError as exc:
                        raise ProviderProtocolError(
                            "Ollama returned malformed pull progress NDJSON"
                        ) from exc
                    if not isinstance(chunk, dict):
                        raise ProviderProtocolError(
                            "Ollama returned a non-object pull progress event"
                        )
                    if chunk.get("error"):
                        raise ProviderConnectionError(
                            provider_error_message(
                                chunk, fallback="Ollama pull failed"
                            ),
                            code="ollama_error",
                        )
                    saw_event = True
                    if on_progress is not None:
                        callback_result = on_progress(chunk)
                        if inspect.isawaitable(callback_result):
                            await callback_result
                if not saw_event:
                    raise ProviderProtocolError(
                        "Ollama pull returned no progress events"
                    )
        except (httpx.TimeoutException, httpx.TransportError) as exc:
            raise ProviderConnectionError(
                self._friendly_error(exc),
                code="ollama_unavailable",
            ) from exc

    async def stream(self, request: CompletionRequest) -> AsyncIterator[StreamEvent]:
        if not self._model:
            yield _error_result(
                "No Ollama model is selected. Install a "
                "model and select it in Settings."
            )
            return
        tools_enabled = bool(request.tools) and request.tool_choice != "none"
        if tools_enabled and self._supports_tools is None:
            try:
                inspected = await self.show_model()
                self._supports_tools = inspected.capabilities.tool_calling
            except Exception as exc:
                yield _error_result(
                    self._friendly_error(exc),
                    code=getattr(exc, "code", "provider_connection_error"),
                )
                return
        if tools_enabled and self._supports_tools is False:
            yield _error_result(
                f"Ollama model '{self._model}' does not support native tool calling; "
                "select a tool-capable model."
            )
            return

        async with aclosing(
            stream_with_retry(
                lambda: self._stream_once(request),
                policy=self._retry_policy,
                format_error=self._friendly_error,
            )
        ) as stream:
            async for event in stream:
                yield event

    def _chat_payload(self, request: CompletionRequest) -> dict[str, Any]:
        """The /api/chat body for a prepared request, shared with prefill()."""

        options: dict[str, Any] = {
            "temperature": request.temperature
            if request.temperature is not None
            else self._temperature,
            "num_predict": request.max_tokens or self._default_max_tokens,
        }
        if self._context_window is not None:
            options["num_ctx"] = self._context_window
        if self._seed is not None:
            options["seed"] = self._seed
        if request.stop:
            options["stop"] = request.stop
        payload: dict[str, Any] = {
            "model": self._model,
            "messages": to_openai_messages(request.messages, ollama=True),
            "stream": True,
            "options": options,
        }
        if request.tool_choice not in {None, "auto", "none"}:
            raise ProviderError(
                "Ollama cannot force a specific tool choice on this interface.",
                kind="invalid_request",
            )
        if request.tools and request.tool_choice != "none":
            payload["tools"] = to_openai_tools(request.tools)
        efforts = self._capabilities.reasoning_efforts
        if self._supports_reasoning and not efforts:
            # Ollama returns thinking in its own field, but only when asked, and
            # rejects the flag on models without the capability -- so it is
            # sent only once /api/show has reported it. Thinking is off unless
            # the conversation turns it on (any reasoning option does) or the
            # user wants it everywhere: on a CPU the thinking is most of the
            # wait for an answer (ADR-036).
            payload["think"] = request.reasoning is not None or self._think_by_default
        elif (
            self._supports_reasoning
            and efforts
            and "none" in efforts
            and request.reasoning is None
            and not self._think_by_default
        ):
            payload["think"] = False
        if self._keep_alive is not None:
            # Without it Ollama applies its own five-minute default, and the
            # model leaves memory between two messages.
            payload["keep_alive"] = self._keep_alive
        if request.reasoning is not None:
            if request.reasoning.thinking_budget is not None or (
                request.reasoning.effort not in {None, "none"}
                and (
                    self._capabilities.reasoning_efforts is None
                    or request.reasoning.effort
                    not in self._capabilities.reasoning_efforts
                )
            ):
                raise ProviderError(
                    "Discover this model's supported thinking controls "
                    "before selecting an effort.",
                    kind="invalid_request",
                )
            if request.reasoning.effort == "none":
                payload["think"] = False
            elif request.reasoning.effort is not None:
                payload["think"] = request.reasoning.effort
        return payload

    async def _stream_once(
        self, request: CompletionRequest
    ) -> AsyncGenerator[StreamEvent, None]:
        request = prepare_request(
            request, self._capabilities, self._reasoning, self._default_max_tokens
        )
        payload = self._chat_payload(request)

        content_parts: list[str] = []
        reasoning_parts: list[str] = []
        content_chars = 0
        reasoning_chars = 0
        splitter = ReasoningSplitter()
        content_limit = _content_limit(request.max_tokens or self._default_max_tokens)
        tool_calls = ToolCallAccumulator(id_prefix="ollama_call")
        usage: Usage | None = None
        saw_done = False
        truncated = False
        async with self._client.stream(
            "POST",
            self._url("/api/chat"),
            json=payload,
            headers=self._headers("application/x-ndjson"),
            timeout=httpx.Timeout(self._stream_timeout, connect=10.0),
        ) as response:
            if response.status_code >= 400:
                body = await _bounded_response_json(response)
                details = provider_error_details(
                    body, fallback=f"Ollama returned HTTP {response.status_code}"
                )
                error_message = details.message
                code = ollama_error_code(error_message, response.status_code)
                raise ProviderConnectionError(
                    error_message,
                    kind=failure_kind(response.status_code, details.provider_code),
                    provider_message=error_message,
                    code=code,
                    # Asked again, it reads the weights from the disk again and
                    # runs out of the same memory.
                    retryable=code != "model_out_of_memory"
                    and retryable_response(response.status_code),
                    retry_after=retry_after_seconds(response.headers),
                )
            stream_chars = 0
            event_count = 0
            async for line in iter_bounded_utf8_lines(
                response,
                max_line_bytes=_MAX_STREAM_LINE_BYTES,
                line_too_large_message="Ollama stream event exceeded the 1 MB limit",
                invalid_utf8_message="Ollama stream contained invalid UTF-8",
                max_total_bytes=_MAX_STREAM_BYTES,
                total_too_large_message="Ollama stream exceeded its cumulative limit",
            ):
                if not line.strip():
                    continue
                stream_chars += len(line)
                event_count += 1
                if stream_chars > _MAX_STREAM_BYTES or event_count > 100_000:
                    raise ProviderProtocolError(
                        "Ollama stream exceeded its cumulative limit"
                    )
                try:
                    chunk = json.loads(line)
                except json.JSONDecodeError as exc:
                    raise ProviderProtocolError(
                        "Ollama returned malformed NDJSON"
                    ) from exc
                if not isinstance(chunk, dict):
                    raise ProviderProtocolError(
                        "Ollama returned a non-object stream event"
                    )
                if chunk.get("error"):
                    said = provider_error_message(chunk, fallback="Ollama chat failed")
                    raise ProviderConnectionError(said, code=ollama_error_code(said))
                message = chunk.get("message")
                if isinstance(message, dict):
                    thinking = message.get("thinking")
                    if thinking:
                        thought = str(thinking)
                        reasoning_chars += len(thought)
                        if reasoning_chars > content_limit:
                            raise ProviderProtocolError(
                                "Ollama reasoning exceeded the "
                                "configured completion limit"
                            )
                        reasoning_parts.append(thought)
                        yield StreamReasoningDelta(delta=thought)
                    text = message.get("content")
                    if text:
                        # Models pulled before Ollama had a thinking field, and
                        # any served without `think`, put the block inline.
                        for kind, delta in splitter.feed(str(text)):
                            if kind == "reasoning":
                                reasoning_chars += len(delta)
                                if reasoning_chars > content_limit:
                                    raise ProviderProtocolError(
                                        "Ollama reasoning exceeded the "
                                        "configured completion limit"
                                    )
                                reasoning_parts.append(delta)
                                yield StreamReasoningDelta(delta=delta)
                                continue
                            content_chars += len(delta)
                            if content_chars > content_limit:
                                raise ProviderProtocolError(
                                    "Ollama output exceeded the configured "
                                    "completion limit"
                                )
                            content_parts.append(delta)
                            yield StreamTextDelta(delta=delta)
                    raw_calls = message.get("tool_calls")
                    if isinstance(raw_calls, list):
                        tool_calls.add(raw_calls)
                if chunk.get("done") is True:
                    for kind, delta in splitter.finish():
                        if kind == "reasoning":
                            reasoning_chars += len(delta)
                            if reasoning_chars > content_limit:
                                raise ProviderProtocolError(
                                    "Ollama reasoning exceeded the "
                                    "configured completion limit"
                                )
                            reasoning_parts.append(delta)
                            yield StreamReasoningDelta(delta=delta)
                        else:
                            content_chars += len(delta)
                            if content_chars > content_limit:
                                raise ProviderProtocolError(
                                    "Ollama output exceeded the configured "
                                    "completion limit"
                                )
                            content_parts.append(delta)
                            yield StreamTextDelta(delta=delta)
                    saw_done = True
                    # The answer ran into num_predict: the loop continues it.
                    truncated = chunk.get("done_reason") == "length"
                    prompt = token_count(chunk.get("prompt_eval_count"))
                    completion = token_count(chunk.get("eval_count"))
                    if prompt is not None and completion is not None:
                        usage = Usage(
                            prompt_tokens=prompt,
                            completion_tokens=completion,
                            total_tokens=prompt + completion,
                            cache_read_tokens=token_count(
                                chunk.get("prompt_eval_cached_count")
                            ),
                            prompt_seconds=_seconds(chunk.get("prompt_eval_duration")),
                            output_seconds=_seconds(chunk.get("eval_duration")),
                        )
                    break
        if not saw_done:
            raise ProviderProtocolError("Ollama stream ended without a terminal event")

        calls = tool_calls.finish()
        text = "".join(content_parts) or None
        yield StreamDone(
            result=CompletionResult(
                message=ChatMessage(
                    role="assistant",
                    content=text,
                    tool_calls=calls,
                    provider_reasoning="".join(reasoning_parts) or None,
                ),
                stop_reason=(
                    "tool_calls" if calls else "max_tokens" if truncated else "end_turn"
                ),
                usage=usage,
            )
        )

    async def _request_json(
        self,
        method: str,
        path: str,
        *,
        json_body: dict[str, Any] | None = None,
        time_limit: float | None = None,
    ) -> dict[str, Any]:
        limit = self._total_timeout if time_limit is None else time_limit
        try:
            async with asyncio.timeout(limit):
                async with self._client.stream(
                    method,
                    self._url(path),
                    json=json_body,
                    headers=self._headers("application/json"),
                    timeout=httpx.Timeout(limit, connect=10.0),
                ) as response:
                    if response.status_code >= 400:
                        body = await _bounded_response_json(response)
                        said = provider_error_message(
                            body,
                            fallback=f"Ollama returned HTTP {response.status_code}",
                        )
                        raise ProviderConnectionError(
                            said,
                            code=ollama_error_code(said, response.status_code),
                            kind=failure_kind(response.status_code),
                            retryable=retryable_response(response.status_code),
                            retry_after=retry_after_seconds(response.headers),
                        )
                    content = await read_bounded_body(
                        response,
                        max_bytes=_MAX_JSON_RESPONSE_BYTES,
                        too_large_message="Ollama response exceeded the 5 MB limit",
                    )
        except (TimeoutError, httpx.TimeoutException, httpx.TransportError) as exc:
            raise ProviderConnectionError(
                self._friendly_error(exc), code="ollama_unavailable"
            ) from exc
        try:
            payload = json.loads(content)
        except (json.JSONDecodeError, UnicodeDecodeError) as exc:
            raise ProviderProtocolError("Ollama returned invalid JSON") from exc
        if not isinstance(payload, dict):
            raise ProviderProtocolError("Ollama returned a non-object response")
        return payload

    def _url(self, path: str) -> str:
        return f"{self._base_url}{path}"

    @staticmethod
    def _headers(accept: str) -> dict[str, str]:
        return {"Accept": accept, **IDENTITY_ENCODING}

    def _friendly_error(self, exc: Exception) -> str:
        if isinstance(exc, ProviderConnectionError):
            return str(exc)
        if isinstance(exc, (httpx.ConnectError, httpx.ConnectTimeout)):
            return (
                f"Ollama is not reachable at {self._base_url}. "
                "Install Ollama, start its "
                f"daemon, "
                "and verify the address in Settings."
            )
        if isinstance(exc, (TimeoutError, httpx.TimeoutException)):
            return f"Ollama timed out at {self._base_url}."
        if isinstance(exc, httpx.TransportError):
            # Its own text is empty or about sockets. Ollama closing in the
            # middle of an answer is nearly always the model being killed.
            return (
                "Ollama closed the connection before it finished. The model may "
                "have run out of memory: send the message again, or choose a "
                "smaller model."
            )
        return f"Ollama request failed: {str(exc)[:1_500]}"


async def _bounded_response_json(response: httpx.Response) -> Any:
    try:
        content = await read_bounded_body(
            response,
            max_bytes=_MAX_ERROR_RESPONSE_BYTES,
            too_large_message="provider error response exceeded 1 MB",
        )
    except ProviderProtocolError:
        return {"error": "provider error response exceeded 1 MB"}
    try:
        return json.loads(content)
    except (json.JSONDecodeError, UnicodeDecodeError):
        return {}


def _find_context_window(model_info: Any) -> int | None:
    if not isinstance(model_info, dict):
        return None
    values: list[int] = []
    for key, value in model_info.items():
        if "context_length" in str(key).lower():
            parsed = _as_int(value)
            if parsed and parsed > 0:
                values.append(parsed)
    return max(values) if values else None


def _content_limit(max_tokens: int) -> int:
    return min(8_000_000, max(16_384, max(1, int(max_tokens)) * 16))


def _seconds(nanoseconds: Any) -> float | None:
    """One of Ollama's durations in seconds; it reports them in nanoseconds."""

    value = _as_int(nanoseconds)
    return value / 1e9 if value is not None and value >= 0 else None


def _as_int(value: Any) -> int | None:
    try:
        return int(value) if value is not None else None
    except (TypeError, ValueError):
        return None


def _parse_datetime(value: Any) -> datetime | None:
    if not value:
        return None
    try:
        return datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    except ValueError:
        return None


def _error_result(message: str, *, code: str = "provider_error") -> StreamDone:
    return StreamDone(
        result=CompletionResult(
            message=ChatMessage(role="assistant", content=None),
            stop_reason="error",
            error=message,
            error_code=code,
        )
    )


__all__ = ["OllamaClient", "ollama_error_code"]
