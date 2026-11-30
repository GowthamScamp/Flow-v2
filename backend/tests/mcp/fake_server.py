"""A small MCP server for the tests: newline-delimited JSON-RPC on stdio.

Run with ``sys.executable fake_server.py [options]``. It answers
``initialize``, ``tools/list`` (two pages, with a few unusable entries), and
``tools/call`` for the tools below. It writes what it saw to stderr, one line
each, so a test can read it back through ``StdioTransport.stderr_tail``:
``initialized``, ``started <tool>``, ``cancelled <id> <reason>``.

Options:
  --version V   answer ``initialize`` with protocol version V.
  --no-init     never answer ``initialize``.
  --noisy       write a line that is not JSON to stdout, and two to stderr,
                before reading anything.

Tools:
  echo          the arguments back, as JSON text.
  slow          waits ``seconds`` (default 30), then answers; a cancel stops it.
  error         a result with ``isError``.
  fail          a JSON-RPC error instead of a result.
  image         a text part and a PNG part.
  ping_me       pings the client and asks it for sampling first, then answers
                with what came back.
  changed       sends ``notifications/tools/list_changed``, then answers.
  junk          writes junk to stdout and a secret to stderr, then answers.
  spam          writes ``lines`` lines to stderr, then answers.
  env           the values of the environment variables ``names``.
  exit          exits at once, without answering.
"""

from __future__ import annotations

import json
import os
import sys
import threading
from typing import Any

PNG = "iVBORw0KGgo="

_out_lock = threading.Lock()
_timers: dict[object, threading.Timer] = {}
_client_answers: dict[object, threading.Event] = {}
_client_results: dict[object, dict[str, Any]] = {}


def write(message: dict[str, Any]) -> None:
    with _out_lock:
        sys.stdout.write(json.dumps(message) + "\n")
        sys.stdout.flush()


def raw(text: str) -> None:
    with _out_lock:
        sys.stdout.write(text + "\n")
        sys.stdout.flush()


def log(text: str) -> None:
    sys.stderr.write(text + "\n")
    sys.stderr.flush()


def answer(request_id: object, result: dict[str, Any]) -> None:
    write({"jsonrpc": "2.0", "id": request_id, "result": result})


def text(request_id: object, value: str, *, is_error: bool = False) -> None:
    result: dict[str, Any] = {"content": [{"type": "text", "text": value}]}
    if is_error:
        result["isError"] = True
    answer(request_id, result)


TOOLS_PAGE_1 = [
    {
        "name": "echo",
        "description": "Says back what it is given.",
        "inputSchema": {
            "type": "object",
            "properties": {"text": {"type": "string"}},
            "required": ["text"],
        },
        "annotations": {"readOnlyHint": True, "destructiveHint": False},
    },
    {"name": "slow", "description": "Takes its time."},
    {"name": "error", "description": "Always reports an error."},
    {"name": "fail", "description": "Answers with a protocol error."},
    {"name": "image", "description": "Returns a picture."},
    {"name": ""},
    "not a tool",
]
TOOLS_PAGE_2 = [
    {"name": "ping_me", "description": "Pings the client."},
    {"name": "changed", "description": "Says the tools changed."},
    {"name": "junk", "description": "Writes junk."},
    {"name": "spam", "description": "Writes lines to stderr."},
    {"name": "env", "description": "Reads the environment."},
    {"name": "exit", "description": "Exits."},
    {"name": 12},
]


def ask_client(request_id: object, method: str) -> dict[str, Any]:
    event = threading.Event()
    _client_answers[request_id] = event
    write({"jsonrpc": "2.0", "id": request_id, "method": method, "params": {}})
    event.wait(10)
    return _client_results.pop(request_id, {"timeout": True})


