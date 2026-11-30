"""Flow's browser for this Flow process (3.0, PLAN §4).

One browser serves every Work conversation, as one MCP manager does: it is
made on first use, and making it starts nothing, since Edge starts on the
first call that needs a page (edge.py). The stop key reaches it, and the
server's shutdown closes it.
"""

from __future__ import annotations

from collections.abc import Callable
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from .edge import EdgeBrowser
    from .session import BrowserSession

_BROWSER: EdgeBrowser | None = None
_UNHOOK: Callable[[], None] | None = None


def get_browser() -> BrowserSession:
    """The process's browser, made on first use."""

    global _BROWSER, _UNHOOK
    if _BROWSER is None:
        from ..stop_all import register_stop_hook
        from .edge import EdgeBrowser

        _BROWSER = EdgeBrowser()
        _UNHOOK = register_stop_hook(_BROWSER.stop, name="browser")
    return _BROWSER


async def shutdown_browser() -> None:
    """Close Flow's browser, for the server's own shutdown."""

    global _BROWSER, _UNHOOK
    browser, _BROWSER = _BROWSER, None
    if _UNHOOK is not None:
        _UNHOOK()
        _UNHOOK = None
    if browser is not None:
        await browser.aclose()


__all__ = ["get_browser", "shutdown_browser"]
