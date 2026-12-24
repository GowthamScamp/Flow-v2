"""The SKILL.md front-matter reader: flat YAML, read strictly."""

from __future__ import annotations

import time

import pytest

from app.skills.frontmatter import FrontMatterError, parse_front_matter


def test_plain_quoted_and_block_values() -> None:
    parsed = parse_front_matter(
        "﻿---\r\n"
        "name: pdf-tools\r\n"
        "description: Use when: the user asks about PDFs  # a comment\r\n"
        "license: 'Apache-2.0'\r\n"
        "allowed-tools:\r\n"
        "  - read\r\n"
        "  - write\r\n"
        "metadata:\r\n"
        "  version: 1.0\r\n"
        "notes: |\r\n"
        "  line one\r\n"
        "  line two\r\n"
        "---\r\n"
        "Body\r\n"
    )

    assert parsed.fields == {
        "name": "pdf-tools",
        "description": "Use when: the user asks about PDFs",
        "license": "Apache-2.0",
        "allowed-tools": ["read", "write"],
        "metadata": {"version": "1.0"},
        "notes": "line one\nline two\n",
    }
    assert parsed.body == "Body\n"


def test_values_stay_strings() -> None:
    parsed = parse_front_matter("---\nname: no\ndescription: 2024-01-01\n---\n")

    assert parsed.fields == {"name": "no", "description": "2024-01-01"}


@pytest.mark.parametrize(
    "header",
    [
        "name: &a x\ndescription: *a",
        "name: !!python/object x",
        "description: {a: b}",
        "name: one\nname: two",
        "name: x\n\tdescription: y",
        "just words",
    ],
)
def test_what_it_does_not_read_is_refused(header: str) -> None:
    with pytest.raises(FrontMatterError):
        parse_front_matter(f"---\n{header}\n---\nbody\n")


def test_a_header_must_open_and_close() -> None:
    with pytest.raises(FrontMatterError):
        parse_front_matter("name: x\n")
    with pytest.raises(FrontMatterError):
        parse_front_matter("---\nname: x\n")


def test_a_long_line_of_spaces_is_read_at_once() -> None:
    """A folder anyone may have written once held everything up for minutes."""

    started = time.perf_counter()
    parsed = parse_front_matter(f"---\nname: a{' ' * 60_000}b\n---\n")

    assert parsed.fields["name"] == f"a{' ' * 60_000}b"
    assert time.perf_counter() - started < 2


def test_an_unknown_key_it_cannot_read_is_left_out() -> None:
    parsed = parse_front_matter(
        "---\nname: x\nhooks: {pre: run}\ndescription: y\n---\n"
    )

    assert parsed.fields == {"name": "x", "description": "y"}
