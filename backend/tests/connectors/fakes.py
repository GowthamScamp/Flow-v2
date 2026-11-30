"""Fakes for the connector tests: a secret keeper, a recording HTTP service,
and a connector signed in with kept tokens. No real network."""

from __future__ import annotations

import contextlib
import json
from collections.abc import AsyncIterator, Callable, Mapping
from dataclasses import dataclass, field
from typing import Any
from urllib.parse import parse_qs

import httpx

from app.connectors import connector_auth, connector_server
from app.connectors.oauth import ConnectorAuth, StoredTokens, TokenVault
from app.mcp.inprocess import InProcessServer
from app.mcp.protocol import CallResult

TOKEN = "access-token-0123456789"
NEW_TOKEN = "access-token-refreshed-9876543210"
REFRESH = "refresh-token-0123456789"
CLIENT_ID = "client-id-for-tests"
NOW = 1_000_000.0

Reply = httpx.Response | Callable[[httpx.Request], httpx.Response]


class Keeper:
    """A SecretKeeper in a dict, keeping any reference it is given."""

    def __init__(self) -> None:
        self.values: dict[str, str] = {}

    def put(self, value: str, *, reference: str | None = None) -> str:
        ref = reference or f"keyring:{len(self.values)}"
        self.values[ref] = value
        return ref

    def get(self, reference: str) -> str | None:
        return self.values.get(reference)

    def delete(self, reference: str) -> None:
        self.values.pop(reference, None)


class Service:
    """An HTTP service answering from a list of replies, recording requests."""

    def __init__(self, *replies: Reply) -> None:
        self.replies = list(replies)
        self.requests: list[httpx.Request] = []

    def __call__(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(request)
        if not self.replies:
            raise AssertionError(f"Unexpected request: {request.method} {request.url}")
        reply = self.replies.pop(0)
        return reply(request) if callable(reply) else reply

    def client(self) -> httpx.AsyncClient:
        return httpx.AsyncClient(transport=httpx.MockTransport(self))


def reply(
    body: object = None, status: int = 200, headers: Mapping[str, str] | None = None
) -> httpx.Response:
    if body is None:
        return httpx.Response(status, headers=headers)
    return httpx.Response(status, json=body, headers=headers)


def form(request: httpx.Request) -> dict[str, str]:
    parsed = parse_qs(request.content.decode())
    return {key: values[0] for key, values in parsed.items()}


def sent_json(request: httpx.Request) -> Any:
    return json.loads(request.content)


def tokens(**changes: Any) -> StoredTokens:
    values: dict[str, Any] = {
        "access_token": TOKEN,
        "refresh_token": REFRESH,
        "expires_at": NOW + 3_600,
        "client_id": CLIENT_ID,
        "scope": "",
    }
    values.update(changes)
    return StoredTokens(**values)


@dataclass
class Rig:
    server: InProcessServer
    auth: ConnectorAuth
    keeper: Keeper
    service: Service
    vault: TokenVault
    slept: list[float] = field(default_factory=list)

    async def call(self, name: str, **args: Any) -> CallResult:
        found = self.server.find(name)
        assert found is not None, name
        return await found.handler(args)

    @property
    def requests(self) -> list[httpx.Request]:
        return self.service.requests


@contextlib.asynccontextmanager
async def rig(
    connector_id: str,
    *replies: Reply,
    kept: StoredTokens | None = None,
    signed_in: bool = True,
    client_id: str | None = CLIENT_ID,
    environ: Mapping[str, str] | None = None,
) -> AsyncIterator[Rig]:
    """A connector's server, signed in unless told not to, its HTTP calls
    answered by ``replies`` in order (token requests included)."""

    keeper = Keeper()
    service = Service(*replies)
    vault = TokenVault(keeper, f"flow.connector.{connector_id}")
    if signed_in:
        vault.save(kept or tokens())
    slept: list[float] = []

    async def sleep(seconds: float) -> None:
        slept.append(seconds)

    async with service.client() as client:
        auth = connector_auth(
            connector_id,
            keeper,
            client_id=client_id,
            environ=environ if environ is not None else {},
            http=client,
            clock=lambda: NOW,
        )
        server = connector_server(connector_id, auth, client=client, sleep=sleep)
        yield Rig(server, auth, keeper, service, vault, slept)


def bearer(request: httpx.Request) -> str:
    return request.headers.get("authorization", "")


__all__ = [
    "CLIENT_ID",
    "NEW_TOKEN",
    "NOW",
    "REFRESH",
    "TOKEN",
    "Keeper",
    "Rig",
    "Service",
    "bearer",
    "form",
    "reply",
    "rig",
    "sent_json",
    "tokens",
]
