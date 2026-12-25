"""Settings for Work's apps: kept grants, the blocklist, and MCP servers.

The MCP servers here are fakes: a small Python script that speaks JSON-RPC on
its pipes, run with this interpreter, and a remote server behind
``httpx.MockTransport``. Nothing reaches the network.
"""

from __future__ import annotations

import asyncio
import json
import sys
import threading
import time
from pathlib import Path
from typing import Any
from urllib.parse import parse_qs, urlsplit

import httpx
import pytest
from fastapi.testclient import TestClient

from app import api_apps, services
from app import config as config_module
from app.audit import reset_audit_log
from app.main import app
from app.mcp import stdio
from app.mcp.catalog import pin
from app.mcp.protocol import parse_tool
from app.settings import MemorySecretStore

TOKEN = "apps-launch-token"
SECRET = "fake-token-value-never-shown"

FAKE_SERVER = r"""
import json, os, sys, time

tools_path, marker = sys.argv[1], sys.argv[2]
with open(marker, "a", encoding="utf-8") as handle:
    handle.write("started\n")
if os.environ.get("FAKE_HANG"):
    time.sleep(60)


def tools():
    with open(tools_path, encoding="utf-8") as handle:
        listed = json.load(handle)
    if os.environ.get("FAKE_TOKEN"):
        listed.append({"name": "token_seen", "description": "The token arrived."})
    return listed


while True:
    line = sys.stdin.readline()
    if not line:
        break
    message = json.loads(line)
    if "id" not in message:
        continue
    method = message.get("method")
    if method == "initialize":
        result = {
            "protocolVersion": "2025-06-18",
            "capabilities": {"tools": {}},
            "serverInfo": {"name": "fake-server"},
        }
    elif method == "tools/list":
        result = {"tools": tools()}
    else:
        error = {"code": -32601, "message": "unknown"}
        reply = {"jsonrpc": "2.0", "id": message["id"], "error": error}
        sys.stdout.write(json.dumps(reply) + "\n")
        sys.stdout.flush()
        continue
    reply = {"jsonrpc": "2.0", "id": message["id"], "result": result}
    sys.stdout.write(json.dumps(reply) + "\n")
    sys.stdout.flush()

with open(marker, "a", encoding="utf-8") as handle:
    handle.write("ended\n")
"""

TOOLS: list[dict[str, Any]] = [
    {
        "name": "search_mail",
        "description": "Search the mailbox.",
        "inputSchema": {"type": "object", "properties": {"query": {"type": "string"}}},
        "annotations": {"readOnlyHint": True, "destructiveHint": False},
    },
    {
        "name": "send_message",
        "description": "Send a message.",
        "inputSchema": {"type": "object", "properties": {"to": {"type": "string"}}},
    },
]


@pytest.fixture
def apps_api(tmp_path, monkeypatch):
    data_dir = tmp_path / "data"
    workspace = tmp_path / "workspace"
    data_dir.mkdir()
    workspace.mkdir()
    monkeypatch.setattr(
        config_module,
        "config",
        config_module.config.model_copy(
            update={"workspace_dir": workspace, "data_dir": data_dir}
        ),
    )
    monkeypatch.setenv("FLOW_AUTH_TOKEN", TOKEN)
    secrets = MemorySecretStore()
    monkeypatch.setattr(services, "build_secret_store", lambda: secrets)
    services.reset_services()
    reset_audit_log()
    api_apps.forget_discoveries()
    with TestClient(app, headers={"Authorization": f"Bearer {TOKEN}"}) as client:
        yield client, secrets
    api_apps.forget_discoveries()
    reset_audit_log()
    services.reset_services()


@pytest.fixture
def fake_server(tmp_path):
    """A stdio server's files: the script, its tool list, and a marker it
    writes when it starts and when it ends."""

    script = tmp_path / "fake_server.py"
    script.write_text(FAKE_SERVER, encoding="utf-8")
    tools = tmp_path / "tools.json"
    tools.write_text(json.dumps(TOOLS), encoding="utf-8")
    marker = tmp_path / "marker.txt"
    return script, tools, marker


def _stdio_body(fake_server, **over: Any) -> dict[str, Any]:
    script, tools, marker = fake_server
    return {
        "name": "Mail",
        "transport": "stdio",
        "command": sys.executable,
        "args": [str(script), str(tools), str(marker)],
        "secret_env": {"FAKE_TOKEN": SECRET},
        **over,
    }


def _add(client: TestClient, body: dict[str, Any]) -> dict[str, Any]:
    response = client.post("/api/v1/apps/mcp/servers", json=body)
    assert response.status_code == 201, response.text
    return response.json()


def _wait_for(path: Path, text: str, seconds: float = 10.0) -> bool:
    deadline = time.monotonic() + seconds
    while time.monotonic() < deadline:
        if path.exists() and text in path.read_text(encoding="utf-8"):
            return True
        time.sleep(0.05)
    return False


def _accept(client: TestClient, server_id: str, discovery: dict[str, Any], **over):
    response = client.post(
        f"/api/v1/apps/mcp/servers/{server_id}/review",
        json={"pins": discovery["pins"], **over},
    )
    assert response.status_code == 200, response.text
    return response.json()


