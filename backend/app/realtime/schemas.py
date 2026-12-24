"""Validated client-to-server WebSocket messages.

Transport validation lives outside the connection implementation so protocol
versions can share one strict input contract and tests can exercise malformed
messages without constructing an agent runtime.
"""

from __future__ import annotations

from typing import Annotated, Literal, TypeAlias

from pydantic import AfterValidator, BaseModel, ConfigDict, Field, TypeAdapter

from ..research.sources import MAX_DOMAINS, normalize_domain
from ..text_safety import well_formed_json

#: The longest direction a research run takes while it works.
MAX_STEER_CHARS = 1_000


class ClientMessageBase(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)


def _site(value: str) -> str:
    # Refused rather than dropped: an "only these sites" list whose entries
    # all vanished would let the run read the whole web.
    domain = normalize_domain(value)
    if domain is None:
        raise ValueError(f"{value!r} is not a site name such as example.com")
    return domain


Site = Annotated[str, Field(min_length=1, max_length=253), AfterValidator(_site)]
SourceUrl = Annotated[
    str, Field(min_length=8, max_length=2_048, pattern=r"^[Hh][Tt][Tt][Pp][Ss]?://\S+$")
]


class ResearchOptions(ClientMessageBase):
    """One research run's depth, budgets, report style and source rules;
    limits only tighten the preset."""

    #: "quick" is accepted from older clients and runs as Standard.
    preset: Literal["quick", "standard", "deep"] | None = None
    max_sources: int | None = Field(default=None, ge=1, le=200)
    max_minutes: float | None = Field(default=None, ge=1, le=120)
    max_cost_usd: float | None = Field(default=None, ge=0, le=50)
    #: The output format; "brief" is accepted from older clients as "chat".
    style: (
        Literal["chat", "detailed", "brief", "comparison", "literature", "fact_check"]
        | None
    ) = None
    #: Only material from this recent a period.
    recency: Literal["day", "week", "month", "year"] | None = None
    only_domains: list[Site] = Field(default_factory=list, max_length=MAX_DOMAINS)
    prefer_domains: list[Site] = Field(default_factory=list, max_length=MAX_DOMAINS)
    exclude_domains: list[Site] = Field(default_factory=list, max_length=MAX_DOMAINS)
    #: Pages to read first, with any links in the question.
    source_urls: list[SourceUrl] = Field(default_factory=list, max_length=10)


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
    #: The Think toggle as it stood when this prompt was sent, for a model that
    #: can switch its thinking (ADR-036). It travels with the prompt so that
    #: changing it never reconnects the conversation (B-121).
    thinking: bool | None = None
    #: Web search for this turn, as chosen in the chat box (ADR-057): off,
    #: ask before each search (each round in Research), or auto. None keeps
    #: what the conversation started with.
    web_search: Literal["off", "ask", "auto"] | None = None


class ResearchControlMessage(ClientMessageBase):
    """Steer a running research run, approve its plan, or resume one."""

    type: Literal["research_control"]
    action: Literal["confirm_plan", "steer", "resume", "write_now"]
    brief: str | None = Field(default=None, max_length=3_000)
    sub_questions: list[Annotated[str, Field(min_length=1, max_length=500)]] | None = (
        Field(default=None, max_length=12)
    )
    text: str | None = Field(default=None, max_length=MAX_STEER_CHARS)
    run_id: str | None = Field(default=None, min_length=1, max_length=64)
    #: confirm_plan: the pages to read first, as edited (omitted: unchanged).
    source_urls: list[SourceUrl] | None = Field(default=None, max_length=10)


class SelectBranchMessage(ClientMessageBase):
    """Show the branch that runs through the message with this seq."""

    type: Literal["select_branch"]
    seq: int = Field(ge=0)


class RewindMessage(ClientMessageBase):
    """Go back to the prompt with this seq: its files, its messages, or both."""

    type: Literal["rewind"]
    seq: int = Field(ge=0)
    restore_code: bool
    restore_conversation: bool


class CompactMessage(ClientMessageBase):
    """Shorten older context at the next request."""

    type: Literal["compact"]


class ApprovalMessage(ClientMessageBase):
    type: Literal["approval"]
    id: str = Field(min_length=1, max_length=128)
    approved: bool
    remember_session: bool = False
    edited_content: str | None = Field(default=None, max_length=2 * 1024 * 1024)
    #: Also allow the prefix the server offered, in this workspace, from now on.
    always_allow: bool = False
    #: Rejecting: what the agent should do instead.
    message: str | None = Field(default=None, max_length=2_000)
    #: Which of the request's offers the user chose (3.0): an app grant
    #: ("look_task", "act_always", ...) or a folder grant ("read_task",
    #: "edit_always", ...). A tool honours it only if it offered it.
    grant: str | None = Field(
        default=None, max_length=32, pattern=r"^(look|act|read|edit)_(task|always)$"
    )
    #: The user does this step themselves ("Take over").
    take_over: bool = False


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
    | RewindMessage
    | CompactMessage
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

    # Text pasted with half an emoji in it is still the user's message.
    return CLIENT_MESSAGE_ADAPTER.validate_python(well_formed_json(value), strict=True)
