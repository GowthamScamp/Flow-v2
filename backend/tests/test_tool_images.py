"""Images in tool results: screenshots from computer use and the browser.

A tool keeps an image as an attachment of the conversation and returns its id
(ToolResult.images). The tool's message holds the text and a reference to each
image; a conversation without images is stored and sent exactly as before.
On the wire the images move out of the tool message into one user message
after the round, since providers reject or ignore images in tool messages.
"""

from __future__ import annotations

import base64
import io
from dataclasses import replace
from pathlib import Path
from typing import Any, ClassVar

import pytest
from PIL import Image

from app import attachments as attachments_module
from app.agent.content import TOOL_IMAGE_NOTE, ImagePart, TextPart
from app.agent.events import AgentEvent, ChatMessage, ToolCall, ToolResultEvent
from app.agent.loop import AgentLoop
from app.attachments import AttachmentError, AttachmentService
from app.harness.core import (
    ATTACHMENT_REFERENCE,
    TurnState,
    tool_content,
    with_images,
)
from app.harness.images import OMITTED, ImageWindow, newest_images
from app.llm.base import CompletionRequest
from app.llm.http_utils import to_openai_messages
from app.llm.mock_client import MockLLMClient, MockTurn
from app.llm.model_controls import tool_images_as_text
from app.media.screens import prepare_screenshot
from app.memory.db import SessionStore
from app.tools.base import Tool, ToolContext, ToolResult
from app.tools.registry import ToolRegistry


def _png(width: int = 4, height: int = 4, mode: str = "RGB") -> bytes:
    out = io.BytesIO()
    Image.new(mode, (width, height), (10, 20, 30, 128)[: len(mode)]).save(
        out, format="PNG"
    )
    return out.getvalue()


async def _allowed() -> bool:
    return True


def _shot(name: str, text: str, *data: str) -> ChatMessage:
    return ChatMessage(
        role="tool",
        content=[
            TextPart(text=text),
            *(ImagePart(data=item, media_type="image/png") for item in data),
        ],
        tool_call_id=f"c-{name}",
        name=name,
    )


def _call(call_id: str, name: str) -> ChatMessage:
    return ChatMessage(
        role="assistant",
        content=None,
        tool_calls=[ToolCall(id=call_id, name=name, arguments="{}")],
    )


# ---- the tool message --------------------------------------------------------


def test_without_images_a_tool_message_is_its_text_as_before() -> None:
    assert tool_content("done", ()) == "done"
    assert with_images(None, ()) is None
    assert with_images({"a": 1}, ()) == {"a": 1}


def test_with_images_the_text_comes_first_then_a_reference_each() -> None:
    content = tool_content("Notepad is open.", ("a1", "b2"))

    assert content == [
        TextPart(text="Notepad is open."),
        ImagePart(path="attachment:a1"),
        ImagePart(path="attachment:b2"),
    ]
    assert with_images({"window": 3}, ("a1",)) == {
        "window": 3,
        "images": [{"attachment_id": "a1"}],
    }


def test_the_core_spells_the_reference_as_the_attachments_do() -> None:
    assert ATTACHMENT_REFERENCE == attachments_module.REFERENCE_PREFIX


class _Screenshot(Tool):
    name = "look"
    description = "Look at the screen."
    parameters: ClassVar[dict[str, object]] = {"type": "object", "properties": {}}

    async def execute(self, args: dict[str, Any], ctx: ToolContext) -> ToolResult:
        return replace(ToolResult.success("A window."), images=("img1",))


