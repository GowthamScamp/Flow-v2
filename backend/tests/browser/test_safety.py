"""One step in Flow's browser, judged: a key that clicks is judged as a click."""

from __future__ import annotations

from typing import Any

import pytest

from app.browser.session import BrowserAction, PageNode
from app.tools.browser.safety import classify_step, rule, user_wrote


def _verdict(
    node: PageNode | None, action: BrowserAction, text: str | None = None
) -> str:
    step = classify_step(action, node, text)
    return rule(step, tainted=False, user_wrote_text=False, read_only=False).verdict


def _node(role: str, name: str, **more: Any) -> PageNode:
    return PageNode("e1", role, name, **more)


STEPS = [("click", None), ("press", "Enter"), ("press", "Return"), ("press", "Space")]


@pytest.mark.parametrize(("action", "text"), STEPS)
@pytest.mark.parametrize(
    "node",
    [
        _node("button", "Delete account"),
        _node("link", "Buy now"),
        _node("menuitem", "Send"),
        _node("checkbox", "Accept the terms"),
        # In a form, with a label that says little: its own words, or its form's.
        _node("button", "Pay 500", is_submit=True, form_submit="Pay 500"),
        _node("button", "", is_submit=True, form_submit="Place order"),
        _node("button", "Continue", is_submit=True, form_has_password=True),
        # An element the page dressed up as a button has whatever role it likes.
        _node("generic", "Delete account"),
    ],
    ids=lambda node: f"{node.role}-{node.name}",
)
def test_a_key_that_clicks_asks_as_the_click_does(
    node: PageNode, action: BrowserAction, text: str | None
) -> None:
    assert _verdict(node, action, text) == "ask"


@pytest.mark.parametrize("name", ["Message", "Reply\u2026", "Write a comment"])
def test_enter_in_a_box_for_a_message_sends_it(name: str) -> None:
    assert _verdict(_node("textbox", name), "press", "Enter") == "ask"
    assert _verdict(_node("textbox", name), "press", "Tab") == "allow"
    assert _verdict(_node("textbox", "City"), "press", "Enter") == "allow"


@pytest.mark.parametrize("end", ["\n", "\r\n", "\u2028", "\nand more"])
def test_a_line_break_is_never_the_users_own_words(end: str) -> None:
    said = "tell her hello\nand more"
    assert user_wrote("hello", said)
    assert not user_wrote(f"hello{end}", said)


@pytest.mark.parametrize("keys", ["win+r", "alt+tab", "ctrl+esc"])
def test_system_keys_are_refused_in_a_page_too(keys: str) -> None:
    assert _verdict(None, "press", keys) == "deny"


@pytest.mark.parametrize("keys", ["shift+enter", "Ctrl+Enter", " enter "])
def test_a_chord_with_enter_is_enter(keys: str) -> None:
    assert _verdict(_node("button", "Delete account"), "press", keys) == "ask"


@pytest.mark.parametrize("keys", ["Enter", "Space", "a", "Ctrl+V"])
def test_a_key_into_a_frame_asks_since_its_focus_cannot_be_seen(keys: str) -> None:
    assert _verdict(_node("iframe", "Card details"), "press", keys) == "ask"


@pytest.mark.parametrize("keys", ["Tab", "Shift+Tab", "Escape", "PageDown", "Down"])
def test_moving_about_in_a_frame_does_not(keys: str) -> None:
    assert _verdict(_node("iframe", "Card details"), "press", keys) == "allow"


@pytest.mark.parametrize(
    ("node", "keys"),
    [
        (_node("button", "Show details"), "Enter"),
        (_node("link", "Next page"), "Enter"),
        (_node("checkbox", "Remember me"), "Space"),
        # Other keys press nothing.
        (_node("button", "Delete account"), "Tab"),
        (_node("button", "Delete account"), "Escape"),
        # In a field a space is a space, and Enter goes by the form, not the name.
        (_node("textbox", "Delete which file?"), "Space"),
        (_node("textbox", "Order number"), "Enter"),
        (_node("searchbox", "Search posts to share"), "Enter"),
        (_node("textbox", "Post", multiline=True), "Space"),
        (None, "Enter"),
    ],
)
def test_other_keys_still_run(node: PageNode | None, keys: str) -> None:
    assert _verdict(node, "press", keys) == "allow"
