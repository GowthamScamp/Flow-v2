"""A session over stdio with a real server process (mcp/stdio.py, session.py).

The server is tests/mcp/fake_server.py, run with this interpreter. It writes
what it saw to stderr, which the transport keeps, so each test reads the
server's side of the conversation back from ``stderr_tail``.
"""

from __future__ import annotations

import asyncio
import json
import sys
import time
from collections.abc import AsyncIterator, Awaitable, Callable, Mapping
from pathlib import Path

import pytest

from app.mcp import session as session_module
from app.mcp import stdio as stdio_module
from app.mcp.protocol import (
    ImageContent,
    McpClosed,
    McpError,
    McpTimeout,
    ToolHints,
)
from app.mcp.session import ClientSession
from app.mcp.stdio import STDERR_LINES, StdioTransport
from tests.mcp.helpers import guarded

FAKE_SERVER = Path(__file__).with_name("fake_server.py")

Open = Callable[..., Awaitable[tuple[ClientSession, StdioTransport]]]


def _transport(*options: str, env: Mapping[str, str] | None = None) -> StdioTransport:
    return StdioTransport(
        sys.executable, ["-u", str(FAKE_SERVER), *options], env=env, name="fake"
    )


async def _until(
    check: Callable[[], bool], *, timeout_s: float = 10.0, what: str = ""
) -> None:
    deadline = time.monotonic() + timeout_s
    while not check():
        if time.monotonic() > deadline:
            raise AssertionError(f"timed out waiting for {what or check}")
        await asyncio.sleep(0.02)


def _logged(transport: StdioTransport, text: str) -> Callable[[], bool]:
    return lambda: any(text in line for line in transport.stderr_tail(STDERR_LINES))


@pytest.fixture
async def opened() -> AsyncIterator[Open]:
    """Open a session with the fake server; every one is closed afterwards."""

    sessions: list[ClientSession] = []

    async def make(
        *options: str,
        env: Mapping[str, str] | None = None,
        request_timeout_s: float = 10.0,
        start: bool = True,
    ) -> tuple[ClientSession, StdioTransport]:
        transport = _transport(*options, env=env)
        session = ClientSession(
            transport, name="fake", request_timeout_s=request_timeout_s
        )
        sessions.append(session)
        if start:
            await session.open()
        return session, transport

    yield make
    for session in sessions:
        await asyncio.wait_for(session.close(), 20)


# ---- the handshake --------------------------------------------------------------


@guarded()
async def test_initialize_then_initialized(opened: Open) -> None:
    session, transport = await opened()

    assert session.alive
    assert session.server_name == "fake"
    assert session.instructions == "Use me kindly."
    assert session.protocol_version == "2025-06-18"
    assert transport.pid is not None
    await _until(_logged(transport, "initialized"), what="initialized")

    lines = transport.stderr_tail(STDERR_LINES)
    init = next(line for line in lines if line.startswith("init "))
    assert json.loads(init.removeprefix("init ")) == {
        "capabilities": {},
        "clientInfo": {"name": "Flow", "version": "3.0"},
        "protocolVersion": "2025-06-18",
    }
    # The notification follows the answer, never comes before it.
    assert lines.index(init) < lines.index("initialized")


@guarded()
async def test_open_twice_is_one_handshake(opened: Open) -> None:
    session, transport = await opened()

    await session.open()

    await _until(_logged(transport, "initialized"))
    inits = [line for line in transport.stderr_tail(STDERR_LINES) if "init " in line]
    assert len(inits) == 1


@guarded()
async def test_an_older_supported_version_is_accepted(opened: Open) -> None:
    session, _ = await opened("--version", "2024-11-05")

    assert session.protocol_version == "2024-11-05"


@guarded()
async def test_a_version_flow_does_not_speak_is_refused_and_closed(
    opened: Open,
) -> None:
    session, transport = await opened("--version", "1999-01-01", start=False)

    with pytest.raises(McpError, match="1999-01-01"):
        await session.open()

    assert not session.alive
    assert not transport.alive


@guarded()
async def test_a_server_that_never_initializes_times_out_and_is_told(
    opened: Open,
) -> None:
    session, transport = await opened("--no-init", request_timeout_s=0.3, start=False)

    with pytest.raises(McpTimeout, match="initialize"):
        await session.open()

    assert not session.alive
    await _until(_logged(transport, "cancelled 1 timed out"))


@guarded()
async def test_a_command_that_does_not_exist_is_an_mcp_error() -> None:
    transport = StdioTransport("flow-no-such-command-for-tests", name="ghost")
    session = ClientSession(transport, name="ghost")

    with pytest.raises(McpError, match="could not be started"):
        await session.open()

    assert not transport.alive
    await session.close()


