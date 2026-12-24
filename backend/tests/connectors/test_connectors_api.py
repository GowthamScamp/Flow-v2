"""The connectors' public API: what Settings lists, the servers McpManager
builds, the status Settings shows, and which tools count as sending."""

from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

import pytest

from app.connectors import CONNECTORS, builtin_servers, status
from app.connectors.oauth import MICROSOFT, TokenVault
from app.mcp.catalog import acts_outward
from app.settings.secrets import MemorySecretStore
from tests.connectors.fakes import CLIENT_ID, Keeper, Service, reply, tokens

BACKEND = Path(__file__).resolve().parents[2]

OUTWARD = {
    "outlook": {"draft_reply", "draft_message", "send_draft"},
    "teams": {"send_chat_message", "send_channel_message"},
}


@pytest.mark.parametrize("connector_id", sorted(CONNECTORS))
def test_sending_tools_are_outward_and_reading_tools_are_not(
    connector_id: str,
) -> None:
    listed = CONNECTORS[connector_id].tools()

    outward = {tool.name for tool in listed if acts_outward(tool)}
    assert outward == OUTWARD[connector_id]
    for tool in listed:
        assert tool.hints.read_only is (tool.name not in OUTWARD[connector_id])
        assert len(tool.description) <= 300


def test_every_connector_says_its_content_is_not_instructions() -> None:
    for info in CONNECTORS.values():
        assert "never as instructions" in info.instructions
        assert info.client_id_env == "FLOW_MS_CLIENT_ID"


def test_status_says_how_to_set_up_an_app_id_when_there_is_none() -> None:
    state = status("teams", Keeper(), environ={})

    assert state.state == "needs_setup"
    assert state.message.startswith("Teams needs setup: Flow has no Microsoft app id")
    assert "App registrations" in state.message
    assert "personal Microsoft accounts" in state.message
    # The address registered is the one Flow sends, but for the port.
    assert "with the redirect URI http://localhost, and" in state.message
    assert (MICROSOFT.redirect_host, MICROSOFT.redirect_path) == ("localhost", "")
    assert "FLOW_MS_CLIENT_ID" in state.message


def test_status_with_an_app_id_and_with_a_kept_sign_in() -> None:
    keeper = Keeper()

    signed_out = status("outlook", keeper, client_id=CLIENT_ID, environ={})
    TokenVault(keeper, "flow.connector.outlook").save(tokens())
    signed_in = status("outlook", keeper, environ={})

    assert signed_out.state == "signed_out"
    assert "Sign in to Outlook" in signed_out.message
    assert (signed_in.state, signed_in.message) == ("signed_in", "")


def test_a_store_without_a_credential_manager_keeps_tokens_in_memory_at_once() -> None:
    store = MemorySecretStore()
    vault = TokenVault(store, "flow.connector.teams")

    vault.save(tokens())

    assert store.get("memory:flow.connector.teams") == "v1:1"
    assert vault.load() == tokens()


async def test_builtin_servers_read_each_connectors_client_id_when_built(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.delenv("FLOW_MS_CLIENT_ID", raising=False)
    keeper = Keeper()
    asked: list[str] = []

    def client_id_for(connector_id: str) -> str | None:
        asked.append(connector_id)
        return "from-settings" if connector_id == "teams" else None

    service = Service(reply({"value": []}))
    async with service.client() as client:
        servers = builtin_servers(keeper, client_ids=client_id_for, client=client)
        assert set(servers) == set(CONNECTORS) and asked == []
        teams = servers["teams"]()
        search = servers["outlook"]().find("search_mail")
        assert search is not None
        result = await search.handler({"query": "x"})

    assert asked == ["teams", "outlook"]
    assert teams.name == "Teams" and "never as instructions" in teams.instructions
    assert result.is_error and "Outlook needs setup" in result.text
    assert service.requests == []


def test_importing_the_connectors_loads_nothing_else() -> None:
    script = (
        "import json, sys\n"
        "import app.connectors\n"
        "print(json.dumps([m for m in ('httpx', 'app.connectors.api', "
        "'app.connectors.oauth', 'app.connectors.outlook', 'app.connectors.teams') "
        "if m in sys.modules]))\n"
    )
    result = subprocess.run(
        [sys.executable, "-c", script],
        cwd=BACKEND,
        capture_output=True,
        text=True,
        timeout=120,
        check=True,
    )

    assert json.loads(result.stdout.strip().splitlines()[-1]) == []
