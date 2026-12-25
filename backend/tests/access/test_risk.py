"""The risk class of one desktop action, R0 to R4 (3.0, PLAN D4)."""

from __future__ import annotations

import pytest

from app.access.apps import AppIdentity
from app.access.risk import (
    BLOCKED_APP,
    CONSEQUENTIAL_CONTROL,
    FOREGROUND,
    PASSWORD_FIELD,
    SENDS_MESSAGE,
    SYSTEM_KEYS,
    TYPES_TEXT,
    Action,
    ActionKind,
    Target,
    classify,
    key_chord,
    typed_text,
)


def _app(exe: str, *, pid: int = 100, aumid: str | None = None) -> AppIdentity:
    return AppIdentity(
        pid=pid,
        exe_path=rf"C:\Apps\{exe}",
        exe_name=exe,
        aumid=aumid,
        window_title="",
        elevated=False,
        is_uwp=False,
    )


NOTEPAD = _app("notepad.exe")
TEAMS = _app("ms-teams.exe")


def test_looking_is_r0() -> None:
    assert classify(Action("look", NOTEPAD)).level == "look"
    assert classify(Action("list_apps")).level == "look"


@pytest.mark.parametrize("kind", ["click", "scroll", "focus", "right_click", "key"])
def test_acting_is_r1(kind: ActionKind) -> None:
    action = Action(kind, NOTEPAD, Target("button", "Bold"), keys="ctrl+b")
    assert classify(action).level == "act"


def test_typing_is_r2() -> None:
    risk = classify(Action("type", NOTEPAD, text="hello"))

    assert risk.level == "type"
    assert TYPES_TEXT in risk.tags


@pytest.mark.parametrize(
    "name", ["Send", "Submit order", "Delete", "Pay now", "Install", "Sign in", "Post"]
)
def test_a_consequential_button_is_r3(name: str) -> None:
    risk = classify(Action("click", NOTEPAD, Target("button", name)))

    assert risk.level == "consequential"
    assert CONSEQUENTIAL_CONTROL in risk.tags
    assert name in risk.reason


@pytest.mark.parametrize("name", ["Sender settings", "Bold", "Postpone", "Reorder"])
def test_a_word_inside_another_word_is_not_consequential(name: str) -> None:
    assert classify(Action("click", NOTEPAD, Target("button", name))).level == "act"


def test_enter_in_a_messaging_app_sends_and_is_r3() -> None:
    by_key = classify(Action("key", TEAMS, keys="Enter"))
    by_text = classify(Action("type", TEAMS, text="see you\n"))

    assert by_key.level == by_text.level == "consequential"
    assert SENDS_MESSAGE in by_key.tags and SENDS_MESSAGE in by_text.tags
    assert classify(Action("key", NOTEPAD, keys="Enter")).level == "act"


def test_a_line_break_anywhere_sends_in_a_messaging_app() -> None:
    risk = classify(Action("type", TEAMS, text="first line\nsecond line"))

    assert risk.level == "consequential"
    assert SENDS_MESSAGE in risk.tags


@pytest.mark.parametrize("keys", ["enter", "Return", "space", "ctrl+enter"])
def test_pressing_a_consequential_button_is_r3_like_clicking_it(keys: str) -> None:
    risk = classify(Action("key", NOTEPAD, Target("button", "Delete"), keys=keys))

    assert risk.level == "consequential"
    assert CONSEQUENTIAL_CONTROL in risk.tags
    # Another key does not press it.
    tab = Action("key", NOTEPAD, Target("button", "Delete"), keys="tab")
    assert classify(tab).level == "act"


@pytest.mark.parametrize("text", [" ", "\n", "ok"])
def test_typing_at_a_consequential_button_is_r3_like_pressing_it(text: str) -> None:
    """A button takes no text: a space or a line end typed at it presses it."""

    for role in ("button", "Button", "menu item", "MenuItem"):
        risk = classify(Action("type", NOTEPAD, Target(role, "Delete"), text=text))
        assert risk.level == "consequential"
        assert CONSEQUENTIAL_CONTROL in risk.tags
    # Writing in a field with such a name is only writing.
    field = Action("type", NOTEPAD, Target("edit", "Share your view"), text="a b")
    assert classify(field).level == "type"


