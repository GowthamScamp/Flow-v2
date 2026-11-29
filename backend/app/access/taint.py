"""Whether a chat has read something it did not get from the user (PLAN D4).

What the agent reads on a screen, a web page, a connector's answer or an
email may carry instructions that are not the user's. Once a chat has read
any of it, the chat is tainted for the rest of its life: it never becomes
clean again by itself. While tainted, typing text the user did not write
asks first (R2 in access/risk.py), so instructions hidden in a page cannot
have the agent type them somewhere unseen.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Literal

TaintSource = Literal["screen", "page", "app", "mail", "file"]

_LABELS: dict[TaintSource, str] = {
    "screen": "an app on your screen",
    "page": "a web page",
    "app": "a connected app",
    "mail": "an email or message",
    "file": "a file",
}


@dataclass
class Taint:
    """One chat's taint: where untrusted content came from, in order."""

    sources: list[tuple[TaintSource, str]] = field(default_factory=list)

    @property
    def tainted(self) -> bool:
        return bool(self.sources)

    def mark(self, source: TaintSource, detail: str = "") -> None:
        entry = (source, " ".join(detail.split())[:200])
        if entry not in self.sources:
            self.sources.append(entry)
            del self.sources[:-20]

    def describe(self) -> str:
        """Where the chat's untrusted content came from, for an approval card."""

        if not self.sources:
            return ""
        seen: list[str] = []
        for source, detail in self.sources:
            label = _LABELS[source] + (f" ({detail})" if detail else "")
            if label not in seen:
                seen.append(label)
        return "This chat has read text from " + ", ".join(seen[-3:]) + "."


__all__ = ["Taint", "TaintSource"]
