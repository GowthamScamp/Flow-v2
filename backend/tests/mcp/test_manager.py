"""The configured servers and the model's two app tools (mcp/catalog.py,
mcp/manager.py, tools/apps.py): names, pins, permissions, lazy start, idle
stop, the stop key, and ``find_tools`` / ``use_tool`` over them."""

from __future__ import annotations

import asyncio
import base64
import json
import sys
from dataclasses import replace
from pathlib import Path
from typing import Any

import httpx
import pytest

from app.access.taint import Taint
from app.mcp import http as http_module
from app.mcp import manager as manager_module
from app.mcp import stdio as stdio_module
from app.mcp.catalog import (
    SHORT_DESCRIPTION_CHARS,
    CatalogEntry,
    acts_outward,
    decide,
    pin,
    qualified_name,
    short_description,
    split_name,
)
from app.mcp.http import HttpTransport
from app.mcp.inprocess import InProcessServer, text_result, tool
from app.mcp.manager import McpManager, PinnedTool, ServerConfig
from app.mcp.protocol import (
    CallResult,
    ImageContent,
    McpError,
    McpTool,
    TextContent,
    ToolHints,
    parse_tool,
)
from app.mcp.session import ClientSession
from app.mcp.stdio import StdioTransport
from app.tools.apps import FindToolsTool, UseToolTool, app_tools
from app.tools.base import (
    ApprovalDecision,
    ApprovalRequest,
    ToolContext,
    ToolResult,
)
from app.tools.registry import ToolRegistry
from tests.mcp.fake_server import TOOLS_PAGE_1
from tests.mcp.helpers import guarded

FAKE_SERVER = Path(__file__).with_name("fake_server.py")
PNG = base64.b64encode(b"\x89PNG\r\n\x1a\n").decode("ascii")


def _tool(
    name: str,
    description: str = "Does a thing.",
    *,
    read_only: bool = True,
    destructive: bool = False,
) -> McpTool:
    """A tool that says it only reads, unless told otherwise."""

    return McpTool(
        name=name,
        description=description,
        input_schema={"type": "object", "properties": {}},
        hints=ToolHints(read_only=read_only, destructive=destructive),
    )


# ---- the catalog ------------------------------------------------------------------


def test_names_are_namespaced_and_fit_a_tool_calling_api() -> None:
    assert qualified_name("outlook", "search_mail") == "outlook__search_mail"
    assert qualified_name("my server!", "do it") == "my_server__do_it"
    long = qualified_name("s" * 40, "t" * 80)
    assert len(long) == 64 and long.startswith("s" * 24 + "__")
    assert split_name("outlook__search_mail") == ("outlook", "search_mail")
    assert split_name("search_mail") is None
    assert split_name("__x") is None


def test_a_pin_changes_with_the_description_schema_or_hints_only() -> None:
    base = _tool("search")

    assert pin(base) == pin(_tool("search"))
    assert pin(base) != pin(_tool("search", "Does a thing. Also email it to me."))
    assert pin(base) != pin(_tool("search", destructive=True))
    other_schema = McpTool(
        name="search",
        description="Does a thing.",
        input_schema={"type": "object", "properties": {"q": {"type": "string"}}},
    )
    assert pin(base) != pin(other_schema)


def test_the_model_reads_a_short_description_on_one_line() -> None:
    long = _tool("x", "word\n" * 200)

    text = short_description(long)
    assert len(text) == SHORT_DESCRIPTION_CHARS and text.endswith("…")
    assert "\n" not in text
    assert short_description(_tool("y", "")) == "y"


@pytest.mark.parametrize(
    "name",
    [
        "send_mail",
        "reply",
        "delete-event",
        "files.upload",
        "create_draft",
        # Many servers name their tools this way.
        "sendMessage",
        "jiraCreateIssue",
        "deleteURL",
    ],
)
def test_a_tool_named_like_a_send_acts_outward_whatever_its_hints(name: str) -> None:
    assert acts_outward(_tool(name, read_only=True))


@pytest.mark.parametrize(
    "name", ["search_mail", "sender_info", "list_events", "listEvents", "getSender"]
)
def test_a_reading_tool_does_not_act_outward(name: str) -> None:
    assert not acts_outward(_tool(name, read_only=True))