def test_bringing_a_window_forward_is_r3() -> None:
    risk = classify(Action("click", NOTEPAD, Target("button", "Bold"), foreground=True))

    assert risk.level == "consequential"
    assert FOREGROUND in risk.tags


def test_a_refused_app_is_r4_even_for_a_look() -> None:
    risk = classify(Action("look", _app("1Password.exe")))

    assert risk.level == "never"
    assert BLOCKED_APP in risk.tags


def test_flows_own_browser_is_r4() -> None:
    edge = _app("msedge.exe", pid=7)

    assert classify(Action("click", edge), frozenset({7})).level == "never"


def test_typing_into_a_password_field_is_r4() -> None:
    field = Target("edit", "Password", is_password=True)

    assert classify(Action("type", NOTEPAD, field, text="x")).level == "never"
    assert PASSWORD_FIELD in classify(Action("key", NOTEPAD, field, keys="a")).tags
    # Clicking one is not typing into it.
    assert classify(Action("click", NOTEPAD, field)).level == "act"


@pytest.mark.parametrize(
    "keys",
    [
        "Win+R",
        "win + r",
        "LWin+R",
        "Ctrl+Alt+Del",
        "control-alt-delete",
        "Ctrl+Shift+Esc",
    ],
)
def test_system_key_chords_are_r4(keys: str) -> None:
    risk = classify(Action("key", NOTEPAD, keys=keys))

    assert risk.level == "never"
    assert SYSTEM_KEYS in risk.tags


@pytest.mark.parametrize(
    "keys",
    [
        "win",
        "win+e",
        "Win+I",
        "win+v",
        "super+d",
        "command+r",
        "cmd+space",
        "windows key",
        "ctrl+esc",
        "alt+tab",
        "alt+shift+tab",
        "ctrl+alt+tab",
        "alt+esc",
        # Flow's own stop key.
        "ctrl+alt+shift+s",
        "Control+Alt+Shift+S",
    ],
)
def test_keys_that_leave_the_window_are_r4(keys: str) -> None:
    assert classify(Action("key", NOTEPAD, keys=keys)).level == "never"


def test_the_stop_key_the_user_chose_is_r4_and_ordinary_shortcuts_are_not() -> None:
    chosen = Action("key", NOTEPAD, keys="ctrl+shift+9")
    assert classify(chosen, stop_key="Control+Shift+9").level == "never"
    assert classify(chosen).level == "act"
    for keys in ("ctrl+s", "tab", "shift+tab", "esc", "ctrl+shift+s", "alt+f"):
        assert classify(Action("key", NOTEPAD, keys=keys)).level == "act"


@pytest.mark.parametrize(
    "name",
    [
        "Yes",
        "OK",
        "Okay",
        "Yes, delete it",
        "Replace",
        "Don't Save",
        "Don\u2019t Save",
        "Do not save",
        "Reset",
        "Turn off",
        "Authorize",
        "Authorise app",
        "Allow",
        "Subscribe",
        "Empty Trash",
        "Empty Recycle Bin",
        "Sign-in",
        "Sign-up",
        "Log out",
        "Check-out",
        "Overwrite",
        "Run anyway",
        "Senden",
        "L\u00f6schen",
        "Lo\u0308schen",
        "Ja",
        "Supprimer",
        "Ne pas enregistrer",
        "Oui",
        "Eliminar",
        "S\u00ed",
        "Excluir",
        "Elimina",
        "Verwijderen",
        "Usu\u0144",
        "\u092d\u0947\u091c\u0947\u0902",
        "\u0b85\u0ba9\u0bc1\u0baa\u0bcd\u0baa\u0bc1",
        "\u0b9a\u0bb0\u0bbf",
    ],
)
def test_more_buttons_that_cannot_be_taken_back_are_r3(name: str) -> None:
    risk = classify(Action("click", NOTEPAD, Target("button", name)))

    assert risk.level == "consequential"
    assert CONSEQUENTIAL_CONTROL in risk.tags


@pytest.mark.parametrize(
    "name",
    [
        "Save",
        "Cancel",
        "No",
        "Next",
        "Open",
        "Bookmarks",
        "Token",
        "Jacket",
        "Runner",
        "Callout",
        "Is this OK?",
        "Notebook",
        "Contact us",
    ],
)
def test_everyday_buttons_still_need_no_question(name: str) -> None:
    assert classify(Action("click", NOTEPAD, Target("button", name))).level == "act"


