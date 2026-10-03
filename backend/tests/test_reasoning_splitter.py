"""The inline <think> parser, which is the one heuristic in the reasoning path."""

from __future__ import annotations

import pytest

from app.llm.reasoning import ReasoningSplitter


def run(chunks: list[str]) -> list[tuple[str, str]]:
    splitter = ReasoningSplitter()
    out: list[tuple[str, str]] = []
    for chunk in chunks:
        out += splitter.feed(chunk)
    return out + splitter.finish()


def joined(chunks: list[str], kind: str) -> str:
    return "".join(text for got, text in run(chunks) if got == kind)


def test_a_whole_block_in_one_chunk():
    assert run(["<think>weighing it</think>Answer."]) == [
        ("reasoning", "weighing it"),
        ("content", "Answer."),
    ]


def test_tags_split_across_chunk_boundaries():
    """Every character of both tags can arrive in a different frame."""

    chunks = [
        "<",
        "th",
        "ink",
        ">",
        "step one",
        " step two",
        "</",
        "thi",
        "nk>",
        "Done.",
    ]
    assert joined(chunks, "reasoning") == "step one step two"
    assert joined(chunks, "content") == "Done."


def test_a_closing_tag_is_never_leaked_into_reasoning():
    for split in range(1, len(" </think> ")):
        body = "thought</think>visible"
        chunks = ["<think>", body[:split], body[split:]]
        assert "</think>" not in joined(chunks, "reasoning")
        assert joined(chunks, "content") == "visible"


def test_leading_whitespace_before_the_tag_is_tolerated():
    assert joined(["\n\n  <think>x</think>y"], "reasoning") == "x"
    assert joined(["\n\n  <think>x</think>y"], "content") == "y"


def test_a_think_tag_after_visible_content_is_left_alone():
    """The safety rule: only a leading tag counts.

    A model asked about this very feature will write <think> inside a code
    fence. Splitting on that would delete part of the answer -- much worse than
    showing the tag.
    """

    text = "Here is an example:\n```\n<think>...</think>\n```\n"
    assert joined([text], "content") == text
    assert joined([text], "reasoning") == ""


def test_plain_output_passes_through_untouched():
    assert run(["Hello ", "world"]) == [("content", "Hello "), ("content", "world")]


def test_an_unterminated_block_stays_reasoning():
    """A stream cut mid-thought must not dump chain of thought into the answer."""

    segments = run(["<think>half a thou", "ght"])
    assert joined(["<think>half a thou", "ght"], "reasoning") == "half a thought"
    assert all(kind == "reasoning" for kind, _ in segments)


def test_content_immediately_after_the_close_tag_is_not_lost():
    assert joined(["<think>a</think>b"], "content") == "b"


def test_empty_reasoning_block():
    assert run(["<think></think>answer"]) == [("content", "answer")]


@pytest.mark.parametrize("noise", ["<thinking>", "<thin", "< think>"])
def test_near_miss_tags_are_content(noise: str):
    text = f"{noise} rest"
    assert joined([text], "reasoning") == ""
    assert joined([text], "content") == text


def test_a_pathological_whitespace_stream_is_bounded():
    splitter = ReasoningSplitter()
    out: list[tuple[str, str]] = []
    for _ in range(200):
        out += splitter.feed(" " * 64)
    out += splitter.finish()
    assert "".join(text for _, text in out) == " " * (200 * 64)
    assert all(kind == "content" for kind, _ in out)