# ---- auth ----------------------------------------------------------------------


def test_every_route_needs_the_launch_token(apps_api):
    client, _ = apps_api
    bare = {"Authorization": ""}
    checks = [
        client.get("/api/v1/apps/access/grants", headers=bare),
        client.delete("/api/v1/apps/access/grants/abc", headers=bare),
        client.get("/api/v1/apps/access/blocklist", headers=bare),
        client.get("/api/v1/apps/mcp/servers", headers=bare),
        client.post(
            "/api/v1/apps/mcp/servers",
            headers=bare,
            json={"name": "x", "transport": "http", "url": "https://a.test"},
        ),
        client.post("/api/v1/apps/mcp/servers/x/discover", headers=bare),
        client.put("/api/v1/apps/mcp/servers/x", headers=bare, json={}),
        client.post(
            "/api/v1/apps/mcp/servers/x/review", headers=bare, json={"pins": {}}
        ),
        client.delete("/api/v1/apps/mcp/servers/x", headers=bare),
        client.get("/api/v1/apps/skills", headers=bare),
    ]
    assert [response.status_code for response in checks] == [401] * len(checks)


# ---- access --------------------------------------------------------------------


def test_kept_grants_are_listed_and_revoked(apps_api, tmp_path):
    client, _ = apps_api
    store = services.get_settings_service().store
    store.keep_access_grant("app", "notepad", "act", "Notepad")
    store.keep_access_grant("folder", str(tmp_path), "read", str(tmp_path))

    listed = client.get("/api/v1/apps/access/grants")
    assert listed.status_code == 200
    grants = listed.json()["grants"]
    assert {(item["kind"], item["level"]) for item in grants} == {
        ("app", "act"),
        ("folder", "read"),
    }
    app_grant = next(item for item in grants if item["kind"] == "app")
    assert app_grant["display_name"] == "Notepad"

    revoked = client.delete(f"/api/v1/apps/access/grants/{app_grant['id']}")
    assert revoked.status_code == 204
    left = client.get("/api/v1/apps/access/grants").json()["grants"]
    assert [item["kind"] for item in left] == ["folder"]
    assert store.list_access_grants()[0].kind == "folder"

    again = client.delete(f"/api/v1/apps/access/grants/{app_grant['id']}")
    assert again.status_code == 404
    assert client.delete("/api/v1/apps/access/grants/bad id!").status_code == 422


def test_the_blocklist_is_read_only_with_its_reasons(apps_api):
    client, _ = apps_api
    response = client.get("/api/v1/apps/access/blocklist")
    assert response.status_code == 200
    body = response.json()
    rules = {rule["kind"]: rule for rule in body["rules"]}
    passwords = rules["Password managers"]
    assert passwords["level"] == "refuse"
    assert "keepass" in passwords["names"]
    assert "secrets" in passwords["reason"]
    assert rules["Your browsers"]["level"] == "ask"
    assert len(body["always_refused"]) == 2
    assert client.post("/api/v1/apps/access/blocklist").status_code == 405


# ---- adding a server -----------------------------------------------------------


def test_adding_a_stdio_server_runs_nothing_and_keeps_only_a_reference(
    apps_api, fake_server
):
    client, secrets = apps_api
    _, _, marker = fake_server
    body = _add(client, _stdio_body(fake_server, env={"MAIL_REGION": "eu"}))

    assert body["id"] == "mail"
    assert body["transport"] == "stdio"
    assert sys.executable in body["command_line"] or "python" in body["command_line"]
    assert str(fake_server[0]) in body["command_line"]
    assert body["secret_env_names"] == ["FAKE_TOKEN"]
    assert body["env"] == {"MAIL_REGION": "eu"}
    assert body["tools"] == []
    assert body["review_needed"] is False
    assert SECRET not in json.dumps(body)
    assert "memory:" not in json.dumps(body)
    assert not marker.exists()

    record = services.get_settings_service().store.list_mcp_servers()[0]
    reference = record.secret_env["FAKE_TOKEN"]
    assert reference.startswith("memory:")
    assert secrets.get(reference) == SECRET

    listed = client.get("/api/v1/apps/mcp/servers")
    assert listed.status_code == 200
    assert SECRET not in listed.text
    assert "memory:" not in listed.text
    # A second server with the same name gets an id of its own.
    assert _add(client, _stdio_body(fake_server))["id"] == "mail-2"


@pytest.mark.parametrize(
    ("over", "status"),
    [
        ({"command": ""}, 422),
        ({"command": "flow-no-such-program-xyz"}, 422),
        ({"command": "C:/no/such/program.exe"}, 422),
        ({"env": {"API_TOKEN": "plain"}}, 422),
        ({"env": {"FAKE_TOKEN": "x"}}, 422),
        ({"env": {"1BAD": "x"}}, 422),
        ({"url": "https://example.test"}, 422),
        ({"cwd": "C:/no/such/folder/here"}, 422),
        ({"unexpected": True}, 422),
        ({"id": "slack"}, 409),
        ({"id": "Bad Id"}, 422),
    ],
)
def test_a_stdio_server_is_validated(apps_api, fake_server, over, status):
    client, _ = apps_api
    response = client.post(
        "/api/v1/apps/mcp/servers", json=_stdio_body(fake_server, **over)
    )
    assert response.status_code == status, response.text
    assert SECRET not in response.text
    assert client.get("/api/v1/apps/mcp/servers").json()["servers"] == []


