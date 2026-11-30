"""What can go wrong in Flow's browser, as exceptions a caller can tell apart.

Every one derives from ``BrowserError``, so a tool can catch the family in one
place and still offer the right next step for the ones that need it: "Take over"
for a password field, a fresh look for a stale reference.
"""

from __future__ import annotations

from typing import Any


class BrowserError(Exception):
    """Something in Flow's browser engine failed."""


class BrowserNotFoundError(BrowserError):
    """No Edge (or Chromium on Linux) could be found on this computer."""


class BrowserLaunchError(BrowserError):
    """The browser did not start, or started but never became ready to be driven."""


class BrowserClosedError(BrowserError):
    """The browser, its connection or its tab has gone away (or was never open)."""


class BrowserStoppedError(BrowserError):
    """The user pressed Stop while the browser was doing something."""


class CdpError(BrowserError):
    """The browser answered a DevTools command with an error.

    ``code`` and ``message`` are the protocol's own; ``data`` is its optional
    detail, kept as raw JSON.
    """

    def __init__(
        self, method: str, code: int, message: str, data: Any | None = None
    ) -> None:
        super().__init__(f"{method} failed: {message} (code {code})")
        self.method = method
        self.code = code
        self.message = message
        self.data = data


class CdpTimeoutError(BrowserError, TimeoutError):
    """A DevTools command or an awaited event did not arrive in time."""


class BlockedUrlError(BrowserError, ValueError):
    """A URL Flow's browser refuses to open, such as file: or a private address."""


class NavigationError(BrowserError):
    """The browser could not load a page (for example, a name that does not resolve)."""


class StaleReferenceError(BrowserError):
    """An element reference that no longer points at anything on the page.

    The page navigated, or the element was removed, since the look that handed
    out the reference. Looking again gives fresh references.
    """


class PasswordFieldError(BrowserError):
    """Flow will not type into a password field; the user takes over instead."""


class BrowserActionError(BrowserError):
    """An action that cannot be done as asked (unknown key, not a list, ...)."""


__all__ = [
    "BlockedUrlError",
    "BrowserActionError",
    "BrowserClosedError",
    "BrowserError",
    "BrowserLaunchError",
    "BrowserNotFoundError",
    "BrowserStoppedError",
    "CdpError",
    "CdpTimeoutError",
    "NavigationError",
    "PasswordFieldError",
    "StaleReferenceError",
]
