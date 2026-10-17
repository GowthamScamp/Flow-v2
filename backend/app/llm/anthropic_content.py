"""Anthropic request translation without filesystem access or SDK state."""

from __future__ import annotations

import copy
import json
from typing import Any

from ..agent.content import ImagePart, MessageContent, TextPart, content_text
from ..agent.events import ChatMessage
from .base import CompletionRequest, NamedToolChoice
from .errors import ProviderError
from .http_utils import to_openai_tools


def _invalid(message: str) -> ProviderError:
    return ProviderError(
        message, kind="invalid_request", code="provider_configuration_error"
    )


def _parts(content: MessageContent) -> list[dict[str, Any]]:
    if not isinstance(content, list):
        return [{"type": "text", "text": content}] if content else []
    blocks: list[dict[str, Any]] = []
    for part in content:
        if isinstance(part, TextPart):
            blocks.append({"type": "text", "text": part.text})
        elif part.data is None:
            raise _invalid("Attachment sources must be resolved before inference.")
        else:
            item: dict[str, Any] = {
                "type": "image" if isinstance(part, ImagePart) else "document",
                "source": {
                    "type": "base64",
                    "media_type": part.media_type,
                    "data": part.data,
                },
            }
            if not isinstance(part, ImagePart):
                item["title"] = part.filename
            blocks.append(item)
    return blocks


def _assistant_blocks(message: ChatMessage) -> list[dict[str, Any]]:
    # The complete provider-native block sequence retains signed thinking order.
    # Never mutate the stored response when inserting a cache breakpoint.
    if message.provider_reasoning_details:
        return copy.deepcopy(message.provider_reasoning_details)
    blocks = _parts(message.content)
    for call in message.tool_calls:
        try:
            arguments = json.loads(call.arguments)
        except json.JSONDecodeError as exc:
            raise _invalid("Tool arguments must be a JSON object.") from exc
        if not isinstance(arguments, dict):
            raise _invalid("Tool arguments must be a JSON object.")
        blocks.append(
            {"type": "tool_use", "id": call.id, "name": call.name, "input": arguments}
        )
    return blocks


def anthropic_payload(
    request: CompletionRequest,
    *,
    model: str,
    max_tokens: int,
    temperature: float,
    sampling: bool,
    adaptive_default: bool,
) -> dict[str, Any]:
    """The Messages API body for ``request``.

    ``sampling`` says whether the model accepts sampling parameters, and
    ``adaptive_default`` whether it takes adaptive thinking but no manual
    budget; both come from what the Models API reports (B-072).
    """

    if not model:
        raise _invalid("Select an Anthropic model in Settings.")
    system: list[dict[str, Any]] = []
    messages: list[dict[str, Any]] = []
    for message in request.messages:
        if message.role == "system":
            if isinstance(message.content, list) and any(
                not isinstance(p, TextPart) for p in message.content
            ):
                raise _invalid("Anthropic system instructions accept text only.")
            system.extend(_parts(message.content))
            continue
        role = "assistant" if message.role == "assistant" else "user"
        if message.role == "tool":
            if not message.tool_call_id:
                raise _invalid("A tool result must identify its tool call.")
            blocks = [
                {
                    "type": "tool_result",
                    "tool_use_id": message.tool_call_id,
                    "content": content_text(message.content) or "(no output)",
                }
            ]
        else:
            blocks = (
                _assistant_blocks(message)
                if role == "assistant"
                else _parts(message.content)
            )
        if not blocks:
            continue
        if messages and messages[-1]["role"] == role:
            messages[-1]["content"].extend(blocks)
        else:
            messages.append({"role": role, "content": blocks})
    if not messages or messages[0]["role"] != "user":
        raise _invalid("Anthropic conversations must begin with a user message.")
    payload: dict[str, Any] = {
        "model": model,
        "max_tokens": max_tokens,
        "messages": messages,
        "stream": True,
    }
    if system:
        payload["system"] = system
        if request.cache_hints.system:
            system[-1]["cache_control"] = {"type": "ephemeral"}
    if request.tools:
        payload["tools"] = [
            {
                "name": tool["function"]["name"],
                "description": tool["function"].get("description", ""),
                "input_schema": tool["function"]["parameters"],
            }
            for tool in to_openai_tools(request.tools)
        ]
        if request.cache_hints.tools:
            payload["tools"][-1]["cache_control"] = {"type": "ephemeral"}
    if request.cache_hints.last_user:
        for message in reversed(messages):
            if message["role"] == "user":
                message["content"][-1]["cache_control"] = {"type": "ephemeral"}
                break
    if request.tool_choice is not None:
        if isinstance(request.tool_choice, NamedToolChoice):
            payload["tool_choice"] = {"type": "tool", "name": request.tool_choice.name}
        else:
            payload["tool_choice"] = {
                "type": "any"
                if request.tool_choice == "required"
                else request.tool_choice
            }
    if request.stop:
        payload["stop_sequences"] = request.stop
    thinking = False
    # Without "summarized", current models stream their thinking with empty
    # text: the thinking card stayed blank through a long pause.
    adaptive = {"type": "adaptive", "display": "summarized"}
    if request.reasoning is not None:
        budget = request.reasoning.thinking_budget
        effort = request.reasoning.effort
        if budget is not None:
            if not 1024 <= budget < max_tokens:
                raise _invalid(
                    "Thinking budget must be at least 1024 "
                    "and smaller than the output limit."
                )
            if request.tool_choice == "required" or isinstance(
                request.tool_choice, NamedToolChoice
            ):
                raise _invalid("Manual thinking cannot force a tool choice.")
            payload["thinking"] = {"type": "enabled", "budget_tokens": budget}
            thinking = True
        elif effort == "none":
            payload["thinking"] = {"type": "disabled"}
        elif effort is not None:
            if effort == "minimal":
                raise _invalid("Anthropic does not support minimal reasoning effort.")
            payload["thinking"] = dict(adaptive)
            payload["output_config"] = {"effort": effort}
            thinking = True
    elif adaptive_default:
        # Thinking is on by default on these models, its text hidden unless
        # asked for; on those where it is not, adaptive is the documented
        # default for agentic work.
        payload["thinking"] = dict(adaptive)
        thinking = True
    if not thinking and sampling:
        # Claude temperature range is narrower than the shared config range.
        configured = (
            request.temperature if request.temperature is not None else temperature
        )
        if not 0 <= configured <= 1:
            raise _invalid("Anthropic temperature must be between 0 and 1.")
        payload["temperature"] = configured
    return payload
