"""Outlook mail and calendar through Microsoft Graph, as a built-in MCP server.

Reading: ``search_mail``, ``read_message``, ``list_events``. Writing goes
through drafts: ``draft_reply`` and ``draft_message`` leave a draft in the
user's Drafts folder, and only ``send_draft`` sends one, so what is sent is
what the user could see first. The send-like names are what
``app.mcp.catalog.acts_outward`` reads to keep them behind Sending.
"""

from __future__ import annotations

from datetime import datetime, timedelta
from typing import Any

from ..mcp.inprocess import InProcessServer
from .api import Api, ApiSession, ConnectorSpec
from .base import (
    BODY_CHARS,
    LIST_CHARS,
    BadArguments,
    addresses_arg,
    clip,
    get,
    id_arg,
    int_arg,
    items,
    join_bounded,
    moment_arg,
    names,
    one_line,
    parse_time,
    path_part,
    text_arg,
    utc_text,
    when,
    when_iso,
)
from .text import html_to_text, plain_text

GRAPH = "https://graph.microsoft.com/v1.0"
#: Delegated Graph permissions, the least these tools need.
SCOPES = (
    "offline_access",
    "User.Read",
    "Mail.ReadWrite",
    "Mail.Send",
    "Calendars.Read",
)

_LIST_FIELDS = "id,subject,from,receivedDateTime,bodyPreview,hasAttachments,isRead"
_READ_FIELDS = (
    "id,subject,from,toRecipients,ccRecipients,receivedDateTime,body,"
    "hasAttachments,isDraft"
)
_EVENT_FIELDS = "subject,start,end,location,organizer,isAllDay,isCancelled,showAs"
#: The longest calendar range one call reads.
_MAX_RANGE = timedelta(days=93)


def _person(value: object) -> str:
    address = get(value, "emailAddress")
    name = one_line(get(address, "name"), 80)
    mail = one_line(get(address, "address"), 120)
    if name and mail and name != mail:
        return f"{name} <{mail}>"
    return name or mail or "someone unknown"


def _people(values: object) -> str:
    found = [_person(item) for item in values] if isinstance(values, list) else []
    return names(found, 10)


def _subject(message: dict[str, Any]) -> str:
    return one_line(message.get("subject"), 200) or "(no subject)"


def _kql(query: str) -> str:
    return query.replace("\\", "\\\\").replace('"', '\\"')


def _summary(index: int, message: dict[str, Any]) -> str:
    flags = [when_iso(message.get("receivedDateTime"))]
    if message.get("isRead") is False:
        flags.append("unread")
    if message.get("hasAttachments") is True:
        flags.append("attachments")
    lines = [
        f"{index}. {_subject(message)}",
        f"   From {_person(message.get('from'))} · {' · '.join(flags)}",
    ]
    preview = one_line(message.get("bodyPreview"), 160)
    if preview:
        lines.append(f"   {preview}")
    lines.append(f"   id: {message.get('id')}")
    return "\n".join(lines)


async def search_mail(s: ApiSession, args: dict[str, Any]) -> str:
    query = text_arg(args, "query", required=False, max_chars=500)
    top = int_arg(args, "top", default=10, low=1, high=25)
    if query:
        data = await s.get(
            f"{GRAPH}/me/messages",
            params={
                "$search": f'"{_kql(query)}"',
                "$top": top,
                "$select": _LIST_FIELDS,
            },
        )
    else:
        data = await s.get(
            f"{GRAPH}/me/mailFolders/inbox/messages",
            params={
                "$top": top,
                "$select": _LIST_FIELDS,
                "$orderby": "receivedDateTime desc",
            },
        )
    found = items(data)
    if not found:
        return f"No mail matches {query!r}." if query else "The inbox is empty."
    head = f"Mail matching {query!r}:" if query else "Newest mail in the inbox:"
    blocks = [_summary(index, message) for index, message in enumerate(found, 1)]
    return f"{head}\n{join_bounded(blocks, LIST_CHARS)}"


def _body(message: dict[str, Any]) -> str:
    body = message.get("body")
    content = get(body, "content")
    if not isinstance(content, str) or not content.strip():
        return "(no text)"
    if str(get(body, "contentType")).lower() == "html":
        return html_to_text(content, BODY_CHARS) or "(no text)"
    return plain_text(content, BODY_CHARS)


def _size(value: object) -> str:
    if not isinstance(value, int) or value < 0:
        return ""
    if value < 1024:
        return f" ({value} B)"
    if value < 1024 * 1024:
        return f" ({value // 1024} KB)"
    return f" ({value / (1024 * 1024):.1f} MB)"


