"""Dedicated OpenRouter adapter built on the OpenAI-compatible wire protocol."""

from __future__ import annotations

import asyncio
import hashlib
from itertools import takewhile
from typing import Any, Literal

import httpx

from ..agent.events import ChatMessage
from ..settings.models import (
    OPENROUTER_DEFAULT_BASE_URL,
    ProviderCapabilities,
    ProviderKind,
)
from .base import CompletionRequest
from .controls import ReasoningOptions
from .errors import ProviderConnectionError
from .http_utils import ProviderErrorDetails
from .openai_compatible_client import OpenAICompatibleClient


def _mark_for_cache(messages: list[dict[str, Any]]) -> None:
    """Ask Claude's cache to keep what the next request starts with too.

    Two marks: the end of the instructions, which carries the tools before them,
    and the newest message the user sent, which carries the conversation. They go
    on text blocks, the only place OpenRouter documents for them.
    """

    instructions = list(takewhile(lambda item: item["role"] == "system", messages))
    said = [item for item in messages if item["role"] == "user"]
    for message in (*instructions[-1:], *said[-1:]):
        content = message["content"]
        if isinstance(content, str):
            content = [{"type": "text", "text": content}]
        for index in range(len(content) - 1, -1, -1):
            if content[index].get("text"):
                content[index] = {
                    **content[index],
                    "cache_control": {"type": "ephemeral"},
                }
                message["content"] = content
                break


class OpenRouterClient(OpenAICompatibleClient):
    """Use OpenRouter's official API root and application-attribution header."""

    def __init__(
        self,
        *,
        api_key: str,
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
        task_id: str | None = None,
    ) -> None:
        #: Which of the user's tasks this is, as a hash: it says nothing about it.
        self._task_key = (
            hashlib.sha256(f"flow-task:{task_id}".encode()).hexdigest()[:32]
            if task_id
            else None
        )
        super().__init__(
            api_key=api_key,
            model=model,
            base_url=base_url,
            default_max_tokens=default_max_tokens,
            temperature=temperature,
            capabilities=capabilities,
            reasoning=reasoning,
            supports_tools=supports_tools,
            context_window=context_window,
            max_retries=max_retries,
            base_backoff=base_backoff,
            timeout=timeout,
            client=client,
            provider_kind=ProviderKind.OPENROUTER,
            provider_name="OpenRouter",
            extra_headers={
                # OpenRouter has used both names across API revisions. Sending
                # both is harmless and keeps attribution working for either.
                "X-Title": "Flow",
                "X-OpenRouter-Title": "Flow",
                # Adds typed routing fields to failures. Only allowlisted scalar
                # error fields are surfaced by the base adapter.
                "X-OpenRouter-Metadata": "enabled",
            },
        )

    async def verify_credentials(self) -> None:
        """Confirm the API key itself is accepted, with no model involved.

        OpenRouter serves /models without authentication, so listing models
        proves nothing about the key. /key is authenticated and cheap: it is the
        only way to distinguish a valid key from a typo before a model has been
        chosen, which is exactly the state a first-time user tests from.
        """

        try:
            async with asyncio.timeout(self._total_timeout):
                async with self._client.stream(
                    "GET", self._url("/key"), headers=self._headers()
                ) as response:
                    await self._checked_json(response)
        except (TimeoutError, httpx.TimeoutException, httpx.TransportError) as exc:
            raise ProviderConnectionError(
                self._friendly_error(exc),
                code="provider_unavailable",
            ) from exc

    async def probe_chat(self) -> None:
        """Verify streamed inference and tool acceptance, not only key discovery."""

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
                    event.result.error or "OpenRouter inference health check failed.",
                    code="provider_inference_probe_failed",
                )
            return
        raise ProviderConnectionError(
            "OpenRouter inference health check ended without a completion.",
            code="provider_inference_probe_failed",
        )

    def _customize_payload(
        self, payload: dict[str, Any], request: CompletionRequest
    ) -> None:
        if request.reasoning is not None:
            if request.reasoning.thinking_budget is not None:
                payload["reasoning"] = {"max_tokens": request.reasoning.thinking_budget}
            elif request.reasoning.effort is not None:
                payload["reasoning"] = {"effort": request.reasoning.effort}
        # Do not route a coding/research request to an endpoint that silently
        # ignores tools. Provider failover remains enabled for model uptime.
        payload["provider"] = {
            "allow_fallbacks": True,
            "require_parameters": bool(request.tools),
        }
        # A task's messages all go to the provider that served its first, whose
        # cache holds what was already read (OpenRouter's sticky routing).
        if self._task_key is not None:
            payload["session_id"] = self._task_key
        # Most providers cache by themselves; Claude only where it is asked to.
        if self._model.lower().removeprefix("~").startswith("anthropic/"):
            _mark_for_cache(payload["messages"])

    def _error_code(
        self, details: ProviderErrorDetails, status_code: int | None
    ) -> str:
        if status_code == 403 and not _is_key_failure(details, status_code):
            if _forbidden_by(details) == "limit":
                return "provider_payment_required"
            return "provider_refused"
        return super()._error_code(details, status_code)

    def _format_provider_error(
        self, details: ProviderErrorDetails, status_code: int | None
    ) -> str:
        category = (details.error_type or details.provider_code or "").strip()
        label = f" ({category})" if category else ""
        http_label = (
            f"HTTP {status_code}" if status_code is not None else "provider error"
        )
        raw = details.message.strip()
        generic = raw.lower() in {
            "provider returned error",
            "provider chat request failed",
            "internal server error",
        }

        if details.provider_code == "context_length_exceeded":
            return (
                f"This is longer than '{self._model}' can read at once "
                f"({http_label}). Start a new task, attach less, or choose a model "
                "with a larger context window."
                + ("" if generic else f" Provider message: {raw}")
            )
        if status_code == 403 and not _is_key_failure(details, status_code):
            if _forbidden_by(details) == "limit":
                return (
                    f"A spending limit on the OpenRouter account stopped this request "
                    f"({http_label}): {raw.rstrip('.')}. Raise the limit in the "
                    "OpenRouter account, then try again."
                )
            return f"OpenRouter refused this request ({http_label}): {raw}"
        if _is_key_failure(details, status_code):
            return (
                f"OpenRouter rejected the API "
                f"key ({http_label}){label}. Re-enter the key in "
                "Settings and test the provider again."
            )
        if status_code == 402 or category in {
            "insufficient_credits",
            "payment_required",
        }:
            return (
                f"OpenRouter has insufficient "
                f"credits or free quota ({http_label}){label}. "
                "Check the OpenRouter account limits or select an available free model."
            )
        if status_code == 404 and "no endpoints found" in raw.lower():
            # The model exists; no provider behind it accepts this request.
            return (
                f"OpenRouter has no endpoint for model '{self._model}' that accepts "
                f"this request ({http_label}): {raw[:200]} Refresh models in Settings "
                "so Flow knows which parameters the model takes, or choose another "
                "model."
            )
        if status_code == 404 or category == "not_found":
            return (
                f"OpenRouter could not find "
                f"model '{self._model}' ({http_label}){label}. "
                "Refresh models in Settings and select a current tool-capable model."
            )
        if status_code == 429 or category in {"rate_limit_exceeded", "rate_limited"}:
            return (
                f"OpenRouter rate-limited model '{self._model}' ({http_label}){label}. "
                "Flow will back off before retrying; if it persists, select "
                "'openrouter/free' or another tool-capable model."
            )
        if (status_code is not None and status_code >= 500) or category in {
            "provider_overloaded",
            "provider_unavailable",
            "server",
            "server_error",
            "timeout",
            "temporarily_unavailable",
            "unmapped",
        }:
            detail = "" if generic else f" Provider message: {raw}"
            return (
                f"OpenRouter's upstream provider is temporarily unable to serve model "
                f"'{self._model}' ({http_label}){label}.{detail} "
                "The API key was accepted; "
                "retry or select 'openrouter/free' for broader model fallback."
            )
        return f"OpenRouter request failed ({http_label}){label}: {raw}"


