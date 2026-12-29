# backend/tests/mcp

Tests of the MCP client ([`../../app/mcp/`](../../app/mcp/README.md)): the protocol, sessions, the
stdio transport against `fake_server.py` (a small MCP server on stdio), Streamable HTTP against a
local app, the in-process servers, sign-in and the manager. `helpers.py` gives every async test a
time limit.

```powershell
backend/.venv/Scripts/python.exe -m pytest backend/tests/mcp -q
```

[Up: backend/tests](../README.md)