@guarded()
async def test_sending_before_start_says_it_is_not_running() -> None:
    transport = _transport()

    with pytest.raises(McpClosed):
        await transport.send({"jsonrpc": "2.0", "method": "x"})
    assert [message async for message in transport.messages()] == []
    await transport.close()


# ---- tools -----------------------------------------------------------------------


@guarded()
async def test_tools_are_listed_across_pages(opened: Open) -> None:
    session, _ = await opened()

    tools = await session.list_tools()

    assert [tool.name for tool in tools] == [
        "echo",
        "slow",
        "error",
        "fail",
        "image",
        "ping_me",
        "changed",
        "junk",
        "spam",
        "env",
        "exit",
    ]
    echo = tools[0]
    assert echo.input_schema["required"] == ["text"]
    assert echo.hints == ToolHints(read_only=True, destructive=False)
    assert session.tools_changed is False


@guarded()
async def test_at_most_max_tools_are_read(
    opened: Open, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(session_module, "MAX_TOOLS", 3)
    session, _ = await opened()

    assert [tool.name for tool in await session.list_tools()] == [
        "echo",
        "slow",
        "error",
    ]


@guarded()
async def test_a_call_and_its_result(opened: Open) -> None:
    session, _ = await opened()

    result = await session.call_tool("echo", {"text": "naïve"})

    assert json.loads(result.text) == {"text": "naïve"}
    assert result.is_error is False


@guarded()
async def test_a_tool_error_is_a_result_and_a_protocol_error_raises(
    opened: Open,
) -> None:
    session, _ = await opened()

    reported = await session.call_tool("error", {})
    assert reported.is_error is True
    assert reported.text == "it broke"

    with pytest.raises(McpError, match="no such thing") as raised:
        await session.call_tool("fail", {})
    assert raised.value.code == -32000


@guarded()
async def test_an_image_comes_back_with_its_text(opened: Open) -> None:
    session, _ = await opened()

    result = await session.call_tool("image", {})

    assert result.text == "a picture"
    assert result.images == (ImageContent("iVBORw0KGgo=", "image/png"),)


@guarded()
async def test_the_server_may_ping_and_is_refused_anything_else(
    opened: Open,
) -> None:
    session, _ = await opened()

    result = await session.call_tool("ping_me", {})

    answers = json.loads(result.text)
    assert answers["ping"] == {"jsonrpc": "2.0", "id": "srv-ping", "result": {}}
    assert answers["sampling"]["id"] == "srv-sampling"
    assert answers["sampling"]["error"]["code"] == -32601
    assert "sampling/createMessage" in answers["sampling"]["error"]["message"]


@guarded()
async def test_list_changed_is_noted_until_the_tools_are_listed_again(
    opened: Open,
) -> None:
    session, _ = await opened()
    assert session.tools_changed is False

    await session.call_tool("changed", {})
    assert session.tools_changed is True

    await session.list_tools()
    assert session.tools_changed is False


# ---- time limits, stopping and ending ------------------------------------------


@guarded()
async def test_a_call_that_times_out_is_cancelled_at_the_server(
    opened: Open,
) -> None:
    session, transport = await opened()

    started = time.monotonic()
    with pytest.raises(McpTimeout, match=r"did not answer tools/call in 0\.3 s"):
        await session.call_tool("slow", {}, timeout_s=0.3)
    assert time.monotonic() - started < 5

    await _until(_logged(transport, "timed out"), what="the cancel")
    cancel = next(
        line for line in transport.stderr_tail(STDERR_LINES) if "cancelled" in line
    )
    assert cancel == "cancelled 2 timed out"
    # The session goes on working.
    assert json.loads((await session.call_tool("echo", {"text": "a"})).text)


@guarded()
async def test_a_stopped_call_is_cancelled_at_the_server(opened: Open) -> None:
    session, transport = await opened()

    call = asyncio.create_task(session.call_tool("slow", {}))
    await _until(_logged(transport, "started slow"))
    call.cancel()

    with pytest.raises(asyncio.CancelledError):
        await call
    await _until(_logged(transport, "cancelled 2 stopped"), what="the cancel")
    assert session.alive


@guarded()
async def test_a_slow_call_answers_when_given_the_time(opened: Open) -> None:
    session, _ = await opened()

    result = await session.call_tool("slow", {"seconds": 0.1}, timeout_s=10)

    assert result.text == "slept"


@guarded()
async def test_a_server_that_exits_mid_call_fails_it_at_once(opened: Open) -> None:
    session, transport = await opened()
    waiting = asyncio.create_task(session.call_tool("slow", {}))
    await _until(_logged(transport, "started slow"))

    started = time.monotonic()
    with pytest.raises(McpClosed):
        await session.call_tool("exit", {}, timeout_s=60)
    with pytest.raises(McpClosed):
        await waiting
    assert time.monotonic() - started < 10

    await _until(lambda: not session.alive, what="the session to end")
    with pytest.raises(McpClosed):
        await session.call_tool("echo", {"text": "x"})


@guarded()
async def test_kill_ends_the_server_and_fails_waiting_calls(opened: Open) -> None:
    session, transport = await opened()
    call = asyncio.create_task(session.call_tool("slow", {}))
    await _until(_logged(transport, "started slow"))

    session.kill()

    with pytest.raises(McpClosed, match="stopped"):
        await asyncio.wait_for(call, 1)
    assert not session.alive
    await _until(lambda: not transport.alive, what="the process to end")


@guarded()
async def test_close_ends_the_process_and_fails_waiting_calls(opened: Open) -> None:
    session, transport = await opened()
    process = transport._process
    assert process is not None
    call = asyncio.create_task(session.call_tool("slow", {}))
    await _until(_logged(transport, "started slow"))

    await session.close()

    with pytest.raises(McpClosed):
        await call
    assert process.returncode is not None
    assert not transport.alive and not session.alive
    assert transport.pid is None


@guarded()
async def test_close_is_safe_twice_and_before_open() -> None:
    transport = _transport()
    session = ClientSession(transport, name="fake")

    await session.close()
    await session.open()
    await session.close()
    await session.close()

    assert not session.alive


# ---- what the server writes besides messages -----------------------------------


@guarded()
async def test_junk_on_stdout_is_kept_with_stderr(opened: Open) -> None:
    session, transport = await opened()

    result = await session.call_tool("junk", {})

    assert result.text == "junk written"
    tail = transport.stderr_tail(STDERR_LINES)
    assert "this is not json" in tail
    assert "{also not json" in tail
    assert session.alive


@guarded()
async def test_noise_before_the_handshake_does_not_break_it(opened: Open) -> None:
    session, transport = await opened("--noisy")

    assert session.alive
    await _until(_logged(transport, "noisy: starting"))
    assert "starting up, not json" in transport.stderr_tail(STDERR_LINES)


@guarded()
async def test_stderr_is_redacted(opened: Open) -> None:
    session, transport = await opened("--noisy")

    await session.call_tool("junk", {})
    await _until(_logged(transport, "Authorization"), what="the secret line")
    await _until(_logged(transport, "noisy: password"))

    text = "\n".join(transport.stderr_tail(STDERR_LINES))
    assert "abcdefghijklmnopqrstuvwxyz0123" not in text
    assert "hunter2hunter2" not in text
    assert "[REDACTED]" in text


@guarded()
async def test_stderr_is_bounded_to_its_last_lines(opened: Open) -> None:
    session, transport = await opened()

    await session.call_tool("spam", {"lines": STDERR_LINES + 100})
    await _until(_logged(transport, f"line {STDERR_LINES + 99}"))

    tail = transport.stderr_tail(STDERR_LINES * 5)
    assert len(tail) == STDERR_LINES
    assert tail[-1] == f"line {STDERR_LINES + 99}"
    assert transport.stderr_tail(3) == tail[-3:]


@guarded()
async def test_a_line_over_the_limit_ends_the_reader_and_the_session(
    opened: Open, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(stdio_module, "MAX_MESSAGE_BYTES", 4_096)
    session, _ = await opened()

    with pytest.raises(McpError, match="longer than 16 MB"):
        await session.call_tool("echo", {"text": "x" * 10_000}, timeout_s=10)
    # Nothing reads the server any more, so the session is over rather than
    # leaving each later call to wait out its time limit.
    assert not session.alive
    started = time.monotonic()
    with pytest.raises(McpClosed):
        await session.call_tool("echo", {"text": "x"}, timeout_s=10)
    assert time.monotonic() - started < 1


@guarded()
async def test_the_environment_has_no_credentials_but_those_given(
    opened: Open, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("FLOW_FAKE_API_KEY", "from-flow")
    monkeypatch.setenv("FLOW_FAKE_PLAIN", "plain")
    session, _ = await opened(env={"FLOW_FAKE_GIVEN_TOKEN": "given"})

    result = await session.call_tool(
        "env",
        {"names": ["FLOW_FAKE_API_KEY", "FLOW_FAKE_PLAIN", "FLOW_FAKE_GIVEN_TOKEN"]},
    )

    assert json.loads(result.text) == {
        "FLOW_FAKE_API_KEY": None,
        "FLOW_FAKE_PLAIN": "plain",
        "FLOW_FAKE_GIVEN_TOKEN": "given",
    }


@guarded()
async def test_a_server_gets_nothing_the_desktop_app_sets_for_flow(
    opened: Open, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("DATA_DIR", "C:/Users/me/AppData/Roaming/code-chat/data")
    monkeypatch.setenv("FLOW_INSTALLED", "1")
    names = ["DATA_DIR", "FLOW_INSTALLED"]

    session, _ = await opened()
    result = await session.call_tool("env", {"names": names})
    assert json.loads(result.text) == dict.fromkeys(names)

    # A DATA_DIR the user wrote into the server's own settings is the server's.
    session, _ = await opened(env={"DATA_DIR": "D:/notes"})
    result = await session.call_tool("env", {"names": names})
    assert json.loads(result.text) == {"DATA_DIR": "D:/notes", "FLOW_INSTALLED": None}


# ---- a launcher that is a batch file, as npx is on Windows ----------------------


@pytest.mark.skipif(sys.platform != "win32", reason="cmd.exe reads batch files")
@guarded()
async def test_a_batch_file_gets_its_arguments_whole(tmp_path: Path) -> None:
    folder = tmp_path / "a folder"
    folder.mkdir()
    server = folder / "server.py"
    server.write_text(
        "import json, sys\n"
        "for line in sys.stdin:\n"
        "    message = json.loads(line)\n"
        "    if 'id' in message:\n"
        "        result = {'protocolVersion': '2025-06-18',\n"
        "                  'instructions': json.dumps(sys.argv[1:])}\n"
        "        reply = {'jsonrpc': '2.0', 'id': message['id'], 'result': result}\n"
        "        print(json.dumps(reply), flush=True)\n",
        encoding="utf-8",
    )
    launcher = folder / "launch.cmd"
    launcher.write_text(
        f'@echo off\r\n"{sys.executable}" "{server}" %*\r\n', encoding="utf-8"
    )
    arguments = [
        "https://host/sse?a=1&b=2",
        "C:\\My Docs\\",
        "x|y",
        "p^q",
        "100%",
        "%PATH%",
        'say "hi" & go',
        "plain",
        "",
    ]
    session = ClientSession(StdioTransport(str(launcher), arguments), name="batch")
    try:
        await session.open()
        assert json.loads(session.instructions) == arguments
    finally:
        await session.close()


def test_only_a_batch_file_with_such_an_argument_goes_through_the_shell() -> None:
    line = stdio_module.batch_command_line

    assert line(r"C:\node\npx.cmd", ["-y", "a package", r"C:\My Docs"]) is None
    assert line(r"C:\python.exe", ["a&b"]) is None
    assert line(r"C:\node\npx.CMD", ["a&b"]) == r'"C:\node\npx.CMD" "a&b"'
    with pytest.raises(McpError, match="line break"):
        line("x.bat", ["a\nb"])


@guarded(15)
async def test_a_server_that_stops_reading_ends_the_call_at_its_time_limit() -> None:
    # It answers initialize, then never reads its stdin again.
    code = (
        "import json, sys, time\n"
        "message = json.loads(sys.stdin.readline())\n"
        "result = {'protocolVersion': '2025-06-18'}\n"
        "reply = {'jsonrpc': '2.0', 'id': message['id'], 'result': result}\n"
        "print(json.dumps(reply), flush=True)\n"
        "time.sleep(60)\n"
    )
    session = ClientSession(
        StdioTransport(sys.executable, ["-u", "-c", code]), name="deaf"
    )
    try:
        await session.open()
        with pytest.raises(McpTimeout):
            await session.call_tool("echo", {"text": "x" * 4_000_000}, timeout_s=0.3)
    finally:
        await session.close()


@pytest.mark.parametrize(
    ("printed", "kept"),
    [
        ("raw -----BEGIN KEY-----", "raw [secret]"),
        ("MIIabc123secretline", "[secret]"),
        ("env was {'v': 'pa\"ss\\\\word\\'9'}", "env was {'v': '[secret]'}"),
        ('env was {"v": "pa\\"ss\\\\word\'9"}', 'env was {"v": "[secret]"}'),
        ("server is starting", "server is starting"),
    ],
)
def test_a_secret_is_hidden_however_a_server_prints_it(printed: str, kept: str) -> None:
    """A key file is printed a line at a time, and a settings dump quotes it."""

    key = "-----BEGIN KEY-----\nMIIabc123secretline\n-----END KEY-----"
    transport = StdioTransport("x", secrets=[key, "pa\"ss\\word'9", "s"])
    transport._keep_stderr(printed)
    assert transport.stderr_tail() == [kept]


def test_a_secret_with_spaces_is_not_half_shown() -> None:
    # Google's app passwords have them. The general rule took "abcd" for the
    # password and showed the rest, in Settings.
    transport = StdioTransport(
        "server",
        env={"MAIL_PASSWORD": "abcd efgh ijkl mnop", "USER": "ana"},
        secrets=["abcd efgh", "abcd efgh ijkl mnop"],
    )

    transport._keep_stderr("Login of ana failed with password: abcd efgh ijkl mnop\n")

    (line,) = transport.stderr_tail()
    assert "ana failed" in line
    assert not any(part in line for part in ("abcd", "efgh", "ijkl", "mnop"))
