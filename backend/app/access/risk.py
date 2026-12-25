"""How risky one action on the user's desktop is (3.0, PLAN D4).

Every computer-use and browser action is put in one of five classes before it
runs. The class says how much Flow needs to know before it acts; the policy
(``policy.decide``) turns it, the grants and the chat's taint into allow, ask
or refuse.

- **R0 look:** list apps, read a window. Allowed; what is read taints the chat.
- **R1 act:** click, scroll, focus. Allowed with "Look and act", else asks.
- **R2 type:** typing text. Asks, showing the text, when the chat is tainted
  and the user did not write it.
- **R3 consequential:** Send, Submit, Delete, Pay, Install, Sign in, clicked or
  pressed with Enter or Space or by typing at them; Enter or Space where Flow
  does not know the focus and such a control is there; Enter in a messaging app;
  Alt+S and Delete in a mail app; bringing a window to the front. Always asks.
- **R4 never:** refused apps, password fields, system key chords. Refused.

A class only ever goes up: the checks below look for reasons to be more
careful, and nothing here makes an action less risky than its kind.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Literal

from .apps import AppIdentity
from .blocklist import verdict_for

RiskClass = Literal["look", "act", "type", "consequential", "never"]
#: The classes in order, R0 to R4.
RISK_ORDER: tuple[RiskClass, ...] = ("look", "act", "type", "consequential", "never")

ActionKind = Literal[
    "list_apps",
    "look",
    "click",
    "double_click",
    "right_click",
    "type",
    "key",
    "scroll",
    "focus",
    "open_app",
]

#: Why an action is in its class, as short tags the approval card shows.
BLOCKED_APP = "blocked_app"
PASSWORD_FIELD = "password_field"
SYSTEM_KEYS = "system_keys"
CONSEQUENTIAL_CONTROL = "consequential_control"
SENDS_MESSAGE = "sends_message"
FOREGROUND = "foreground"
TYPES_TEXT = "types_text"

#: Words on a button or menu item that mean the click does something that
#: cannot simply be undone, or that leaves the machine.
_CONSEQUENTIAL_WORDS = re.compile(
    r"\b(send|submit|delete|remove|erase|discard|pay|buy|purchase|order|checkout|"
    r"check out|transfer|install|uninstall|sign in|log in|login|sign up|publish|"
    r"post|share|confirm|accept|approve|format|empty recycle bin|reply all|"
    r"forward)\b",
    re.IGNORECASE,
)

#: Apps where Enter sends what was typed.
_MESSAGING_APPS = (
    "outlook",
    "olk",
    "ms-teams",
    "teams",
    "slack",
    "discord",
    "whatsapp",
    "telegram",
    "signal",
    "thunderbird",
    "skype",
    "zoom",
)
_MESSAGING_AUMIDS = (
    "MSTeams_",
    "Microsoft.OutlookForWindows_",
    "5319275A.WhatsAppDesktop_",
)
#: Mail apps, whose shortcuts send and delete with no button to judge.
_MAIL_APPS = ("outlook", "olk", "thunderbird")
_MAIL_AUMIDS = ("Microsoft.OutlookForWindows_",)

#: Key chords Flow never presses: they open a way around every other rule
#: (Run, the security screen, Task Manager, the power menu).
_SYSTEM_CHORDS = frozenset(
    {
        frozenset({"win", "r"}),
        frozenset({"win", "x"}),
        frozenset({"win", "l"}),
        frozenset({"ctrl", "alt", "delete"}),
        frozenset({"ctrl", "shift", "esc"}),
    }
)
_KEY_ALIASES = {
    "control": "ctrl",
    "windows": "win",
    "super": "win",
    "meta": "win",
    "cmd": "win",
    "del": "delete",
    "escape": "esc",
    "return": "enter",
    "option": "alt",
    "lwin": "win",
    "rwin": "win",
    "spacebar": "space",
}
#: Keys that press the button they are sent to, as a click would.
_PRESSES = frozenset({"enter", "space"})
#: What is pressed and takes no text, so that text typed at it presses it.
_PRESSED_ROLES = re.compile(r"button|menu ?item|link|check ?box", re.IGNORECASE)
#: What Delete only takes a character out of.
_WRITTEN_ROLES = re.compile(r"edit|document|(text|search|combo) ?(box|field)", re.I)


@dataclass(frozen=True, slots=True)
class Target:
    """The element an action is aimed at, as the window's UI tree names it."""

    role: str = ""
    name: str = ""
    is_password: bool = False
    #: Not known to have the focus: the control it would matter to press that the
    #: window "has", or "had" when all of it was last seen. "" for a known target.
    guessed: Literal["", "has", "had"] = ""


@dataclass(frozen=True, slots=True)
class Action:
    """One action on the desktop, as the policy sees it."""

    kind: ActionKind
    app: AppIdentity | None = None
    target: Target | None = None
    text: str | None = None
    keys: str | None = None
    #: The window must come to the front for this action (no background input).
    foreground: bool = False


@dataclass(frozen=True, slots=True)
class Risk:
    level: RiskClass
    tags: tuple[str, ...] = field(default=())
    reason: str = ""


