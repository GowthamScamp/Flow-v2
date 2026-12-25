"""The permission layer's one decision: may this action run, ask, or not.

Every computer-use and browser action comes here before it runs. ``decide``
takes the action's risk class (risk.py), the app's grant (grants.py), the
chat's taint (taint.py) and what the mode allows, and answers allow, ask or
deny, with the tags and the reason the approval card shows, and the grants
the card may offer the user.

The rules (PLAN D4):

- R4 never: refused, whatever was granted.
- The mode first: Ask and Plan deny computer use outright.
- An app the blocklist marks ask-only asks before every step.
- R0 look: allowed with a Look grant, else asks to look.
- R1 act: allowed with Look and act, else asks.
- R2 type: as act, and also asks, showing the text, while the chat is tainted
  and the user did not write the text.
- R3 consequential: always asks.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Literal

from .blocklist import verdict_for
from .grants import Grants
from .risk import DEFAULT_STOP_KEY, Action, Risk, classify
from .taint import Taint

Verdict = Literal["allow", "ask", "deny"]
#: Grants the approval card can offer with its answer.
Offer = Literal["look_task", "look_always", "act_task", "act_always", "take_over"]


@dataclass(frozen=True)
class Decision:
    verdict: Verdict
    risk: Risk
    reason: str = ""
    offers: tuple[Offer, ...] = ()

    @property
    def tags(self) -> tuple[str, ...]:
        return self.risk.tags


def decide(
    action: Action,
    *,
    grants: Grants,
    taint: Taint,
    user_wrote_text: bool = False,
    mode: Verdict | None = None,
    flow_pids: frozenset[int] = frozenset(),
    stop_key: str = DEFAULT_STOP_KEY,
) -> Decision:
    """See the module docstring. ``mode`` is the permission mode's decision
    for computer use: deny in Ask and Plan, ask otherwise."""

    risk = classify(action, flow_pids, stop_key)
    if risk.level == "never":
        return Decision("deny", risk, risk.reason, ("take_over",))
    if mode == "deny":
        return Decision(
            "deny",
            risk,
            "This permission mode does not let Flow use your apps. Switch to "
            "Ask before edits or a mode with more access.",
        )
    app = action.app
    if app is None:
        # Listing open apps names them and nothing more.
        if action.kind == "list_apps":
            return Decision("allow", risk)
        return Decision("deny", risk, "Flow could not tell which app this is.")

    name = app.label
    level = grants.app_level(app)
    verdict = verdict_for(app, flow_pids)
    if verdict.level == "ask" and risk.level != "look":
        return Decision("ask", risk, verdict.reason, ("take_over",))

    if risk.level == "consequential":
        return Decision(
            "ask",
            risk,
            risk.reason or f"This may do something in {name} that cannot be undone.",
            ("take_over",),
        )
    if risk.level == "look":
        if level is not None:
            return Decision("allow", risk)
        return Decision(
            "ask",
            risk,
            f"Allow Flow to look at {name}?",
            ("look_task", "look_always", "act_task", "act_always"),
        )
    if level != "act":
        return Decision(
            "ask",
            risk,
            f"Allow Flow to use {name} for this task?",
            ("act_task", "act_always"),
        )
    if risk.level == "type" and taint.tainted and not user_wrote_text:
        return Decision(
            "ask",
            risk,
            f"Flow wants to type text you did not write into {name}. "
            + taint.describe(),
            ("take_over",),
        )
    return Decision("allow", risk)


__all__ = ["Decision", "Offer", "Verdict", "decide"]
