"""Provider-aware counting with a checksum-verified, offline o200k asset."""

from __future__ import annotations

import asyncio
import base64
import hashlib
import json
import logging
import math
from functools import lru_cache
from pathlib import Path
from typing import TYPE_CHECKING, Protocol, runtime_checkable

import httpx

from ..llm.base import CompletionRequest, LLMClient
from ..llm.errors import ProviderError
from .content import TextPart, content_text

if TYPE_CHECKING:
    import tiktoken

_SHA256 = "446a9538cb6c348e3516120d7c08b09f57c36495e2acfffe59a5bf8b0cfb1a2d"
_LOG = logging.getLogger(__name__)


@runtime_checkable
class NativeTokenCounter(Protocol):
    async def count_tokens(self, request: CompletionRequest) -> int: ...


@lru_cache(maxsize=1)
def encoding() -> tiktoken.Encoding:
    import tiktoken

    payload = (
        Path(__file__).parents[1] / "assets/tokenizer/o200k_base.tiktoken"
    ).read_bytes()
    if hashlib.sha256(payload).hexdigest() != _SHA256:
        raise ValueError("offline tokenizer asset checksum mismatch")
    ranks = {
        base64.b64decode(token, validate=True): int(rank)
        for token, rank in (line.split() for line in payload.splitlines())
    }
    pattern = "|".join(
        [
            r"[^\r\n\p{L}\p{N}]?[\p{Lu}\p{Lt}\p{Lm}\p{Lo}\p{M}]*"
            r"[\p{Ll}\p{Lm}\p{Lo}\p{M}]+(?i:'s|'t|'re|'ve|'m|'ll|'d)?",
            r"[^\r\n\p{L}\p{N}]?[\p{Lu}\p{Lt}\p{Lm}\p{Lo}\p{M}]+"
            r"[\p{Ll}\p{Lm}\p{Lo}\p{M}]*(?i:'s|'t|'re|'ve|'m|'ll|'d)?",
            r"\p{N}{1,3}",
            r" ?[^\s\p{L}\p{N}]+[\r\n/]*",
            r"\s*[\r\n]+",
            r"\s+(?!\S)",
            r"\s+",
        ]
    )
    return tiktoken.Encoding(
        name="o200k_base",
        pat_str=pattern,
        mergeable_ranks=ranks,
        special_tokens={"<|endoftext|>": 199999, "<|endofprompt|>": 200018},
    )


class TokenCounter:
    def __init__(self, kind: str = "unknown") -> None:
        self.kind = kind
        # Updated from this model's reported prompt usage, never shared across
        # providers/models. The initial UTF-8 heuristic is deliberately conservative.
        self.bytes_per_token = 3.5

    def text(self, text: str) -> int:
        if not text:
            return 0
        if self.kind in {"openrouter", "openai_compatible", "vllm"}:
            return len(encoding().encode(text, disallowed_special=()))
        return max(1, math.ceil(len(text.encode("utf-8")) / self.bytes_per_token))

    def estimate(self, request: CompletionRequest) -> int:
        count = 3
        for message in request.messages:
            count += 6 + self.text(content_text(message.content))
            if isinstance(message.content, list):
                count += sum(
                    max(2048, len(part.data or "") // 4)
                    for part in message.content
                    if not isinstance(part, TextPart)
                )
            if message.tool_calls:
                count += self.text(
                    json.dumps(
                        [
                            {
                                "id": call.id,
                                "name": call.name,
                                "arguments": call.arguments,
                            }
                            for call in message.tool_calls
                        ],
                        ensure_ascii=False,
                    )
                )
            count += self.text(message.provider_reasoning or "")
            if message.provider_reasoning_details:
                count += self.text(
                    json.dumps(message.provider_reasoning_details, ensure_ascii=False)
                )
        if request.tools:
            count += self.text(
                json.dumps(request.tools, ensure_ascii=False, separators=(",", ":"))
            )
        return count

    async def count(
        self, client: LLMClient, request: CompletionRequest
    ) -> tuple[int, bool]:
        if isinstance(client, NativeTokenCounter):
            try:
                count = await asyncio.wait_for(
                    client.count_tokens(request), timeout=5.0
                )
                if count >= 0:
                    return count, False
            except (ProviderError, TimeoutError, OSError, httpx.HTTPError):
                _LOG.warning("Native token count unavailable; using a labeled estimate")
        return await asyncio.to_thread(self.estimate, request), True

    def calibrate(self, estimated: int, reported: int) -> None:
        if (
            self.kind in {"openrouter", "openai_compatible", "vllm", "anthropic"}
            or reported <= 0
            or estimated <= 0
        ):
            return
        observed = self.bytes_per_token * estimated / reported
        self.bytes_per_token = max(
            1.0, min(8.0, 0.75 * self.bytes_per_token + 0.25 * observed)
        )
