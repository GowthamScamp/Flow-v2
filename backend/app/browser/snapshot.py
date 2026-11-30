"""A page's accessibility tree, as the few elements a model can act on.

``Accessibility.getFullAXTree`` returns every node of the page; most are text
runs and generic containers. Kept are the elements a person would click,
type into or choose from, the headings that say where they are, and the
alerts and dialogs that say what went wrong, each with a ref built from its
DOM node (``e<backendDOMNodeId>``), which stays the same while the element
exists, so a look and the act after it agree on what a ref means.

Pure functions over the protocol's JSON: no browser here.
"""

from __future__ import annotations

import re
from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from typing import Any

from .session import PageNode

#: Roles a model can act on.
INTERACTIVE_ROLES = frozenset(
    {
        "button",
        "link",
        "textbox",
        "searchbox",
        "combobox",
        "checkbox",
        "radio",
        "switch",
        "slider",
        "spinbutton",
        "listbox",
        "option",
        "menuitem",
        "menuitemcheckbox",
        "menuitemradio",
        "tab",
        "treeitem",
    }
)
#: Roles kept so the model knows where it is and what the page says.
CONTEXT_ROLES = frozenset({"heading", "alert", "alertdialog", "dialog"})
#: Roles that may be a password field, checked against the DOM.
TEXT_ROLES = frozenset({"textbox"})
_CHECKABLE = frozenset({"checkbox", "radio", "switch", "menuitemcheckbox"})
#: Labels that mean a secret is asked for, whatever the field's type says.
_SECRET_LABEL = re.compile(
    r"\b(pass\s?word|passcode|passphrase|passwort|contrase[ñn]a|mot de passe|"
    r"senha|pin|one[- ]time code|otp|security code|verification code)\b",
    re.IGNORECASE,
)
_REF = re.compile(r"^e([1-9][0-9]{0,11})$")
_SPACE = re.compile(r"\s+")
_NAME_CHARS = 120
_VALUE_CHARS = 120


@dataclass(frozen=True)
class ParsedTree:
    nodes: tuple[PageNode, ...]
    #: More elements matched than were kept.
    truncated: bool
    #: Backend ids of kept text fields, to check against the DOM for passwords.
    text_fields: tuple[int, ...]


def ref_for(backend_id: int) -> str:
    return f"e{backend_id}"


def backend_id(ref: str) -> int | None:
    """The DOM node a ref names, or None for something that is not a ref."""

    match = _REF.match(ref.strip())
    return int(match.group(1)) if match else None


def clean(text: object, limit: int) -> str:
    """Text on one line, with runs of space collapsed, cut to ``limit``."""

    if not isinstance(text, str):
        text = "" if text is None else str(text)
    flat = _SPACE.sub(" ", text).strip()
    return flat if len(flat) <= limit else flat[: limit - 1].rstrip() + "…"


def _value(field: object) -> Any:
    return field.get("value") if isinstance(field, Mapping) else None


def _properties(node: Mapping[str, Any]) -> dict[str, Any]:
    props: dict[str, Any] = {}
    for prop in node.get("properties") or ():
        if isinstance(prop, Mapping) and isinstance(prop.get("name"), str):
            props[prop["name"]] = _value(prop.get("value"))
    return props


def secret_label(name: str) -> bool:
    """Whether a field's label asks for a password or a one-time code."""

    return bool(_SECRET_LABEL.search(name))


def node_from_ax(
    ax: Mapping[str, Any], *, is_password: bool = False
) -> PageNode | None:
    """One AX node as a PageNode, or None when it has no DOM node to act on."""

    backend = ax.get("backendDOMNodeId")
    if not isinstance(backend, int) or backend <= 0:
        return None
    role = clean(_value(ax.get("role")), 40).lower()
    name = clean(_value(ax.get("name")), _NAME_CHARS)
    props = _properties(ax)
    secret = is_password or (role in TEXT_ROLES and secret_label(name))
    value = "" if secret else clean(_value(ax.get("value")), _VALUE_CHARS)
    if role in _CHECKABLE:
        checked = props.get("checked")
        value = "checked" if checked in ("true", True, "mixed") else "not checked"
    elif props.get("disabled") is True:
        value = (value + " (disabled)").strip()
    return PageNode(ref_for(backend), role, name, value, secret)


def parse_ax_tree(
    raw_nodes: Iterable[object],
    *,
    find: str | None = None,
    max_nodes: int = 120,
) -> ParsedTree:
    """The elements worth showing, in page order, at most ``max_nodes``.

    ``find`` keeps only those whose role, name or value contains it (any
    case). Options of a closed drop-down list are left out: ``select`` picks
    one by its label.
    """

    nodes = [node for node in raw_nodes if isinstance(node, Mapping)]
    roles = {
        node.get("nodeId"): clean(_value(node.get("role")), 40)
        for node in nodes
        if isinstance(node.get("nodeId"), str)
    }
    wanted = (find or "").strip().lower()
    kept: list[PageNode] = []
    text_fields: list[int] = []
    seen: set[str] = set()
    matched = 0
    for node in nodes:
        if node.get("ignored"):
            continue
        role = clean(_value(node.get("role")), 40).lower()
        if role not in INTERACTIVE_ROLES and role not in CONTEXT_ROLES:
            continue
        if role == "option" and roles.get(node.get("parentId")) == "MenuListPopup":
            continue
        page_node = node_from_ax(node)
        if page_node is None or page_node.ref in seen:
            continue
        if role in CONTEXT_ROLES and not page_node.name:
            continue
        if wanted and wanted not in (
            f"{page_node.role} {page_node.name} {page_node.value}".lower()
        ):
            continue
        matched += 1
        if len(kept) >= max_nodes:
            continue
        seen.add(page_node.ref)
        kept.append(page_node)
        if role in TEXT_ROLES:
            text_fields.append(int(page_node.ref[1:]))
    return ParsedTree(tuple(kept), matched > len(kept), tuple(text_fields))


def is_password_input(description: Mapping[str, Any]) -> bool:
    """Whether ``DOM.describeNode``'s answer is a password or one-time-code field."""

    node = description.get("node")
    if not isinstance(node, Mapping):
        return False
    if str(node.get("nodeName", "")).upper() != "INPUT":
        return False
    raw = node.get("attributes") or []
    attributes = {
        str(raw[i]).lower(): str(raw[i + 1]).lower() for i in range(0, len(raw) - 1, 2)
    }
    autocomplete = attributes.get("autocomplete", "")
    return attributes.get("type") == "password" or any(
        word in autocomplete for word in ("password", "one-time-code")
    )


__all__ = [
    "CONTEXT_ROLES",
    "INTERACTIVE_ROLES",
    "TEXT_ROLES",
    "ParsedTree",
    "backend_id",
    "clean",
    "is_password_input",
    "node_from_ax",
    "parse_ax_tree",
    "ref_for",
    "secret_label",
]