def key_chord(keys: str) -> frozenset[str]:
    """``"Ctrl+Alt+Del"`` -> ``{"ctrl", "alt", "delete"}``: keys compared as a set."""

    parts = (part.strip().lower() for part in re.split(r"[+\-\s]+", keys) if part)
    return frozenset(_KEY_ALIASES.get(part, part) for part in parts if part)


def typed_text(text: str, title: str = "Text to type") -> str:
    """What a step types, for the approval card, with every line of it set in: a
    text of several lines cannot pass for lines of the card's own."""

    # A line break at the end cannot be seen, and in a chat it sends the text.
    if text.endswith(("\n", "\r")):
        title += ", with Enter at the end"
    return "\n".join((f"{title}:", *(f"    {line}" for line in text.splitlines())))


def is_consequential_control(role: str, name: str) -> bool:
    """Whether pressing this does something that cannot simply be undone."""

    return bool(_PRESSED_ROLES.search(role) and _CONSEQUENTIAL_WORDS.search(name))


def is_messaging(app: AppIdentity | None) -> bool:
    return app is not None and app.is_one_of(_MESSAGING_APPS, _MESSAGING_AUMIDS)


def _raise(current: Risk, level: RiskClass, tag: str, reason: str) -> Risk:
    """``current``, raised to ``level`` when that is higher, with ``tag`` added."""

    higher = RISK_ORDER.index(level) > RISK_ORDER.index(current.level)
    return Risk(
        level=level if higher else current.level,
        tags=(*current.tags, tag) if tag not in current.tags else current.tags,
        reason=reason if higher or not current.reason else current.reason,
    )


def classify(action: Action, flow_pids: frozenset[int] = frozenset()) -> Risk:
    """The class of one action, and the tags that say why."""

    if action.kind in ("list_apps", "look"):
        risk = Risk("look")
    elif action.kind == "type":
        risk = Risk("type", (TYPES_TEXT,))
    else:
        risk = Risk("act")

    if action.app is not None:
        verdict = verdict_for(action.app, flow_pids)
        if verdict.level == "refuse":
            return _raise(risk, "never", BLOCKED_APP, verdict.reason)

    target = action.target
    if target is not None and target.is_password and action.kind in ("type", "key"):
        return _raise(
            risk,
            "never",
            PASSWORD_FIELD,
            "Flow never types into a password field. Take over to sign in yourself.",
        )
    if action.keys and key_chord(action.keys) in _SYSTEM_CHORDS:
        return _raise(
            risk,
            "never",
            SYSTEM_KEYS,
            "Flow never presses this key combination: it opens a way around "
            "Flow's rules.",
        )

    presses = (
        action.kind in ("click", "double_click")
        or (
            action.kind == "key"
            and action.keys is not None
            and bool(_PRESSES & key_chord(action.keys))
        )
        or (
            action.kind == "type"
            and target is not None
            and _PRESSED_ROLES.search(target.role) is not None
        )
    )
    if target is not None and presses and _CONSEQUENTIAL_WORDS.search(target.name):
        risk = _raise(
            risk,
            "consequential",
            CONSEQUENTIAL_CONTROL,
            f'"{target.name.strip()[:80]}" may do something that cannot be undone.'
            if not target.guessed
            else "Flow cannot tell what this key would press, and this window "
            f'{target.guessed} "{target.name.strip()[:80]}".',
        )
    if is_messaging(action.app) and (
        (action.keys is not None and "enter" in key_chord(action.keys))
        # Anywhere in the text: each line break is an Enter, so everything before
        # the first one is sent.
        or (action.text is not None and re.search(r"[\r\n]", action.text))
    ):
        risk = _raise(
            risk,
            "consequential",
            SENDS_MESSAGE,
            "Enter sends the message in this app.",
        )
    if (
        action.keys is not None
        and action.app is not None
        and action.app.is_one_of(_MAIL_APPS, _MAIL_AUMIDS)
    ):
        chord = key_chord(action.keys)
        if chord == {"alt", "s"}:
            risk = _raise(
                risk, "consequential", SENDS_MESSAGE, "Alt+S sends the message here."
            )
        if "delete" in chord and not (
            target is not None and _WRITTEN_ROLES.search(target.role)
        ):
            risk = _raise(
                risk,
                "consequential",
                CONSEQUENTIAL_CONTROL,
                "Delete removes the message that is selected.",
            )
    if action.foreground:
        risk = _raise(
            risk,
            "consequential",
            FOREGROUND,
            "This brings the window to the front, over what you are doing.",
        )
    return risk


__all__ = [
    "BLOCKED_APP",
    "CONSEQUENTIAL_CONTROL",
    "FOREGROUND",
    "PASSWORD_FIELD",
    "RISK_ORDER",
    "SENDS_MESSAGE",
    "SYSTEM_KEYS",
    "TYPES_TEXT",
    "Action",
    "ActionKind",
    "Risk",
    "RiskClass",
    "Target",
    "classify",
    "is_consequential_control",
    "is_messaging",
    "key_chord",
    "typed_text",
]