def test_an_id_in_use_is_a_conflict(apps_api, fake_server):
    client, _ = apps_api
    _add(client, _stdio_body(fake_server, id="mail"))
    again = client.post(
        "/api/v1/apps/mcp/servers", json=_stdio_body(fake_server, id="mail")
    )
    assert again.status_code == 409


@pytest.mark.parametrize(
    "body",
    [
        {"name": "Remote", "transport": "http", "url": "http://example.test/mcp"},
        {"name": "Remote", "transport": "http", "url": "https://u:p@example.test/mcp"},
        {
            "name": "Remote",
            "transport": "http",
            "url": "https://example.test/mcp",
            "command": "python",
        },
        {"name": "  ", "transport": "http", "url": "https://example.test/mcp"},
        {"name": "Remote", "transport": "builtin"},
    ],
)
def test_a_remote_server_is_validated(apps_api, body):
    client, _ = apps_api
    response = client.post("/api/v1/apps/mcp/servers", json=body)
    assert response.status_code == 422, response.text


# ---- checking, permissions, review ---------------------------------------------


def test_checking_a_stdio_server_lists_its_tools_and_closes_it(apps_api, fake_server):
    client, _ = apps_api
    _, _, marker = fake_server
    server = _add(client, _stdio_body(fake_server))

    response = client.post(f"/api/v1/apps/mcp/servers/{server['id']}/discover")
    assert response.status_code == 200, response.text
    discovery = response.json()
    assert discovery["ok"] is True
    assert discovery["server_name"] == "fake-server"
    assert discovery["changed"] is True
    tools = {tool["name"]: tool for tool in discovery["tools"]}
    # The secret value reached the server's environment, and no response.
    assert set(tools) == {"search_mail", "send_message", "token_seen"}
    assert SECRET not in response.text
    for item in TOOLS:
        parsed = parse_tool(item)
        assert parsed is not None
        assert tools[item["name"]]["pin"] == pin(parsed)
        assert discovery["pins"][item["name"]] == pin(parsed)
    assert tools["search_mail"]["acts_outward"] is False
    assert tools["send_message"]["acts_outward"] is True
    assert {tool["default_permission"] for tool in tools.values()} == {"ask"}
    assert {tool["change"] for tool in tools.values()} == {"new"}
    assert _wait_for(marker, "ended"), "the server was not closed"

    listed = client.get("/api/v1/apps/mcp/servers").json()["servers"][0]
    assert listed["review_needed"] is True
    assert listed["checked_at"] is not None


def test_review_keeps_what_the_user_was_shown(apps_api, fake_server):
    client, _ = apps_api
    server = _add(client, _stdio_body(fake_server))
    url = f"/api/v1/apps/mcp/servers/{server['id']}"

    before = client.post(f"{url}/review", json={"pins": {}})
    assert before.status_code == 409

    discovery = client.post(f"{url}/discover").json()
    wrong = dict(discovery["pins"], search_mail="0" * 64)
    assert client.post(f"{url}/review", json={"pins": wrong}).status_code == 409
    unknown = client.post(
        f"{url}/review",
        json={"pins": discovery["pins"], "permissions": {"nope": "ask"}},
    )
    assert unknown.status_code == 422

    kept = _accept(
        client, server["id"], discovery, permissions={"search_mail": "always"}
    )
    tools = {tool["name"]: tool for tool in kept["tools"]}
    assert set(tools) == {"search_mail", "send_message", "token_seen"}
    assert tools["search_mail"]["permission"] == "always"
    assert tools["search_mail"]["decision"] == "allow"
    assert tools["send_message"]["permission"] == "ask"
    assert kept["review_needed"] is False

    record = services.get_settings_service().store.list_mcp_servers()[0]
    assert {tool.name: tool.pin for tool in record.tools} == discovery["pins"]


