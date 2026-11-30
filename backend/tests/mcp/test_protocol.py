"""JSON-RPC messages and the MCP shapes Flow reads (mcp/protocol.py).

Everything a server sends is untrusted: these tests feed the readers what a
broken or hostile server might, and check each takes only what it needs.
"""

from __future__ import annotations

import json

import pytest

from app.mcp import protocol
from app.mcp.protocol import (
    INTERNAL_ERROR,
    MAX_DESCRIPTION_CHARS,
    MAX_TEXT_CHARS,
    CallResult,
    ImageContent,
    McpError,
    TextContent,
    ToolHints,
    decode,
    encode,
    error_of,
    error_response,
    notification,
    parse_call_result,
    parse_tool,
    request,
    response,
)

# ---- messages ------------------------------------------------------------------


def test_a_request_and_a_notification_are_json_rpc_2() -> None:
    assert request(3, "tools/list", {"cursor": "a"}) == {
        "jsonrpc": "2.0",
        "id": 3,
        "method": "tools/list",
        "params": {"cursor": "a"},
    }
    assert "params" not in request(1, "ping", None)
    assert notification("notifications/initialized") == {
        "jsonrpc": "2.0",
        "method": "notifications/initialized",
    }
    assert notification("x", {"a": 1})["params"] == {"a": 1}
    assert response(7, {}) == {"jsonrpc": "2.0", "id": 7, "result": {}}
    assert error_response(7, -32601, "no")["error"] == {
        "code": -32601,
        "message": "no",
    }


def test_encode_writes_one_line_of_utf8_json() -> None:
    line = encode({"jsonrpc": "2.0", "id": 1, "result": {"text": "naïve\nline"}})

    assert line.endswith(b"\n")
    assert line.count(b"\n") == 1  # the newline inside the text is escaped
    assert "naïve".encode() in line
    assert decode(line) == [
        {"jsonrpc": "2.0", "id": 1, "result": {"text": "naïve\nline"}}
    ]


def test_decode_reads_a_message_or_a_batch() -> None:
    one = {"jsonrpc": "2.0", "method": "ping", "id": 1}
    two = {"jsonrpc": "2.0", "method": "notifications/x"}

    assert decode(json.dumps(one)) == [one]
    assert decode(json.dumps([one, two]).encode()) == [one, two]
    assert decode("[]") == []


@pytest.mark.parametrize(
    "payload",
    [
        "not json",
        "{",
        '{"jsonrpc": "1.0", "id": 1}',
        '{"id": 1, "result": {}}',
        '"a string"',
        "42",
        '[{"jsonrpc": "2.0", "id": 1}, "junk"]',
        pytest.param("[" * 100_000, id="nested-too-deep"),
    ],
)
def test_decode_refuses_what_is_not_json_rpc(payload: str) -> None:
    with pytest.raises(McpError):
        decode(payload)


