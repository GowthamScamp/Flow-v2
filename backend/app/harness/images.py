"""Only the newest screenshots go to the model.

Computer use and the browser take a screenshot after almost every action, and
each one costs the model a thousand tokens or more. The newest few say where
things stand now; older ones mostly repeat it. :class:`ImageWindow` keeps the
newest ``keep`` images from tools in each outgoing request and writes a short
note where each older one was. It works on the request only: the durable
history keeps every screenshot, so the transcript can still show them all and
a later request with a larger window could send them.

An image the user attached is never dropped here. It is what the user asked
about, and it is not a screenshot to be superseded by the next one.
"""

from __future__ import annotations

from dataclasses import replace

from ..agent.content import ContentPart, ImagePart, TextPart
from ..agent.events import ChatMessage
from ..llm.base import CompletionRequest
from .core import Extension, TurnState

#: What the model reads where an older screenshot was left out.
OMITTED = "[earlier screenshot omitted]"
#: Screenshots kept for most models.
DEFAULT_KEEP = 3
#: Screenshots kept for a small model, whose window cannot hold several.
SMALL_KEEP = 1
#: Below this context window, in tokens, a model counts as small.
SMALL_WINDOW_TOKENS = 32_768


class ImageWindow(Extension):
    """A ``prepare_request`` safeguard: the newest ``keep`` tool images only."""

    def __init__(self, keep: int = DEFAULT_KEEP) -> None:
        if keep < 0:
            raise ValueError("keep must be zero or more")
        self.keep = keep

    @classmethod
    def for_model(cls, *, small: bool) -> ImageWindow:
        """One screenshot for a small model, three for any other."""

        return cls(SMALL_KEEP if small else DEFAULT_KEEP)

    @classmethod
    def for_window(
        cls, max_tokens: int, *, small_below: int = SMALL_WINDOW_TOKENS
    ) -> ImageWindow:
        """The window for a model with this many tokens of context."""

        return cls.for_model(small=max_tokens < small_below)

    def prepare_request(
        self, state: TurnState, request: CompletionRequest
    ) -> CompletionRequest:
        messages = newest_images(request.messages, self.keep)
        if messages is request.messages:
            return request
        return replace(request, messages=messages)


def newest_images(messages: list[ChatMessage], keep: int) -> list[ChatMessage]:
    """The messages with all but the newest ``keep`` tool images replaced by
    :data:`OMITTED`.

    Returns the same list when nothing is left out, so a request without
    screenshots is sent untouched. Messages that change are copied; the ones
    given, which are the history's own, are never modified.
    """

    seen = 0
    out: list[ChatMessage] | None = None
    for index in range(len(messages) - 1, -1, -1):
        message = messages[index]
        if message.role != "tool" or not isinstance(message.content, list):
            continue
        content: list[ContentPart] = []
        changed = False
        # Newest first within a message too: its last image is its newest.
        for part in reversed(message.content):
            if isinstance(part, ImagePart):
                seen += 1
                if seen > keep:
                    content.append(TextPart(text=OMITTED))
                    changed = True
                    continue
            content.append(part)
        if not changed:
            continue
        if out is None:
            out = list(messages)
        out[index] = replace(message, content=content[::-1])
    return messages if out is None else out


__all__ = [
    "DEFAULT_KEEP",
    "OMITTED",
    "SMALL_KEEP",
    "SMALL_WINDOW_TOKENS",
    "ImageWindow",
    "newest_images",
]