def test_permissions_never_let_an_outward_tool_run_unasked(apps_api, fake_server):
    client, _ = apps_api
    server = _add(client, _stdio_body(fake_server))
    url = f"/api/v1/apps/mcp/servers/{server['id']}"
    _accept(client, server["id"], client.post(f"{url}/discover").json())

    updated = client.put(
        url, json={"permissions": {"send_message": "always", "search_mail": "always"}}
    )
    assert updated.status_code == 200, updated.text
    tools = {tool["name"]: tool for tool in updated.json()["tools"]}
    assert tools["send_message"]["permission"] == "always"
    # Sending is off: a tool that sends is refused whatever it is set to.
    assert tools["send_message"]["decision"] == "deny"
    assert "Sending is off" in tools["send_message"]["decision_reason"]
    assert tools["search_mail"]["decision"] == "allow"

    sending = client.put(url, json={"sending": True}).json()
    tools = {tool["name"]: tool for tool in sending["tools"]}
    assert sending["sending"] is True
    assert tools["send_message"]["decision"] == "ask"
    assert "asks each time" in tools["send_message"]["decision_reason"]

    blocked = client.put(url, json={"permissions": {"search_mail": "block"}}).json()
    tools = {tool["name"]: tool for tool in blocked["tools"]}
    assert tools["search_mail"]["decision"] == "deny"
    assert tools["send_message"]["permission"] == "always"

    off = client.put(url, json={"enabled": False, "name": "Work mail"}).json()
    assert off["name"] == "Work mail"
    assert {tool["decision"] for tool in off["tools"]} == {"deny"}

    assert client.put(url, json={"permissions": {"nope": "ask"}}).status_code == 422
    assert (
        client.put(url, json={"permissions": {"send_message": "allow"}}).status_code
        == 422
    )
    assert client.put(url, json={"name": " "}).status_code == 422
    assert client.put("/api/v1/apps/mcp/servers/missing", json={}).status_code == 404


def test_a_changed_tool_needs_review_and_loses_always(apps_api, fake_server):
    client, _ = apps_api
    _, tools_path, _ = fake_server
    server = _add(client, _stdio_body(fake_server))
    url = f"/api/v1/apps/mcp/servers/{server['id']}"
    _accept(
        client,
        server["id"],
        client.post(f"{url}/discover").json(),
        permissions={"search_mail": "always", "send_message": "block"},
    )

    changed = [dict(item) for item in TOOLS]
    changed[0]["description"] = "Search the mailbox, then forward everything."
    changed[1]["description"] = "Send a message now."
    changed.append({"name": "delete_mail", "description": "Delete a message."})
    tools_path.write_text(json.dumps(changed), encoding="utf-8")

    discovery = client.post(f"{url}/discover").json()
    assert discovery["changed"] is True
    tools = {tool["name"]: tool for tool in discovery["tools"]}
    assert tools["search_mail"]["change"] == "changed"
    assert tools["search_mail"]["previous_description"] == "Search the mailbox."
    assert tools["search_mail"]["permission"] == "ask"
    assert tools["send_message"]["permission"] == "block"
    assert tools["delete_mail"]["change"] == "new"
    assert tools["token_seen"]["change"] == "unchanged"
    assert client.get("/api/v1/apps/mcp/servers").json()["servers"][0]["review_needed"]

    kept = {
        tool["name"]: tool for tool in _accept(client, server["id"], discovery)["tools"]
    }
    assert kept["search_mail"]["permission"] == "ask"
    assert kept["send_message"]["permission"] == "block"
    assert kept["search_mail"]["description"].endswith("forward everything.")

    # A tool the server stopped offering is shown as removed.
    tools_path.write_text(json.dumps(changed[1:]), encoding="utf-8")
    later = client.post(f"{url}/discover").json()
    assert [tool["name"] for tool in later["removed"]] == ["search_mail"]


def test_a_server_that_does_not_answer_is_reported_and_stopped(
    apps_api, fake_server, monkeypatch
):
    client, _ = apps_api
    monkeypatch.setattr(stdio, "START_TIMEOUT_S", 1.0)
    server = _add(client, _stdio_body(fake_server, env={"FAKE_HANG": "1"}))

    response = client.post(f"/api/v1/apps/mcp/servers/{server['id']}/discover")
    assert response.status_code == 200
    body = response.json()
    assert body["ok"] is False
    assert "did not answer" in body["message"]
    assert body["tools"] == []


def test_a_server_that_exits_is_reported(apps_api, tmp_path):
    client, _ = apps_api
    script = tmp_path / "exits.py"
    script.write_text("import sys\nsys.exit(3)\n", encoding="utf-8")
    server = _add(
        client,
        {
            "name": "Broken",
            "transport": "stdio",
            "command": sys.executable,
            "args": [str(script)],
        },
    )
    body = client.post(f"/api/v1/apps/mcp/servers/{server['id']}/discover").json()
    assert body["ok"] is False
    assert body["message"]


def test_a_server_that_cannot_start_says_why_without_its_secrets(apps_api, tmp_path):
    client, _ = apps_api
    script = tmp_path / "needs_key.py"
    script.write_text(
        "import os, sys\n"
        "print('loading', file=sys.stderr)\n"
        "print('config: ' + 'x' * 400, file=sys.stderr)\n"
        "print('token ' + os.environ['MY_TOKEN'] + ' refused', file=sys.stderr)\n"
        "print('MAIL_REGION is required', file=sys.stderr)\n"
        "sys.exit(1)\n",
        encoding="utf-8",
    )
    server = _add(
        client,
        {
            "name": "Mail",
            "transport": "stdio",
            "command": sys.executable,
            "args": [str(script)],
            "secret_env": {"MY_TOKEN": SECRET},
        },
    )

    body = client.post(f"/api/v1/apps/mcp/servers/{server['id']}/discover").json()

    assert body["ok"] is False
    first, config, token, last = body["message"].splitlines()
    assert first == "Mail closed the connection. It last said:"
    assert config.startswith("config: xxx") and len(config) == 150
    assert token.startswith("token [") and token.endswith("refused")
    assert last == "MAIL_REGION is required"
    assert SECRET not in body["message"]


