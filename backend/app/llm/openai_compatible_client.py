"""OpenAI-compatible Chat Completions adapter using direct async HTTP."""

from __future__ import annotations

import asyncio
import json
import logging
from collections.abc import AsyncIterator, Mapping
from datetime import UTC, datetime
from email.utils import parsedate_to_datetime
from typing import Any

import httpx

from ..agent.events import ChatMessage, Usage
from ..settings.models import (
    OPENAI_DEFAULT_BASE_URL,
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
    StreamRetry,
    StreamTextDelta,
)
from .errors import ProviderConnectionError, ProviderError
from .http_limits import IDENTITY_ENCODING, iter_bounded_utf8_lines, read_bounded_body
from .http_utils import (
    ProviderErrorDetails,
    ProviderProtocolError,
    ToolCallAccumulator,
    provider_error_details,
    to_openai_messages,
    to_openai_tools,
    token_count,
)
from .reasoning import ReasoningSplitter

_MAX_JSON_RESPONSE_BYTES = 5_000_000
_MAX_ERROR_RESPONSE_BYTES = 1_000_000
_MAX_STREAM_LINE_BYTES = 1_000_000
_MAX_STREAM_BYTES = 16_000_000
# One SSE event may span many `data:` continuation lines. Each line is already
# bounded, but without a per-event ceiling an event could still accumulate the
# whole cumulative stream budget in a list and double it again when joined.
_MAX_STREAM_EVENT_BYTES = 2_000_000
_MAX_STREAM_EVENTS = 100_000


