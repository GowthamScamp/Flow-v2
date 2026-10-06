"""Validated client-to-server WebSocket messages.

Transport validation lives outside the connection implementation so protocol
versions can share one strict input contract and tests can exercise malformed
messages without constructing an agent runtime.
"""

from __future__ import annotations

from typing import Annotated, Literal, TypeAlias

from pydantic import BaseModel, ConfigDict, Field, TypeAdapter


class ClientMessageBase(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)


class PromptMessage(ClientMessageBase):
    type: Literal["prompt"]
    text: str = Field(max_length=64 * 1024)
    #: Send this as a new version of the earlier prompt with this seq (edit or
    #: regenerate): it becomes that prompt's sibling, on a new branch.
    branch_from: int | None = Field(default=None, ge=0)
    #: Files uploaded to /api/v1/attachments for this conversation.
    attachments: list[Annotated[str, Field(min_length=1, max_length=64)]] = Field(
        default_factory=list, max_length=10
    )


class SelectBranchMessage(ClientMessageBase):
    """Show the branch that runs through the message with this seq."""

    type: Literal["select_branch"]
    seq: int = Field(ge=0)


class ApprovalMessage(ClientMessageBase):
    type: Literal["approval"]
    id: str = Field(min_length=1, max_length=128)
    approved: bool
    remember_session: bool = False
    edited_content: str | None = Field(default=None, max_length=2 * 1024 * 1024)


class ArtifactUpdateMessage(ClientMessageBase):
    type: Literal["artifact_update"]
    artifact_id: str = Field(min_length=1, max_length=128)
    content: str = Field(max_length=5 * 1024 * 1024)


class TerminalInputMessage(ClientMessageBase):
    type: Literal["terminal_input"]
    data: str = Field(max_length=64 * 1024)


class CancelMessage(ClientMessageBase):
    type: Literal["stop", "cancel"]


ClientMessage: TypeAlias = (
    PromptMessage
    | SelectBranchMessage
    | ApprovalMessage
    | ArtifactUpdateMessage
    | TerminalInputMessage
    | CancelMessage
)

CLIENT_MESSAGE_ADAPTER: TypeAdapter[ClientMessage] = TypeAdapter(
    Annotated[
        ClientMessage,
        Field(discriminator="type"),
    ]
)


def parse_client_message(value: object) -> ClientMessage:
    """Parse one strict discriminated client frame or raise ValidationError."""

    return CLIENT_MESSAGE_ADAPTER.validate_python(value, strict=True)