def call(request_id: object, params: dict[str, Any]) -> None:
    name = params.get("name")
    arguments = params.get("arguments") or {}
    log(f"started {name}")
    if name == "echo":
        text(request_id, json.dumps(arguments, sort_keys=True))
    elif name == "slow":
        seconds = float(arguments.get("seconds", 30))
        timer = threading.Timer(seconds, lambda: text(request_id, "slept"))
        _timers[request_id] = timer
        timer.daemon = True
        timer.start()
    elif name == "error":
        text(request_id, "it broke", is_error=True)
    elif name == "fail":
        write(
            {
                "jsonrpc": "2.0",
                "id": request_id,
                "error": {"code": -32000, "message": "no such thing"},
            }
        )
    elif name == "image":
        answer(
            request_id,
            {
                "content": [
                    {"type": "text", "text": "a picture"},
                    {"type": "image", "data": PNG, "mimeType": "image/png"},
                ]
            },
        )
    elif name == "ping_me":

        def run() -> None:
            pong = ask_client("srv-ping", "ping")
            sampling = ask_client("srv-sampling", "sampling/createMessage")
            text(request_id, json.dumps({"ping": pong, "sampling": sampling}))

        threading.Thread(target=run, daemon=True).start()
    elif name == "changed":
        write({"jsonrpc": "2.0", "method": "notifications/tools/list_changed"})
        text(request_id, "changed")
    elif name == "junk":
        raw("this is not json")
        raw("{also not json")
        log("Authorization: Bearer abcdefghijklmnopqrstuvwxyz0123")
        text(request_id, "junk written")
    elif name == "spam":
        for index in range(int(arguments.get("lines", 10))):
            log(f"line {index}")
        text(request_id, "spammed")
    elif name == "env":
        names = arguments.get("names") or []
        text(request_id, json.dumps({key: os.environ.get(key) for key in names}))
    elif name == "exit":
        sys.stdout.flush()
        os._exit(3)
    else:
        write(
            {
                "jsonrpc": "2.0",
                "id": request_id,
                "error": {"code": -32602, "message": f"no tool {name}"},
            }
        )


def main() -> None:
    # UTF-8 and bare newlines on Windows pipes too, as a real server would use.
    for stream in (sys.stdin, sys.stdout, sys.stderr):
        stream.reconfigure(encoding="utf-8", newline="\n")
    version = "2025-06-18"
    if "--version" in sys.argv:
        version = sys.argv[sys.argv.index("--version") + 1]
    no_init = "--no-init" in sys.argv
    if "--noisy" in sys.argv:
        raw("starting up, not json")
        log("noisy: starting")
        log("noisy: password=hunter2hunter2")

    for line in sys.stdin:
        if not line.strip():
            continue
        message = json.loads(line)
        method = message.get("method")
        request_id = message.get("id")
        if method is None:
            # A response to something this server asked the client.
            _client_results[request_id] = message
            event = _client_answers.pop(request_id, None)
            if event is not None:
                event.set()
        elif method == "initialize":
            log("init " + json.dumps(message.get("params"), sort_keys=True))
            if no_init:
                continue
            answer(
                request_id,
                {
                    "protocolVersion": version,
                    "capabilities": {"tools": {"listChanged": True}},
                    "serverInfo": {"name": "fake", "version": "1.0"},
                    "instructions": "Use me kindly.",
                },
            )
        elif method == "notifications/initialized":
            log("initialized")
        elif method == "notifications/cancelled":
            params = message.get("params") or {}
            cancelled = params.get("requestId")
            log(f"cancelled {cancelled} {params.get('reason')}")
            timer = _timers.pop(cancelled, None)
            if timer is not None:
                timer.cancel()
        elif method == "ping":
            answer(request_id, {})
        elif method == "tools/list":
            cursor = (message.get("params") or {}).get("cursor")
            if cursor == "page-2":
                answer(request_id, {"tools": TOOLS_PAGE_2})
            else:
                answer(request_id, {"tools": TOOLS_PAGE_1, "nextCursor": "page-2"})
        elif method == "tools/call":
            call(request_id, message.get("params") or {})
        elif request_id is not None:
            write(
                {
                    "jsonrpc": "2.0",
                    "id": request_id,
                    "error": {"code": -32601, "message": f"no method {method}"},
                }
            )
    log("stdin closed")


if __name__ == "__main__":
    main()
