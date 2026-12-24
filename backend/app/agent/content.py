"""Typed model inputs; file resolution belongs to the attachment service.

Keep binary inputs separate from display text. Paths identify unresolved local
assets and must be resolved under backend-owned permissions before inference;
provider serializers never read files or forward local paths.
"""

from __future__ import annotations

import base64
import binascii
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, TypeAdapter, model_validator


class TextPart(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True, hide_input_in_errors=True)
    type: Literal["text"] = "text"
    text: str


class _BinaryPart(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True, hide_input_in_errors=True)
    # The attachment service applies tighter per-type/page/model limits in 4.4.
    data: str | None = Field(default=None, max_length=28_000_000, repr=False)
    path: str | None = Field(default=None, min_length=1, max_length=32_768, repr=False)

    @model_validator(mode="after")
    def validate_source(self) -> _BinaryPart:
        if (self.data is None) == (self.path is None):
            raise ValueError("Supply exactly one binary data or unresolved path source")
        if self.data is not None:
            try:
                if not self.data or not base64.b64decode(self.data, validate=True):
                    raise ValueError("Binary data must be nonempty base64")
            except (ValueError, binascii.Error) as exc:
                raise ValueError("Binary data must be nonempty base64") from exc
        return self


class ImagePart(_BinaryPart):
    type: Literal["image"] = "image"
    media_type: Literal["image/png", "image/jpeg", "image/webp", "image/gif"] = (
        "image/png"
    )
    detail: Literal["auto", "low", "high"] = "auto"


class DocumentPart(_BinaryPart):
    type: Literal["document"] = "document"
    media_type: Literal["application/pdf"] = "application/pdf"
    filename: str = Field(default="document.pdf", min_length=1, max_length=255)


ContentPart = Annotated[
    TextPart | ImagePart | DocumentPart, Field(discriminator="type")
]
MessageContent = str | list[ContentPart] | None
_parts_adapter = TypeAdapter(list[ContentPart])

#: What a model that cannot see images reads where a tool's screenshot was.
TOOL_IMAGE_NOTE = "[A screenshot was taken here; this model cannot see images.]"

#: What a model that runs elsewhere reads there until the user agrees to send
#: them (Settings \u2192 Apps, ``apps.cloud_screenshots``).
TOOL_IMAGE_NOT_SENT = (
    "[A screenshot was taken here but not sent: this model does not run on the "
    "user's device, and sending screenshots to a cloud model is off. Work from the "
    "text above. If the picture is needed, tell the user they can allow it in "
    "Settings \u2192 Apps.]"
)


def content_text(content: MessageContent) -> str:
    """Display/summary projection, excluding binary bytes and local paths."""
    if isinstance(content, str):
        return content
    return "\n".join(part.text for part in content or [] if isinstance(part, TextPart))


def parts_json(content: list[ContentPart]) -> str:
    return _parts_adapter.dump_json(content).decode("utf-8")


def parts_from_json(content: str) -> list[ContentPart]:
    return _parts_adapter.validate_json(content)