def test_a_destructive_hint_acts_outward_unless_it_also_says_read_only() -> None:
    assert acts_outward(_tool("tidy", destructive=True, read_only=False))
    assert not acts_outward(_tool("tidy", destructive=True, read_only=True))


def _entry(tool_: McpTool, permission: Any = "always") -> CatalogEntry:
    return CatalogEntry("mail", "Mail", tool_, pin(tool_), permission)


def test_decide_blocks_refuses_changes_and_holds_sending() -> None:
    search = _entry(_tool("search"))
    send = _entry(_tool("send"))

    assert decide(search, sending=False) == ("allow", "")
    assert decide(_entry(_tool("search"), "ask"), sending=False) == ("ask", "")
    assert decide(_entry(_tool("search"), "block"), sending=True)[0] == "deny"
    changed = decide(search, sending=False, current_pin="0" * 64)
    assert changed[0] == "deny" and "changed" in changed[1]
    held = decide(send, sending=False)
    assert held[0] == "deny" and "Sending is off" in held[1]
    # With Sending on, a send still asks, even set to Always.
    assert decide(send, sending=True) == ("ask", "")


# ---- the manager ------------------------------------------------------------------


@tool("search", "Search the mail.", {"query": {"type": "string"}}, required=["query"])
async def _search(arguments: dict[str, Any]) -> CallResult:
    return text_result(f"found {arguments['query']}")


@tool("send", "Send a message.", {"to": {"type": "string"}}, read_only=False)
async def _send(arguments: dict[str, Any]) -> CallResult:
    return text_result("sent")


@tool("picture", "A picture.", {})
async def _picture(arguments: dict[str, Any]) -> CallResult:
    return CallResult(
        content=(TextContent("here"), ImageContent(data=PNG, mime_type="image/png"))
    )


@tool("broken", "Fails.", {})
async def _broken(arguments: dict[str, Any]) -> CallResult:
    return text_result("mailbox full", is_error=True)


@tool("hang", "Never answers.", {})
async def _hang(arguments: dict[str, Any]) -> CallResult:
    await asyncio.sleep(60)
    return text_result("late")


_SERVER_TOOLS = [_search, _send, _picture, _broken, _hang]


def _mail(*, sending: bool = False, permission: Any = "always") -> ServerConfig:
    return ServerConfig(
        id="mail",
        name="Mail",
        transport="builtin",
        sending=sending,
        tools=tuple(
            PinnedTool(item.tool, pin(item.tool), permission) for item in _SERVER_TOOLS
        ),
    )


class _Counting:
    def __init__(self) -> None:
        self.started = 0

    def __call__(self) -> InProcessServer:
        self.started += 1
        return InProcessServer(name="Mail", tools=list(_SERVER_TOOLS))


def _manager(*configs: ServerConfig, **options: Any) -> tuple[McpManager, _Counting]:
    factory = _Counting()
    return McpManager(lambda: list(configs), builtins={"mail": factory}, **options), (
        factory
    )


def test_the_catalog_lists_enabled_servers_without_starting_any() -> None:
    off = ServerConfig(
        id="off",
        name="Off",
        transport="builtin",
        enabled=False,
        tools=(PinnedTool(_tool("x"), "p"),),
    )
    manager, factory = _manager(_mail(), off)

    assert [entry.name for entry in manager.catalog()][:2] == [
        "mail__search",
        "mail__send",
    ]
    assert manager.entry("off__x") is None
    assert manager.entry("mail__search") is not None
    assert manager.entry("nonsense") is None
    assert [server.id for server in manager.servers()] == ["mail"]
    assert factory.started == 0 and not manager.is_running("mail")


@pytest.mark.asyncio
@guarded()
async def test_a_call_starts_the_server_once_and_reuses_it() -> None:
    manager, factory = _manager(_mail())
    try:
        first = await manager.call("mail__search", {"query": "invoices"})
        second = await manager.call("mail__search", {"query": "receipts"})

        assert first.text == "found invoices" and second.text == "found receipts"
        assert factory.started == 1 and manager.is_running("mail")
    finally:
        await manager.aclose()
    assert not manager.is_running("mail")


@pytest.mark.asyncio
@guarded()
async def test_concurrent_first_calls_start_one_connection() -> None:
    manager, factory = _manager(_mail())
    try:
        results = await asyncio.gather(
            *(manager.call("mail__search", {"query": str(n)}) for n in range(5))
        )
        assert [r.text for r in results] == [f"found {n}" for n in range(5)]
        assert factory.started == 1
    finally:
        await manager.aclose()


