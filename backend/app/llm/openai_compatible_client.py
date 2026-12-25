"""Chat Completions over the OpenAI wire protocol, using direct async HTTP.

OpenRouter speaks this protocol and is the one provider built on it
(``OpenRouterClient``); the generic OpenAI-compatible and vLLM profiles that
also used it were retired (ADR-035).
"""

from __future__ import annotations

import asyncio
import json
from collections.abc import AsyncGenerator, AsyncIterator, Mapping
from contextlib import aclosing
from typing import Any

import httpx

from ..agent.events import ChatMessage, Usage
from ..settings.models import (
    OPENROUTER_DEFAULT_BASE_URL,
    ModelInfo,
    ProviderCapabilities,
    ProviderKind,
    normalize_provider_base_url,
)
from .base import (
    CompletionRequest,
    CompletionResult,
    NamedToolChoice,
    StreamDone,
    StreamEvent,
    StreamReasoningDelta,
    StreamTextDelta,
)
from .controls import ReasoningOptions
from .errors import ProviderConnectionError, ProviderError
from .http_limits import IDENTITY_ENCODING, read_bounded_body
from .http_utils import (
    ProviderErrorDetails,
    ProviderProtocolError,
    ToolCallAccumulator,
    provider_error_details,
    to_openai_messages,
    to_openai_tools,
    token_count,
    without_top_level_choices,
)
from .model_controls import prepare_request, thinking_for
from .model_metadata import (
    THINKS_WHEN_ASKED,
    reasoning_metadata,
    thinks_only_when_asked,
    token_limit,
)
from .reasoning import ReasoningDetails, ReasoningSplitter, forget_thinking
from .retry import (
    RetryPolicy,
    failure_kind,
    retry_after_seconds,
    retryable_response,
    stream_with_retry,
)
from .sse import iter_stream_data

_MAX_JSON_RESPONSE_BYTES = 5_000_000
_MAX_ERROR_RESPONSE_BYTES = 1_000_000
_MAX_STREAM_LINE_BYTES = 1_000_000
_MAX_STREAM_BYTES = 16_000_000
# One SSE event may span many `data:` continuation lines. Each line is already
# bounded, but without a per-event ceiling an event could still accumulate the
# whole cumulative stream budget in a list and double it again when joined.
_MAX_STREAM_EVENT_BYTES = 2_000_000
_MAX_STREAM_EVENTS = 100_000


#: An idle connection is kept for two minutes. httpx drops it after five seconds,
#: so nearly every message began by connecting to the provider again.
_LIMITS = httpx.Limits(
    max_connections=100, max_keepalive_connections=20, keepalive_expiry=120.0
)