def test_decode_refuses_a_message_over_the_size_limit(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(protocol, "MAX_MESSAGE_BYTES", 64)
    small = json.dumps({"jsonrpc": "2.0", "id": 1, "result": {}})
    big = json.dumps({"jsonrpc": "2.0", "id": 1, "result": {"x": "y" * 100}})

    assert decode(small)
    with pytest.raises(McpError, match="larger than 16 MB"):
        decode(big)


def test_error_of_reads_a_response_error() -> None:
    assert error_of({"jsonrpc": "2.0", "id": 1, "result": {}}) is None

    error = error_of({"error": {"code": -32602, "message": "bad params"}})
    assert isinstance(error, McpError)
    assert str(error) == "bad params" and error.code == -32602

    long = error_of({"error": {"code": 1, "message": "x" * 2_000}})
    assert long is not None and len(str(long)) == 500


@pytest.mark.parametrize(
    ("error", "message", "code"),
    [
        ("boom", "The server sent a malformed error.", INTERNAL_ERROR),
        ([1, 2], "The server sent a malformed error.", INTERNAL_ERROR),
        ({}, "The server reported an error.", INTERNAL_ERROR),
        ({"code": "7", "message": ""}, "The server reported an error.", INTERNAL_ERROR),
        ({"code": 5, "message": 12}, "12", 5),
    ],
)
def test_error_of_survives_a_malformed_error(
    error: object, message: str, code: int
) -> None:
    found = error_of({"error": error})

    assert found is not None
    assert str(found) == message
    assert found.code == code


# ---- tools ---------------------------------------------------------------------


def test_parse_tool_reads_a_full_entry() -> None:
    tool = parse_tool(
        {
            "name": "  search_mail ",
            "title": "Search mail",
            "description": "Find messages.",
            "inputSchema": {
                "type": "object",
                "properties": {"q": {"type": "string"}},
                "required": ["q"],
            },
            "annotations": {
                "readOnlyHint": True,
                "destructiveHint": False,
                "idempotentHint": True,
                "openWorldHint": False,
            },
        }
    )

    assert tool is not None
    assert tool.name == "search_mail"
    assert tool.title == "Search mail"
    assert tool.description == "Find messages."
    assert tool.input_schema["required"] == ["q"]
    assert tool.hints == ToolHints(
        read_only=True, destructive=False, idempotent=True, open_world=False
    )


@pytest.mark.parametrize(
    "value",
    [
        None,
        "search",
        ["name"],
        {},
        {"name": ""},
        {"name": "   "},
        {"name": 12},
        {"name": "x" * 129},
    ],
)
def test_parse_tool_skips_an_unusable_entry(value: object) -> None:
    assert parse_tool(value) is None


def test_a_name_of_128_characters_is_kept() -> None:
    tool = parse_tool({"name": "x" * 128})

    assert tool is not None and len(tool.name) == 128


@pytest.mark.parametrize(
    "schema",
    [
        None,
        "object",
        [],
        {"type": "array", "items": {}},
        {"type": "string"},
    ],
)
def test_a_missing_or_odd_schema_falls_back_to_an_empty_object(
    schema: object,
) -> None:
    tool = parse_tool({"name": "t", "inputSchema": schema})

    assert tool is not None
    assert tool.input_schema == {"type": "object", "properties": {}}


def test_a_schema_without_a_type_is_taken_as_an_object() -> None:
    schema = {"properties": {"a": {"type": "string"}}}
    tool = parse_tool({"name": "t", "inputSchema": schema})

    assert tool is not None and tool.input_schema == schema


def test_hints_default_to_the_careful_side() -> None:
    bare = parse_tool({"name": "t"})
    odd = parse_tool(
        {
            "name": "t",
            "annotations": {
                "readOnlyHint": "yes",
                "destructiveHint": 0,
                "idempotentHint": None,
                "openWorldHint": "no",
            },
        }
    )

    careful = ToolHints(
        read_only=False, destructive=True, idempotent=False, open_world=True
    )
    assert bare is not None and bare.hints == careful
    # Hints that are not booleans are ignored, not guessed at.
    assert odd is not None and odd.hints == careful


def test_the_title_falls_back_to_the_annotations_title() -> None:
    from_annotations = parse_tool({"name": "t", "annotations": {"title": "Nice"}})
    own_wins = parse_tool(
        {"name": "t", "title": "Own", "annotations": {"title": "Nice"}}
    )
    not_text = parse_tool({"name": "t", "title": 5, "annotations": []})

    assert from_annotations is not None and from_annotations.title == "Nice"
    assert own_wins is not None and own_wins.title == "Own"
    assert not_text is not None and not_text.title == ""


def test_a_long_description_and_title_are_cut() -> None:
    tool = parse_tool({"name": "t", "description": "d" * 10_000, "title": "t" * 1_000})

    assert tool is not None
    assert len(tool.description) == MAX_DESCRIPTION_CHARS
    assert len(tool.title) == 200


def test_a_description_that_is_not_text_is_dropped() -> None:
    tool = parse_tool({"name": "t", "description": {"evil": True}})

    assert tool is not None and tool.description == ""


# ---- tool results --------------------------------------------------------------


def test_a_text_result() -> None:
    result = parse_call_result(
        {"content": [{"type": "text", "text": "one"}, {"type": "text", "text": "two"}]}
    )

    assert result == CallResult(content=(TextContent("one"), TextContent("two")))
    assert result.text == "one\ntwo"
    assert result.images == ()
    assert result.is_error is False


def test_a_long_text_part_is_cut() -> None:
    result = parse_call_result(
        {"content": [{"type": "text", "text": "x" * (MAX_TEXT_CHARS + 50)}]}
    )

    assert len(result.text) == MAX_TEXT_CHARS


def test_an_image_part_is_kept_when_its_type_is_one_flow_reads() -> None:
    result = parse_call_result(
        {
            "content": [
                {"type": "image", "data": "iVBORw0K", "mimeType": "image/png"},
                {"type": "image", "data": "PHN2Zz4=", "mimeType": "image/svg+xml"},
                {"type": "image", "data": 12, "mimeType": "image/png"},
            ]
        }
    )

    assert result.images == (ImageContent("iVBORw0K", "image/png"),)
    # The others are named, not passed on or dropped silently.
    assert result.text.count("[A image part Flow does not read.]") == 2


def test_an_embedded_resource_is_read_as_text() -> None:
    result = parse_call_result(
        {
            "content": [
                {
                    "type": "resource",
                    "resource": {"uri": "file:///a.txt", "text": "hello"},
                },
                {
                    "type": "resource",
                    "resource": {"uri": "file:///b.bin", "blob": "AAAA"},
                },
                {"type": "resource", "resource": "not an object"},
            ]
        }
    )

    texts = [part.text for part in result.content if isinstance(part, TextContent)]
    assert texts[0] == "[file:///a.txt]\nhello"
    assert texts[1] == "[A resource: file:///b.bin]"
    assert texts[2] == "[A resource part Flow does not read.]"


def test_a_resource_link_is_named_with_its_uri() -> None:
    result = parse_call_result(
        {"content": [{"type": "resource_link", "uri": "https://x/" + "a" * 900}]}
    )

    assert result.text.startswith("[A link: https://x/")
    assert len(result.text) <= len("[A link: ]") + 500


def test_unknown_and_malformed_parts() -> None:
    result = parse_call_result(
        {
            "content": [
                "a string",
                {"type": "audio", "data": "AAAA"},
                {"type": "text", "text": 5},
                {"type": "x" * 100},
                {"no": "type"},
            ]
        }
    )

    texts = [part.text for part in result.content if isinstance(part, TextContent)]
    assert texts == [
        "[A audio part Flow does not read.]",
        "[A text part Flow does not read.]",
        f"[A {'x' * 40} part Flow does not read.]",
        "[A None part Flow does not read.]",
    ]


def test_is_error_must_be_exactly_true() -> None:
    assert parse_call_result({"content": [], "isError": True}).is_error is True
    assert parse_call_result({"content": [], "isError": "true"}).is_error is False
    assert parse_call_result({"content": [], "isError": 1}).is_error is False


def test_structured_content_is_the_text_only_when_there_is_no_text() -> None:
    only = parse_call_result({"structuredContent": {"n": 1, "name": "é"}})
    both = parse_call_result(
        {
            "content": [{"type": "text", "text": "plain"}],
            "structuredContent": {"n": 1},
        }
    )
    not_object = parse_call_result({"structuredContent": [1, 2]})

    assert only.structured == {"n": 1, "name": "é"}
    assert json.loads(only.text) == {"n": 1, "name": "é"}
    assert both.text == "plain"
    assert both.structured == {"n": 1}
    assert not_object.structured is None and not_object.text == ""


def test_content_that_is_not_a_list_is_empty() -> None:
    assert parse_call_result({"content": "hello"}).content == ()
    assert parse_call_result({}).text == ""


@pytest.mark.parametrize("value", [None, [], "result", 3])
def test_a_result_that_is_not_an_object_is_an_error(value: object) -> None:
    with pytest.raises(McpError):
        parse_call_result(value)