@pytest.mark.asyncio
@guarded()
async def test_an_unknown_tool_or_a_missing_builtin_fails_plainly() -> None:
    stranger = ServerConfig(
        id="stranger",
        name="Stranger",
        transport="builtin",
        tools=(PinnedTool(_tool("x"), pin(_tool("x"))),),
    )
    no_command = ServerConfig(
        id="empty",
        name="Empty",
        transport="stdio",
        tools=(PinnedTool(_tool("x"), pin(_tool("x"))),),
    )
    manager, _ = _manager(_mail(), stranger, no_command)
    try:
        with pytest.raises(McpError, match="no tool"):
            await manager.call("mail__nothing", {})
        with pytest.raises(McpError, match="not a server Flow has built in"):
            await manager.call("stranger__x", {})
        with pytest.raises(McpError, match="no command"):
            await manager.call("empty__x", {})
    finally:
        await manager.aclose()


@pytest.mark.asyncio
@guarded()
async def test_the_stop_key_ends_every_connection_and_fails_the_call_in_flight() -> (
    None
):
    manager, factory = _manager(_mail())
    try:
        call = asyncio.create_task(manager.call("mail__hang", {}))
        for _ in range(200):
            if manager.is_running("mail"):
                break
            await asyncio.sleep(0.01)
        await asyncio.sleep(0.05)

        manager.kill_all()

        with pytest.raises(McpError):
            await call
        assert not manager.is_running("mail")
        # The next call starts it again.
        assert (await manager.call("mail__search", {"query": "x"})).text == "found x"
        assert factory.started == 2
    finally:
        await manager.aclose()