class OpenAICompatibleClient:
    def __init__(
        self,
        *,
        api_key: str | None,
        model: str,
        base_url: str = OPENAI_DEFAULT_BASE_URL,
        default_max_tokens: int = 4_096,
        temperature: float = 0.2,
        supports_tools: bool | None = None,
        max_retries: int = 1,
        base_backoff: float = 0.25,
        timeout: float = 90.0,
        client: httpx.AsyncClient | None = None,
        provider_kind: ProviderKind = ProviderKind.OPENAI_COMPATIBLE,
        provider_name: str = "OpenAI-compatible provider",
        extra_headers: Mapping[str, str] | None = None,
    ) -> None:
        self._api_key = api_key.strip() if api_key else None
        if (
            provider_kind
            not in {
                ProviderKind.LOCAL_OPENAI_COMPATIBLE,
                ProviderKind.VLLM,
            }
            and not self._api_key
        ):
            raise ValueError("api_key must not be empty")
        self._base_url = normalize_provider_base_url(provider_kind, base_url)
        self._provider_name = provider_name.strip() or "OpenAI-compatible provider"
        self._extra_headers = dict(extra_headers or {})
        self._model = model.strip()
        self._default_max_tokens = default_max_tokens
        self._temperature = temperature
        self._supports_tools = supports_tools
        self._max_retries = max_retries
        self._base_backoff = base_backoff
        self._total_timeout = max(1.0, float(timeout))
        self._owns_client = client is None
        self._client = client or httpx.AsyncClient(
            timeout=httpx.Timeout(timeout, connect=min(timeout, 10.0)),
            follow_redirects=False,
        )

    async def aclose(self) -> None:
        if self._owns_client:
            await self._client.aclose()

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
                    context_window=_as_int(raw.get("context_length")),
                    capabilities=capabilities,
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
                    "name": "open_friday_health_check",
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
            max_tokens=8,
        )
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

        attempt = 0
        while True:
            emitted_visible_delta = False
            try:
                # httpx enforces connect/read inactivity deadlines. A wall-clock
                # deadline around the whole iterator would kill a healthy local
                # model that keeps streaming for longer than 90 seconds.
                async for event in self._stream_once(request):
                    if isinstance(event, (StreamTextDelta, StreamReasoningDelta)):
                        emitted_visible_delta = True
                    yield event
                return
            except Exception as exc:
                retryable = isinstance(
                    exc, (TimeoutError, httpx.TimeoutException, httpx.TransportError)
                ) or bool(getattr(exc, "retryable", False))
                if (
                    retryable
                    and not emitted_visible_delta
                    and attempt < self._max_retries
                ):
                    attempt += 1
                    exponential_delay = self._base_backoff * (2 ** (attempt - 1))
                    retry_after = getattr(exc, "retry_after_s", None)
                    delay = min(60.0, max(exponential_delay, retry_after or 0.0))
                    yield StreamRetry(
                        attempt=attempt,
                        max_attempts=self._max_retries,
                        delay_s=delay,
                        reason=self._friendly_error(exc),
                    )
                    await asyncio.sleep(delay)
                    continue
                yield _error_result(
                    self._friendly_error(exc),
                    code=getattr(exc, "code", "provider_connection_error"),
                )
                return

    async def _stream_once(
        self, request: CompletionRequest
    ) -> AsyncIterator[StreamEvent]:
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
            payload["tools"] = to_openai_tools(request.tools)
        if request.stop:
            payload["stop"] = request.stop
        if request.tool_choice is not None:
            payload["tool_choice"] = (
                {"type": "function", "function": {"name": request.tool_choice.name}}
                if isinstance(request.tool_choice, NamedToolChoice)
                else request.tool_choice
            )
        self._customize_payload(payload, request)

        content_parts: list[str] = []
        reasoning_parts: list[str] = []
        reasoning_details: list[dict[str, Any]] = []
        content_chars = 0
        reasoning_chars = 0
        reasoning_detail_chars = 0
        splitter = ReasoningSplitter()
        content_limit = _content_limit(request.max_tokens or self._default_max_tokens)
        tool_calls = ToolCallAccumulator(id_prefix="openai_call")
        usage: Usage | None = None
        saw_data = False
        saw_terminal = False
        async with self._client.stream(
            "POST",
            self._url("/chat/completions"),
            headers={**self._headers(), "Accept": "text/event-stream"},
            json=payload,
        ) as response:
            if response.status_code >= 400:
                body = await _bounded_response_json(response)
                raise self._provider_failure(
                    body,
                    fallback=f"provider returned HTTP {response.status_code}",
                    status_code=response.status_code,
                    retry_after_s=_retry_after_seconds(
                        response.headers.get("retry-after")
                    ),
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
                        # `reasoning_content` is the DeepSeek/vLLM spelling and
                        # `reasoning` is OpenRouter's; both were being dropped.
                        raw_reasoning = delta.get("reasoning_content") or delta.get(
                            "reasoning"
                        )
                        raw_details = delta.get("reasoning_details")
                        detail_text = ""
                        if isinstance(raw_details, list):
                            for detail in raw_details:
                                if not isinstance(detail, dict):
                                    continue
                                detail_size = len(
                                    json.dumps(
                                        detail,
                                        ensure_ascii=False,
                                        separators=(",", ":"),
                                    )
                                )
                                reasoning_detail_chars += detail_size
                                if reasoning_detail_chars > content_limit:
                                    raise ProviderProtocolError(
                                        "provider reasoning details exceeded the "
                                        "configured completion limit"
                                    )
                                # Retain signed/encrypted entries for the next
                                # tool round, but only render human-readable
                                # text or summary entries in the chat.
                                reasoning_details.append(dict(detail))
                                if detail.get("type") in {
                                    "reasoning.text",
                                    "reasoning.summary",
                                }:
                                    value = detail.get("text") or detail.get("summary")
                                    if value:
                                        detail_text += str(value)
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
                        text = delta.get("content")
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
        yield StreamDone(
            result=CompletionResult(
                message=ChatMessage(
                    role="assistant",
                    content="".join(content_parts) or None,
                    tool_calls=calls,
                    provider_reasoning="".join(reasoning_parts) or None,
                    provider_reasoning_details=reasoning_details,
                ),
                stop_reason="tool_calls" if calls else "end_turn",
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
                retry_after_s=_retry_after_seconds(response.headers.get("retry-after")),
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
            code=_status_code(effective_status),
            retryable=_is_transient_error(
                effective_status, details.error_type, details.provider_code
            ),
            retry_after_s=retry_after_s,
        )

    def _format_provider_error(
        self, details: ProviderErrorDetails, status_code: int | None
    ) -> str:
        return details.message

    def _friendly_error(self, exc: Exception) -> str:
        if isinstance(exc, ProviderConnectionError):
            return self._safe_error(str(exc))
        if isinstance(exc, (TimeoutError, httpx.TimeoutException)):
            return f"{self._provider_name} timed out at {self._base_url}."
        if isinstance(exc, httpx.TransportError):
            return f"{self._provider_name} is not reachable at {self._base_url}: {exc}"
        return self._safe_error(
            f"{self._provider_name} request failed: {str(exc)[:1_500]}"
        )

    def _safe_error(self, message: str) -> str:
        return (
            message.replace(self._api_key, "[REDACTED]") if self._api_key else message
        )


async def _iter_stream_data(response: httpx.Response) -> AsyncIterator[str]:
    """Yield SSE data payloads, accepting NDJSON from looser compatible APIs."""

    data_lines: list[str] = []
    event_chars = 0
    total_chars = 0
    event_count = 0

    def count_event() -> None:
        nonlocal event_count
        event_count += 1
        if event_count > _MAX_STREAM_EVENTS:
            raise ProviderProtocolError("provider stream exceeded the event limit")

    async for raw_line in iter_bounded_utf8_lines(
        response,
        max_line_bytes=_MAX_STREAM_LINE_BYTES,
        line_too_large_message="provider stream line exceeded the 1 MB limit",
        invalid_utf8_message="provider stream contained invalid UTF-8",
        max_total_bytes=_MAX_STREAM_BYTES,
        total_too_large_message="provider stream exceeded the 16 MB limit",
    ):
        total_chars += len(raw_line)
        if total_chars > _MAX_STREAM_BYTES:
            raise ProviderProtocolError("provider stream exceeded the 16 MB limit")
        line = raw_line.rstrip("\r")
        if not line:
            if data_lines:
                count_event()
                yield "\n".join(data_lines)
                data_lines = []
                event_chars = 0
            continue
        if line.startswith(":") or line.startswith("event:") or line.startswith("id:"):
            continue
        if line.startswith("data:"):
            fragment = line[5:].lstrip()
            event_chars += len(fragment) + 1
            if event_chars > _MAX_STREAM_EVENT_BYTES:
                raise ProviderProtocolError(
                    "provider stream event exceeded the 2 MB limit"
                )
            data_lines.append(fragment)
        elif line.lstrip().startswith("{") or line.strip() == "[DONE]":
            if data_lines:
                count_event()
                yield "\n".join(data_lines)
                data_lines = []
                event_chars = 0
            count_event()
            yield line.strip()
    if data_lines:
        yield "\n".join(data_lines)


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


_TRANSIENT_ERROR_TYPES = {
    "rate_limit_exceeded",
    "rate_limited",
    "provider_overloaded",
    "provider_unavailable",
    "server",
    "server_error",
    "timeout",
    "temporarily_unavailable",
    "unmapped",
}


def _is_transient_error(
    status_code: int | None, error_type: str | None, provider_code: str | None
) -> bool:
    if status_code in {408, 425, 429} or (
        status_code is not None and status_code >= 500
    ):
        return True
    labels = {
        value.strip().lower()
        for value in (error_type, provider_code)
        if value and value.strip()
    }
    return bool(labels & _TRANSIENT_ERROR_TYPES)


def _retry_after_seconds(value: str | None) -> float | None:
    if not value or not value.strip():
        return None
    raw = value.strip()
    try:
        return max(0.0, min(float(raw), 60.0))
    except ValueError:
        logging.getLogger(__name__).debug(
            "Handled failure in _retry_after_seconds", exc_info=True
        )
    try:
        target = parsedate_to_datetime(raw)
    except (TypeError, ValueError, OverflowError):
        return None
    if target.tzinfo is None:
        target = target.replace(tzinfo=UTC)
    return max(0.0, min((target - datetime.now(UTC)).total_seconds(), 60.0))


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
    return ProviderCapabilities(
        tool_calling=None if supported is None else "tools" in supported,
        vision=None if modalities is None else bool({"image", "video"} & modalities),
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
