"""What Flow's browser tools need from a browser (3.0, PLAN §4).

Implemented over the Chrome DevTools Protocol for the Edge that Flow starts
with its own profile; tests use a fake. A page is seen as an accessibility
snapshot whose nodes have refs, and acted on by ref.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Literal, Protocol

BrowserAction = Literal["click", "type", "select", "press", "scroll", "back"]


@dataclass(frozen=True)
class PageNode:
    ref: str
    role: str
    name: str
    value: str = ""
    is_password: bool = False


@dataclass(frozen=True)
class PageSnapshot:
    url: str
    title: str
    nodes: tuple[PageNode, ...]
    #: The page's visible text, shortened.
    text_excerpt: str
    screenshot_png: bytes | None = None


@dataclass(frozen=True)
class BrowserActResult:
    ok: bool
    message: str = ""
    #: Where the page went, when the action navigated.
    navigated_to: str | None = None


class BrowserSession(Protocol):
    """Flow's browser for one Flow process: started on first use."""

    async def open(self, url: str) -> PageSnapshot: ...

    async def snapshot(
        self, *, find: str | None = None, screenshot: bool = False
    ) -> PageSnapshot: ...

    async def act(
        self, ref: str, action: BrowserAction, *, text: str | None = None
    ) -> BrowserActResult: ...

    def stop(self) -> None:
        """The stop key: interrupt whatever the browser is doing, now."""
        ...

    async def aclose(self) -> None: ...


__all__ = [
    "BrowserActResult",
    "BrowserAction",
    "BrowserSession",
    "PageNode",
    "PageSnapshot",
]
