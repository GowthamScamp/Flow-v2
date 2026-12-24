"""Whether a chat has read something it did not get from the user (PLAN D4).

What the agent reads on a screen, a web page, a connector's answer or an
email may carry instructions that are not the user's. Once a chat has read
any of it, the chat is tainted for the rest of its life: it never becomes
clean again by itself. While tainted, typing text the user did not write
asks first (R2 in access/risk.py), so instructions hidden in a page cannot
have the agent type them somewhere unseen.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from dataclasses import dataclass, field
from types import MappingProxyType
from typing import Literal

TaintSource = Literal["screen", "page", "app", "mail", "file"]

_LABELS: dict[TaintSource, str] = {
    "screen": "an app on your screen",
    "page": "a web page",
    "app": "a connected app",
    "mail": "an email or message",
    "file": "a file",
}

#: The tools that mark a chat while it runs, by what they read. Opening the chat
#: again finds their results in its history, and has to mark it the same way.
_READ_BY: Mapping[str, TaintSource] = MappingProxyType(
    {
        "web_search": "page",
        "fetch_page": "page",
        "browser_open": "page",
        "browser_look": "page",
        "browser_act": "page",
        "computer_apps": "screen",
        "computer_look": "screen",
        "computer_act": "screen",
        "office_read": "file",
        "search_documents": "file",
        "use_skill": "file",
        "read_skill_file": "file",
        "use_tool": "app",
    }
)
#: What a skill from the task's own folder says of itself (tools/skills.py). One
#: the user installed is their own choice, and marks nothing.
_FOLDER_SKILL = "comes from this task's folder"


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

    def restore(self, results: Iterable[tuple[str | None, str]]) -> None:
        """Mark what a stored conversation has read: its tools' names and results."""

        for name, text in results:
            source = _READ_BY.get(name or "")
            # "ERROR:" is a call that did not work, so there was nothing to read.
            if source is None or text.startswith("ERROR: "):
                continue
            if name in ("use_skill", "read_skill_file") and _FOLDER_SKILL not in text:
                continue
            if all(source != known for known, _detail in self.sources):
                self.mark(source)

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
