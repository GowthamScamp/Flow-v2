"""Whether a chat has read something it did not get from the user (PLAN D4).

What the agent reads on a screen, a web page, a connector's answer or an
email may carry instructions that are not the user's. Once a chat has read
any of it, the chat is tainted for the rest of its life: it never becomes
clean again by itself. While tainted, typing text the user did not write
asks first (R2 in access/risk.py), so instructions hidden in a page cannot
have the agent type them somewhere unseen. Nor can they have it open an address
that carries away what the chat has read (tools/browser/addresses.py).
"""

from __future__ import annotations

import re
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
#: What of these is the user's own, and nobody else's to read.
_PRIVATE = frozenset({"screen", "app", "mail", "file"})
#: Addresses in a text, as far as the first sign that cannot be in one.
_LINK = re.compile(r"https?://[^\s<>\"'`\\]+", re.IGNORECASE)
_MAX_LINKS = 2_000
#: What a skill from the task's own folder says of itself (tools/skills.py). One
#: the user installed is their own choice, and marks nothing.
_FOLDER_SKILL = "comes from this task's folder"


@dataclass
class Taint:
    """One chat's taint: where untrusted content came from, in order."""

    sources: list[tuple[TaintSource, str]] = field(default_factory=list)
    #: Addresses the chat was shown whole. Opening one gives away nothing that the
    #: page it came from did not have.
    links: set[str] = field(default_factory=set)

    @property
    def tainted(self) -> bool:
        return bool(self.sources)

    @property
    def private(self) -> bool:
        """Whether it has read something that is the user's own."""

        return any(source in _PRIVATE for source, _detail in self.sources)

    def saw_links(self, text: str) -> None:
        """Remember the addresses in what a page or a search showed."""

        for found in _LINK.findall(text):
            if len(self.links) < _MAX_LINKS:
                self.links.add(found.rstrip(".,;:!?)]}"))

    def mark(self, source: TaintSource, detail: str = "") -> None:
        entry = (source, " ".join(detail.split())[:200])
        if entry not in self.sources:
            self.sources.append(entry)
            del self.sources[:-20]

    def restore(
        self, results: Iterable[tuple[str | None, str]], *, researched: bool = False
    ) -> None:
        """Mark what a stored conversation has read: its tools' names and results.

        ``researched``: research has read web pages for it. That calls no tool the
        conversation shows, but its answers quote the pages.
        """

        if researched and all(known != "page" for known, _detail in self.sources):
            self.mark("page")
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