@pytest.mark.asyncio
async def test_a_tools_images_are_kept_in_its_message_and_shown_to_the_window() -> None:
    registry = ToolRegistry(ToolContext())
    registry.register(_Screenshot())
    loop = AgentLoop(
        MockLLMClient(
            [
                MockTurn(tool_calls=[ToolCall(id="1", name="look", arguments="{}")]),
                MockTurn(text="I see a window."),
            ]
        ),
        registry,
        "You are helpful.",
    )

    events: list[AgentEvent] = [event async for event in loop.run_turn("look")]

    [tool] = [message for message in loop.history if message.role == "tool"]
    assert isinstance(tool.content, list)
    assert tool.content[0] == TextPart(text="A window.")
    assert tool.content[1] == ImagePart(path="attachment:img1")
    [result] = [event for event in events if isinstance(event, ToolResultEvent)]
    assert result.details == {"images": [{"attachment_id": "img1"}]}


# ---- on the wire -------------------------------------------------------------


def test_images_move_after_the_round_into_one_user_message() -> None:
    messages = [
        ChatMessage(role="user", content="look twice"),
        _call("c-look", "look"),
        _shot("look", "Left window.", "AAAA"),
        _shot("browser_look", "A page.", "BBBB"),
        ChatMessage(role="assistant", content="Two windows."),
    ]

    wire = to_openai_messages(messages)

    assert [item["role"] for item in wire] == [
        "user",
        "assistant",
        "tool",
        "tool",
        "user",
        "assistant",
    ]
    assert wire[2]["content"] == "Left window."
    assert wire[3]["content"] == "A page."
    assert wire[4]["content"] == [
        {"type": "text", "text": "Screenshot from look:"},
        {
            "type": "image_url",
            "image_url": {"url": "data:image/png;base64,AAAA", "detail": "auto"},
        },
        {"type": "text", "text": "Screenshot from browser_look:"},
        {
            "type": "image_url",
            "image_url": {"url": "data:image/png;base64,BBBB", "detail": "auto"},
        },
    ]


def test_ollama_gets_the_images_in_its_own_shape() -> None:
    wire = to_openai_messages(
        [_call("c-look", "look"), _shot("look", "Hi.", "AAAA")], ollama=True
    )

    assert wire[1] == {"role": "tool", "content": "Hi.", "tool_name": "look"}
    assert wire[2] == {
        "role": "user",
        "content": "Screenshot from look:",
        "images": ["AAAA"],
    }


def test_images_can_stay_in_the_tool_message_for_a_provider_that_takes_them() -> None:
    wire = to_openai_messages(
        [_call("c-look", "look"), _shot("look", "Hi.", "AAAA")], tool_images_inline=True
    )

    assert len(wire) == 2
    assert wire[1]["content"][1]["type"] == "image_url"


def test_a_tool_message_with_only_text_parts_moves_nothing() -> None:
    wire = to_openai_messages([_call("c-look", "look"), _shot("look", "Hi.")])

    assert [item["role"] for item in wire] == ["assistant", "tool"]
    assert wire[1]["content"] == "Hi."


# ---- a model that cannot see images ------------------------------------------


def test_a_text_only_model_reads_a_note_where_each_screenshot_was() -> None:
    messages = [_call("c-look", "look"), _shot("look", "Hi.", "AAAA")]
    user = ChatMessage(
        role="user", content=[ImagePart(data="CCCC", media_type="image/png")]
    )

    out = tool_images_as_text([*messages, user])

    assert out[1].content == [TextPart(text="Hi."), TextPart(text=TOOL_IMAGE_NOTE)]
    # The user's own image is theirs to be told about: it is left as it was.
    assert out[2] is user
    assert messages[1].content != out[1].content
    plain = [ChatMessage(role="user", content="hi")]
    assert tool_images_as_text(plain) is plain


# ---- the attachments ---------------------------------------------------------