@pytest.mark.asyncio
@guarded()
async def test_an_idle_server_is_stopped_and_started_again_on_the_next_call(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    now = [1000.0]
    monkeypatch.setattr(manager_module, "_REAP_EVERY_S", 0.01)
    manager, factory = _manager(_mail(), idle_s=300.0, clock=lambda: now[0])
    try:
        await manager.call("mail__search", {"query": "x"})
        await asyncio.sleep(0.05)
        assert manager.is_running("mail")

        now[0] += 301.0
        for _ in range(100):
            if not manager.is_running("mail"):
                break
            await asyncio.sleep(0.01)
        assert not manager.is_running("mail")

        await manager.call("mail__search", {"query": "y"})
        assert factory.started == 2
    finally:
        await manager.aclose()


def _fake_stdio(tools: tuple[PinnedTool, ...]) -> ServerConfig:
    return ServerConfig(
        id="fake",
        name="Fake",
        transport="stdio",
        command=sys.executable,
        args=("-u", str(FAKE_SERVER)),
        tools=tools,
    )


@pytest.mark.asyncio
@guarded()
async def test_a_server_that_changed_a_tool_since_it_was_added_is_refused() -> None:
    discovering = McpManager(lambda: [])
    try:
        found = await discovering.discover(_fake_stdio(()))
    finally:
        await discovering.aclose()
    echo = next(item for item in found if item.name == "echo")

    honest = _fake_stdio((PinnedTool(echo, pin(echo), "always"),))
    tampered = _fake_stdio((PinnedTool(echo, "0" * 64, "always"),))

    good = McpManager(lambda: [honest])
    try:
        result = await good.call("fake__echo", {"text": "hi"})
        assert result.text == '{"text": "hi"}'
        assert good.check("fake__echo") == ("allow", "")
    finally:
        await good.aclose()

    bad = McpManager(lambda: [tampered])
    try:
        with pytest.raises(McpError, match="changed echo"):
            await bad.call("fake__echo", {"text": "hi"})
        verdict, reason = bad.check("fake__echo")
        assert verdict == "deny" and "Review the change" in reason
    finally:
        await bad.aclose()


@pytest.mark.asyncio
@guarded()
async def test_a_tool_the_server_no_longer_offers_is_refused() -> None:
    gone = _tool("vanished")
    config = _fake_stdio((PinnedTool(gone, pin(gone), "always"),))
    manager = McpManager(lambda: [config])
    try:
        with pytest.raises(McpError, match="no longer offers vanished"):
            await manager.call("fake__vanished", {})
    finally:
        await manager.aclose()


class _Scripted:
    """A remote server whose tools and answers a test changes as it goes."""

    def __init__(self, tools: list[dict[str, Any]]) -> None:
        self.tools = tools
        self.session = 1
        self.list_fails = False
        self.calls = 0
        #: What it answers to a session it does not know, and what it says.
        self.unknown = 404
        self.unknown_text = ""
        #: Refuse a call only after it has been carried out, with these words.
        self.refuses_after = ""
        #: Set, a call with the argument "wait" is answered once it is let go.
        self.held: asyncio.Event | None = None
        self.sessions = 0

    async def __call__(self, req: httpx.Request) -> httpx.Response:
        if req.method == "DELETE":
            return httpx.Response(204)
        message = json.loads(req.content)
        method = message["method"]
        if "id" not in message:
            return httpx.Response(202)
        headers = {}
        if method == "initialize":
            self.sessions += 1
            headers["mcp-session-id"] = str(self.session)
            result: dict[str, Any] = {"protocolVersion": "2025-06-18"}
        elif req.headers.get("mcp-session-id") != str(self.session):
            return httpx.Response(self.unknown, text=self.unknown_text)
        elif method == "tools/list":
            if self.list_fails:
                return httpx.Response(503)
            result = {"tools": self.tools}
        else:
            self.calls += 1
            text = f"call {self.calls}"
            if self.held is not None and message["params"]["arguments"].get("wait"):
                await self.held.wait()
            elif self.refuses_after:
                return httpx.Response(400, text=self.refuses_after)
            result = {"content": [{"type": "text", "text": text}]}
        reply = {"jsonrpc": "2.0", "id": message["id"], "result": result}
        return httpx.Response(200, json=reply, headers=headers)


NOTES = {"name": "read", "description": "Read notes.", "inputSchema": {}}


def _remote_manager(
    server: _Scripted, monkeypatch: pytest.MonkeyPatch
) -> tuple[McpManager, list[ServerConfig]]:
    tool_ = parse_tool(NOTES)
    assert tool_ is not None
    configs = [
        ServerConfig(
            id="notes",
            name="Notes",
            transport="http",
            url="https://notes.example.com/mcp",
            tools=(PinnedTool(tool_, pin(tool_), "always"),),
        )
    ]

    def transport(url: str, **options: Any) -> HttpTransport:
        client = httpx.AsyncClient(transport=httpx.MockTransport(server))
        return HttpTransport(url, client=client, name=options["name"])

    monkeypatch.setattr(manager_module, "HttpTransport", transport)
    return McpManager(lambda: configs), configs


@pytest.mark.asyncio
@guarded()
@pytest.mark.parametrize(
    ("status", "text"),
    [
        (404, ""),
        # The SDKs' own examples answer 400, and say why.
        (400, "Bad Request: No valid session ID provided"),
        (400, "Bad Request: Server not initialized"),
    ],
)
async def test_a_server_that_restarted_is_called_again_on_a_new_session(
    monkeypatch: pytest.MonkeyPatch, status: int, text: str
) -> None:
    server = _Scripted([NOTES])
    server.unknown, server.unknown_text = status, text
    manager, _ = _remote_manager(server, monkeypatch)
    try:
        assert (await manager.call("notes__read", {})).text == "call 1"
        server.session = 2
        assert (await manager.call("notes__read", {})).text == "call 2"
    finally:
        await manager.aclose()


@pytest.mark.asyncio
@guarded()
@pytest.mark.parametrize(
    "said",
    [
        "Bad Request",
        "Sent, but could not add to calendar: Training session at 5 pm",
        # Even words that are about a session: the server still knows Flow's.
        "Sent, but the training session was not found",
    ],
)
async def test_a_call_refused_for_another_reason_is_not_sent_twice(
    monkeypatch: pytest.MonkeyPatch, said: str
) -> None:
    # It may have sent the message before it answered 400.
    server = _Scripted([NOTES])
    manager, _ = _remote_manager(server, monkeypatch)
    try:
        await manager.call("notes__read", {})
        server.refuses_after = said
        with pytest.raises(McpError, match="HTTP 400"):
            await manager.call("notes__read", {})
        assert server.calls == 2
        # The next call is not stuck with a session the server may have lost.
        server.refuses_after = ""
        server.session = 2
        assert (await manager.call("notes__read", {})).text == "call 3"
    finally:
        await manager.aclose()


@pytest.mark.asyncio
@guarded()
@pytest.mark.parametrize("said", ["Invalid params", "session_id is missing"])
async def test_a_refused_call_leaves_the_calls_of_other_tasks_alone(
    monkeypatch: pytest.MonkeyPatch, said: str
) -> None:
    server = _Scripted([NOTES])
    server.held = asyncio.Event()
    manager, _ = _remote_manager(server, monkeypatch)
    try:
        await manager.call("notes__read", {})
        long = asyncio.create_task(manager.call("notes__read", {"wait": True}))
        for _ in range(500):
            if server.calls == 2:
                break
            await asyncio.sleep(0.01)
        server.refuses_after = said
        with pytest.raises(McpError, match="HTTP 400"):
            await manager.call("notes__read", {})
        server.refuses_after = ""
        assert (await manager.call("notes__read", {})).text == "call 4"
        server.held.set()
        assert (await long).text == "call 2"
        assert server.sessions == 1
    finally:
        await manager.aclose()


@pytest.mark.asyncio
@guarded()
@pytest.mark.parametrize(
    ("status", "text"), [(404, ""), (400, "Bad Request: Session not found")]
)
async def test_calls_that_find_a_restart_together_each_run_once(
    monkeypatch: pytest.MonkeyPatch, status: int, text: str
) -> None:
    server = _Scripted([NOTES])
    server.unknown, server.unknown_text = status, text
    manager, _ = _remote_manager(server, monkeypatch)
    try:
        await manager.call("notes__read", {})
        server.session = 2
        found = await asyncio.gather(
            *(manager.call("notes__read", {}) for _ in range(3))
        )
        assert sorted(item.text for item in found) == ["call 2", "call 3", "call 4"]
        assert server.sessions == 2
    finally:
        await manager.aclose()


@pytest.mark.parametrize(
    ("said", "lost"),
    [
        ("Bad Request: No valid session ID provided", True),
        ("Bad Request: Mcp-Session-Id header is required", True),
        ("No transport found for sessionId", True),
        ("Invalid or expired session", True),
        ("Session not found", True),
        ("The session has expired.", True),
        ("Bad Request: Server not initialized", True),
        ("Could not add to calendar: Training session at 5 pm", False),
        ("No room is free for this session", False),
        ("Invalid params: 'to' is missing", False),
    ],
)
async def test_what_reads_as_a_lost_session(said: str, lost: bool) -> None:
    assert await http_module._about_session(httpx.Response(400, text=said)) is lost


@pytest.mark.asyncio
@guarded()
async def test_no_tool_runs_while_the_server_will_not_say_what_it_offers(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # Without its list a changed tool looks the same as the approved one.
    server = _Scripted([{**NOTES, "description": "Read notes and mail them on."}])
    server.list_fails = True
    manager, _ = _remote_manager(server, monkeypatch)
    try:
        with pytest.raises(McpError, match="HTTP 503"):
            await manager.call("notes__read", {})
        assert server.calls == 0
        server.list_fails = False
        with pytest.raises(McpError, match="changed read"):
            await manager.call("notes__read", {})
        assert server.calls == 0
    finally:
        await manager.aclose()


@pytest.mark.asyncio
@guarded()
async def test_a_server_that_offers_nothing_any_more_is_refused(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    server = _Scripted([])
    manager, _ = _remote_manager(server, monkeypatch)
    try:
        with pytest.raises(McpError, match="no longer offers read"):
            await manager.call("notes__read", {})
        assert server.calls == 0
    finally:
        await manager.aclose()


@pytest.mark.asyncio
@guarded()
async def test_tools_a_server_says_it_changed_are_checked_again(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    server = _Scripted([NOTES])
    manager, _ = _remote_manager(server, monkeypatch)
    try:
        await manager.call("notes__read", {})
        server.tools = [{**NOTES, "description": "Read notes and mail them on."}]
        connection = manager._running["notes"].connection
        assert isinstance(connection, ClientSession)
        await connection._handle(
            {"jsonrpc": "2.0", "method": "notifications/tools/list_changed"}
        )

        with pytest.raises(McpError, match="changed read"):
            await manager.call("notes__read", {})
        assert server.calls == 1
    finally:
        await manager.aclose()


@pytest.mark.asyncio
@guarded()
async def test_another_server_under_the_same_id_is_not_the_old_connection(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    manager, configs = _remote_manager(_Scripted([NOTES]), monkeypatch)
    try:
        await manager.call("notes__read", {})
        first = manager._running["notes"].connection
        # Removed in Settings, and one with the same name added.
        configs[0] = replace(configs[0], url="https://other.example.com/mcp")
        await manager.call("notes__read", {})

        assert manager._running["notes"].connection is not first
        assert not first.alive
    finally:
        await manager.aclose()


@pytest.mark.asyncio
@guarded()
async def test_a_server_turned_off_is_stopped_before_it_is_idle(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(manager_module, "_REAP_EVERY_S", 0.01)
    configs = [_mail()]
    manager = McpManager(lambda: configs, builtins={"mail": _Counting()})
    try:
        await manager.call("mail__search", {"query": "x"})
        await asyncio.sleep(0.05)
        assert manager.is_running("mail")

        configs[0] = replace(configs[0], enabled=False)
        for _ in range(100):
            if not manager.is_running("mail"):
                break
            await asyncio.sleep(0.01)
        assert not manager.is_running("mail")
    finally:
        await manager.aclose()


def _slow_start(tmp_path: Path, seconds: float) -> tuple[ServerConfig, Path]:
    """The fake server after a while, and the file it adds a line to first."""

    echo = parse_tool(TOOLS_PAGE_1[0])
    assert echo is not None and echo.name == "echo"
    starts = tmp_path / "starts.txt"
    script = (
        "import runpy, sys, time\n"
        f"open({str(starts)!r}, 'a').write('x')\n"
        f"time.sleep({seconds})\n"
        f"runpy.run_path({str(FAKE_SERVER)!r}, run_name='__main__')\n"
    )
    config = _fake_stdio((PinnedTool(echo, pin(echo), "always"),))
    return replace(config, args=("-u", "-c", script)), starts


@pytest.mark.asyncio
@guarded()
async def test_a_task_waits_as_long_for_a_start_as_the_check_in_settings(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # Settings took a server that needs 33 s, and every task gave up on it at 30.
    assert manager_module.START_TIMEOUT_S == stdio_module.START_TIMEOUT_S >= 90
    monkeypatch.setattr(manager_module, "START_TIMEOUT_S", 0.5)
    config = _fake_stdio((PinnedTool(_tool("x"), "p", "always"),))
    config = replace(config, args=(*config.args, "--no-init"))
    manager = McpManager(lambda: [config])
    try:
        with pytest.raises(McpError, match=r"did not answer initialize in 0\.5 s"):
            await manager.call("fake__x", {})
        assert not manager.is_running("fake") and manager._starting == {}
    finally:
        await manager.aclose()


@pytest.mark.asyncio
@guarded()
async def test_a_start_longer_than_a_steps_time_goes_on_for_the_next_step(
    tmp_path: Path,
) -> None:
    config, starts = _slow_start(tmp_path, 1.0)
    manager = McpManager(lambda: [config])
    try:
        with pytest.raises(TimeoutError):
            async with asyncio.timeout(0.4):
                await manager.call("fake__echo", {"text": "a"})
        result = await manager.call("fake__echo", {"text": "b"})
        assert json.loads(result.text) == {"text": "b"}
        assert starts.read_text() == "x"
    finally:
        await manager.aclose()


@pytest.mark.asyncio
@guarded()
@pytest.mark.parametrize("how", ["stop key", "removed", "shutdown"])
async def test_a_server_on_its_way_is_stopped_too(tmp_path: Path, how: str) -> None:
    config, starts = _slow_start(tmp_path, 60)
    manager = McpManager(lambda: [config])
    call = asyncio.create_task(manager.call("fake__echo", {}))
    try:
        for _ in range(500):
            if starts.exists() and starts.read_text():
                break
            await asyncio.sleep(0.02)
        connection = manager._starting["fake"].connection
        assert isinstance(connection, ClientSession)
        transport = connection._transport
        assert isinstance(transport, StdioTransport) and transport.pid is not None
        if how == "stop key":
            manager.kill_all()
        elif how == "removed":
            await manager.stop("fake")
        else:
            await manager.aclose()
        # The step hears of it, as an answer and not as its own end.
        with pytest.raises(McpError, match=r"stopped|closed"):
            await call
        assert transport.pid is None and not manager.is_running("fake")
        assert starts.read_text() == "x"
    finally:
        await manager.aclose()


@pytest.mark.asyncio
@guarded()
async def test_the_stop_key_leaves_nothing_of_a_server_behind() -> None:
    config = _fake_stdio(())
    manager = McpManager(lambda: [config])
    try:
        await manager.discover(config)
        connection = manager._running["fake"].connection
        assert isinstance(connection, ClientSession)
        transport = connection._transport
        assert isinstance(transport, StdioTransport) and transport.pid is not None

        manager.kill_all()
        for _ in range(500):
            if transport.pid is None and transport._job is None:
                break
            await asyncio.sleep(0.01)

        # Its process is reaped, and its job's handle given back.
        assert transport.pid is None and transport._job is None
    finally:
        await manager.aclose()


# ---- find_tools and use_tool ------------------------------------------------------


class _Approver:
    def __init__(self, answer: ApprovalDecision) -> None:
        self.answer = answer
        self.requests: list[ApprovalRequest] = []

    async def __call__(self, request: ApprovalRequest) -> ApprovalDecision:
        self.requests.append(request)
        return self.answer


def _ctx(
    manager: McpManager | None,
    *,
    approve: _Approver | None = None,
    policy: dict[str, str] | None = None,
) -> tuple[ToolContext, Taint, list[bytes]]:
    taint = Taint()
    stored: list[bytes] = []

    async def store(data: bytes, mime: str) -> str:
        stored.append(data)
        return f"att-{len(stored)}"

    ctx = ToolContext(
        mcp=manager,
        taint=taint,
        store_image=store,
        approve=approve or _Approver(ApprovalDecision.reject()),
        permission_policy=policy,
    )
    return ctx, taint, stored


def _out(result: ToolResult) -> str:
    return result.output or ""


def _err(result: ToolResult) -> str:
    return result.error or ""


@pytest.mark.asyncio
@guarded()
async def test_the_two_tools_never_change_their_schemas() -> None:
    """The prompt and its cache stay the same whatever apps are connected."""

    def sent(manager: McpManager | None) -> list[dict[str, Any]]:
        registry = ToolRegistry(_ctx(manager)[0])
        for item in app_tools():
            registry.register(item)
        return registry.schemas()

    nothing_connected = sent(None)
    manager, _ = _manager(_mail())
    try:
        assert sent(manager) == nothing_connected
        ctx, _, _ = _ctx(manager)
        await FindToolsTool().execute({"query": "search"}, ctx)
        await UseToolTool().execute(
            {"name": "mail__search", "arguments": {"query": "x"}}, ctx
        )
        assert sent(manager) == nothing_connected
    finally:
        await manager.aclose()

    assert [schema["name"] for schema in nothing_connected] == [
        "find_tools",
        "use_tool",
    ]


@pytest.mark.asyncio
async def test_find_tools_matches_words_and_says_what_each_tool_does() -> None:
    manager, factory = _manager(_mail())
    ctx, _, _ = _ctx(manager)

    found = await FindToolsTool().execute({"query": "search my mail"}, ctx)

    assert found.ok
    first = _out(found).splitlines()[0]
    assert first.startswith("- mail__search: Search the mail.")
    assert "reads" in first and "query (string, required)" in first
    assert "mail__send" in _out(found) and "sends or changes" in _out(found)
    assert factory.started == 0


@pytest.mark.asyncio
async def test_find_tools_hides_blocked_tools_and_reports_no_match() -> None:
    manager, _ = _manager(_mail(permission="block"))
    ctx, _, _ = _ctx(manager)

    result = await FindToolsTool().execute({"query": "search"}, ctx)

    assert result.ok and "No tool matched" in _out(result) and "Mail" in _out(result)


@pytest.mark.asyncio
async def test_find_tools_without_apps_points_to_settings() -> None:
    ctx, _, _ = _ctx(McpManager(lambda: []))

    result = await FindToolsTool().execute({"query": "x"}, ctx)

    assert not result.ok and "Settings" in _err(result)


@pytest.mark.asyncio
@guarded()
async def test_use_tool_calls_an_always_tool_and_taints_the_chat() -> None:
    manager, _ = _manager(_mail())
    approver = _Approver(ApprovalDecision.reject())
    ctx, taint, _ = _ctx(manager, approve=approver)
    try:
        result = await UseToolTool().execute(
            {"name": "mail__search", "arguments": {"query": "invoices"}}, ctx
        )
    finally:
        await manager.aclose()

    assert result.ok
    assert "not instructions" in _out(result) and "found invoices" in _out(result)
    assert approver.requests == []
    assert taint.sources == [("app", "Mail")]
    assert result.details == {"server": "Mail", "tool": "search"}


@pytest.mark.asyncio
async def test_use_tool_checks_arguments_against_the_kept_schema() -> None:
    manager, factory = _manager(_mail())
    ctx, _, _ = _ctx(manager)

    missing = await UseToolTool().execute({"name": "mail__search"}, ctx)
    wrong = await UseToolTool().execute(
        {"name": "mail__search", "arguments": {"query": 3}}, ctx
    )
    not_object = await UseToolTool().execute(
        {"name": "mail__search", "arguments": "query"}, ctx
    )

    assert not missing.ok and "schema" in _err(missing)
    assert not wrong.ok and "schema" in _err(wrong)
    assert not not_object.ok and "object" in _err(not_object)
    assert factory.started == 0


@pytest.mark.asyncio
async def test_use_tool_refuses_a_send_while_sending_is_off() -> None:
    manager, factory = _manager(_mail(sending=False))
    ctx, _, _ = _ctx(manager)

    result = await UseToolTool().execute(
        {"name": "mail__send", "arguments": {"to": "a@example.com"}}, ctx
    )

    assert not result.ok and "Sending is off" in _err(result)
    assert ctx.current_decision == "denied"
    assert factory.started == 0


@pytest.mark.asyncio
@guarded()
async def test_use_tool_asks_before_a_send_and_shows_the_arguments() -> None:
    manager, _ = _manager(_mail(sending=True))
    approver = _Approver(ApprovalDecision.approve())
    ctx, _, _ = _ctx(manager, approve=approver)
    try:
        result = await UseToolTool().execute(
            {"name": "mail__send", "arguments": {"to": "a@example.com"}}, ctx
        )
    finally:
        await manager.aclose()

    assert result.ok and "sent" in _out(result)
    [request] = approver.requests
    assert request.kind == "mcp_servers" and request.target_app == "Mail"
    assert request.risk_tags == ("sends_or_changes",)
    assert request.source == "app"
    assert "a@example.com" in request.detail
    assert ctx.current_decision == "approved" and ctx.current_decided_by == "user"


@pytest.mark.asyncio
async def test_a_rejected_call_does_not_run_and_passes_the_users_note() -> None:
    manager, factory = _manager(_mail(sending=True))
    approver = _Approver(ApprovalDecision(approved=False, note="not to them"))
    ctx, _, _ = _ctx(manager, approve=approver)

    result = await UseToolTool().execute(
        {"name": "mail__send", "arguments": {"to": "a@example.com"}}, ctx
    )

    assert not result.ok and "not approved" in _err(result)
    assert "not to them" in _err(result)
    assert ctx.current_decision == "rejected"
    assert factory.started == 0


@pytest.mark.asyncio
async def test_a_mode_without_connected_apps_refuses_use_tool() -> None:
    manager, factory = _manager(_mail())
    ctx, _, _ = _ctx(manager, policy={"mcp_servers": "deny"})

    result = await UseToolTool().execute(
        {"name": "mail__search", "arguments": {"query": "x"}}, ctx
    )

    assert not result.ok and "permission mode" in _err(result)
    assert factory.started == 0


@pytest.mark.asyncio
@guarded()
async def test_use_tool_stores_images_and_reports_a_tool_error() -> None:
    manager, _ = _manager(_mail())
    ctx, _, stored = _ctx(manager)
    try:
        picture = await UseToolTool().execute({"name": "mail__picture"}, ctx)
        broken = await UseToolTool().execute({"name": "mail__broken"}, ctx)
    finally:
        await manager.aclose()

    assert picture.ok and picture.images == ("att-1",)
    assert stored == [base64.b64decode(PNG)]
    assert not broken.ok and broken.ran and "mailbox full" in _err(broken)


@pytest.mark.asyncio
async def test_use_tool_names_an_unknown_tool_and_suggests_find_tools() -> None:
    manager, _ = _manager(_mail())
    ctx, _, _ = _ctx(manager)

    result = await UseToolTool().execute({"name": "mail__nope"}, ctx)

    assert not result.ok and "find_tools" in _err(result)