async def read_message(s: ApiSession, args: dict[str, Any]) -> str:
    message_id = id_arg(args)
    url = f"{GRAPH}/me/messages/{path_part(message_id)}"
    message = await s.get(url, params={"$select": _READ_FIELDS})
    if not isinstance(message, dict):
        raise BadArguments("Outlook gave no message for that id.")
    lines = [
        f"Subject: {_subject(message)}",
        f"From: {_person(message.get('from'))}",
        f"To: {_people(message.get('toRecipients')) or '(nobody)'}",
    ]
    cc = _people(message.get("ccRecipients"))
    if cc:
        lines.append(f"Cc: {cc}")
    lines.append(f"Date: {when_iso(message.get('receivedDateTime'))}")
    if message.get("isDraft") is True:
        lines.append("This is a draft: it has not been sent.")
    if message.get("hasAttachments") is True:
        attached = await s.get(
            f"{url}/attachments", params={"$select": "name,size", "$top": 20}
        )
        files = [
            f"{one_line(item.get('name'), 120) or 'unnamed'}{_size(item.get('size'))}"
            for item in items(attached)
        ]
        lines.append(f"Attachments: {', '.join(files) or 'yes'}")
    return "\n".join(lines) + "\n\n" + _body(message)


def _days(start: datetime | None, end: datetime | None) -> str:
    """The days of an all-day event. Graph gives them as midnights without a
    place, so they are not moved to the user's zone: that made a holiday on
    the 30th the 29th for everyone west of Greenwich."""

    if start is None:
        return when(None)
    first = start.strftime("%a %d %b %Y")
    if end is None or end - start <= timedelta(days=1):
        return first
    return f"{first} to {(end - timedelta(days=1)).strftime('%a %d %b %Y')}"


def _event(event: dict[str, Any]) -> str:
    start = parse_time(get(event, "start", "dateTime"))
    end = parse_time(get(event, "end", "dateTime"))
    if event.get("isAllDay") is True:
        span = f"{_days(start, end)} (all day)"
    else:
        span = f"{when(start)} to {when(end).rsplit(' ', 1)[-1]}"
        if start and end and end - start >= timedelta(days=1):
            span = f"{when(start)} to {when(end)}"
    parts = [span, one_line(event.get("subject"), 160) or "(no title)"]
    place = one_line(get(event, "location", "displayName"), 100)
    if place:
        parts.append(f"at {place}")
    organizer = _person(event.get("organizer"))
    if organizer != "someone unknown":
        parts.append(f"organizer {organizer}")
    if event.get("isCancelled") is True:
        parts.append("CANCELLED")
    elif event.get("showAs") in ("free", "tentative"):
        parts.append(str(event["showAs"]))
    return " · ".join(parts)


async def list_events(s: ApiSession, args: dict[str, Any]) -> str:
    start = moment_arg(args, "start", end_of_day=False)
    end = moment_arg(args, "end", end_of_day=True)
    if end <= start:
        raise BadArguments("end must be after start.")
    if end - start > _MAX_RANGE:
        raise BadArguments("Ask for at most 93 days at once.")
    data = await s.get(
        f"{GRAPH}/me/calendarView",
        params={
            "startDateTime": utc_text(start),
            "endDateTime": utc_text(end),
            "$select": _EVENT_FIELDS,
            "$orderby": "start/dateTime",
            "$top": 50,
        },
        headers={"Prefer": 'outlook.timezone="UTC"'},
    )
    found = items(data)
    span = f"{when(start)} to {when(end)}"
    if not found:
        return f"No events from {span}."
    text = join_bounded([_event(event) for event in found], LIST_CHARS)
    more = get(data, "@odata.nextLink")
    note = "\nMore events are in this range: ask for a shorter one." if more else ""
    return f"Events from {span}:\n{text}{note}"


def _draft_text(verb: str, draft: object) -> str:
    if not isinstance(draft, dict) or not draft.get("id"):
        return f"{verb}, but Outlook did not say the draft's id."
    to = _people(draft.get("toRecipients")) or "(nobody yet)"
    return (
        f"{verb} (not sent): {_subject(draft)!r} to {to}.\n"
        f"It is in Outlook's Drafts. Draft id: {draft['id']}\n"
        "Show it to the user; send it with send_draft only when they say so."
    )


async def draft_reply(s: ApiSession, args: dict[str, Any]) -> str:
    message_id = id_arg(args)
    body = text_arg(args, "body", max_chars=50_000, strip=False)
    draft = await s.post(
        f"{GRAPH}/me/messages/{path_part(message_id)}/createReply",
        json={"comment": body},
    )
    return _draft_text("Drafted a reply", draft)


async def draft_message(s: ApiSession, args: dict[str, Any]) -> str:
    to = addresses_arg(args, "to")
    subject = one_line(text_arg(args, "subject", max_chars=400), 400)
    body = text_arg(args, "body", max_chars=50_000, strip=False)
    draft = await s.post(
        f"{GRAPH}/me/messages",
        json={
            "subject": subject,
            "body": {"contentType": "Text", "content": body},
            "toRecipients": [{"emailAddress": {"address": address}} for address in to],
        },
    )
    return _draft_text("Drafted a message", draft)


def _everyone(values: object) -> str:
    """Every address, none counted away: this is who a message goes to."""

    return (
        ", ".join(_person(item) for item in values) if isinstance(values, list) else ""
    )


