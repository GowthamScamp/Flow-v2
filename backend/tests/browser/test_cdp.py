"""The minimal DevTools client: commands, sessions, events, limits, closing."""

from __future__ import annotations

import asyncio
import json
from collections.abc import AsyncIterator
from typing import Any

import pytest
import pytest_asyncio

from app.browser.cdp import CdpClient
from app.browser.errors import (
    BrowserClosedError,
    BrowserStoppedError,
    CdpError,
    CdpTimeoutError,
)

from .fake_cdp import NO_REPLY, FakeCdp, Fault


@pytest_asyncio.fixture
async def fake() -> AsyncIterator[FakeCdp]:
    server = FakeCdp()
    yield server
    await server.stop()


async def _client(fake: FakeCdp, **options: Any) -> CdpClient:
    return await CdpClient.connect(await fake.start(), **options)


@pytest.mark.asyncio
async def test_a_command_gets_its_own_answer(fake: FakeCdp) -> None:
    async def slow(params: dict[str, Any], session: str | None) -> dict[str, Any]:
        await asyncio.sleep(0.05)
        return {"which": "slow"}

    fake.handlers["Slow.call"] = slow
    fake.handlers["Fast.call"] = lambda params, session: {"which": params["n"]}
    client = await _client(fake)
    try:
        slow_answer, fast_answer = await asyncio.gather(
            client.send("Slow.call"), client.send("Fast.call", {"n": 7})
        )
    finally:
        await client.close()

    assert slow_answer == {"which": "slow"} and fast_answer == {"which": 7}
    ids = [call.method for call in fake.calls]
    assert sorted(ids) == ["Fast.call", "Slow.call"]


@pytest.mark.asyncio
async def test_a_session_command_carries_its_session(fake: FakeCdp) -> None:
    fake.handlers["Target.attachToTarget"] = lambda p, s: {"sessionId": "S1"}
    fake.handlers["Page.enable"] = lambda p, s: {}
    client = await _client(fake)
    try:
        attached = await client.send(
            "Target.attachToTarget", {"targetId": "T1", "flatten": True}
        )
        await client.send("Page.enable", session_id=attached["sessionId"])
    finally:
        await client.close()

    assert fake.calls[0].params == {"targetId": "T1", "flatten": True}
    assert fake.calls[1].session_id == "S1" and fake.calls[0].session_id is None


@pytest.mark.asyncio
async def test_an_error_answer_raises_with_the_protocols_code(fake: FakeCdp) -> None:
    def refuse(params: dict[str, Any], session: str | None) -> dict[str, Any]:
        raise Fault("No node with given id found", code=-32000)

    fake.handlers["DOM.resolveNode"] = refuse
    client = await _client(fake)
    try:
        with pytest.raises(CdpError) as caught:
            await client.send("DOM.resolveNode", {"backendNodeId": 9})
        with pytest.raises(CdpError, match="wasn't found"):
            await client.send("Nope.method")
    finally:
        await client.close()

    assert caught.value.code == -32000
    assert caught.value.method == "DOM.resolveNode"
    assert "No node" in caught.value.message


@pytest.mark.asyncio
async def test_a_command_that_gets_no_answer_times_out(fake: FakeCdp) -> None:
    fake.handlers["Hang.forever"] = lambda p, s: NO_REPLY
    fake.handlers["Ping.ping"] = lambda p, s: {"pong": True}
    client = await _client(fake)
    try:
        with pytest.raises(CdpTimeoutError, match=r"Hang\.forever"):
            await client.send("Hang.forever", timeout_s=0.1)
        # The connection is still good afterwards.
        assert await client.send("Ping.ping") == {"pong": True}
    finally:
        await client.close()


