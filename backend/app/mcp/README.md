# backend/app/mcp

Flow's MCP client (ADR-073): the connection layer for apps. A small client of Flow's own on
packages Flow already ships, not the `mcp` SDK. Servers start when first used and stop when idle,
and the model reaches their tools only through Work's `find_tools` and `use_tool`.

| Module         | What it does                                                                     |
| -------------- | -------------------------------------------------------------------------------- |
| `protocol.py`  | JSON-RPC 2.0 messages and the MCP shapes Flow reads (spec 2025-06-18)            |
| `session.py`   | One initialised connection to a server: list its tools, call one                 |
| `stdio.py`     | A server Flow starts itself, in a Job Object, over stdin and stdout              |
| `http.py`      | A remote server over Streamable HTTP                                             |
| `inprocess.py` | Servers that run inside Flow: the built-in connectors                            |
| `oauth.py`     | Signing in to a remote server (discovery, PKCE, a loopback redirect, refresh)    |
| `catalog.py`   | What the model may know of a server's tools and what each may do; pinned by hash |
| `manager.py`   | The configured servers: started when first used, stopped when idle               |
| `runtime.py`   | The manager for this Flow process, built from the servers in settings            |

Per-tool permissions are Always, Ask or Block; a tool that sends is blocked until Sending is on,
and a changed tool description needs review. Tests, with a fake server, are in
[`../../tests/mcp/`](../../tests/mcp/).

## Tests

From the repository root:

```powershell
backend/.venv/Scripts/python.exe -m pytest backend/tests/mcp -q
```

[Up: backend/app](../README.md) · [Threat model](../../../docs/v3/THREAT_MODEL.md)
