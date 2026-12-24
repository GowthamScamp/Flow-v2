"""What Flow's browser tools need from a browser (3.0, PLAN §4).

Implemented over the Chrome DevTools Protocol for the Edge that Flow starts
with its own profile (edge.py); tests use a fake. A page is seen as an
accessibility snapshot whose nodes have refs, and acted on by ref.

``get_browser()`` is the one browser of this Flow process and
``shutdown_browser()`` closes it when Flow ends.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from typing import Literal, Protocol

BrowserAction = Literal["click", "type", "select", "press", "scroll", "back"]

#: Whose page a call without a task works on.
SHARED_TASK = "flow"

#: How many elements a snapshot holds unless the caller asks for fewer.
MAX_NODES = 120


@dataclass(frozen=True)
class PageNode:
    ref: str
    role: str
    name: str
    value: str = ""
    is_password: bool = False
    #: Filled in by ``describe``: what the buttons of the form this element
    #: belongs to say, whether that form asks for a password, whether this
    #: element submits it, and whether Enter here may send what was typed (a
    #: multi-line box or an editable area, as in a chat).
    form_submit: str = ""
    form_has_password: bool = False
    is_submit: bool = False
    multiline: bool = False


@dataclass(frozen=True)
class PageSnapshot:
    url: str
    title: str
    nodes: tuple[PageNode, ...]
    #: The page's visible text, shortened.
    text_excerpt: str
    screenshot_png: bytes | None = None
    #: More elements matched than ``nodes`` holds.
    truncated: bool = False
    #: What happened since the last look that the page caused: a dialog it
    #: showed, a page or a download that was refused. Page text: data.
    notes: tuple[str, ...] = ()


@dataclass(frozen=True)
class ElementInfo:
    """Where the tab is, and one element of it as it is now."""

    url: str
    #: None when ``describe(None)`` finds nothing focused.
    node: PageNode | None


@dataclass(frozen=True)
class BrowserActResult:
    ok: bool
    message: str = ""
    #: Where the page went, when the action navigated.
    navigated_to: str | None = None
    #: As PageSnapshot.notes.
    notes: tuple[str, ...] = ()


class BrowserSession(Protocol):
    """Flow's browser for one Flow process: started on first use.

    ``task`` says whose page a call works on. Each task has a tab of its own
    and reaches no other: with no page of its own, a look or an act fails.

    ``downloads_to`` is a folder the user granted Edit for, or None: with
    None the browser refuses every download.
    """

    async def open(
        self, url: str, *, downloads_to: str | None = None, task: str = SHARED_TASK
    ) -> PageSnapshot:
        """Load ``url`` (public http and https only) and look at it."""
        ...

    async def snapshot(
        self,
        *,
        find: str | None = None,
        screenshot: bool = False,
        max_nodes: int = MAX_NODES,
        task: str = SHARED_TASK,
    ) -> PageSnapshot: ...

    async def describe(
        self, ref: str | None, *, task: str = SHARED_TASK
    ) -> ElementInfo:
        """The element ``ref`` names as it is now, or the focused one for None."""
        ...

    async def act(
        self,
        ref: str | None,
        action: BrowserAction,
        *,
        text: str | None = None,
        downloads_to: str | None = None,
        task: str = SHARED_TASK,
    ) -> BrowserActResult: ...

    async def show(self, *, task: str = SHARED_TASK) -> None:
        """Bring the task's page to the front, for the user to go on in it."""
        ...

    def stop(self) -> None:
        """The stop key: interrupt whatever the browser is doing, now."""
        ...

    async def aclose(self) -> None: ...


_BROWSER: BrowserSession | None = None
_UNREGISTER: Callable[[], None] | None = None


def get_browser() -> BrowserSession:
    """This process's browser, made on first use. Cheap: Edge starts with the
    first ``open``. The stop key reaches it from the moment it exists."""

    global _BROWSER, _UNREGISTER
    if _BROWSER is None:
        from ..stop_all import register_stop_hook
        from .edge import EdgeBrowser

        browser = EdgeBrowser()
        _UNREGISTER = register_stop_hook(browser.stop, name="Flow's browser")
        _BROWSER = browser
    return _BROWSER


async def shutdown_browser() -> None:
    """Close this process's browser if it was made (at Flow's shutdown)."""

    global _BROWSER, _UNREGISTER
    browser, _BROWSER = _BROWSER, None
    unregister, _UNREGISTER = _UNREGISTER, None
    if unregister is not None:
        unregister()
    if browser is not None:
        await browser.aclose()


__all__ = [
    "MAX_NODES",
    "SHARED_TASK",
    "BrowserActResult",
    "BrowserAction",
    "BrowserSession",
    "ElementInfo",
    "PageNode",
    "PageSnapshot",
    "get_browser",
    "shutdown_browser",
]