@pytest.mark.asyncio
async def test_events_reach_their_subscribers_by_session(fake: FakeCdp) -> None:
    client = await _client(fake)
    seen: list[tuple[str, Any]] = []
    try:
        off = client.on(
            "Page.loadEventFired", lambda p: seen.append(("S1", p)), session_id="S1"
        )
        client.on("Target.targetCreated", lambda p: seen.append(("browser", p)))
        waited = client.expect(
            "Page.lifecycleEvent",
            session_id="S1",
            predicate=lambda p: p.get("name") == "load",
        )
        await fake.emit("Page.loadEventFired", {"timestamp": 1}, "S2")
        await fake.emit("Page.loadEventFired", {"timestamp": 2}, "S1")
        await fake.emit("Target.targetCreated", {"targetInfo": {"targetId": "T2"}})
        await fake.emit("Page.lifecycleEvent", {"name": "init"}, "S1")
        await fake.emit("Page.lifecycleEvent", {"name": "load"}, "S1")
        assert (await asyncio.wait_for(waited, 2)) == {"name": "load"}
        off()
        await fake.emit("Page.loadEventFired", {"timestamp": 3}, "S1")
        await asyncio.sleep(0.05)
    finally:
        await client.close()

    assert seen == [
        ("S1", {"timestamp": 2}),
        ("browser", {"targetInfo": {"targetId": "T2"}}),
    ]


@pytest.mark.asyncio
async def test_waiting_for_an_event_times_out(fake: FakeCdp) -> None:
    client = await _client(fake)
    try:
        with pytest.raises(CdpTimeoutError, match=r"Page\.loadEventFired"):
            await client.wait_for("Page.loadEventFired", timeout_s=0.05)
    finally:
        await client.close()


@pytest.mark.asyncio
async def test_interrupt_fails_what_is_in_flight_and_keeps_the_connection(
    fake: FakeCdp,
) -> None:
    fake.handlers["Hang.forever"] = lambda p, s: NO_REPLY
    fake.handlers["Ping.ping"] = lambda p, s: {"pong": True}
    client = await _client(fake)
    try:
        command = asyncio.create_task(client.send("Hang.forever"))
        event = asyncio.create_task(client.wait_for("Page.loadEventFired"))
        await asyncio.sleep(0.05)
        assert client.interrupt("Stopped by the user.") == 2
        with pytest.raises(BrowserStoppedError, match="Stopped by the user"):
            await command
        with pytest.raises(BrowserStoppedError):
            await event
        assert await client.send("Ping.ping") == {"pong": True}
    finally:
        await client.close()


@pytest.mark.asyncio
async def test_a_dropped_connection_fails_what_waits_and_what_comes(
    fake: FakeCdp,
) -> None:
    fake.handlers["Hang.forever"] = lambda p, s: NO_REPLY
    client = await _client(fake)
    command = asyncio.create_task(client.send("Hang.forever"))
    await asyncio.sleep(0.05)
    await fake.drop_connections()

    with pytest.raises(BrowserClosedError):
        await command
    assert client.closed
    with pytest.raises(BrowserClosedError):
        await client.send("Ping.ping")
    await client.close()


@pytest.mark.asyncio
async def test_a_message_over_the_size_limit_closes_the_connection(
    fake: FakeCdp,
) -> None:
    fake.handlers["Hang.forever"] = lambda p, s: NO_REPLY
    client = await _client(fake, max_size=4096)
    command = asyncio.create_task(client.send("Hang.forever"))
    await asyncio.sleep(0.05)
    await fake.send_raw(
        json.dumps({"method": "Big.event", "params": {"x": "y" * 10_000}})
    )

    with pytest.raises(BrowserClosedError):
        await asyncio.wait_for(command, 5)
    await client.close()


@pytest.mark.asyncio
async def test_messages_that_make_no_sense_are_passed_over(fake: FakeCdp) -> None:
    fake.handlers["Ping.ping"] = lambda p, s: {"pong": True}
    client = await _client(fake)
    try:
        for raw in ("not json", "[1, 2]", '{"id": 999, "result": {}}', '{"method": 5}'):
            await fake.send_raw(raw)
        assert await client.send("Ping.ping", timeout_s=2) == {"pong": True}
    finally:
        await client.close()


@pytest.mark.asyncio
async def test_close_is_clean_and_idempotent(fake: FakeCdp) -> None:
    client = await _client(fake)
    await client.close()
    await client.close()

    assert client.closed
    with pytest.raises(BrowserClosedError):
        client.expect("Page.loadEventFired")


@pytest.mark.asyncio
async def test_nothing_listening_is_a_closed_error() -> None:
    with pytest.raises(BrowserClosedError, match="Could not connect"):
        await CdpClient.connect("ws://127.0.0.1:9/devtools/browser/x", open_timeout=2)