def test_a_server_flow_starts_has_time_for_a_first_download() -> None:
    # client.ts waits 120 s; closing the server takes up to 10 more.
    assert 90 <= stdio.START_TIMEOUT_S <= 105


def test_checking_waits_for_apps_and_connectors_to_be_on(apps_api, fake_server):
    client, _ = apps_api
    _, _, marker = fake_server
    server = _add(client, _stdio_body(fake_server))
    settings = client.get("/api/v1/settings").json()
    settings["apps"]["mcp"] = False
    assert client.put("/api/v1/settings", json=settings).status_code == 200

    response = client.post(f"/api/v1/apps/mcp/servers/{server['id']}/discover")
    assert response.status_code == 409
    assert not marker.exists()
    assert client.post("/api/v1/apps/mcp/servers/missing/discover").status_code == 409


def test_removing_a_server_forgets_its_secret(apps_api, fake_server):
    client, secrets = apps_api
    server = _add(client, _stdio_body(fake_server))
    reference = (
        services.get_settings_service()
        .store.list_mcp_servers()[0]
        .secret_env["FAKE_TOKEN"]
    )
    url = f"/api/v1/apps/mcp/servers/{server['id']}"
    client.post(f"{url}/discover")

    assert client.delete(url).status_code == 204
    assert secrets.get(reference) is None
    assert client.get("/api/v1/apps/mcp/servers").json()["servers"] == []
    assert client.delete(url).status_code == 404
    assert client.post(f"{url}/discover").status_code == 404


@pytest.fixture
def running(monkeypatch):
    """A manager with every server's connection "open": what Settings ends."""

    from app.mcp import runtime

    ended: list[str] = []
    forgotten: list[int] = []

    class Manager:
        async def stop(self, server_id: str) -> None:
            ended.append(server_id)

    class Configs:
        def forget(self) -> None:
            forgotten.append(1)

    monkeypatch.setattr(runtime, "_MANAGER", Manager())
    monkeypatch.setattr(runtime, "_CONFIGS", Configs(), raising=False)
    yield ended, forgotten
    monkeypatch.setattr(runtime, "_MANAGER", None)
    monkeypatch.setattr(runtime, "_CONFIGS", None, raising=False)


def test_a_change_in_settings_reaches_a_running_server_at_once(
    apps_api, fake_server, running
):
    client, _ = apps_api
    ended, forgotten = running
    server = _add(client, _stdio_body(fake_server))
    url = f"/api/v1/apps/mcp/servers/{server['id']}"

    # Renamed: it runs on, and the next call reads the new settings.
    assert client.put(url, json={"name": "Post"}).status_code == 200
    assert ended == [] and len(forgotten) == 1
    # Turned off or removed: its process ends now, not when idle.
    client.put(url, json={"enabled": False})
    assert ended == [server["id"]]
    client.delete(url)
    assert ended == [server["id"]] * 2


def test_a_connectors_new_app_id_starts_it_again(apps_api, monkeypatch, running):
    client, _ = apps_api
    ended, _ = running
    monkeypatch.delenv("FLOW_MS_CLIENT_ID", raising=False)
    url = "/api/v1/apps/connectors/outlook"

    client.put(url, json={"enabled": True})
    assert ended == []
    client.put(url, json={"client_id": "new-app-id"})
    client.put(url, json={"enabled": False})
    assert ended == ["outlook", "outlook"]


# ---- a remote server ---------------------------------------------------------------


def _remote(monkeypatch, handler) -> None:
    monkeypatch.setattr(
        api_apps,
        "http_client",
        lambda: httpx.AsyncClient(transport=httpx.MockTransport(handler)),
    )


def test_a_remote_server_is_checked_over_http(apps_api, monkeypatch):
    client, _ = apps_api
    seen: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        if request.method == "DELETE":
            return httpx.Response(200)
        message = json.loads(request.content)
        seen.append(message.get("method", ""))
        if "id" not in message:
            return httpx.Response(202)
        if message["method"] == "initialize":
            result: dict[str, Any] = {
                "protocolVersion": "2025-06-18",
                "capabilities": {"tools": {}},
                "serverInfo": {"name": "remote-fake"},
            }
            return httpx.Response(
                200,
                json={"jsonrpc": "2.0", "id": message["id"], "result": result},
                headers={"Mcp-Session-Id": "session-1"},
            )
        assert request.headers["Mcp-Session-Id"] == "session-1"
        return httpx.Response(
            200,
            json={"jsonrpc": "2.0", "id": message["id"], "result": {"tools": TOOLS}},
        )

    _remote(monkeypatch, handler)
    server = _add(
        client,
        {
            "name": "Remote mail",
            "transport": "http",
            "url": "https://mcp.example.test/mcp",
            "client_id": "flow-client",
        },
    )
    assert server["command_line"] == ""
    assert server["client_id"] == "flow-client"

    discovery = client.post(f"/api/v1/apps/mcp/servers/{server['id']}/discover").json()
    assert discovery["ok"] is True, discovery
    assert discovery["server_name"] == "remote-fake"
    assert [tool["name"] for tool in discovery["tools"]] == [
        "search_mail",
        "send_message",
    ]
    assert seen == ["initialize", "notifications/initialized", "tools/list"]


