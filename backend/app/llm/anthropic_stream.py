"""Bounded Anthropic stream state; signed blocks stay provider-private."""

from __future__ import annotations

import copy
import json
from typing import Any

from ..agent.events import ChatMessage, ToolCall, Usage
from .base import CompletionResult, StreamEvent, StreamReasoningDelta, StreamTextDelta
from .http_utils import ProviderProtocolError, token_count


class AnthropicStream:
    def __init__(self, max_tokens: int) -> None:
        self.started = False
        self.stopped = False
        self.stop_reason: str | None = None
        self.stop_details: dict[str, Any] | None = None
        self.blocks: list[dict[str, Any]] = []
        self.active: int | None = None
        self.arguments = ""
        self.usage: dict[str, Any] = {}
        self.limit = min(8_000_000, max(16_384, max_tokens * 16))
        self.characters = 0

    def accept(self, event: dict[str, Any]) -> list[StreamEvent]:
        kind = event.get("type")
        if kind == "message_start":
            if self.started or not isinstance(event.get("message"), dict):
                raise ProviderProtocolError("Invalid Anthropic message start")
            self.started = True
            self._usage(event["message"].get("usage"))
        elif kind == "content_block_start":
            index = event.get("index")
            raw = event.get("content_block")
            if (
                not self.started
                or self.active is not None
                or type(index) is not int
                or index != len(self.blocks)
                or index >= 256
                or not isinstance(raw, dict)
            ):
                raise ProviderProtocolError("Invalid Anthropic content block start")
            self.active = index
            self.arguments = ""
            item = copy.deepcopy(raw)
            if item.get("type") not in {
                "text",
                "thinking",
                "redacted_thinking",
                "tool_use",
            }:
                raise ProviderProtocolError("Unsupported Anthropic content block")
            self.blocks.append(item)
            self._bound(json.dumps(item))
            field = "text" if item["type"] == "text" else "thinking"
            initial = item.get(field)
            if (
                item["type"] in {"text", "thinking"}
                and isinstance(initial, str)
                and initial
            ):
                return [
                    StreamTextDelta(initial)
                    if field == "text"
                    else StreamReasoningDelta(initial)
                ]
        elif kind == "content_block_delta":
            index = event.get("index")
            delta = event.get("delta")
            if (
                type(index) is not int
                or index != self.active
                or not isinstance(delta, dict)
            ):
                raise ProviderProtocolError("Invalid Anthropic content delta")
            item = self.blocks[index]
            delta_type = delta.get("type")
            fields = {
                "text_delta": ("text", "text"),
                "thinking_delta": ("thinking", "thinking"),
                "signature_delta": ("thinking", "signature"),
                "input_json_delta": ("tool_use", "partial_json"),
            }
            if delta_type not in fields:
                return []
            block_type, field = fields[delta_type]
            value = delta.get(field)
            if item.get("type") != block_type or not isinstance(value, str):
                raise ProviderProtocolError("Invalid Anthropic content delta value")
            self._bound(value)
            if field == "partial_json":
                self.arguments += value
            else:
                previous = item.get(field, "")
                if not isinstance(previous, str):
                    raise ProviderProtocolError("Invalid Anthropic content block value")
                item[field] = previous + value
                if field == "text":
                    return [StreamTextDelta(value)]
                if field == "thinking":
                    return [StreamReasoningDelta(value)]
        elif kind == "content_block_stop":
            if type(event.get("index")) is not int or event["index"] != self.active:
                raise ProviderProtocolError("Invalid Anthropic content block stop")
            assert self.active is not None
            item = self.blocks[self.active]
            if item["type"] == "tool_use" and self.arguments:
                try:
                    item["input"] = json.loads(self.arguments)
                except json.JSONDecodeError as exc:
                    raise ProviderProtocolError("Invalid Anthropic tool JSON") from exc
            if item["type"] == "tool_use" and (
                not isinstance(item.get("input"), dict)
                or not isinstance(item.get("id"), str)
                or not item.get("id")
                or not isinstance(item.get("name"), str)
                or not item.get("name")
            ):
                raise ProviderProtocolError("Invalid Anthropic tool invocation")
            if item["type"] == "thinking" and (
                not isinstance(item.get("signature"), str) or not item["signature"]
            ):
                raise ProviderProtocolError("Anthropic thinking block has no signature")
            self.active = None
        elif kind == "message_delta":
            delta = event.get("delta")
            if (
                not self.started
                or self.active is not None
                or not isinstance(delta, dict)
            ):
                raise ProviderProtocolError("Invalid Anthropic message delta")
            reason = delta.get("stop_reason")
            if reason is not None:
                if not isinstance(reason, str):
                    raise ProviderProtocolError("Invalid Anthropic stop reason")
                self.stop_reason = reason
            details = delta.get("stop_details")
            if isinstance(details, dict):
                self.stop_details = details
            self._usage(event.get("usage"))
        elif kind == "message_stop":
            if not self.started or self.active is not None or not self.stop_reason:
                raise ProviderProtocolError(
                    "Anthropic stream ended without a stop reason"
                )
            self.stopped = True
        # Ping and future event types have no state or visible text effects.
        return []

    def _bound(self, value: str) -> None:
        self.characters += len(value)
        if self.characters > self.limit:
            raise ProviderProtocolError(
                "Anthropic output exceeded the configured completion limit"
            )

    def _usage(self, value: Any) -> None:
        if isinstance(value, dict):
            # message_delta usage is cumulative; replace fields, never add them.
            self.usage.update(value)

    def _refusal(self, usage: Usage | None) -> CompletionResult:
        """A safety classifier declined the request (B-072).

        It arrives as an ordinary HTTP 200 stream, and read as one it was an
        empty answer with nothing said about why. The call is still billed,
        so its usage is kept.
        """

        category = (self.stop_details or {}).get("category")
        about = f" ({category} safeguards)" if isinstance(category, str) else ""
        return CompletionResult(
            message=ChatMessage(role="assistant"),
            stop_reason="error",
            usage=usage,
            error=(
                f"The model declined this request{about}. Rephrase it, or choose "
                "another model for this conversation."
            ),
            error_code="provider_refused",
        )

    def _final_usage(self) -> Usage | None:
        prompt = token_count(self.usage.get("input_tokens"))
        output = token_count(self.usage.get("output_tokens"))
        cache_read = token_count(self.usage.get("cache_read_input_tokens"))
        cache_write = token_count(self.usage.get("cache_creation_input_tokens"))
        invalid_cache = any(
            k in self.usage and token_count(self.usage[k]) is None
            for k in ("cache_read_input_tokens", "cache_creation_input_tokens")
        )
        if prompt is None or output is None or invalid_cache:
            return None
        all_input = prompt + (cache_read or 0) + (cache_write or 0)
        return Usage(
            prompt_tokens=all_input,
            completion_tokens=output,
            total_tokens=all_input + output,
            cache_read_tokens=cache_read,
            cache_write_tokens=cache_write,
        )

    def finish(self) -> CompletionResult:
        if not self.stopped:
            raise ProviderProtocolError(
                "Anthropic stream ended without a terminal marker"
            )
        usage = self._final_usage()
        if self.stop_reason == "refusal":
            return self._refusal(usage)
        calls = [
            ToolCall(id=b["id"], name=b["name"], arguments=json.dumps(b["input"]))
            for b in self.blocks
            if b["type"] == "tool_use"
        ]
        if len({call.id for call in calls}) != len(calls):
            raise ProviderProtocolError("Anthropic returned duplicate tool call IDs")
        if bool(calls) != (self.stop_reason == "tool_use"):
            raise ProviderProtocolError(
                "Anthropic stop reason does not match tool calls"
            )
        return CompletionResult(
            message=ChatMessage(
                role="assistant",
                content="".join(
                    b.get("text", "") for b in self.blocks if b["type"] == "text"
                )
                or None,
                tool_calls=calls,
                provider_reasoning_details=self.blocks,
            ),
            stop_reason="tool_calls" if calls else "end_turn",
            usage=usage,
        )
