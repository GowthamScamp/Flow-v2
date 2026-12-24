"""The guard in conftest.py: nothing in this suite may leave the computer."""

from __future__ import annotations

import asyncio
import socket

import httpx
import pytest


@pytest.mark.parametrize("url", ["https://api.example.com/", "http://192.0.2.1/"])
async def test_a_request_to_another_computer_is_refused_and_remembered(
    url: str, tried_to_reach: list[str]
) -> None:
    async with httpx.AsyncClient(trust_env=False, timeout=5) as client:
        with pytest.raises(httpx.ConnectError):
            await client.get(url)
    assert tried_to_reach
    tried_to_reach.clear()


def test_a_plain_socket_is_refused_too(tried_to_reach: list[str]) -> None:
    with socket.socket() as sock, pytest.raises(OSError, match="no network"):
        sock.connect(("192.0.2.1", 80))
    tried_to_reach.clear()


async def test_the_owners_ollama_is_out_of_reach(tried_to_reach: list[str]) -> None:
    with pytest.raises(OSError, match="no network"):
        await asyncio.open_connection("127.0.0.1", 11434)
    tried_to_reach.clear()


async def test_this_computer_is_not(tried_to_reach: list[str]) -> None:
    server = await asyncio.start_server(lambda _r, w: w.close(), "127.0.0.1", 0)
    port = server.sockets[0].getsockname()[1]
    _, writer = await asyncio.open_connection("localhost", port)
    writer.close()
    server.close()
    assert tried_to_reach == []
