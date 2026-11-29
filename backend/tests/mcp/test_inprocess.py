"""Servers that run inside Flow, the built-in connectors (mcp/inprocess.py)."""

from __future__ import annotations

import asyncio
from typing import Any

import pytest

from app.mcp.inprocess import (
    InProcessConnection,
    InProcessServer,
    text_result,
    tool,
)
from app.mcp.protocol import CallResult, McpClosed, McpError, McpTimeout, ToolHints
from tests.mcp.helpers import guarded


@tool(
    "search",
    "Search the mail.",
    {"query": {"type": "string"}},
    required=["query"],
    title="Search mail",
)
async def search(arguments: dict[str, Any]) -> CallResult:
    return text_result(f"found {arguments['query']}")


@tool("send", "Send a message.", {"to": {"type": "string"}}, read_only=False)
async def send(arguments: dict[str, Any]) -> CallResult:
    return text_result("sent")


@tool("wipe", "Delete it all.", {}, read_only=False, destructive=True)
async def wipe(arguments: dict[str, Any]) -> CallResult:
    return text_result("nope", is_error=True)


def _server(*extra: Any) -> InProcessServer:
    return InProcessServer(
        name="mail",
        instructions="Mail for the user.",
        tools=[search, send, wipe, *extra],
    )


def test_the_decorator_declares_a_closed_schema_and_hints() -> None:
    assert search.tool.name == "search"
    assert search.tool.title == "Search mail"
    assert search.tool.description == "Search the mail."
    assert search.tool.input_schema == {
        "type": "object",
        "properties": {"query": {"type": "string"}},
        "required": ["query"],
        "additionalProperties": False,
    }
    # Read-only by default, and so idempotent.
    assert search.tool.hints == ToolHints(
        read_only=True, destructive=False, idempotent=True, open_world=True
    )
    assert send.tool.hints == ToolHints(
        read_only=False, destructive=False, idempotent=False, open_world=True
    )
    assert wipe.tool.hints.destructive is True
    assert send.tool.input_schema["required"] == []


def test_text_result() -> None:
    assert text_result("hi").text == "hi"
    assert text_result("hi").is_error is False
    assert text_result("bad", is_error=True).is_error is True


def test_find_names_a_tool() -> None:
    server = _server()

    assert server.find("send") is send
    assert server.find("nothing") is None


@guarded()
async def test_a_connection_opens_lists_and_calls() -> None:
    connection = InProcessConnection(_server())
    assert not connection.alive

    await connection.open()

    assert connection.alive
    assert connection.instructions == "Mail for the user."
    assert [item.name for item in await connection.list_tools()] == [
        "search",
        "send",
        "wipe",
    ]
    assert (await connection.call_tool("search", {"query": "rent"})).text == (
        "found rent"
    )
    assert (await connection.call_tool("wipe", {})).is_error is True
    await connection.close()
    assert not connection.alive


@guarded()
async def test_calls_before_open_or_to_no_tool_are_errors() -> None:
    connection = InProcessConnection(_server())

    with pytest.raises(McpClosed):
        await connection.call_tool("search", {"query": "x"})
    await connection.open()
    with pytest.raises(McpError, match="has no tool"):
        await connection.call_tool("nothing", {})


@guarded()
async def test_a_slow_handler_times_out_and_is_cancelled() -> None:
    cancelled = asyncio.Event()

    @tool("slow", "Takes its time.", {})
    async def slow(arguments: dict[str, Any]) -> CallResult:
        try:
            await asyncio.sleep(30)
        except asyncio.CancelledError:
            cancelled.set()
            raise
        return text_result("done")

    connection = InProcessConnection(_server(slow))
    await connection.open()

    with pytest.raises(McpTimeout, match=r"did not finish in 0\.05 s"):
        await connection.call_tool("slow", {}, timeout_s=0.05)

    await asyncio.wait_for(cancelled.wait(), 1)
    assert connection.alive
    assert connection._calls == set()


@guarded()
async def test_kill_cancels_calls_in_flight_and_fails_them() -> None:
    running = asyncio.Event()
    cancelled = asyncio.Event()

    @tool("slow", "Takes its time.", {})
    async def slow(arguments: dict[str, Any]) -> CallResult:
        running.set()
        try:
            await asyncio.sleep(30)
        except asyncio.CancelledError:
            cancelled.set()
            raise
        return text_result("done")

    connection = InProcessConnection(_server(slow))
    await connection.open()
    call = asyncio.create_task(connection.call_tool("slow", {}))
    await asyncio.wait_for(running.wait(), 1)

    connection.kill()

    # The caller was not cancelled: its call failed, as a session's would.
    with pytest.raises(McpClosed, match="stopped"):
        await asyncio.wait_for(call, 1)
    assert cancelled.is_set()
    assert not connection.alive
    with pytest.raises(McpClosed):
        await connection.call_tool("search", {"query": "x"})


@guarded()
async def test_a_caller_that_is_cancelled_stays_cancelled() -> None:
    running = asyncio.Event()

    @tool("slow", "Takes its time.", {})
    async def slow(arguments: dict[str, Any]) -> CallResult:
        running.set()
        await asyncio.sleep(30)
        return text_result("done")

    connection = InProcessConnection(_server(slow))
    await connection.open()
    call = asyncio.create_task(connection.call_tool("slow", {}))
    await asyncio.wait_for(running.wait(), 1)

    call.cancel()

    with pytest.raises(asyncio.CancelledError):
        await call
    assert connection.alive

    # The stop key does both at once: the run stays cancelled.
    running.clear()
    second = asyncio.create_task(connection.call_tool("slow", {}))
    await asyncio.wait_for(running.wait(), 1)
    connection.kill()
    second.cancel()
    with pytest.raises(asyncio.CancelledError):
        await second


@guarded()
async def test_a_handler_that_raises_reaches_the_caller() -> None:
    @tool("broken", "Raises.", {})
    async def broken(arguments: dict[str, Any]) -> CallResult:
        raise McpError("the mailbox is gone")

    connection = InProcessConnection(_server(broken))
    await connection.open()

    with pytest.raises(McpError, match="the mailbox is gone"):
        await connection.call_tool("broken", {})
    assert connection._calls == set()
