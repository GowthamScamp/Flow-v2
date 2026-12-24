"""Half of a character pair must never reach a socket or the database."""

from __future__ import annotations

import pytest

from app.realtime import PromptMessage, parse_client_message
from app.text_safety import StreamedText, well_formed, well_formed_json


@pytest.mark.parametrize("text", ["", "plain", "héllo ✓", "a 😀 b", "नमस्ते"])
def test_ordinary_text_is_returned_unchanged(text: str) -> None:
    assert well_formed(text) is text


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("a\ud83d b", "a\ufffd b"),
        ("a\ude00 b", "a\ufffd b"),
        ("end\ud83d", "end\ufffd"),
        ("/[\ud800-\udbff]/", "/[\ufffd-\ufffd]/"),
        # Both halves are there, only written separately: this is one real character.
        ("a \ud83d\ude00 b", "a 😀 b"),
        # A byte that is not UTF-8 in a file name, the way Python carries it on Linux.
        ("caf\udce9.txt", "caf\ufffd.txt"),
    ],
)
def test_a_broken_half_is_replaced_and_the_rest_survives(
    text: str, expected: str
) -> None:
    with pytest.raises(UnicodeEncodeError):
        text.encode("utf-8")

    fixed = well_formed(text)

    assert fixed == expected
    fixed.encode("utf-8")


def test_every_text_in_a_frame_is_cleaned() -> None:
    frame = {"a\ud83d": ["x\ud83d", 1, None, {"b": "ok"}], "c": True}

    assert well_formed_json(frame) == {
        "a\ufffd": ["x\ufffd", 1, None, {"b": "ok"}],
        "c": True,
    }


def test_an_emoji_split_between_two_pieces_arrives_whole() -> None:
    stream = StreamedText()

    shown = [stream.add(piece) for piece in ("a \ud83d", "\ude00 b", "\ud83d")]

    assert shown == ["a ", "😀 b", ""]
    assert stream.rest() == "\ufffd"
    assert stream.rest() == ""


def test_a_pasted_half_emoji_does_not_refuse_the_message() -> None:
    message = parse_client_message({"type": "prompt", "text": "why \ud83d?"})

    assert isinstance(message, PromptMessage)
    assert message.text == "why \ufffd?"
