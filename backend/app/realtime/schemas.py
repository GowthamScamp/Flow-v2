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


class ResearchOptions(ClientMessageBase):
    """One research run's depth and budgets; limits only tighten the preset."""

    preset: Literal["quick", "standard", "deep"] | None = None
    max_sources: int | None = Field(default=None, ge=1, le=200)
    max_minutes: float | None = Field(default=None, ge=1, le=120)
    max_cost_usd: float | None = Field(default=None, ge=0, le=50)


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
    #: Research mode only: the depth preset and budgets for this run.
    research: ResearchOptions | None = None


class ResearchControlMessage(ClientMessageBase):
    """Steer a running research run, approve its plan, or resume one."""

    type: Literal["research_control"]
    action: Literal["confirm_plan", "steer", "resume"]
    brief: str | None = Field(default=None, max_length=3_000)
    sub_questions: list[Annotated[str, Field(min_length=1, max_length=500)]] | None = (
        Field(default=None, max_length=12)
    )
    text: str | None = Field(default=None, max_length=1_000)
    run_id: str | None = Field(default=None, min_length=1, max_length=64)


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
    | ResearchControlMessage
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