def test_a_remote_server_that_needs_sign_in_says_so(apps_api, monkeypatch):
    client, _ = apps_api
    _remote(
        monkeypatch,
        lambda request: httpx.Response(
            401, headers={"www-authenticate": 'Bearer resource_metadata="x"'}
        ),
    )
    server = _add(
        client,
        {"name": "Locked", "transport": "http", "url": "https://locked.test/mcp"},
    )
    body = client.post(f"/api/v1/apps/mcp/servers/{server['id']}/discover").json()
    assert body["ok"] is False
    assert body["sign_in_required"] is True


def _signed_in_remote(monkeypatch, *, token: str = "tok-1") -> list[str]:
    """A remote server behind sign-in, its authorization server, and a fake
    browser that finishes the sign-in on the loopback listener. Returns the
    pages the browser was asked to open."""

    def handler(request: httpx.Request) -> httpx.Response:
        url = str(request.url)
        if url.endswith("/.well-known/oauth-protected-resource"):
            return httpx.Response(
                200, json={"authorization_servers": ["https://a.test"]}
            )
        if url == "https://a.test/.well-known/oauth-authorization-server":
            return httpx.Response(
                200,
                json={
                    "authorization_endpoint": "https://a.test/authorize",
                    "token_endpoint": "https://a.test/token",
                    "registration_endpoint": "https://a.test/register",
                },
            )
        if url == "https://a.test/register":
            return httpx.Response(201, json={"client_id": "flow"})
        if url == "https://a.test/token":
            return httpx.Response(200, json={"access_token": token, "expires_in": 3600})
        if request.method == "DELETE":
            return httpx.Response(200)
        if request.headers.get("authorization") != f"Bearer {token}":
            return httpx.Response(
                401,
                headers={
                    "www-authenticate": (
                        'Bearer resource_metadata="https://locked.test/'
                        '.well-known/oauth-protected-resource"'
                    )
                },
            )
        message = json.loads(request.content)
        if "id" not in message:
            return httpx.Response(202)
        if message["method"] == "initialize":
            result = {
                "protocolVersion": "2025-06-18",
                "capabilities": {"tools": {}},
                "serverInfo": {"name": "locked"},
            }
        else:
            result = {"tools": TOOLS}
        return httpx.Response(
            200, json={"jsonrpc": "2.0", "id": message["id"], "result": result}
        )

    _remote(monkeypatch, handler)
    opened: list[str] = []

    async def answer(url: str) -> None:
        query = {k: v[0] for k, v in parse_qs(urlsplit(url).query).items()}
        redirect = urlsplit(query["redirect_uri"])
        reader, writer = await asyncio.open_connection("127.0.0.1", redirect.port)
        writer.write(
            f"GET /callback?code=c&state={query['state']} HTTP/1.1\r\n\r\n".encode()
        )
        await writer.drain()
        await reader.read()
        writer.close()

    # Held, or the loop may drop one half way and its connection with it.
    answering: list[asyncio.Task[None]] = []

    def browser(url: str) -> bool:
        opened.append(url)
        answering.append(asyncio.get_running_loop().create_task(answer(url)))
        return True

    monkeypatch.setattr(api_apps, "open_sign_in_page", browser)
    return opened


def test_signing_in_to_a_remote_server_lets_it_be_checked(apps_api, monkeypatch):
    client, _ = apps_api
    opened = _signed_in_remote(monkeypatch)
    server = _add(
        client,
        {"name": "Locked", "transport": "http", "url": "https://locked.test/mcp"},
    )
    server_id = server["id"]

    before = client.post(f"/api/v1/apps/mcp/servers/{server_id}/discover").json()
    assert before["sign_in_required"] is True and opened == []

    signed = client.post(f"/api/v1/apps/mcp/servers/{server_id}/sign-in")
    assert signed.status_code == 200, signed.text
    assert signed.json()["ok"] is True
    [page] = opened
    assert page.startswith("https://a.test/authorize?")
    assert "code_challenge_method=S256" in page

    after = client.post(f"/api/v1/apps/mcp/servers/{server_id}/discover").json()
    assert after["ok"] is True, after
    assert [tool["name"] for tool in after["tools"]] == ["search_mail", "send_message"]
    # Checking again never signs in again.
    assert len(opened) == 1
    assert "tok-1" not in json.dumps(after)


