"""Native Anthropic Messages API over bounded HTTPX streams, without an SDK."""

from __future__ import annotations

import asyncio
import json
from collections.abc import AsyncGenerator, AsyncIterator
from contextlib import aclosing
from typing import Any

import httpx

from ..settings.models import (
    ANTHROPIC_DEFAULT_BASE_URL,
    ModelInfo,
    ProviderCapabilities,
    ProviderKind,
    normalize_provider_base_url,
)
from .anthropic_content import anthropic_payload
from .anthropic_stream import AnthropicStream
from .base import CompletionRequest, StreamDone, StreamEvent
from .controls import ReasoningOptions
from .errors import ProviderConnectionError
from .http_limits import IDENTITY_ENCODING, read_bounded_body
from .http_utils import ProviderProtocolError, provider_error_details, token_count
from .model_controls import prepare_request
from .model_metadata import anthropic_capabilities, token_limit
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
_MAX_CATALOG_BYTES = 5_000_000


class AnthropicClient:
    def __init__(
        self,
        *,
        api_key: str,
        model: str,
        base_url: str = ANTHROPIC_DEFAULT_BASE_URL,
        default_max_tokens: int = 4096,
        temperature: float = 0.2,
        capabilities: ProviderCapabilities | None = None,
        reasoning: ReasoningOptions | None = None,
        max_retries: int = 1,
        base_backoff: float = 0.5,
        timeout: float = 90.0,
        client: httpx.AsyncClient | None = None,
    ) -> None:
        if not api_key.strip():
            raise ValueError("Anthropic API key must not be empty")
        self._api_key = api_key.strip()
        self._model = model.strip()
        self._base_url = normalize_provider_base_url(ProviderKind.ANTHROPIC, base_url)
        self._default_max_tokens = default_max_tokens
        self._temperature = temperature
        self._capabilities = capabilities or ProviderCapabilities()
        self._reasoning = reasoning
        self._retry_policy = RetryPolicy(max_retries, base_backoff)
        self._owns_client = client is None
        self._timeout = timeout
        self._client = client or httpx.AsyncClient(
            timeout=httpx.Timeout(timeout, connect=min(timeout, 10)),
            follow_redirects=False,
        )

    async def aclose(self) -> None:
        if self._owns_client:
            await self._client.aclose()

    def _headers(self) -> dict[str, str]:
        return {
            **IDENTITY_ENCODING,
            "x-api-key": self._api_key,
            "anthropic-version": "2023-06-01",
            "Content-Type": "application/json",
        }

    def _url(self, path: str) -> str:
        return f"{self._base_url}/v1{path}"

    def _payload(self, request: CompletionRequest) -> dict[str, Any]:
        capabilities = self._capabilities
        return anthropic_payload(
            request,
            model=self._model,
            max_tokens=request.max_tokens
            if request.max_tokens is not None
            else self._default_max_tokens,
            temperature=self._temperature,
            # Every model since Opus 4.7 rejects sampling parameters, and those
            # are the models that take no manual thinking budget (B-072). With
            # nothing reported, sampling is left out: the provider default
            # works on every model.
            sampling=capabilities.thinking_budget is True,
            adaptive_default=capabilities.reasoning is True
            and capabilities.thinking_budget is False,
        )

    async def stream(self, request: CompletionRequest) -> AsyncIterator[StreamEvent]:
        async with aclosing(
            stream_with_retry(
                lambda: self._stream_once(request),
                policy=self._retry_policy,
                format_error=self._friendly_error,
            )
        ) as stream:
            async for event in stream:
                yield event

    async def _stream_once(
        self, request: CompletionRequest
    ) -> AsyncGenerator[StreamEvent, None]:
        request = prepare_request(
            request, self._capabilities, self._reasoning, self._default_max_tokens
        )
        payload = self._payload(request)
        state = AnthropicStream(payload["max_tokens"])
        async with self._client.stream(
            "POST",
            self._url("/messages"),
            json=payload,
            headers={**self._headers(), "Accept": "text/event-stream"},
        ) as response:
            if response.status_code >= 300:
                await self._checked_json(response)
            async for raw in iter_stream_data(response):
                try:
                    event = json.loads(raw)
                except json.JSONDecodeError as exc:
                    raise ProviderProtocolError(
                        "Anthropic stream contained invalid JSON"
                    ) from exc
                if not isinstance(event, dict):
                    raise ProviderProtocolError(
                        "Anthropic stream contained a non-object event"
                    )
                if event.get("type") == "error":
                    raise self._failure(event)
                for delta in state.accept(event):
                    yield delta
                if state.stopped:
                    break
        yield StreamDone(state.finish())

    async def _checked_json(self, response: httpx.Response) -> dict[str, Any]:
        error = response.status_code >= 300
        content = await read_bounded_body(
            response,
            max_bytes=_MAX_ERROR_RESPONSE_BYTES if error else _MAX_JSON_RESPONSE_BYTES,
            too_large_message="Anthropic response exceeded its body limit",
        )
        try:
            payload = json.loads(content)
        except (json.JSONDecodeError, UnicodeDecodeError) as exc:
            if error:
                raise self._failure(
                    {},
                    status=response.status_code,
                    retry_after=retry_after_seconds(response.headers),
                ) from exc
            raise ProviderProtocolError("Anthropic returned invalid JSON") from exc
        if error:
            raise self._failure(
                payload,
                status=response.status_code,
                retry_after=retry_after_seconds(response.headers),
            )
        if not isinstance(payload, dict):
            raise ProviderProtocolError("Anthropic returned a non-object response")
        return payload

    def _failure(
        self,
        payload: Any,
        *,
        status: int | None = None,
        retry_after: float | None = None,
    ) -> ProviderConnectionError:
        details = provider_error_details(payload, fallback="Anthropic request failed")
        mapped = {
            "overloaded_error": 529,
            "rate_limit_error": 429,
            "authentication_error": 401,
            "permission_error": 403,
            "invalid_request_error": 400,
            "not_found_error": 404,
            "api_error": 500,
        }
        error = payload.get("error") if isinstance(payload, dict) else None
        label = error.get("type") if isinstance(error, dict) else None
        effective = (
            status
            if status is not None
            else mapped.get(label or details.error_type or "")
        )
        code = {
            401: "provider_authentication_failed",
            403: "provider_authentication_failed",
            429: "provider_rate_limited",
            404: "provider_endpoint_or_model_missing",
        }.get(effective or 0, "provider_http_error")
        return ProviderConnectionError(
            self._safe(details.message),
            code=code,
            kind=failure_kind(effective, details.error_type),
            provider_message=self._safe(details.message),
            retryable=retryable_response(effective),
            retry_after=retry_after,
        )

    def _safe(self, message: str) -> str:
        return message.replace(self._api_key, "[REDACTED]")

    def _friendly_error(self, error: Exception) -> str:
        if isinstance(error, (TimeoutError, httpx.TimeoutException)):
            return "Anthropic timed out. Retry the request."
        if isinstance(error, httpx.TransportError):
            return "Anthropic is not reachable. Check the connection and retry."
        return self._safe(str(error))

    async def list_models(self) -> list[ModelInfo]:
        models: list[ModelInfo] = []
        cursor: str | None = None
        seen: set[str] = set()
        catalog_bytes = 0
        async with asyncio.timeout(self._timeout):
            for _ in range(100):
                params = {"limit": "100"}
                if cursor:
                    params["after_id"] = cursor
                async with self._client.stream(
                    "GET", self._url("/models"), params=params, headers=self._headers()
                ) as response:
                    payload = await self._checked_json(response)
                catalog_bytes += len(json.dumps(payload).encode("utf-8"))
                if catalog_bytes > _MAX_CATALOG_BYTES:
                    raise ProviderProtocolError(
                        "Anthropic model catalog exceeded its total limit"
                    )
                data = payload.get("data")
                if not isinstance(data, list):
                    raise ProviderProtocolError("Anthropic model list has invalid data")
                for raw in data:
                    if (
                        not isinstance(raw, dict)
                        or not isinstance(raw.get("id"), str)
                        or not raw["id"]
                    ):
                        raise ProviderProtocolError(
                            "Anthropic model list has an invalid model"
                        )
                    models.append(
                        ModelInfo(
                            id=raw["id"],
                            name=raw.get("display_name") or raw["id"],
                            context_window=token_limit(
                                raw.get("max_input_tokens"), context=True
                            ),
                            max_output_tokens=token_limit(raw.get("max_tokens")),
                            capabilities=anthropic_capabilities(raw),
                            details={k: v for k, v in raw.items() if k != "id"},
                        )
                    )
                if payload.get("has_more") is not True:
                    return models
                cursor = payload.get("last_id")
                if not isinstance(cursor, str) or not cursor or cursor in seen:
                    raise ProviderProtocolError(
                        "Anthropic model pagination has an invalid cursor"
                    )
                seen.add(cursor)
            raise ProviderProtocolError(
                "Anthropic model pagination exceeded its page limit"
            )

    async def count_tokens(self, request: CompletionRequest) -> int:
        payload = self._payload(request)
        for key in (
            "stream",
            "max_tokens",
            "temperature",
            "stop_sequences",
            "output_config",
        ):
            payload.pop(key, None)
        async with asyncio.timeout(self._timeout):
            async with self._client.stream(
                "POST",
                self._url("/messages/count_tokens"),
                json=payload,
                headers=self._headers(),
            ) as response:
                body = await self._checked_json(response)
        count = token_count(body.get("input_tokens"))
        if count is None:
            raise ProviderProtocolError("Anthropic returned an invalid token count")
        return count

    async def probe_chat(self) -> None:
        from ..agent.events import ChatMessage

        request = CompletionRequest(
            messages=[ChatMessage(role="user", content="Reply with OK.")],
            reasoning=ReasoningOptions(),
            max_tokens=8,
            tools=[
                {
                    "name": "flow_health_check",
                    "description": "A no-op tool schema check.",
                    "parameters": {"type": "object", "properties": {}},
                }
            ],
        )
        if self._capabilities.tool_calling is False:
            request.tools = []
        async for event in self.stream(request):
            if event.type == "done" and event.result.stop_reason == "error":
                raise ProviderConnectionError(
                    event.result.error or "Anthropic inference check failed",
                    code="provider_inference_probe_failed",
                )
