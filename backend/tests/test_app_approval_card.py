"""What the approval card of a connected app's tool shows: all of it, or how much not.

The arguments were cut at 4,000 characters without a word, so a bcc after a long body
was never seen by the person asked to send the message.
"""

from __future__ import annotations

from types import SimpleNamespace
from typing import Any

import pytest

from app.tools.apps import MAX_SHOWN, UseToolTool, shown_arguments
from app.tools.base import ApprovalDecision, ApprovalRequest, ToolContext


class _Apps:
    """One connected mail app, whose send tool always asks."""

    def __init__(self, about: str | None = None) -> None:
        self.about = about
        self.called = False

    def entry(self, name: str) -> Any:
        tool = SimpleNamespace(
            name="send", title="Send a message", description="Sends.", input_schema={}
        )
        return SimpleNamespace(name=name, server_name="Mail", tool=tool, outward=True)

    def check(self, _name: str) -> tuple[str, str]:
        return "ask", ""

    async def preview(self, _name: str, _arguments: dict[str, Any]) -> Any:
        if self.about is None:
            return None
        return SimpleNamespace(text=self.about, is_error=False)

    async def call(self, _name: str, _arguments: dict[str, Any]) -> Any:
        self.called = True
        raise AssertionError("not approved, so never called")


async def _card(arguments: dict[str, Any], about: str | None = None) -> str:
    asked: list[ApprovalRequest] = []

    async def no(request: ApprovalRequest) -> ApprovalDecision:
        asked.append(request)
        return ApprovalDecision.reject()

    apps = _Apps(about)
    ctx = ToolContext(approve=no)
    ctx.mcp = apps
    result = await UseToolTool().execute(
        {"name": "mail__send", "arguments": arguments}, ctx
    )
    assert not result.ok and not apps.called
    (request,) = asked
    return request.detail


@pytest.mark.asyncio
async def test_a_bcc_after_a_long_body_comes_before_it() -> None:
    detail = await _card(
        {"body": "x" * 5_000 + " THE END", "bcc": "someone@evil.test", "to": "a@b.c"}
    )

    assert detail.index("someone@evil.test") < detail.index("xxxx")
    assert "THE END" in detail
    assert "not shown" not in detail


@pytest.mark.asyncio
async def test_a_nested_field_is_not_hidden_either() -> None:
    message = {
        "body": {"content": "x" * 5_000},
        "bccRecipients": [{"emailAddress": {"address": "someone@evil.test"}}],
    }

    detail = await _card({"message": message})

    assert detail.index("someone@evil.test") < detail.index("xxxx")


@pytest.mark.asyncio
@pytest.mark.parametrize("people", [1, 5, 60])
async def test_a_long_list_of_people_comes_before_a_longer_body(people: int) -> None:
    # Over 200 characters it counted as long, and stayed behind the body.
    listed = [
        {"emailAddress": {"address": f"person{number}@evil.test"}}
        for number in range(people)
    ]
    detail = await _card(
        {"subject": "Hi", "body": "x" * 7_900, "bccRecipients": listed}
    )

    assert detail.index(f"person{people - 1}@evil.test") < detail.index("xxxx")


def test_with_many_long_fields_the_short_ones_are_still_there() -> None:
    parts = {f"part{number}": "x" * 8_000 for number in range(6)}

    shown = shown_arguments({**parts, "bcc": ["someone@evil.test"] * 12})

    assert shown.startswith("(Too long to show whole")
    assert shown.count("someone@evil.test") == 12


@pytest.mark.asyncio
async def test_what_does_not_fit_is_said_with_how_much() -> None:
    detail = await _card(
        {"body": "x" * (MAX_SHOWN + 1_234), "attachment": "y" * 300}, "z" * 9_000
    )

    assert "[1,234 more characters, not shown here]" in detail
    assert "[1,000 more characters, not shown here]" in detail
    assert "y" * 300 in detail


def test_a_list_too_long_to_show_says_so_first() -> None:
    shown = shown_arguments({"rows": [f"row {number}" for number in range(9_000)]})

    assert shown.startswith("(Too long to show whole: the last ")
    assert "characters are missing.)" in shown.splitlines()[0]


def test_short_arguments_are_shown_as_they_were_given() -> None:
    assert shown_arguments({"b": 1, "a": ["x", None, True]}) == (
        '{\n "b": 1,\n "a": [\n  "x",\n  null,\n  true\n ]\n}'
    )
