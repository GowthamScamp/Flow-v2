"""Computer use: Work looks at and acts in the user's apps (3.0, PLAN §3).

Through Cua Driver, a bundled MCP server that reads each window's UI
Automation tree and acts on its elements without taking the user's focus.
Nothing here is imported when the server starts (tests/test_light_startup.py).

- ``desktop``: what the computer-use tools need from a driver (the contract),
  and ``get_desktop()`` / ``shutdown_desktop()``, the one driver of this
  process.
- ``driver``: ``CuaDesktop``, the contract over Cua Driver.
"""
