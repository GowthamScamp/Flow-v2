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
from typing import TYPE_CHECKING, Any, Protocol, runtime_checkable

import httpx

from ..llm.base import CompletionRequest, LLMClient, ThinkingCarrier
from ..llm.errors import ProviderError
from ..llm.reasoning import detail_text
from .content import TextPart, content_text

if TYPE_CHECKING:
    import tiktoken

_SHA256 = "446a9538cb6c348e3516120d7c08b09f57c36495e2acfffe59a5bf8b0cfb1a2d"
_LOG = logging.getLogger(__name__)
#: Sealed thinking is read by the model once its provider opens it: about four
#: characters a token, a third longer in base64. Counted as the text it looks
#: like, it came to several times that.
_SEALED_CHARS_PER_TOKEN = 6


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
        if self.kind == "openrouter":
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
                # Thinking goes back with the calls it led to, in one form only
                # (llm/http_utils.py), and of that form the model reads the
                # words, not the JSON around them.
                if message.provider_reasoning_details:
                    count += sum(
                        map(self._thinking, message.provider_reasoning_details)
                    )
                else:
                    count += self.text(message.provider_reasoning or "")
        if request.tools:
            count += self.text(
                json.dumps(request.tools, ensure_ascii=False, separators=(",", ":"))
            )
        return count

    def _thinking(self, detail: dict[str, Any]) -> int:
        """One ``reasoning_details`` entry, as the provider counts it.

        Claude's text is a summary, or empty, and the whole thinking is sealed
        in its signature, which counts as input at the thinking's full length.
        """

        sealed = str(detail.get("data") or detail.get("signature") or "")
        return max(
            self.text(detail_text(detail)), len(sealed) // _SEALED_CHARS_PER_TOKEN
        )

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
        count = await asyncio.to_thread(self.estimate, request)
        # Asked before each round's request, so this is where its size is first
        # known: a client that lets go of old thinking sends, and counts, less.
        if isinstance(client, ThinkingCarrier) and client.trim_thinking(request, count):
            count = await asyncio.to_thread(self.estimate, request)
        return count, True

    def calibrate(self, estimated: int, reported: int) -> None:
        if self.kind == "openrouter" or reported <= 0 or estimated <= 0:
            return
        observed = self.bytes_per_token * estimated / reported
        self.bytes_per_token = max(
            1.0, min(8.0, 0.75 * self.bytes_per_token + 0.25 * observed)
        )
