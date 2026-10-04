"""
Per-task budgets: a hard ceiling on tool-call round trips and an approximate
token ceiling. When either is hit the loop stops **gracefully** — it emits a
short summary message instead of just cutting off — which is a safety
requirement that applies to both modes.

Token counting here is a cheap character-based estimate, not a real tokenizer.
That is deliberate for the model-independent agent loop; production provider
adapters report real usage, which the loop prefers when available.
"""

from __future__ import annotations

import json
from dataclasses import dataclass

from .content import TextPart, content_text
from .events import ChatMessage

# ~4 chars per token is the standard rough English approximation. Good enough to
# drive compaction/backstop decisions; never presented as an exact count.
_CHARS_PER_TOKEN = 4


def estimate_tokens(text: str | None) -> int:
    if not text:
        return 0
    return max(1, len(text) // _CHARS_PER_TOKEN)


def estimate_history_tokens(messages: list[ChatMessage]) -> int:
    total = 0
    for m in messages:
        total += estimate_tokens(content_text(m.content))
        if isinstance(m.content, list):
            # Conservative backstop until capability-aware image/PDF counting
            # (2.8/4.4). Never treat a binary attachment as zero context cost.
            total += sum(
                max(2_048, len(part.data or "") // _CHARS_PER_TOKEN)
                for part in m.content
                if not isinstance(part, TextPart)
            )
        if m.provider_reasoning_details:
            total += estimate_tokens(
                json.dumps(
                    m.provider_reasoning_details,
                    ensure_ascii=False,
                    separators=(",", ":"),
                )
            )
        else:
            total += estimate_tokens(m.provider_reasoning)
        for tc in m.tool_calls:
            total += estimate_tokens(tc.arguments) + estimate_tokens(tc.name)
    return total


@dataclass
class Budget:
    """Turn/token budget for a single user turn.

    ``max_turns`` counts model round trips (one model call + any tool calls it
    triggers = one turn). ``max_tokens`` caps the estimated size of the request
    we send the model, so context can't grow without bound.
    """

    max_turns: int = 25
    max_tokens: int = 48_000

    def turns_exhausted(self, turn_index: int) -> bool:
        """True once we've used the whole turn allowance (0-indexed loop)."""
        return turn_index >= self.max_turns

    def tokens_exhausted(self, messages: list[ChatMessage]) -> bool:
        return estimate_history_tokens(messages) > self.max_tokens

    def graceful_summary(self, reason: str) -> str:
        """The message shown to the user when a budget stops the loop early."""
        return (
            f"I stopped because I hit a safety limit ({reason}). "
            "Here is where things stand — you can continue by sending another "
            "message, narrowing the task, or raising the limit."
        )
