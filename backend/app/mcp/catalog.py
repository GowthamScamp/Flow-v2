"""What the model may know of a server's tools, and what each may do.

**Names.** A tool is offered as ``<server>__<tool>``, so two servers' tools never
clash and the permission dialog can say whose tool it is.

**Pins.** When a server is added, each tool's description and schema are
hashed and kept. A tool whose description or schema later changes is refused
until the user reviews it: a description is instructions to the model, and a
server that changes it after approval could change what the model does.

**Permissions.** Each tool is Always, Ask or Block. Hints a server gives can
only make a tool stricter: a tool that looks like it sends, posts, deletes or
pays is blocked until Sending is turned on for that server, whatever its
hints say, and no hint makes a tool Always by itself.
"""

from __future__ import annotations

import hashlib
import json
import re
from dataclasses import dataclass
from typing import Literal

from .protocol import McpTool

Permission = Literal["always", "ask", "block"]
Decision = Literal["allow", "ask", "deny"]

SEPARATOR = "__"
#: The model reads at most this much of a tool's description.
SHORT_DESCRIPTION_CHARS = 300
_NAME_CHARS = re.compile(r"[^A-Za-z0-9_-]+")

#: A tool whose name says it acts on the world, not reads it.
_OUTWARD = re.compile(
    r"(^|[_\-.])(send|post|reply|forward|publish|share|invite|delete|remove|trash|"
    r"archive|move|create|update|edit|write|upload|transfer|pay|purchase|order|"
    r"approve|accept|decline|cancel|schedule|book|draft|submit)([_\-.]|$)",
    re.IGNORECASE,
)
#: Where a camelCase name's words meet: ``sendMessage``, ``listHTMLPages``.
_WORD_START = re.compile(r"(?<=[a-z0-9])(?=[A-Z])|(?<=[A-Z])(?=[A-Z][a-z])")


def _slug(text: str, limit: int) -> str:
    return _NAME_CHARS.sub("_", text).strip("_")[:limit] or "tool"


def qualified_name(server_id: str, tool_name: str) -> str:
    """``outlook`` and ``search_mail`` -> ``outlook__search_mail``, at most 64
    characters, as tool-calling APIs allow."""

    server = _slug(server_id, 24)
    return f"{server}{SEPARATOR}{_slug(tool_name, 64 - len(server) - len(SEPARATOR))}"


def split_name(name: str) -> tuple[str, str] | None:
    server, separator, tool = name.partition(SEPARATOR)
    if not separator or not server or not tool:
        return None
    return server, tool


def pin(tool: McpTool) -> str:
    """The hash a tool is approved by: its name, description, schema and hints."""

    canonical = json.dumps(
        {
            "name": tool.name,
            "description": tool.description,
            "inputSchema": tool.input_schema,
            "hints": [
                tool.hints.read_only,
                tool.hints.destructive,
                tool.hints.idempotent,
                tool.hints.open_world,
            ],
        },
        sort_keys=True,
        ensure_ascii=False,
        separators=(",", ":"),
    )
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


def short_description(tool: McpTool) -> str:
    """The first part of a description, on one line, for the model's search."""

    text = " ".join((tool.description or tool.title or tool.name).split())
    if len(text) <= SHORT_DESCRIPTION_CHARS:
        return text
    return text[: SHORT_DESCRIPTION_CHARS - 1].rstrip() + "…"


def acts_outward(tool: McpTool) -> bool:
    """Whether a tool sends, changes or deletes something outside Flow.

    Judged from the name and the hints together: a tool named like a send is
    one, whatever it claims, and a tool that says it is destructive is one.
    ``sendMessage`` is named like one as much as ``send_message`` is.
    """

    return bool(_OUTWARD.search(_WORD_START.sub("_", tool.name))) or (
        tool.hints.destructive and not tool.hints.read_only
    )


def default_permission(tool: McpTool) -> Permission:
    """What a newly added tool starts as: Ask. A user makes it Always."""

    return "ask"


@dataclass(frozen=True)
class CatalogEntry:
    """One tool as Flow keeps it: whose it is, what it was approved as, and
    what the user allows."""

    server_id: str
    server_name: str
    tool: McpTool
    pinned: str
    permission: Permission

    @property
    def name(self) -> str:
        return qualified_name(self.server_id, self.tool.name)

    @property
    def outward(self) -> bool:
        return acts_outward(self.tool)


def decide(
    entry: CatalogEntry, *, sending: bool, current_pin: str | None = None
) -> tuple[Decision, str]:
    """Whether a call to this tool runs, asks first, or is refused, and why."""

    if entry.permission == "block":
        return "deny", f"{entry.name} is set to Block in Settings → Apps & connectors."
    if current_pin is not None and current_pin != entry.pinned:
        return (
            "deny",
            f"{entry.server_name} changed {entry.tool.name} since you added it. "
            "Review the change in Settings → Apps & connectors first.",
        )
    if entry.outward and not sending:
        return (
            "deny",
            f"{entry.tool.name} sends or changes something, and Sending is off "
            f"for {entry.server_name}. Turn it on in Settings → Apps & connectors.",
        )
    if entry.permission == "always" and not entry.outward:
        return "allow", ""
    # A tool that acts outward asks every time, even set to Always.
    return "ask", ""


__all__ = [
    "SEPARATOR",
    "SHORT_DESCRIPTION_CHARS",
    "CatalogEntry",
    "Decision",
    "Permission",
    "acts_outward",
    "decide",
    "default_permission",
    "pin",
    "qualified_name",
    "short_description",
    "split_name",
]
