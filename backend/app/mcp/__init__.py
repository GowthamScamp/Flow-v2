"""Flow's MCP client: the connection layer for apps (3.0, PLAN §5).

Connectors (Outlook, Teams, Slack, Gmail), servers the user adds, and Cua Driver
for computer use are all MCP servers. Flow speaks to them with this small client
of its own rather than the ``mcp`` SDK, which would add packages and import
time for the three methods Flow uses: ``initialize``, ``tools/list`` and
``tools/call``.

Nothing here is imported when the server starts (tests/test_light_startup.py):
a server is started the first time one of its tools is used.

- ``protocol``: JSON-RPC messages and the MCP shapes Flow reads.
- ``stdio``, ``http``, ``inprocess``: the three ways to reach a server.
- ``session``: one initialised connection: list tools, call one.
- ``oauth``: sign-in for a remote server (RFC 9728, 8414, 7591, PKCE).
- ``catalog``: tool names, pinned descriptions, and what a tool may do.
- ``manager``: the configured servers, started lazily, stopped when idle.
"""