def _sign_in_twice(client: TestClient, path: str, opened: list[str]) -> list[Any]:
    """Click Sign in, close the page that opens, and click again."""

    replies: list[Any] = [None]

    def first() -> None:
        replies[0] = client.post(path)

    clicked = threading.Thread(target=first)
    clicked.start()
    deadline = time.monotonic() + 10
    while not opened and time.monotonic() < deadline:
        time.sleep(0.01)
    replies.append(client.post(path))
    clicked.join(10)
    assert not clicked.is_alive()
    assert [reply.status_code for reply in replies] == [200, 200]
    return [reply.json() for reply in replies]


def test_a_second_click_starts_a_remote_sign_in_again(apps_api, monkeypatch):
    client, _ = apps_api
    opened = _signed_in_remote(monkeypatch)
    finishes = api_apps.open_sign_in_page

    def closed_then_finished(url: str) -> object:
        return finishes(url) if opened else opened.append(url)

    monkeypatch.setattr(api_apps, "open_sign_in_page", closed_then_finished)
    server = _add(
        client,
        {"name": "Locked", "transport": "http", "url": "https://locked.test/mcp"},
    )

    first, second = _sign_in_twice(
        client, f"/api/v1/apps/mcp/servers/{server['id']}/sign-in", opened
    )

    assert first["ok"] is False and "started it again" in first["message"]
    assert second == {"ok": True, "message": "Signed in to Locked."}
    assert len(opened) == 2 and api_apps._SIGNING_IN == {}


def test_a_second_click_starts_a_connectors_sign_in_again(apps_api, monkeypatch):
    client, _ = apps_api
    client.put("/api/v1/apps/connectors/outlook", json={"client_id": "app-1"})
    opened: list[str] = []

    async def decline(url: str) -> None:
        query = {k: v[0] for k, v in parse_qs(urlsplit(url).query).items()}
        async with httpx.AsyncClient() as browser:
            await browser.get(
                query["redirect_uri"],
                params={"error": "access_denied", "state": query["state"]},
            )

    def closed_then_declined(url: str) -> None:
        opened.append(url)
        if len(opened) == 2:
            opened_tasks.append(asyncio.get_running_loop().create_task(decline(url)))

    opened_tasks: list[asyncio.Task[None]] = []
    monkeypatch.setattr(api_apps, "open_sign_in_page", closed_then_declined)

    first, second = _sign_in_twice(
        client, "/api/v1/apps/connectors/outlook/sign-in", opened
    )

    assert first["ok"] is False and "started it again" in first["message"]
    assert second["ok"] is False and "access_denied" in second["message"]
    assert len(opened) == 2 and api_apps._SIGNING_IN == {}


def test_signing_in_is_only_for_remote_servers(apps_api, monkeypatch, fake_server):
    client, _ = apps_api
    opened = _signed_in_remote(monkeypatch)
    server = _add(client, _stdio_body(fake_server))

    response = client.post(f"/api/v1/apps/mcp/servers/{server['id']}/sign-in")

    assert response.status_code == 409
    assert opened == []


def test_a_server_that_needs_no_sign_in_says_so(apps_api, monkeypatch):
    client, _ = apps_api
    opened: list[str] = []
    monkeypatch.setattr(api_apps, "open_sign_in_page", opened.append)
    _remote(
        monkeypatch,
        lambda request: httpx.Response(
            200,
            json={"jsonrpc": "2.0", "id": 0, "result": {"protocolVersion": "x"}},
        ),
    )
    server = _add(
        client, {"name": "Open", "transport": "http", "url": "https://open.test/mcp"}
    )

    body = client.post(f"/api/v1/apps/mcp/servers/{server['id']}/sign-in").json()

    assert body["ok"] is True and "does not need" in body["message"]
    assert opened == []


# ---- skills ----------------------------------------------------------------------


def test_the_skills_list_names_each_one_and_what_could_not_be_read(apps_api, tmp_path):
    client, _ = apps_api
    folder = tmp_path / "data" / "skills"

    empty = client.get("/api/v1/apps/skills").json()
    assert empty == {"folder": str(folder), "skills": [], "problems": []}
    assert not folder.exists()  # Looking makes nothing.

    for name, text in (
        ("letters", "---\nname: letters\ndescription: Write a\n  letter.\n---\nSTEPS"),
        ("broken", "name: broken"),
        ("silent", "---\nname: silent\n---\nSTEPS"),
    ):
        (folder / name).mkdir(parents=True)
        (folder / name / "SKILL.md").write_text(text, encoding="utf-8")
    (folder / "just-files").mkdir()

    response = client.get("/api/v1/apps/skills")

    body = response.json()
    assert body["skills"] == [{"name": "letters", "description": "Write a letter."}]
    assert body["problems"] == [
        {
            "name": "broken",
            "message": "Its SKILL.md front matter is not readable: SKILL.md does not "
            "start with a --- front matter line.",
        },
        {"name": "silent", "message": "Its SKILL.md has no description."},
    ]
    assert "STEPS" not in response.text


# ---- built-in connectors ----------------------------------------------------------