@pytest.mark.asyncio
async def test_a_tools_image_is_kept_as_an_attachment_and_resolved_bare(
    tmp_path: Path,
) -> None:
    store = SessionStore(tmp_path / "code_chat.db")
    service = AttachmentService(store, tmp_path / "attachments")
    session = await store.create_session("chat", "Shots")
    keep = service.image_store(session)

    image_id = await keep(_png(), "image/png")
    row = await store.attachment(image_id)
    assert row is not None and row.kind == "image" and row.session_id == session

    tool = ChatMessage(
        role="tool", content=tool_content("Hi.", (image_id,)), tool_call_id="1"
    )
    [seen] = await service.resolver(vision=True, pdf=None, may_send_screens=_allowed)(
        [tool]
    )
    assert isinstance(seen.content, list)
    assert seen.content[0] == TextPart(text="Hi.")
    image = seen.content[1]
    assert isinstance(image, ImagePart) and image.data is not None
    assert base64.b64decode(image.data) == _png()
    # No "Attached file" label: the tool's own text says what it shows.
    assert len(seen.content) == 2

    [blind] = await service.resolver(vision=False, pdf=None, may_send_screens=_allowed)(
        [tool]
    )
    assert blind.content == [TextPart(text="Hi."), TextPart(text=TOOL_IMAGE_NOTE)]


@pytest.mark.asyncio
async def test_a_tool_cannot_keep_something_that_is_not_an_image(
    tmp_path: Path,
) -> None:
    store = SessionStore(tmp_path / "code_chat.db")
    service = AttachmentService(store, tmp_path / "attachments")
    session = await store.create_session("chat", "Shots")

    with pytest.raises(AttachmentError):
        await service.image_store(session)(b"plain text", "image/png")


# ---- only the newest screenshots ---------------------------------------------


def test_only_the_newest_screenshots_are_sent() -> None:
    first = _shot("look", "one", "QTE=")
    second = _shot("look", "two", "QjE=", "QjI=")
    user = ChatMessage(
        role="user", content=[ImagePart(data="VQ==", media_type="image/png")]
    )
    messages = [first, user, second]

    out = newest_images(messages, 2)

    assert out[0].content == [TextPart(text="one"), TextPart(text=OMITTED)]
    assert out[1] is user
    assert out[2] is second
    assert first.content != out[0].content
    assert newest_images(messages, 3) is messages


def test_the_window_works_on_the_request_alone() -> None:
    messages = [_shot("look", "one", "QTE="), _shot("look", "two", "QjE=")]
    request = CompletionRequest(messages=messages)
    window = ImageWindow.for_model(small=True)

    trimmed = window.prepare_request(TurnState(limit=5), request)

    assert trimmed.messages[0].content == [TextPart(text="one"), TextPart(text=OMITTED)]
    assert request.messages is messages
    assert ImageWindow.for_window(128_000).keep == 3
    with pytest.raises(ValueError):
        ImageWindow(-1)


# ---- screenshots made small ---------------------------------------------------


def test_a_large_screenshot_becomes_a_1280_pixel_jpeg() -> None:
    data, width, height = prepare_screenshot(_png(2560, 1440))

    assert (width, height) == (1280, 720)
    with Image.open(io.BytesIO(data)) as image:
        assert image.format == "JPEG" and image.size == (1280, 720)


def test_a_small_one_is_never_enlarged_and_transparency_goes_on_white() -> None:
    data, width, height = prepare_screenshot(_png(40, 20, "RGBA"))

    assert (width, height) == (40, 20)
    with Image.open(io.BytesIO(data)) as image:
        assert image.mode == "RGB"
        # Half see-through (10, 20, 30) over white; over black it would be dark.
        pixel = image.getpixel((20, 10))
        assert isinstance(pixel, tuple)
        assert all(
            abs(seen - wanted) <= 6
            for seen, wanted in zip(pixel, (132, 137, 142), strict=True)
        ), pixel


def test_bytes_that_are_not_an_image_are_refused() -> None:
    with pytest.raises(ValueError):
        prepare_screenshot(b"not an image")
    with pytest.raises(ValueError):
        prepare_screenshot(_png(), max_px=0)
    with pytest.raises(ValueError):
        prepare_screenshot(_png(), quality=100)