def _is_key_failure(details: ProviderErrorDetails, status_code: int | None) -> bool:
    """Whether the key itself was refused, not what was asked with it."""

    if status_code == 401 or _labels(details) & _KEY_LABELS:
        return True
    return status_code == 403 and _forbidden_by(details) == "key"


def _forbidden_by(details: ProviderErrorDetails) -> Literal["limit", "content", "key"]:
    """What a 403 is about: OpenRouter sends one, with the key accepted, when a
    spending limit is used up or a guardrail or moderation stops the input.

    Its typed fields say which; the message's words decide only without them.
    """

    labels = _labels(details)
    text = details.message.lower()
    if details.limit_source or "payment_required" in labels:
        return "limit"
    if labels & _CONTENT_LABELS:
        return "content"
    if labels & _KEY_LABELS:
        return "key"
    if "permission_denied" in labels:
        # The key is good; it, or a guardrail, does not allow this request.
        return "content"
    if any(word in text for word in ("moderation", "flagged", "guardrail")):
        return "content"
    return "limit" if "limit" in text or "budget" in text else "key"


def _labels(details: ProviderErrorDetails) -> set[str]:
    return {
        label.lower() for label in (details.error_type, details.provider_code) if label
    }


_KEY_LABELS = frozenset({"authentication", "invalid_api_key"})
_CONTENT_LABELS = frozenset({"content_policy_violation", "refusal", "moderation"})


__all__ = ["OpenRouterClient"]