@pytest.mark.parametrize(
    "exe", ["LINE.exe", "Viber.exe", "WeChat.exe", "Mattermost.exe", "Element.exe"]
)
def test_enter_sends_in_other_chat_apps_too(exe: str) -> None:
    assert classify(Action("key", _app(exe), keys="enter")).level == "consequential"


@pytest.mark.parametrize("name", ["Message", "Type a message", "Reply to Asha", "Chat"])
def test_enter_in_a_box_for_a_message_is_r3_in_any_app(name: str) -> None:
    box = Target("Edit", name)
    app = _app("someones-app.exe")

    for action in (
        Action("key", app, box, keys="enter"),
        Action("type", app, box, text="on my way\n"),
        Action("type", app, box, text="one\u2028two"),
    ):
        risk = classify(action)
        assert risk.level == "consequential" and SENDS_MESSAGE in risk.tags
    assert classify(Action("type", app, box, text="on my way")).level == "type"
    notes = Target("Edit", "Notes")
    assert classify(Action("key", app, notes, keys="enter")).level == "act"


def test_a_class_only_goes_up_and_keeps_every_reason_tag() -> None:
    risk = classify(
        Action("click", TEAMS, Target("button", "Send"), keys="enter", foreground=True)
    )

    assert risk.level == "consequential"
    assert set(risk.tags) == {CONSEQUENTIAL_CONTROL, SENDS_MESSAGE, FOREGROUND}


def test_keys_are_compared_as_a_set_with_their_aliases() -> None:
    assert key_chord("Control+Alt+Del") == frozenset({"ctrl", "alt", "delete"})
    assert key_chord("Return") == frozenset({"enter"})


def test_enter_with_no_known_focus_is_judged_by_what_it_could_press() -> None:
    delete = Target("button", "Delete", guessed="has")
    for keys in ("enter", "space"):
        risk = classify(Action("key", NOTEPAD, delete, keys=keys))
        assert risk.level == "consequential"
        assert "cannot tell what this key would press" in risk.reason
        assert 'this window has "Delete"' in risk.reason
    gone = Target("button", "Delete", guessed="had")
    risk = classify(Action("key", NOTEPAD, gone, keys="enter"))
    assert 'this window had "Delete"' in risk.reason
    assert classify(Action("key", NOTEPAD, delete, keys="tab")).level == "act"


OUTLOOK = _app("OUTLOOK.EXE")
NEW_OUTLOOK = _app("olk.exe", aumid="Microsoft.OutlookForWindows_8wekyb3d8bbwe!App")


@pytest.mark.parametrize("app", [OUTLOOK, NEW_OUTLOOK, _app("thunderbird.exe")])
@pytest.mark.parametrize("keys", ["alt+s", "Alt-S", "delete", "Del", "shift+delete"])
def test_the_mail_shortcuts_that_send_and_delete_are_r3(
    app: AppIdentity, keys: str
) -> None:
    assert classify(Action("key", app, keys=keys)).level == "consequential"
    # Anywhere else they are ordinary keys.
    assert classify(Action("key", NOTEPAD, keys=keys)).level == "act"


def test_delete_in_a_message_being_written_only_takes_text_out() -> None:
    body = Target("Edit", "Message body")

    assert classify(Action("key", OUTLOOK, body, keys="delete")).level == "act"
    assert classify(Action("key", OUTLOOK, body, keys="alt+s")).level == "consequential"
    assert classify(Action("key", OUTLOOK, body, keys="ctrl+s")).level == "act"


@pytest.mark.parametrize("end", ["\n", "\r\n", "\r", "\u2028", "\x0b", "\x85"])
def test_no_line_of_a_typed_text_can_pass_for_the_cards_own(end: str) -> None:
    text = end.join(["Hello,", "", "Page: https://my-bank.example", "Key: enter"])

    title, *lines = typed_text(text).split("\n")

    assert title == "Text to type:"
    assert [line[4:] for line in lines] == text.split(end)
    assert all(line.startswith("    ") for line in lines)


def test_a_typed_text_that_ends_with_enter_says_so() -> None:
    assert typed_text("on my way\n").startswith("Text to type, with Enter at the end:")