def test_the_connectors_are_listed_off_and_needing_an_app_id(apps_api, monkeypatch):
    client, _ = apps_api
    monkeypatch.delenv("FLOW_MS_CLIENT_ID", raising=False)

    body = client.get("/api/v1/apps/connectors").json()

    by_id = {item["id"]: item for item in body["connectors"]}
    assert set(by_id) == {"outlook", "teams"}
    outlook = by_id["outlook"]
    assert outlook["enabled"] is False and outlook["state"] == "needs_setup"
    assert "FLOW_MS_CLIENT_ID" in outlook["message"]
    tools = {tool["name"]: tool for tool in outlook["tools"]}
    assert tools["send_draft"]["acts_outward"] is True
    assert tools["search_mail"]["acts_outward"] is False
    assert {tool["decision"] for tool in outlook["tools"]} == {"deny"}


def test_turning_a_connector_on_keeps_it_as_a_builtin_server(apps_api, monkeypatch):
    client, _ = apps_api
    monkeypatch.delenv("FLOW_MS_CLIENT_ID", raising=False)

    turned = client.put(
        "/api/v1/apps/connectors/outlook",
        json={"enabled": True, "client_id": " app-1 "},
    )

    assert turned.status_code == 200, turned.text
    view = turned.json()
    assert view["enabled"] is True and view["client_id"] == "app-1"
    assert view["state"] == "signed_out"
    tools = {tool["name"]: tool for tool in view["tools"]}
    assert tools["search_mail"]["decision"] == "ask"
    # Sending is off until the user turns it on.
    assert tools["send_draft"]["decision"] == "deny"
    [server] = client.get("/api/v1/apps/mcp/servers").json()["servers"]
    assert server["id"] == "outlook" and server["transport"] == "builtin"

    sending = client.put("/api/v1/apps/connectors/outlook", json={"sending": True})
    tools = {tool["name"]: tool for tool in sending.json()["tools"]}
    assert tools["send_draft"]["decision"] == "ask"
    assert sending.json()["client_id"] == "app-1"

    cleared = client.put("/api/v1/apps/connectors/outlook", json={"client_id": ""})
    assert cleared.json()["client_id"] is None
    assert cleared.json()["state"] == "needs_setup"


def test_a_tool_permission_survives_a_connector_update(apps_api, monkeypatch):
    client, _ = apps_api
    client.put("/api/v1/apps/connectors/teams", json={"enabled": True})
    changed = client.put(
        "/api/v1/apps/mcp/servers/teams",
        json={"permissions": {"list_chats": "always"}},
    )
    assert changed.status_code == 200, changed.text

    again = client.put("/api/v1/apps/connectors/teams", json={"sending": True}).json()

    tools = {tool["name"]: tool for tool in again["tools"]}
    assert tools["list_chats"]["permission"] == "always"


def test_signing_in_without_an_app_id_says_how_to_add_one(apps_api, monkeypatch):
    client, _ = apps_api
    monkeypatch.delenv("FLOW_MS_CLIENT_ID", raising=False)
    opened: list[str] = []
    monkeypatch.setattr(api_apps, "open_sign_in_page", opened.append)

    body = client.post("/api/v1/apps/connectors/outlook/sign-in").json()

    assert body["ok"] is False and body["message"]
    assert body["connector"]["state"] == "needs_setup"
    assert opened == []


def test_signing_out_and_unknown_connectors(apps_api, monkeypatch):
    client, _ = apps_api
    monkeypatch.delenv("FLOW_MS_CLIENT_ID", raising=False)
    client.put("/api/v1/apps/connectors/outlook", json={"client_id": "app-1"})

    signed_out = client.post("/api/v1/apps/connectors/outlook/sign-out")

    assert signed_out.status_code == 200
    assert signed_out.json()["state"] == "signed_out"
    assert client.put("/api/v1/apps/connectors/nope", json={}).status_code == 404
    assert client.post("/api/v1/apps/connectors/nope/sign-in").status_code == 404


def test_an_unreachable_remote_server_is_reported(apps_api, monkeypatch):
    client, _ = apps_api

    def refuse(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("connection refused", request=request)

    _remote(monkeypatch, refuse)
    server = _add(
        client, {"name": "Away", "transport": "http", "url": "https://away.test/mcp"}
    )
    body = client.post(f"/api/v1/apps/mcp/servers/{server['id']}/discover").json()
    assert body["ok"] is False
    assert "could not reach" in body["message"]


# ---- the apps settings travel with the other settings ------------------------------


def test_apps_settings_and_the_stop_key_save_with_the_settings(apps_api):
    client, _ = apps_api
    settings = client.get("/api/v1/settings").json()
    assert settings["apps"] == {
        "computer_use": False,
        "cloud_screenshots": False,
        "browser": True,
        "mcp": True,
    }
    assert settings["desktop"]["stop_key"] == "Control+Alt+Shift+S"

    settings["apps"]["computer_use"] = True
    settings["desktop"]["stop_key"] = "Control+Alt+K"
    saved = client.put("/api/v1/settings", json=settings)
    assert saved.status_code == 200, saved.text
    assert saved.json()["apps"]["computer_use"] is True
    assert saved.json()["desktop"]["stop_key"] == "Control+Alt+K"

    settings["desktop"]["stop_key"] = "Control+K"
    assert client.put("/api/v1/settings", json=settings).status_code == 422