async def _draft(s: ApiSession, args: dict[str, Any]) -> tuple[str, dict[str, Any]]:
    """The draft an argument names: its address and what it holds now."""

    url = f"{GRAPH}/me/messages/{path_part(id_arg(args))}"
    draft = await s.get(
        url,
        params={
            "$select": "id,subject,toRecipients,ccRecipients,bccRecipients,"
            "isDraft,hasAttachments,changeKey,body"
        },
    )
    if not isinstance(draft, dict) or draft.get("isDraft") is not True:
        raise BadArguments(
            "That message is not a draft. Flow sends only drafts it can show first."
        )
    if not any(draft.get(kind) for _, kind in _RECIPIENTS):
        raise BadArguments("That draft has no recipients yet.")
    return url, draft


_RECIPIENTS = (("To", "toRecipients"), ("Cc", "ccRecipients"), ("Bcc", "bccRecipients"))


async def show_draft(s: ApiSession, args: dict[str, Any]) -> str:
    """What sending the draft means, for the user to agree to: everyone it goes
    to, hidden copies too, and what it says."""

    _url, draft = await _draft(s, args)
    lines = []
    for label, kind in _RECIPIENTS:
        people = _everyone(draft.get(kind))
        if people:
            lines.append(f"{label}: {people}")
    lines.append(f"Subject: {_subject(draft)}")
    if draft.get("hasAttachments") is True:
        lines.append("It has attachments.")
    s.shown[id_arg(args)] = str(draft.get("changeKey") or "")
    return "\n".join(lines) + "\n\n" + clip(_body(draft), 1_500)


async def send_draft(s: ApiSession, args: dict[str, Any]) -> str:
    url, draft = await _draft(s, args)
    shown = s.shown.pop(id_arg(args), None)
    if shown is not None and shown != str(draft.get("changeKey") or ""):
        raise BadArguments(
            "That draft was changed after the user agreed to it, so it was not "
            "sent. Ask again: they will be shown it as it is now."
        )
    await s.post(f"{url}/send")
    to, cc, bcc = (_everyone(draft.get(kind)) for _, kind in _RECIPIENTS)
    said = "; ".join(
        text
        for text in (
            f"to {to}" if to else "",
            f"cc {cc}" if cc else "",
            f"bcc {bcc}" if bcc else "",
        )
        if text
    )
    return f"Sent {_subject(draft)!r} {said}."


def build(api: Api) -> InProcessServer:
    from . import CONNECTORS

    message_id = {"type": "string", "description": "A message id from search_mail."}
    return InProcessServer(
        name="Outlook",
        instructions=CONNECTORS["outlook"].instructions,
        tools=[
            api.tool(
                search_mail,
                "search_mail",
                "Search the user's Outlook mail. query uses Outlook search words "
                "(from:ana subject:invoice, or plain words); an empty query lists "
                "the newest inbox mail. Gives subjects, senders, previews and ids.",
                {
                    "query": {"type": "string", "description": "What to search for."},
                    "top": {
                        "type": "integer",
                        "minimum": 1,
                        "maximum": 25,
                        "description": "How many messages, at most 25 (10 if unset).",
                    },
                },
                required=["query"],
                read_only=True,
            ),
            api.tool(
                read_message,
                "read_message",
                "Read one Outlook message by id: its sender, recipients, date, "
                "attachment names and text.",
                {"id": message_id},
                required=["id"],
                read_only=True,
            ),
            api.tool(
                list_events,
                "list_events",
                "List the user's Outlook calendar events between two dates or "
                "times (ISO 8601, in the user's time zone unless given).",
                {
                    "start": {
                        "type": "string",
                        "description": "From, like 2026-11-30 or 2026-11-30T09:00.",
                    },
                    "end": {
                        "type": "string",
                        "description": "To; a bare date includes that whole day.",
                    },
                },
                required=["start", "end"],
                read_only=True,
            ),
            api.tool(
                draft_reply,
                "draft_reply",
                "Draft a reply to an Outlook message, to the sender, with the "
                "original quoted below. It is saved in Drafts, not sent.",
                {
                    "id": message_id,
                    "body": {"type": "string", "description": "The reply's text."},
                },
                required=["id", "body"],
                read_only=False,
            ),
            api.tool(
                draft_message,
                "draft_message",
                "Draft a new Outlook message. It is saved in Drafts, not sent.",
                {
                    "to": {
                        "type": "string",
                        "description": "Addresses, separated by commas.",
                    },
                    "subject": {"type": "string"},
                    "body": {"type": "string", "description": "The message's text."},
                },
                required=["to", "subject", "body"],
                read_only=False,
            ),
            api.tool(
                send_draft,
                "send_draft",
                "Send an Outlook draft by its id (from draft_reply or "
                "draft_message). Only drafts can be sent. Sending cannot be undone.",
                {"id": {"type": "string", "description": "The draft's id."}},
                required=["id"],
                read_only=False,
                preview=show_draft,
            ),
        ],
    )


SPEC = ConnectorSpec(provider="microsoft", scopes=SCOPES, build=build)

__all__ = [
    "GRAPH",
    "SCOPES",
    "SPEC",
    "build",
    "draft_message",
    "draft_reply",
    "list_events",
    "read_message",
    "search_mail",
    "send_draft",
    "show_draft",
]
