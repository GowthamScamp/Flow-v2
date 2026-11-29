"""What Flow's computer-use tools need from a desktop driver (3.0, PLAN §3).

The driver over Cua Driver (computer/driver.py) implements this, and tests use
a fake. The tools never see the driver's own tools: they see windows, a
window's elements by index, and a small set of actions, and every action is
decided by the permission layer (access/policy.py) before it reaches here.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Literal, Protocol

ActionName = Literal[
    "click",
    "double_click",
    "right_click",
    "type",
    "key",
    "scroll",
    "focus",
]
ScrollDirection = Literal["up", "down", "left", "right"]


@dataclass(frozen=True)
class WindowRef:
    """One top-level window: how the driver names it, and whose it is."""

    #: The driver's own id for the window, passed back to it unchanged.
    window_id: str
    pid: int
    #: The window's handle, for access/apps.py to identify its app.
    hwnd: int | None
    app_name: str
    title: str


@dataclass(frozen=True)
class Element:
    """One element of a window's UI tree, addressed by its index in a state."""

    index: int
    role: str
    name: str
    value: str = ""
    enabled: bool = True
    is_password: bool = False


@dataclass(frozen=True)
class WindowState:
    """A window as the driver saw it at one moment.

    ``state_id`` names this moment: an action names the state it was chosen
    from, and the driver refuses one whose state is out of date.
    """

    window: WindowRef
    state_id: str
    elements: tuple[Element, ...]
    #: The tree as compact text for the model: role, name and index per line.
    text: str
    #: A PNG of this window only, when one was asked for.
    screenshot_png: bytes | None = None
    #: More elements than were returned.
    truncated: bool = False


@dataclass(frozen=True)
class ActResult:
    ok: bool
    message: str = ""
    #: The action needs the window in front, which needs the user's approval.
    background_unavailable: bool = False


class Desktop(Protocol):
    """A desktop driver for one Flow process: started on first use."""

    async def list_windows(self) -> list[WindowRef]: ...

    async def window_state(
        self,
        window: WindowRef,
        *,
        find: str | None = None,
        screenshot: bool = False,
        max_elements: int = 120,
    ) -> WindowState: ...

    async def act(
        self,
        window: WindowRef,
        action: ActionName,
        *,
        state_id: str,
        element: int | None = None,
        text: str | None = None,
        keys: str | None = None,
        direction: ScrollDirection | None = None,
        foreground: bool = False,
    ) -> ActResult: ...

    async def open_app(self, name: str) -> WindowRef | None: ...

    def stop(self) -> None:
        """The stop key: interrupt whatever the driver is doing, now."""
        ...

    async def aclose(self) -> None: ...


__all__ = [
    "ActResult",
    "ActionName",
    "Desktop",
    "Element",
    "ScrollDirection",
    "WindowRef",
    "WindowState",
]
