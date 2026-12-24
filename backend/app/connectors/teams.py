"""Microsoft Teams chats and channels through Microsoft Graph, as a built-in
MCP server.

Reading: ``list_chats``, ``read_chat``, ``list_channels``, ``read_channel``.
Sending: ``send_chat_message`` and ``send_channel_message``, named so that
``app.mcp.catalog.acts_outward`` keeps them behind the Sending switch, where
each one asks the user first.

Reading channel posts needs ``ChannelMessage.Read.All``, which only an
organisation's admin can consent to. It is not asked for when signing in, so
anyone can sign in and use chats; where an admin has allowed it, the channel
tools work, and elsewhere Graph answers 403 and they say so plainly.
"""

from __future__ import annotations

from typing import Any

from ..mcp.inprocess import InProcessServer
from .api import Api, ApiSession, ConnectorSpec
from .base import (
    BODY_CHARS,
    LIST_CHARS,
    ApiError,
    BadArguments,
    get,
    id_arg,
    int_arg,
    items,
    join_bounded,
    names,
    one_line,
    path_part,
    text_arg,
    when_iso,
)
from .text import html_to_text, plain_text

GRAPH = "https://graph.microsoft.com/v1.0"
#: Delegated Graph permissions, the least these tools need.
SCOPES = (
    "offline_access",
    "User.Read",
    "Chat.Read",
    "ChatMessage.Send",
    "Team.ReadBasic.All",
    "Channel.ReadBasic.All",
    "ChannelMessage.Send",
)
#: How many teams list_channels reads the channels of.
MAX_TEAMS = 20
#: The longest message Flow sends.
MAX_SEND_CHARS = 20_000
#: What a channel tool says when Graph answers 403.
CHANNELS_NEED_ADMIN = "Reading channels needs your organisation's admin to allow it."


async def _channel_get(s: ApiSession, url: str, params: dict[str, Any]) -> Any:
    """A channel read; a 403 is the missing admin consent, said plainly."""

    try:
        return await s.get(url, params=params)
    except ApiError as exc:
        if exc.status == 403:
            raise ApiError(CHANNELS_NEED_ADMIN, status=403) from None
        raise


_CHAT_KINDS = {"oneOnOne": "chat", "group": "group chat", "meeting": "meeting chat"}


def _sender(message: dict[str, Any]) -> str:
    for kind in ("user", "application", "device"):
        name = one_line(get(message, "from", kind, "displayName"), 80)
        if name:
            return name
    return "someone unknown"


def _message_text(message: dict[str, Any], limit: int) -> str:
    body = message.get("body")
    content = get(body, "content")
    if not isinstance(content, str) or not content.strip():
        return "(no text)"
    if str(get(body, "contentType")).lower() == "html":
        return html_to_text(content, limit) or "(no text)"
    return plain_text(content, limit)


def _messages(found: list[dict[str, Any]], per_message: int) -> list[str]:
    blocks: list[str] = []
    for message in found:
        if message.get("messageType") not in (None, "message"):
            continue  # Joins, leaves, renames: not messages.
        if message.get("deletedDateTime"):
            continue
        head = f"{_sender(message)} · {when_iso(message.get('createdDateTime'))}"
        subject = one_line(message.get("subject"), 160)
        if subject:
            head += f" · {subject}"
        text = _message_text(message, per_message)
        blocks.append(f"{head}\n{text}\n(message id: {message.get('id')})")
    return blocks


def _members(chat: dict[str, Any]) -> list[str]:
    found = chat.get("members")
    if not isinstance(found, list):
        return []
    return [
        one_line(member.get("displayName"), 60)
        for member in found
        if isinstance(member, dict)
    ]


def _last_message(chat: dict[str, Any]) -> str:
    return str(get(chat, "lastMessagePreview", "createdDateTime") or "")


async def list_chats(s: ApiSession, args: dict[str, Any]) -> str:
    top = int_arg(args, "top", default=15, low=1, high=50)
    # By the last message: a chat's own lastUpdatedDateTime is when it was
    # renamed or someone joined, so a busy chat could read as months old, or be
    # left out of the few asked for.
    data = await s.get(
        f"{GRAPH}/me/chats",
        params={
            "$expand": "members,lastMessagePreview",
            "$orderby": "lastMessagePreview/createdDateTime desc",
            "$top": top,
        },
    )
    chats = items(data)
    if not chats:
        return "No Teams chats."
    # Graph's ISO times sort as text; a chat without a message goes last.
    chats.sort(key=_last_message, reverse=True)
    blocks = []
    for index, chat in enumerate(chats, 1):
        kind = _CHAT_KINDS.get(str(chat.get("chatType")), "chat")
        topic = one_line(chat.get("topic"), 120)
        people = names(_members(chat), 6)
        title = topic or people or "(untitled)"
        said = _last_message(chat)
        last = f"last message {when_iso(said)}" if said else "no messages"
        lines = [f"{index}. {title} ({kind}, {last})"]
        if topic and people:
            lines.append(f"   With {people}")
        lines.append(f"   chat id: {chat.get('id')}")
        blocks.append("\n".join(lines))
    return "Teams chats, latest first:\n" + join_bounded(blocks, LIST_CHARS)


