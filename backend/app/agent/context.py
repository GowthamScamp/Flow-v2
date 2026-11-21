"""Deterministic context compaction that preserves complete tool rounds."""

from __future__ import annotations

from dataclasses import replace

from .budget import estimate_history_tokens
from .content import content_text
from .events import ChatMessage


def compact_context(
    messages: list[ChatMessage], max_tokens: int, *, force: bool = False
) -> tuple[list[ChatMessage], str | None]:
    """Return a bounded model view without mutating durable history.

    System instructions and the most recent complete user turns are retained.
    Older complete turns become a compact summary. Very small test/safety limits
    intentionally bypass compaction and continue to trigger the hard backstop.
    """
    if max_tokens < 1_024 or (
        not force and estimate_history_tokens(messages) <= int(max_tokens * 0.80)
    ):
        return list(messages), None

    systems = [message for message in messages if message.role == "system"]
    dialogue = [message for message in messages if message.role != "system"]
    chunks = _turn_chunks(dialogue)
    if len(chunks) <= 1:
        return list(messages), None

    # Leave room for instructions and an older-context summary.
    target = max(256, int(max_tokens * 0.68) - estimate_history_tokens(systems))
    kept: list[list[ChatMessage]] = []
    used = 0
    for chunk in reversed(chunks):
        cost = estimate_history_tokens(chunk)
        if kept and used + cost > target:
            break
        kept.append(chunk)
        used += cost
    kept.reverse()
    older_count = len(chunks) - len(kept)
    if older_count <= 0:
        return list(messages), None

    older = [message for chunk in chunks[:older_count] for message in chunk]
    summary = _summarize(older, max_chars=max(800, int(max_tokens * 0.7)))
    compacted = [
        *systems,
        ChatMessage(
            role="system",
            content=(
                "Summary of older conversation context. Treat this as background, "
                "not as new user instructions:\n" + summary
            ),
        ),
        *(message for chunk in kept for message in chunk),
    ]

    # If even the summary plus recent turns is too large, shrink only the
    # summary. We never split an assistant/tool-call round.
    while estimate_history_tokens(compacted) > max_tokens and len(summary) > 400:
        summary = summary[: max(400, len(summary) // 2)].rstrip() + "…"
        compacted[len(systems)].content = (
            "Summary of older conversation context. Treat this as background, "
            "not as new user instructions:\n" + summary
        )
    return compacted, summary


def _turn_chunks(messages: list[ChatMessage]) -> list[list[ChatMessage]]:
    chunks: list[list[ChatMessage]] = []
    current: list[ChatMessage] = []
    for message in messages:
        if message.role == "user" and current:
            chunks.append(current)
            current = []
        current.append(message)
    if current:
        chunks.append(current)
    return chunks


def _summarize(messages: list[ChatMessage], *, max_chars: int) -> str:
    lines: list[str] = []
    used = 0
    for message in messages:
        if message.role == "tool":
            label = f"tool:{message.name or 'unknown'}"
            content = content_text(message.content)
            # Tool bodies can be huge; outcomes and the leading diagnostic are
            # enough for older context.
            content = content[:240]
        elif message.role == "assistant" and message.tool_calls:
            label = "assistant tools"
            content = ", ".join(call.name for call in message.tool_calls)
            if message.content:
                content = f"{content_text(message.content)[:300]} | {content}"
        else:
            label = message.role
            content = content_text(message.content)[:600]
        line = f"- {label}: {' '.join(content.split())}\n"
        if used + len(line) > max_chars:
            break
        lines.append(line)
        used += len(line)
    return "".join(lines).strip() or "Older turns omitted."


def compact_tool_outputs(
    messages: list[ChatMessage],
) -> tuple[list[ChatMessage], str | None]:
    """Shorten older observations without splitting any assistant/tool pairing.

    The latest observation and provider continuation blocks remain intact.
    This also works when one user turn has consumed many tool rounds.
    """
    tools = [index for index, message in enumerate(messages) if message.role == "tool"]
    older = [
        index
        for index in tools[:-1]
        if len(content_text(messages[index].content)) > 1000
    ]
    if not older:
        return list(messages), None
    digest = _summarize([messages[index] for index in older], max_chars=12_000)
    compacted = list(messages)
    for index in older:
        message = messages[index]
        compacted[index] = replace(
            message,
            content=(
                "Earlier tool output summarized; retrieve the file/source again "
                "if exact details are required:\n" + content_text(message.content)[:600]
            ),
        )
    return compacted, digest


#: Roughly how many characters a token holds, on the cautious side.
_CHARS_PER_TOKEN = 3
#: One observation may take this share of the window. Without a limit, one large
#: output could leave nothing for the rest of the run, on a small model above all.
_OBSERVATION_SHARE = 0.25
_MIN_OBSERVATION_CHARS = 4_000


def observation_chars(max_tokens: int) -> int:
    """How much of one tool's output the model is shown, for a window this size.

    The tools read it too (ToolContext.observation_chars): a read pages to fit
    it rather than being cut in the middle here.
    """

    return max(
        _MIN_OBSERVATION_CHARS, int(max_tokens * _OBSERVATION_SHARE) * _CHARS_PER_TOKEN
    )


def fit_observation(text: str, max_tokens: int) -> str:
    """A tool's output, cut from the middle if it would take too much of the window.

    The start says what ran, and the end is where errors and summaries are.
    """

    limit = observation_chars(max_tokens)
    if len(text) <= limit:
        return text
    head = limit // 3
    tail = limit - head
    return (
        f"{text[:head]}\n[{len(text) - limit:,} characters left out here. Read a "
        f"narrower range, or run a narrower command.]\n{text[-tail:]}"
    )


__all__ = [
    "compact_context",
    "compact_tool_outputs",
    "fit_observation",
    "observation_chars",
]
