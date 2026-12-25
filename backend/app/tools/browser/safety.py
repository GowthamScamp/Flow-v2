"""How risky one step in Flow's browser is, and whether it runs, asks or not.

Flow's browser is Flow's own: a profile with none of the user's sign-ins, so
looking, clicking and scrolling there need no grant. What still needs care is
what leaves the page or cannot be undone, and what a page might have told the
agent to do (PLAN §2, §4):

- **R4 never:** any action on a password or one-time-code field, and the
  system key chords. The user can take over and sign in themselves.
- **R3 consequential, always asks:** a click whose label says it submits,
  buys, signs in, sends, deletes and the like (access/risk.py's words); the
  submit button of a form that asks for a password; Enter or Space on either,
  which clicks it; Enter in a box that may send what was typed (a chat), in a
  sign-in form, or in a form whose buttons say such a thing; any key but those
  that move about, in a frame, where Flow cannot see what has the focus.
- **R2 type:** asks, showing the text, while the chat has read a page or an
  app and the user did not write the text.
- **R1 act:** everything else runs; the read-only mode asks first.

Pure functions. access.risk is imported when a step is classified, not when
the tools are made, so starting Flow stays light.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING, Literal

if TYPE_CHECKING:
    from ...browser.session import BrowserAction, PageNode

Level = Literal["look", "act", "type", "consequential", "never"]
Verdict = Literal["allow", "ask", "deny"]

#: Tags of the browser's own, besides access/risk.py's.
SIGN_IN = "sign_in"
SUBMITS_FORM = "submits_form"
READ_ONLY_MODE = "read_only_mode"

#: Where a key writes or chooses. On anything else Enter and Space are a click.
_TEXT_ROLES = frozenset({"textbox", "searchbox", "combobox", "spinbutton", "slider"})

#: A page inside the page. Only it knows which of its elements has the focus.
_FRAME_ROLES = frozenset({"iframe", "iframepresentational", "frame"})
#: Keys that press, enter and send nothing.
_MOVING_KEYS = frozenset(
    {
        "arrowdown",
        "arrowleft",
        "arrowright",
        "arrowup",
        "down",
        "end",
        "esc",
        "home",
        "left",
        "pagedown",
        "pageup",
        "right",
        "shift",
        "tab",
        "up",
    }
)

_ORDER: tuple[Level, ...] = ("look", "act", "type", "consequential", "never")


@dataclass(frozen=True)
class Step:
    """One browser step, judged: its class, why, and the tags the card shows."""

    level: Level
    tags: tuple[str, ...] = ()
    reason: str = ""


@dataclass(frozen=True)
class Ruling:
    verdict: Verdict
    step: Step
    reason: str = ""


def _raise(step: Step, level: Level, tag: str, reason: str) -> Step:
    higher = _ORDER.index(level) > _ORDER.index(step.level)
    return Step(
        level if higher else step.level,
        step.tags if tag in step.tags else (*step.tags, tag),
        reason if higher or not step.reason else step.reason,
    )


def consequential_words(label: str) -> bool:
    """Whether a label says submit, buy, sign in, send, delete and the like."""

    from ...access.risk import Action, Target, classify

    return classify(Action("click", target=Target(name=label))).level == (
        "consequential"
    )


def is_enter(keys: str | None) -> bool:
    from ...access.risk import key_chord

    return keys is not None and "enter" in key_chord(keys)


def _clicks(action: BrowserAction, node: PageNode, text: str | None) -> bool:
    """Whether this step clicks ``node``: with the mouse, or with the key a page
    takes as a click on a button, link, menu item or checkbox."""

    if action != "press" or text is None:
        return action == "click"
    from ...access.risk import key_chord

    if node.multiline or node.role in _TEXT_ROLES:
        return False
    return bool({"enter", "space"} & key_chord(text))


def classify_step(
    action: BrowserAction, node: PageNode | None, text: str | None
) -> Step:
    """The class of one ``browser_act`` step on ``node`` (None: the page)."""

    from ...access.risk import (
        CONSEQUENTIAL_CONTROL,
        PASSWORD_FIELD,
        SENDS_MESSAGE,
        Action,
        classify,
        key_chord,
        writes_to_someone,
    )

    step = Step("type", ("types_text",)) if action == "type" else Step("act")
    if node is not None and node.is_password:
        return _raise(
            step,
            "never",
            PASSWORD_FIELD,
            "Flow never types into or acts on a password field. Take over to "
            "sign in yourself.",
        )
    if action == "press" and text:
        keys = classify(Action("key", keys=text))
        if keys.level == "never":
            return Step("never", keys.tags, keys.reason)
    if node is None:
        return step
    if (
        action == "press"
        and node.role in _FRAME_ROLES
        and not key_chord(text or "") <= _MOVING_KEYS
    ):
        return _raise(
            step,
            "consequential",
            CONSEQUENTIAL_CONTROL,
            "Flow cannot see what this key would press inside this part of the page.",
        )
    label = node.name or (node.form_submit if node.is_submit else "")
    if _clicks(action, node, text):
        if label and consequential_words(label):
            step = _raise(
                step,
                "consequential",
                CONSEQUENTIAL_CONTROL,
                f'"{label[:80]}" may do something that cannot be undone.',
            )
        if node.is_submit and node.form_has_password:
            step = _raise(
                step, "consequential", SIGN_IN, "This submits a sign-in form."
            )
    if action == "press" and is_enter(text):
        if node.multiline or (
            node.role in _TEXT_ROLES and writes_to_someone(node.name)
        ):
            step = _raise(
                step,
                "consequential",
                SENDS_MESSAGE,
                "Enter here may send what was typed.",
            )
        if node.form_has_password:
            step = _raise(
                step, "consequential", SIGN_IN, "Enter here submits a sign-in form."
            )
        if node.form_submit and consequential_words(node.form_submit):
            step = _raise(
                step,
                "consequential",
                SUBMITS_FORM,
                f'Enter here submits the form ("{node.form_submit[:80]}").',
            )
    return step


def user_wrote(text: str, user_text: str) -> bool:
    """Whether ``text`` is the user's own words from this turn. A line break never is:
    typed, it is the Enter key, which sends what is in a chat."""

    if len(f"{text}.".splitlines()) > 1:
        return False
    wanted = " ".join(text.split()).casefold()
    return bool(wanted) and wanted in " ".join(user_text.split()).casefold()


def rule(
    step: Step,
    *,
    tainted: bool,
    user_wrote_text: bool,
    read_only: bool,
    taint_note: str = "",
) -> Ruling:
    """Allow, ask or deny one step, with the reason the card shows."""

    if step.level == "never":
        return Ruling("deny", step, step.reason)
    if step.level == "consequential":
        return Ruling("ask", step, step.reason)
    if read_only and step.level != "look":
        return Ruling(
            "ask",
            _raise(step, step.level, READ_ONLY_MODE, ""),
            "This permission mode asks before Flow acts on a page.",
        )
    if step.level == "type" and tainted and not user_wrote_text:
        reason = "Flow wants to type text you did not write."
        return Ruling("ask", step, f"{reason} {taint_note}".strip())
    return Ruling("allow", step)


__all__ = [
    "READ_ONLY_MODE",
    "SIGN_IN",
    "SUBMITS_FORM",
    "Level",
    "Ruling",
    "Step",
    "Verdict",
    "classify_step",
    "consequential_words",
    "is_enter",
    "rule",
    "user_wrote",
]