class OpenAICompatibleClient:
    def __init__(
        self,
        *,
        api_key: str | None,
        model: str,
        base_url: str = OPENROUTER_DEFAULT_BASE_URL,
        default_max_tokens: int = 4_096,
        temperature: float = 0.2,
        capabilities: ProviderCapabilities | None = None,
        reasoning: ReasoningOptions | None = None,
        supports_tools: bool | None = None,
        context_window: int | None = None,
        max_retries: int = 1,
        base_backoff: float = 0.5,
        timeout: float = 90.0,
        client: httpx.AsyncClient | None = None,
        provider_kind: ProviderKind = ProviderKind.OPENROUTER,
        provider_name: str = "OpenAI-compatible provider",
        extra_headers: Mapping[str, str] | None = None,
    ) -> None:
        self._api_key = api_key.strip() if api_key else None
        if not self._api_key:
            raise ValueError("api_key must not be empty")
        self._base_url = normalize_provider_base_url(provider_kind, base_url)
        self._provider_name = provider_name.strip() or "OpenAI-compatible provider"
        self._extra_headers = dict(extra_headers or {})
        self._model = model.strip()
        self._default_max_tokens = default_max_tokens
        self._temperature = temperature
        self._capabilities = capabilities or ProviderCapabilities()
        self._reasoning = reasoning
        self._supports_tools = supports_tools
        #: The window the conversation keeps to, the user's own limit included.
        self._context_window = context_window
        # Optional parameters this provider rejected for this model (B-073).
        self._refused_parameters: set[str] = set()
        #: The provider refused this turn's earlier thinking (``_send``).
        self._thinking_refused = False
        self._retry_policy = RetryPolicy(
            max_retries=max_retries, base_backoff=base_backoff
        )
        self._total_timeout = max(1.0, float(timeout))
        self._owns_client = client is None
        self._client = client or httpx.AsyncClient(
            timeout=httpx.Timeout(timeout, connect=min(timeout, 10.0)),
            limits=_LIMITS,
            follow_redirects=False,
        )

    async def aclose(self) -> None:
        if self._owns_client:
            await self._client.aclose()

    def bounded_thinking(
        self, chosen: ReasoningOptions | None
    ) -> tuple[ReasoningOptions | None, int]:
        """The reasoning for a call with a small limit, and tokens to add to it."""

        choice = chosen or self._reasoning
        # Options that name neither an effort nor a budget are sent as nothing.
        return thinking_for(
            self._capabilities, None if choice == ReasoningOptions() else choice
        )

    def trim_thinking(self, request: CompletionRequest, input_tokens: int) -> bool:
        """Let go of the earlier rounds' thinking when the window is nearly full.

        Each round of a turn sends all its thinking again, and Claude's is
        counted at its full length. Nothing else could shorten it: the turn
        ended with "max context tokens" while there was still room to work.
        The newest round's stays, so the model carries on from where it was.
        """

        window = self._context_window
        if window is None or window < 1_024:
            return False
        reserve = request.max_tokens or min(4_096, window // 4)
        # Where the agent loop starts to summarise older context, which costs a
        # call and what it leaves out.
        if input_tokens + reserve < int(window * 0.80):
            return False
        return forget_thinking(request.messages, keep_newest=True)

    async def list_models(self) -> list[ModelInfo]:
        try:
            async with asyncio.timeout(self._total_timeout):
                async with self._client.stream(
                    "GET", self._url("/models"), headers=self._headers()
                ) as response:
                    payload = await self._checked_json(response)
        except (TimeoutError, httpx.TimeoutException, httpx.TransportError) as exc:
            raise ProviderConnectionError(
                self._friendly_error(exc),
                code="provider_unavailable",
            ) from exc
        raw_models = payload.get("data", [])
        if not isinstance(raw_models, list):
            raise ProviderProtocolError(
                "provider /models response contains an invalid data field"
            )
        models: list[ModelInfo] = []
        for raw in raw_models:
            if not isinstance(raw, dict) or not raw.get("id"):
                continue
            model_id = str(raw["id"])
            capabilities = _model_capabilities(raw)
            models.append(
                ModelInfo(
                    id=model_id,
                    name=str(raw.get("name") or model_id),
                    context_window=token_limit(raw.get("context_length"), context=True),
                    max_output_tokens=token_limit(
                        raw.get("top_provider", {}).get("max_completion_tokens")
                        if isinstance(raw.get("top_provider"), dict)
                        else None
                    ),
                    capabilities=capabilities,
                    pricing=raw.get("pricing", {}),
                    details={k: v for k, v in raw.items() if k not in {"id"}},
                )
            )
        return models

    async def probe_chat(self) -> None:
        """Verify that the selected endpoint can stream with a tool schema."""

        request = CompletionRequest(
            messages=[ChatMessage(role="user", content="Reply with OK.")],
            tools=[
                {
                    "name": "flow_health_check",
                    "description": (
                        "A no-op tool used only to verify tool-schema support."
                    ),
                    "parameters": {
                        "type": "object",
                        "properties": {},
                        "additionalProperties": False,
                    },
                }
            ],
            temperature=0.0,
            # OpenAI's models refuse a request for fewer than 16 tokens, and a
            # failed check keeps a working model from being used at all.
            max_tokens=32,
            reasoning=ReasoningOptions(),
        )
        if self._supports_tools is False:
            request.tools = []
        async for event in self.stream(request):
            if event.type != "done":
                continue
            if event.result.stop_reason == "error":
                raise ProviderConnectionError(
                    event.result.error
                    or f"{self._provider_name} inference health check failed.",
                    code="provider_inference_probe_failed",
                )
            return
        raise ProviderConnectionError(
            f"{self._provider_name} inference health check ended without a completion.",
            code="provider_inference_probe_failed",
        )

    async def stream(self, request: CompletionRequest) -> AsyncIterator[StreamEvent]:
        if not self._model:
            yield _error_result(
                "No model is selected for the OpenAI-compatible provider."
            )
            return
        if request.tools and self._supports_tools is False:
            yield _error_result(
                f"Model '{self._model}' is marked as not supporting "
                f"native tool calling."
            )
            return

        for attempt in range(2):
            refused = len(self._refused_parameters)
            async with aclosing(
                stream_with_retry(
                    lambda: self._send(request),
                    policy=self._retry_policy,
                    format_error=self._friendly_error,
                )
            ) as stream:
                async for event in stream:
                    if (
                        attempt == 0
                        and event.type == "done"
                        and event.result.stop_reason == "error"
                        and len(self._refused_parameters) > refused
                    ):
                        # The model refused an optional parameter by name;
                        # nothing reached the user yet, so send it again
                        # without that parameter, once.
                        break
                    yield event
                else:
                    return

    async def _send(
        self, request: CompletionRequest
    ) -> AsyncGenerator[StreamEvent, None]:
        """One request, sent once more without Claude's thinking if refused with it.

        Anthropic ties each thought to everything said before it. When Flow
        shortens that during a turn (an older screenshot left out, older context
        summarised), the thought no longer fits and the answer is a 400 that
        says nothing of the sort. Claude can go on without its earlier thinking.
        """

        if request.tools and request.messages and request.messages[-1].role == "user":
            # A new turn: nothing in it has been shortened yet.
            self._thinking_refused = False
        if self._thinking_refused:
            # What moved once in this turn moves again every round, and each
            # time the request would be refused first.
            forget_thinking(request.messages)
        parameters = len(self._refused_parameters)
        answering = False
        try:
            async with aclosing(self._stream_once(request)) as events:
                async for event in events:
                    answering = True
                    yield event
            return
        except ProviderConnectionError as error:
            if (
                answering
                or not _may_be_about_thinking(error)
                or len(self._refused_parameters) > parameters
                or not forget_thinking(request.messages)
            ):
                raise
            refusal = error
        try:
            async with aclosing(self._stream_once(request)) as events:
                async for event in events:
                    answering = True
                    self._thinking_refused = True
                    yield event
        except ProviderConnectionError as error:
            if answering or error.retryable:
                raise
            # It was about something else: the first answer says what.
            raise refusal from error

    async def _stream_once(
        self, request: CompletionRequest
    ) -> AsyncGenerator[StreamEvent, None]:
        request = prepare_request(
            request, self._capabilities, self._reasoning, self._default_max_tokens
        )
        payload: dict[str, Any] = {
            "model": self._model,
            "messages": to_openai_messages(request.messages),
            "stream": True,
            "stream_options": {"include_usage": True},
            "temperature": request.temperature
            if request.temperature is not None
            else self._temperature,
            "max_tokens": request.max_tokens or self._default_max_tokens,
        }
        if request.tools:
            payload["tools"] = to_openai_tools(without_top_level_choices(request.tools))
        if request.stop:
            payload["stop"] = request.stop
        if request.tool_choice is not None:
            payload["tool_choice"] = (
                {"type": "function", "function": {"name": request.tool_choice.name}}
                if isinstance(request.tool_choice, NamedToolChoice)
                else request.tool_choice
            )
        if payload["temperature"] is None:
            del payload["temperature"]
        # Names with a colon are Flow's own notes on the model, not parameters.
        supported = {name for name in self._capabilities.raw if ":" not in name}
        if supported:
            # When the catalogue lists a model's parameters (OpenRouter's does),
            # it is the authority. Current models such as Claude 5.x and GPT-5
            # take no `temperature`, and OpenRouter -- told to require every
            # parameter whenever tools are sent -- then found no endpoint and
            # answered 404 for a model it serves.
            for name in _OPTIONAL_PARAMETERS:
                if name in payload and name not in supported:
                    del payload[name]
        for name in self._refused_parameters:
            payload.pop(name, None)
        self._customize_payload(payload, request)

        content_parts: list[str] = []
        reasoning_parts: list[str] = []
        reasoning_details = ReasoningDetails()
        content_chars = 0
        reasoning_chars = 0
        splitter = ReasoningSplitter()
        content_limit = _content_limit(request.max_tokens or self._default_max_tokens)
        tool_calls = ToolCallAccumulator(id_prefix="openai_call")
        usage: Usage | None = None
        saw_data = False
        saw_terminal = False
        # The answer ran into max_tokens: the loop continues it (B-124).
        truncated = False
        # The provider's content filter ended the answer.
        filtered = False
        async with self._client.stream(
            "POST",
            self._url("/chat/completions"),
            headers={**self._headers(), "Accept": "text/event-stream"},
            json=payload,
        ) as response:
            if response.status_code >= 400:
                body = await _bounded_response_json(response)
                refused = (
                    _refused_parameter(body) if response.status_code == 400 else None
                )
                if refused in _OPTIONAL_PARAMETERS and refused in payload:
                    self._refused_parameters.add(refused)
                raise self._provider_failure(
                    body,
                    fallback=f"provider returned HTTP {response.status_code}",
                    status_code=response.status_code,
                    retry_after_s=retry_after_seconds(response.headers),
                )
            async for data in _iter_stream_data(response):
                if data == "[DONE]":
                    saw_terminal = True
                    break
                try:
                    chunk = json.loads(data)
                except json.JSONDecodeError as exc:
                    raise ProviderProtocolError(
                        "provider returned malformed streaming JSON"
                    ) from exc
                if not isinstance(chunk, dict):
                    raise ProviderProtocolError(
                        "provider returned a non-object stream event"
                    )
                if chunk.get("error"):
                    raise self._provider_failure(
                        chunk,
                        fallback="provider chat request failed",
                    )
                saw_data = True
                raw_usage = chunk.get("usage")
                if isinstance(raw_usage, dict):
                    prompt = token_count(raw_usage.get("prompt_tokens"))
                    completion = token_count(raw_usage.get("completion_tokens"))
                    total = token_count(raw_usage.get("total_tokens"))
                    details = raw_usage.get("completion_tokens_details")
                    reasoning_tokens = (
                        token_count(details.get("reasoning_tokens"))
                        if isinstance(details, dict)
                        else None
                    )
                    prompt_details = raw_usage.get("prompt_tokens_details")
                    if prompt is not None and completion is not None:
                        usage = Usage(
                            prompt_tokens=prompt,
                            completion_tokens=completion,
                            total_tokens=total
                            if total is not None
                            else prompt + completion,
                            reasoning_tokens=reasoning_tokens,
                            cache_read_tokens=(
                                token_count(prompt_details.get("cached_tokens"))
                                if isinstance(prompt_details, dict)
                                else None
                            ),
                            cache_write_tokens=token_count(
                                prompt_details.get("cache_write_tokens")
                                if isinstance(prompt_details, dict)
                                and "cache_write_tokens" in prompt_details
                                else raw_usage.get("cache_creation_input_tokens")
                            ),
                        )
                choices = chunk.get("choices", [])
                if not isinstance(choices, list):
                    raise ProviderProtocolError(
                        "provider stream choices must be a list"
                    )
                for choice in choices:
                    if not isinstance(choice, dict):
                        continue
                    delta = choice.get("delta")
                    if isinstance(delta, dict):
                        # Reasoning models expose chain of thought out of band.
                        # `reasoning_content` is the DeepSeek spelling some
                        # OpenRouter upstreams pass through, and `reasoning` is
                        # OpenRouter's own; both were being dropped.
                        raw_reasoning = delta.get("reasoning_content") or delta.get(
                            "reasoning"
                        )
                        raw_details = delta.get("reasoning_details")
                        detail_text = ""
                        if isinstance(raw_details, list):
                            for detail in raw_details:
                                if not isinstance(detail, dict):
                                    continue
                                # Signed and sealed entries are kept for the
                                # next tool round; only readable text is shown.
                                detail_text += reasoning_details.add(detail)
                            # The text alone: the JSON around each fragment is
                            # not the model's output, and the stream's own size
                            # limit already bounds what is sealed.
                            if reasoning_details.chars > content_limit:
                                raise ProviderProtocolError(
                                    "provider reasoning details exceeded the "
                                    "configured completion limit"
                                )
                        if raw_reasoning:
                            thought = str(raw_reasoning)
                            reasoning_chars += len(thought)
                            if reasoning_chars > content_limit:
                                raise ProviderProtocolError(
                                    "provider reasoning exceeded the "
                                    "configured completion limit"
                                )
                            reasoning_parts.append(thought)
                            yield StreamReasoningDelta(delta=thought)
                        elif detail_text:
                            reasoning_chars += len(detail_text)
                            if reasoning_chars > content_limit:
                                raise ProviderProtocolError(
                                    "provider reasoning exceeded the "
                                    "configured completion limit"
                                )
                            reasoning_parts.append(detail_text)
                            yield StreamReasoningDelta(delta=detail_text)
                        # A refusal is the model's answer: it arrives in a
                        # field of its own, with the content empty.
                        text = delta.get("content") or delta.get("refusal")
                        if text:
                            # A raw endpoint has nowhere to put reasoning but the
                            # content stream, so split a leading <think> block
                            # back out. See llm/reasoning.py for why only a
                            # leading one counts.
                            for kind, part in splitter.feed(str(text)):
                                if kind == "reasoning":
                                    reasoning_chars += len(part)
                                    if reasoning_chars > content_limit:
                                        raise ProviderProtocolError(
                                            "provider reasoning exceeded the "
                                            "configured completion limit"
                                        )
                                    reasoning_parts.append(part)
                                    yield StreamReasoningDelta(delta=part)
                                    continue
                                content_chars += len(part)
                                if content_chars > content_limit:
                                    raise ProviderProtocolError(
                                        "provider output exceeded the configured "
                                        "completion limit"
                                    )
                                content_parts.append(part)
                                yield StreamTextDelta(delta=part)
                        raw_calls = delta.get("tool_calls")
                        if isinstance(raw_calls, list):
                            tool_calls.add(raw_calls)
                    if choice.get("finish_reason") is not None:
                        saw_terminal = True
                        truncated = choice.get("finish_reason") == "length"
                        filtered = choice.get("finish_reason") == "content_filter"

        for kind, part in splitter.finish():
            if kind == "reasoning":
                reasoning_chars += len(part)
                if reasoning_chars > content_limit:
                    raise ProviderProtocolError(
                        "provider reasoning exceeded the configured completion limit"
                    )
                reasoning_parts.append(part)
                yield StreamReasoningDelta(delta=part)
            else:
                content_chars += len(part)
                if content_chars > content_limit:
                    raise ProviderProtocolError(
                        "provider output exceeded the configured completion limit"
                    )
                content_parts.append(part)
                yield StreamTextDelta(delta=part)

        if not saw_data:
            raise ProviderProtocolError("provider stream returned no completion events")
        if not saw_terminal:
            raise ProviderProtocolError(
                "provider stream ended without a terminal marker"
            )

        calls = tool_calls.finish()
        if filtered and not calls and not "".join(content_parts).strip():
            # Told as an empty answer, it was asked again and then blamed on
            # Think and the output limit, which have nothing to do with it. Not
            # raised: the usage the provider reported is paid for all the same.
            yield StreamDone(
                result=CompletionResult(
                    message=ChatMessage(role="assistant"),
                    stop_reason="error",
                    usage=usage,
                    error=f"'{self._model}' refused to answer this: the provider's "
                    "content filter stopped it. Rephrase the message, or choose "
                    "another model.",
                    error_code="provider_refused",
                    error_kind="invalid_request",
                )
            )
            return
        yield StreamDone(
            result=CompletionResult(
                message=ChatMessage(
                    role="assistant",
                    content="".join(content_parts) or None,
                    tool_calls=calls,
                    provider_reasoning="".join(reasoning_parts) or None,
                    provider_reasoning_details=reasoning_details.finish(),
                ),
                stop_reason=(
                    "tool_calls" if calls else "max_tokens" if truncated else "end_turn"
                ),
                usage=usage,
            )
        )

    async def _checked_json(self, response: httpx.Response) -> dict[str, Any]:
        if response.status_code >= 400:
            body = await _bounded_response_json(response)
            raise self._provider_failure(
                body,
                fallback=f"provider returned HTTP {response.status_code}",
                status_code=response.status_code,
                retry_after_s=retry_after_seconds(response.headers),
            )
        content = await read_bounded_body(
            response,
            max_bytes=_MAX_JSON_RESPONSE_BYTES,
            too_large_message="provider response exceeded the 5 MB limit",
        )
        try:
            payload = json.loads(content)
        except (json.JSONDecodeError, UnicodeDecodeError) as exc:
            raise ProviderProtocolError("provider returned invalid JSON") from exc
        if not isinstance(payload, dict):
            raise ProviderProtocolError("provider returned a non-object response")
        return payload

    def _headers(self) -> dict[str, str]:
        headers = {
            **self._extra_headers,
            **IDENTITY_ENCODING,
            "Content-Type": "application/json",
        }
        if self._api_key:
            headers["Authorization"] = f"Bearer {self._api_key}"
        return headers

    def _url(self, path: str) -> str:
        return f"{self._base_url}{path}"

    def _customize_payload(
        self, payload: dict[str, Any], request: CompletionRequest
    ) -> None:
        """Translate controls explicitly; capability gating follows in 2.4."""
        if request.reasoning is not None:
            if request.reasoning.thinking_budget is not None:
                raise ProviderError(
                    "This endpoint accepts reasoning effort, "
                    "not a thinking token budget.",
                    kind="invalid_request",
                )
            if request.reasoning.effort is not None:
                payload["reasoning_effort"] = request.reasoning.effort

    def _provider_failure(
        self,
        payload: Any,
        *,
        fallback: str,
        status_code: int | None = None,
        retry_after_s: float | None = None,
    ) -> ProviderConnectionError:
        details = provider_error_details(payload, fallback=fallback)
        effective_status = status_code or details.status_code
        message = self._format_provider_error(details, effective_status)
        return ProviderConnectionError(
            self._safe_error(message),
            kind=failure_kind(
                effective_status, details.error_type, details.provider_code
            ),
            provider_message=self._safe_error(details.message),
            code=self._error_code(details, effective_status),
            retryable=retryable_response(
                effective_status, details.error_type, details.provider_code
            ),
            retry_after_s=retry_after_s,
            status_code=effective_status,
            error_type=details.error_type,
        )

    def _error_code(
        self, details: ProviderErrorDetails, status_code: int | None
    ) -> str:
        return _status_code(status_code)

    def _format_provider_error(
        self, details: ProviderErrorDetails, status_code: int | None
    ) -> str:
        return details.message

    def _friendly_error(self, exc: Exception) -> str:
        if isinstance(exc, ProviderConnectionError):
            return self._safe_error(str(exc))
        if isinstance(exc, (TimeoutError, httpx.TimeoutException)):
            return f"{self._provider_name} timed out at {self._base_url}."
        if isinstance(exc, httpx.ConnectError):
            return (
                f"{self._provider_name} is not reachable at {self._base_url}. Check "
                "your internet connection, then try again."
            )
        if isinstance(exc, httpx.TransportError):
            return (
                f"The connection to {self._provider_name} dropped before it finished. "
                "Check your internet connection, then try again."
            )
        return self._safe_error(
            f"{self._provider_name} request failed: {str(exc)[:1_500]}"
        )

    def _safe_error(self, message: str) -> str:
        return (
            message.replace(self._api_key, "[REDACTED]") if self._api_key else message
        )


async def _iter_stream_data(response: httpx.Response) -> AsyncIterator[str]:
    async for event in iter_stream_data(
        response,
        max_line_bytes=_MAX_STREAM_LINE_BYTES,
        max_event_bytes=_MAX_STREAM_EVENT_BYTES,
        max_total_bytes=_MAX_STREAM_BYTES,
        max_events=_MAX_STREAM_EVENTS,
    ):
        yield event


def _content_limit(max_tokens: int) -> int:
    return min(8_000_000, max(16_384, max(1, int(max_tokens)) * 16))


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


#: Causes OpenRouter names itself that have nothing to do with thinking sent
#: back; sent again without it, the request would only be refused again.
_OTHER_CAUSES = frozenset(
    {
        "content_policy_violation",
        "context_length_exceeded",
        "invalid_image",
        "max_tokens_exceeded",
        "moderation",
        "refusal",
        "string_too_long",
        "token_limit_exceeded",
    }
)


def _may_be_about_thinking(error: ProviderConnectionError) -> bool:
    """Whether a refusal could mean the thinking sent back no longer fits.

    The provider's own words for it rarely come through, so it is any 400 that
    does not say it is about something else.
    """

    return (
        error.status_code == 400
        and error.kind == "invalid_request"
        and (error.error_type or "").lower() not in _OTHER_CAUSES
    )


#: Sampling parameters a request can do without; dropped when the model's
#: catalogue entry says it does not take them, or when the model refuses one.
_OPTIONAL_PARAMETERS = ("temperature", "stop")


def _refused_parameter(body: Any) -> str | None:
    """The parameter an OpenAI-style 400 names as unsupported, if any.

    Read from the structured error (``param`` and ``code``), never from its
    prose: "Unsupported value: 'temperature' does not support 0.2 with this
    model" arrives as ``{"param": "temperature", "code": "unsupported_value"}``.
    """

    error = body.get("error") if isinstance(body, dict) else None
    if not isinstance(error, dict) or error.get("code") not in {
        "unsupported_value",
        "unsupported_parameter",
    }:
        return None
    param = error.get("param")
    return param if isinstance(param, str) else None


def _status_code(status: int | None) -> str:
    if status in {401, 403}:
        return "provider_authentication_failed"
    if status == 402:
        return "provider_payment_required"
    if status == 404:
        return "provider_endpoint_or_model_missing"
    if status == 429:
        return "provider_rate_limited"
    return "provider_http_error" if status is not None else "provider_error"


def _as_int(value: Any) -> int | None:
    try:
        return int(value) if value is not None else None
    except (TypeError, ValueError):
        return None


def _model_capabilities(raw: dict[str, Any]) -> ProviderCapabilities:
    supported_raw = raw.get("supported_parameters")
    supported = (
        {str(value).strip().lower() for value in supported_raw if str(value).strip()}
        if isinstance(supported_raw, list)
        else None
    )
    architecture = raw.get("architecture")
    modalities_raw = (
        architecture.get("input_modalities") if isinstance(architecture, dict) else None
    )
    modalities = (
        {str(value).strip().lower() for value in modalities_raw if str(value).strip()}
        if isinstance(modalities_raw, list)
        else None
    )
    raw_names = set()
    if supported is not None:
        raw_names.update(supported)
    if modalities is not None:
        raw_names.update(f"input:{value}" for value in modalities)
    if thinks_only_when_asked(raw):
        raw_names.add(THINKS_WHEN_ASKED)
    capabilities = ProviderCapabilities(
        tool_calling=None if supported is None else "tools" in supported,
        vision=None if modalities is None else bool({"image", "video"} & modalities),
        pdf=None if modalities is None else "file" in modalities,
        json_mode=(
            None
            if supported is None
            else bool({"response_format", "structured_outputs"} & supported)
        ),
        reasoning=(
            None
            if supported is None
            else bool(
                {"reasoning", "reasoning_effort", "include_reasoning"} & supported
            )
        ),
        raw=raw_names,
    )
    return ProviderCapabilities.model_validate(
        {**capabilities.model_dump(), **reasoning_metadata(raw)}
    )


def _error_result(message: str, *, code: str = "provider_error") -> StreamDone:
    return StreamDone(
        result=CompletionResult(
            message=ChatMessage(role="assistant", content=None),
            stop_reason="error",
            error=message,
            error_code=code,
        )
    )


__all__ = ["OpenAICompatibleClient"]
