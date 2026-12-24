"""Text that can always be stored and sent.

Half of a character pair (a lone UTF-16 surrogate) is legal in a Python string but has
no UTF-8 form, so the first `encode()` it meets raises. A model can write one by
escaping half an emoji in a tool call, a connected app can cut its text in the middle of
one, and a file name that is not valid UTF-8 arrives as one on Linux. None of these is a
reason to end a run or to lose a task's messages, so such a half becomes the replacement
mark.
"""

from __future__ import annotations

from typing import Any


def well_formed(text: str) -> str:
    """The same text with every broken half replaced by U+FFFD.

    Two halves that belong together are joined into the character they stand for.
    """
    # Almost every text is already fine, and plain ASCII is answered at no cost.
    if text.isascii():
        return text
    try:
        text.encode("utf-8")
    except UnicodeEncodeError:
        return text.encode("utf-16-le", "surrogatepass").decode("utf-16-le", "replace")
    return text


def well_formed_json(value: Any) -> Any:
    """A JSON value with every text in it made ``well_formed``, keys included."""

    if isinstance(value, str):
        return well_formed(value)
    if isinstance(value, dict):
        return {
            well_formed_json(key): well_formed_json(item) for key, item in value.items()
        }
    if isinstance(value, list | tuple):
        return [well_formed_json(item) for item in value]
    return value


class StreamedText:
    """Text that arrives in pieces, one of which may end inside a character pair.

    The first half waits for the second, so an emoji split between two pieces is
    shown as itself and not as two replacement marks.
    """

    def __init__(self) -> None:
        self._half = ""

    def add(self, delta: str) -> str:
        """What can be shown now that ``delta`` has arrived."""

        text, self._half = self._half + delta, ""
        if text and "\ud800" <= text[-1] <= "\udbff":
            text, self._half = text[:-1], text[-1]
        return well_formed(text)

    def rest(self) -> str:
        """At the end of the stream: a half whose other half never came."""

        half, self._half = self._half, ""
        return well_formed(half)
