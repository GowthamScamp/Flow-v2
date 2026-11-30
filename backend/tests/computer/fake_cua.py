"""A stand-in for Cua Driver: an MCP server on stdio with its real tool names.

Run as ``python -I fake_cua.py mcp --direct``. What it shows comes from the
JSON file named by ``FAKE_CUA_SCENARIO``; every call it gets, and how it was
started, is appended to ``FAKE_CUA_LOG`` as JSON lines. It touches nothing on
the desktop: it only answers.

Scenario keys:
- ``windows``: list_windows records (window_id, pid, app_name, title, ...);
- ``elements``: window id -> get_window_state elements;
- ``results``: tool name -> structured result for that tool's calls;
- ``errors``: tool name -> text of an error result;
- ``hang``: tool names that never answer.
"""

from __future__ import annotations

import json
import os
import sys
import time

PNG_1X1 = (
    "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mP8z8BQDwAEhQGAhKmMIQAAAABJ"
    "RU5ErkJggg=="
)
TOOLS = (
    "list_apps",
    "list_windows",
    "get_window_state",
    "click",
    "double_click",
    "right_click",
    "type_text",
    "press_key",
    "hotkey",
    "scroll",
    "bring_to_front",
    "launch_app",
)


def log(entry: dict[str, object]) -> None:
    path = os.environ.get("FAKE_CUA_LOG")
    if path:
        with open(path, "a", encoding="utf-8") as handle:
            handle.write(json.dumps(entry) + "\n")


def scenario() -> dict[str, object]:
    path = os.environ.get("FAKE_CUA_SCENARIO")
    if not path:
        return {}
    with open(path, encoding="utf-8") as handle:
        loaded = json.load(handle)
    return loaded if isinstance(loaded, dict) else {}


def write(message: dict[str, object]) -> None:
    sys.stdout.write(json.dumps(message) + "\n")
    sys.stdout.flush()


def result(structured: dict[str, object], *, text: str = "", image: bool = False):
    content: list[dict[str, object]] = [
        {"type": "text", "text": text or json.dumps(structured)[:2000]}
    ]
    if image:
        content.append({"type": "image", "data": PNG_1X1, "mimeType": "image/png"})
    return {"content": content, "structuredContent": structured, "isError": False}


def main() -> None:
    log(
        {
            "started": sys.argv[1:],
            "env": {k: v for k, v in os.environ.items() if k.startswith("CUA_")},
            "cwd": os.getcwd(),
        }
    )
    snapshots = 0
    for line in sys.stdin:
        if not line.strip():
            continue
        message = json.loads(line)
        method = message.get("method")
        request_id = message.get("id")
        if method == "initialize":
            write(
                {
                    "jsonrpc": "2.0",
                    "id": request_id,
                    "result": {
                        "protocolVersion": message["params"]["protocolVersion"],
                        "capabilities": {"tools": {}},
                        "serverInfo": {"name": "cua-driver", "version": "0.68.1"},
                        "instructions": "cua-driver: background GUI automation.",
                    },
                }
            )
            continue
        if method == "tools/list":
            tools = [
                {"name": name, "description": name, "inputSchema": {"type": "object"}}
                for name in TOOLS
            ]
            write({"jsonrpc": "2.0", "id": request_id, "result": {"tools": tools}})
            continue
        if method != "tools/call":
            if request_id is not None:
                write({"jsonrpc": "2.0", "id": request_id, "result": {}})
            continue
        name = message["params"]["name"]
        args = message["params"].get("arguments") or {}
        log({"call": name, "args": args})
        plan = scenario()
        if name in (plan.get("hang") or []):
            time.sleep(3600)
        errors = plan.get("errors") or {}
        if isinstance(errors, dict) and name in errors:
            body = {
                "content": [{"type": "text", "text": errors[name]}],
                "isError": True,
            }
            write({"jsonrpc": "2.0", "id": request_id, "result": body})
            continue
        canned = (plan.get("results") or {}).get(name)
        if name == "list_windows":
            answer = result({"windows": plan.get("windows") or []})
        elif name == "get_window_state":
            snapshots += 1
            window = str(args.get("window_id"))
            elements = (plan.get("elements") or {}).get(window, [])
            answer = result(
                {
                    "snapshot_id": f"s{snapshots:08x}",
                    "window_id": args.get("window_id"),
                    "pid": args.get("pid"),
                    "elements": elements,
                    "truncated": False,
                },
                image=bool(args.get("include_screenshot")),
            )
        elif isinstance(canned, dict):
            answer = result(canned)
        else:
            answer = result(
                {"effect": "confirmed", "summary": f"{name} done", "error": None}
            )
        write({"jsonrpc": "2.0", "id": request_id, "result": answer})


if __name__ == "__main__":
    main()