async def read_chat(s: ApiSession, args: dict[str, Any]) -> str:
    chat_id = id_arg(args, "chat_id")
    top = int_arg(args, "top", default=20, low=1, high=50)
    data = await s.get(
        f"{GRAPH}/me/chats/{path_part(chat_id)}/messages",
        params={"$top": top, "$orderby": "createdDateTime desc"},
    )
    blocks = _messages(items(data), BODY_CHARS // 4)
    if not blocks:
        return "No messages in that chat."
    return "Messages, newest first:\n\n" + join_bounded(blocks, BODY_CHARS)


async def list_channels(s: ApiSession, args: dict[str, Any]) -> str:
    teams = items(
        await _channel_get(
            s, f"{GRAPH}/me/joinedTeams", {"$select": "id,displayName,description"}
        )
    )
    if not teams:
        return "You are not in any Teams teams."
    blocks: list[str] = []
    for team in teams[:MAX_TEAMS]:
        team_id = str(team.get("id") or "")
        name = one_line(team.get("displayName"), 120) or "(unnamed team)"
        channels = items(
            await _channel_get(
                s,
                f"{GRAPH}/teams/{path_part(team_id)}/channels",
                {"$select": "id,displayName"},
            )
        )
        lines = [f"Team {name} (team id: {team_id})"]
        for channel in channels:
            title = one_line(channel.get("displayName"), 120) or "(unnamed)"
            lines.append(f"  - {title} (channel id: {channel.get('id')})")
        if not channels:
            lines.append("  (no channels Flow can see)")
        blocks.append("\n".join(lines))
    more = len(teams) - MAX_TEAMS
    text = join_bounded(blocks, LIST_CHARS)
    if more > 0:
        text += f"\n… and {more} more teams."
    return text


async def read_channel(s: ApiSession, args: dict[str, Any]) -> str:
    team_id = id_arg(args, "team_id")
    channel_id = id_arg(args, "channel_id")
    top = int_arg(args, "top", default=20, low=1, high=50)
    data = await _channel_get(
        s,
        f"{GRAPH}/teams/{path_part(team_id)}/channels/{path_part(channel_id)}/messages",
        {"$top": top},
    )
    blocks = _messages(items(data), BODY_CHARS // 4)
    if not blocks:
        return "No messages in that channel."
    return "Channel posts, newest first:\n\n" + join_bounded(blocks, BODY_CHARS)


def _send_body(args: dict[str, Any]) -> dict[str, Any]:
    text = text_arg(args, "text", max_chars=MAX_SEND_CHARS, strip=False)
    if not text.strip():
        raise BadArguments("text is required.")
    return {"body": {"contentType": "text", "content": text}}


def _sent(where: str, reply: object) -> str:
    message_id = get(reply, "id")
    said = f" (message id: {message_id})" if message_id else ""
    return f"Sent to {where}{said}."


async def send_chat_message(s: ApiSession, args: dict[str, Any]) -> str:
    chat_id = id_arg(args, "chat_id")
    body = _send_body(args)
    reply = await s.post(f"{GRAPH}/chats/{path_part(chat_id)}/messages", json=body)
    return _sent("the chat", reply)


async def send_channel_message(s: ApiSession, args: dict[str, Any]) -> str:
    team_id = id_arg(args, "team_id")
    channel_id = id_arg(args, "channel_id")
    body = _send_body(args)
    reply = await s.post(
        f"{GRAPH}/teams/{path_part(team_id)}/channels/{path_part(channel_id)}/messages",
        json=body,
    )
    return _sent("the channel", reply)


def build(api: Api) -> InProcessServer:
    from . import CONNECTORS

    chat_id = {"type": "string", "description": "A chat id from list_chats."}
    team_id = {"type": "string", "description": "A team id from list_channels."}
    channel_id = {"type": "string", "description": "A channel id from list_channels."}
    top = {
        "type": "integer",
        "minimum": 1,
        "maximum": 50,
        "description": "How many, at most 50.",
    }
    text = {"type": "string", "description": "The message's text."}
    return InProcessServer(
        name="Teams",
        instructions=CONNECTORS["teams"].instructions,
        tools=[
            api.tool(
                list_chats,
                "list_chats",
                "List the user's Teams chats, latest first, with their ids.",
                {"top": top},
                read_only=True,
            ),
            api.tool(
                read_chat,
                "read_chat",
                "Read the latest messages of one Teams chat by its id.",
                {"chat_id": chat_id, "top": top},
                required=["chat_id"],
                read_only=True,
            ),
            api.tool(
                list_channels,
                "list_channels",
                "List the user's Teams teams and their channels, with ids.",
                {},
                read_only=True,
            ),
            api.tool(
                read_channel,
                "read_channel",
                "Read the latest posts of one Teams channel.",
                {"team_id": team_id, "channel_id": channel_id, "top": top},
                required=["team_id", "channel_id"],
                read_only=True,
            ),
            api.tool(
                send_chat_message,
                "send_chat_message",
                "Send a message to a Teams chat. It cannot be unsent by Flow.",
                {"chat_id": chat_id, "text": text},
                required=["chat_id", "text"],
                read_only=False,
            ),
            api.tool(
                send_channel_message,
                "send_channel_message",
                "Post a message in a Teams channel. It cannot be unsent by Flow.",
                {"team_id": team_id, "channel_id": channel_id, "text": text},
                required=["team_id", "channel_id", "text"],
                read_only=False,
            ),
        ],
    )


SPEC = ConnectorSpec(provider="microsoft", scopes=SCOPES, build=build)

__all__ = [
    "GRAPH",
    "SCOPES",
    "SPEC",
    "build",
    "list_channels",
    "list_chats",
    "read_channel",
    "read_chat",
    "send_channel_message",
    "send_chat_message",
]
