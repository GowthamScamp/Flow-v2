"""Flow's browser: the Edge Flow started, driven over CDP (3.0, PLAN §4).

``EdgeBrowser`` is the ``BrowserSession`` the browser tools use. It is cheap to
make: Edge starts on the first call that needs a page, and closes again after
ten idle minutes.

- **Only its own Edge.** It connects to the endpoint that the Edge it started
  wrote into Flow's own profile folder (launcher.py), never to a browser that
  was already running.
- **One tab.** It drives one page target. A window the page opens is closed
  and noted, so the model never acts in a tab it did not choose.
- **Every page load is checked.** ``Fetch`` pauses each document request (a
  link, a redirect, a frame) and lets it go on only to a public http or https
  address (urls.py).
- **Downloads are refused** unless the tool names a folder the user granted;
  then they go there and nowhere else.
- **Dialogs** a page shows are dismissed and noted.
- **Refs** are ``e<backendDOMNodeId>`` (snapshot.py). An act names one from a
  look since the page last navigated; the element is found again in the DOM
  each time, so a ref to something that has gone is refused, not guessed.
- Page scripts run in an isolated world, so a page cannot change what Flow's
  own reads and checks see.
- ``stop()`` (the stop key) fails every command in flight at once.
"""

from __future__ import annotations

import asyncio
import base64
import binascii
import contextlib
import logging
import os
import re
from collections.abc import AsyncIterator, Awaitable, Callable, Collection, Coroutine
from contextlib import asynccontextmanager
from dataclasses import replace
from pathlib import Path
from typing import Any, Protocol

from .cdp import DEFAULT_TIMEOUT_S, CdpClient
from .errors import (
    BlockedUrlError,
    BrowserActionError,
    BrowserClosedError,
    BrowserError,
    CdpError,
    NavigationError,
    PasswordFieldError,
    StaleReferenceError,
)
from .session import (
    MAX_NODES,
    BrowserAction,
    BrowserActResult,
    ElementInfo,
    PageNode,
    PageSnapshot,
)
from .snapshot import (
    backend_id,
    clean,
    is_password_input,
    node_from_ax,
    parse_ax_tree,
    ref_for,
    secret_label,
)
from .urls import Resolver, check_url, resolve_host

logger = logging.getLogger(__name__)

#: Edge closes after this long without a call.
IDLE_CLOSE_S = 600.0
#: The most elements one look returns, whatever the caller asks.
MAX_NODES_CAP = 150
#: The most page text one look returns.
TEXT_CHARS = 4_000
#: How long a page may take to load before Flow looks at what is there.
NAVIGATION_TIMEOUT_S = 30.0
#: How long an action waits to see whether it started a page load.
SETTLE_S = 0.6
#: The most notes kept between looks.
MAX_NOTES = 10
#: Who the approval cards say acts.
BROWSER_NAME = "Flow's browser"

_WORLD = "flow"
_JS_PAGE_TEXT = (
    "(() => ({url: location.href, title: document.title, "
    "text: document.body ? document.body.innerText.slice(0, 20000) : ''}))()"
)
_JS_FOCUSED = "document.activeElement"
_JS_SCROLL_PAGE = """(dir) => {
  /*flow:scroll-page*/
  const step = Math.round(window.innerHeight * 0.8) || 600;
  if (dir === 'top') window.scrollTo(0, 0);
  else if (dir === 'bottom') window.scrollTo(0, document.documentElement.scrollHeight);
  else window.scrollBy(0, dir === 'up' ? -step : step);
  const max = Math.max(0, document.documentElement.scrollHeight - window.innerHeight);
  return {y: Math.round(window.scrollY), max: Math.round(max)};
}"""
_JS_RECT = """function() {
  /*flow:rect*/
  this.scrollIntoView({block: 'center', inline: 'center'});
  const r = this.getBoundingClientRect();
  const x = r.left + r.width / 2, y = r.top + r.height / 2;
  const hit = document.elementFromPoint(x, y);
  return {x: x, y: y, w: r.width, h: r.height,
          hit: !!hit && (hit === this || this.contains(hit))};
}"""
_JS_CLICK = "function() { /*flow:click*/ this.click(); }"
_JS_FOCUS = """function() {
  /*flow:focus*/
  this.scrollIntoView({block: 'center'});
  this.focus();
  return document.activeElement === this;
}"""
_JS_FOCUS_AND_SELECT = """function() {
  /*flow:select-text*/
  this.scrollIntoView({block: 'center'});
  this.focus();
  if (this.isContentEditable) {
    const range = document.createRange();
    range.selectNodeContents(this);
    const sel = window.getSelection();
    sel.removeAllRanges();
    sel.addRange(range);
    return 'editable';
  }
  if ('value' in this && typeof this.select === 'function') {
    this.select();
    return 'field';
  }
  return 'none';
}"""
_JS_SELECT_OPTION = """function(wanted) {
  /*flow:select-option*/
  if (this.tagName !== 'SELECT') return {ok: false, why: 'not_a_list'};
  const w = String(wanted).trim().toLowerCase();
  const options = Array.from(this.options);
  const label = (o) => (o.label || o.text || '').trim();
  const exact = (o) => label(o).toLowerCase() === w || o.value.toLowerCase() === w;
  const match = options.find(exact)
    || options.find((o) => label(o).toLowerCase().includes(w));
  const some = options.slice(0, 20).map(label);
  if (!match) return {ok: false, why: 'no_option', options: some};
  if (match.disabled) return {ok: false, why: 'disabled', options: [label(match)]};
  this.focus();
  this.value = match.value;
  match.selected = true;
  this.dispatchEvent(new Event('input', {bubbles: true}));
  this.dispatchEvent(new Event('change', {bubbles: true}));
  return {ok: true, label: label(match)};
}"""
_JS_SCROLL_INTO_VIEW = (
    "function() { /*flow:scroll-into-view*/ "
    "this.scrollIntoView({block: 'center', inline: 'nearest'}); }"
)
_JS_FORM = """function() {
  /*flow:form*/
  const tag = (this.tagName || '').toLowerCase();
  const type = ((this.getAttribute && this.getAttribute('type')) || '').toLowerCase();
  const form = this.form || (this.closest ? this.closest('form') : null);
  const isSubmit = (tag === 'button' && (type === '' || type === 'submit') && !!form)
    || (tag === 'input' && (type === 'submit' || type === 'image'));
  let submit = '';
  let hasPassword = false;
  if (form) {
    const buttons = form.querySelectorAll(
      'button, input[type=submit], input[type=image], [role=button]');
    submit = Array.from(buttons)
      .map((b) => (b.innerText || b.value || b.getAttribute('aria-label') || '').trim())
      .filter(Boolean).slice(0, 5).join(' / ');
    hasPassword = !!form.querySelector(
      'input[type=password], input[autocomplete~="current-password"], '
      + 'input[autocomplete~="new-password"], input[autocomplete~="one-time-code"]');
  }
  return {isSubmit: isSubmit, multiline: tag === 'textarea' || !!this.isContentEditable,
          submit: submit, hasPassword: hasPassword, inForm: !!form};
}"""

#: Keys ``press`` knows: name -> (key, code, virtual key code, text).
_KEYS: dict[str, tuple[str, str, int, str]] = {
    "enter": ("Enter", "Enter", 13, "\r"),
    "return": ("Enter", "Enter", 13, "\r"),
    "tab": ("Tab", "Tab", 9, ""),
    "escape": ("Escape", "Escape", 27, ""),
    "esc": ("Escape", "Escape", 27, ""),
    "backspace": ("Backspace", "Backspace", 8, ""),
    "delete": ("Delete", "Delete", 46, ""),
    "space": (" ", "Space", 32, " "),
    "arrowup": ("ArrowUp", "ArrowUp", 38, ""),
    "up": ("ArrowUp", "ArrowUp", 38, ""),
    "arrowdown": ("ArrowDown", "ArrowDown", 40, ""),
    "down": ("ArrowDown", "ArrowDown", 40, ""),
    "arrowleft": ("ArrowLeft", "ArrowLeft", 37, ""),
    "left": ("ArrowLeft", "ArrowLeft", 37, ""),
    "arrowright": ("ArrowRight", "ArrowRight", 39, ""),
    "right": ("ArrowRight", "ArrowRight", 39, ""),
    "home": ("Home", "Home", 36, ""),
    "end": ("End", "End", 35, ""),
    "pageup": ("PageUp", "PageUp", 33, ""),
    "pagedown": ("PageDown", "PageDown", 34, ""),
}
_MODIFIERS = {"alt": 1, "ctrl": 2, "control": 2, "meta": 4, "cmd": 4, "shift": 8}
_FUNCTION_KEY = re.compile(r"^f([1-9]|1[0-2])$")


class BrowserProcess(Protocol):
    """A started browser, as ``launcher.LaunchedBrowser`` is (tests use a fake)."""

    @property
    def ws_url(self) -> str: ...

    @property
    def pid(self) -> int: ...

    def alive(self) -> bool: ...

    async def aclose(
        self,
        ask_to_close: Callable[[], Awaitable[object]] | None = None,
        *,
        timeout_s: float = ...,
    ) -> None: ...

    def kill(self) -> None: ...


#: Starts the browser and returns it once it listens.
Starter = Callable[[], Awaitable[BrowserProcess]]


def key_events(spec: str) -> list[dict[str, Any]]:
    """The ``Input.dispatchKeyEvent`` params for one key or chord, down then up.

    ``"Enter"``, ``"Shift+Tab"``, ``"Ctrl+A"``, ``"PageDown"``, ``"F5"``, a
    single character. Raises BrowserActionError for anything else.
    """

    parts = [part.strip() for part in re.split(r"\+", spec.strip()) if part.strip()]
    if not parts:
        raise BrowserActionError("Say which key to press, e.g. Enter.")
    *mods, last = parts
    modifiers = 0
    for mod in mods:
        bit = _MODIFIERS.get(mod.lower())
        if bit is None:
            raise BrowserActionError(f"'{mod[:20]}' is not a modifier key.")
        modifiers |= bit
    lowered = last.lower()
    if lowered in _KEYS:
        key, code, vk, text = _KEYS[lowered]
    elif _FUNCTION_KEY.match(lowered):
        number = int(lowered[1:])
        key, code, vk, text = f"F{number}", f"F{number}", 111 + number, ""
    elif len(last) == 1 and last.isprintable():
        char = last.upper() if modifiers & 8 else last
        if last.isalpha():
            code, vk = f"Key{last.upper()}", ord(last.upper())
        elif last.isdigit():
            code, vk = f"Digit{last}", ord(last)
        else:
            code, vk = "", 0
        key, text = char, char
    else:
        raise BrowserActionError(
            f"Flow's browser does not know the key '{last[:20]}'. Use Enter, Tab, "
            "Escape, Backspace, Delete, Space, an arrow, Home, End, PageUp, "
            "PageDown, F1-F12 or one character."
        )
    if modifiers & (1 | 2 | 4):
        # A chord types nothing: Ctrl+A selects, it does not write "a".
        text = ""
    down: dict[str, Any] = {
        "type": "keyDown" if text else "rawKeyDown",
        "key": key,
        "code": code,
        "windowsVirtualKeyCode": vk,
        "nativeVirtualKeyCode": vk,
        "modifiers": modifiers,
    }
    if text:
        down["text"] = text
        down["unmodifiedText"] = text
    up = {
        name: value
        for name, value in down.items()
        if name not in ("text", "unmodifiedText")
    }
    up["type"] = "keyUp"
    return [down, up]


def download_folder(folder: str | None) -> str | None:
    """``folder`` resolved, when it is a folder that exists; else None (refuse)."""

    if folder is None or not os.path.isdir(folder):
        return None
    return os.path.realpath(folder)


def page_text(raw: object, limit: int = TEXT_CHARS) -> str:
    """A page's visible text, spaces collapsed and empty lines dropped, cut."""

    lines: list[str] = []
    for line in str(raw or "").splitlines():
        flat = " ".join(line.split())
        if flat and (not lines or lines[-1] != flat):
            lines.append(flat)
    text = "\n".join(lines)
    return text if len(text) <= limit else text[: limit - 1].rstrip() + "…"


class EdgeBrowser:
    """See the module docstring."""

    def __init__(
        self,
        *,
        profile_dir: Path | None = None,
        start: Starter | None = None,
        resolver: Resolver = resolve_host,
        allowed_origins: Collection[str] = (),
        idle_close_s: float = IDLE_CLOSE_S,
        navigation_timeout_s: float = NAVIGATION_TIMEOUT_S,
        settle_s: float = SETTLE_S,
        command_timeout_s: float = DEFAULT_TIMEOUT_S,
    ) -> None:
        self._profile_dir = profile_dir
        self._start: Starter = start or self._launch
        self._resolver = resolver
        self._allowed = tuple(allowed_origins)
        self._idle_close_s = idle_close_s
        self._nav_timeout = navigation_timeout_s
        self._settle_s = settle_s
        self._command_timeout = command_timeout_s
        self._process: BrowserProcess | None = None
        self._client: CdpClient | None = None
        self._target_id: str | None = None
        self._session_id: str | None = None
        self._attaching = False
        self._start_lock = asyncio.Lock()
        self._op_lock = asyncio.Lock()
        self._busy = 0
        self._idle: asyncio.TimerHandle | None = None
        self._notes: list[str] = []
        self._known_refs: set[str] = set()
        self._downloads_set = False
        self._downloads_to: str | None = None
        self._offs: list[Callable[[], None]] = []
        self._tasks: set[asyncio.Task[None]] = set()
        self._last_refusal: str | None = None

    # -- The contract (session.BrowserSession) ---------------------------------

    async def open(self, url: str, *, downloads_to: str | None = None) -> PageSnapshot:
        async with self._operation():
            normalized = await check_url(
                url, resolver=self._resolver, allowed_origins=self._allowed
            )
            client, session = await self._ensure(start=True)
            await self._set_downloads(client, downloads_to)
            await self._navigate(client, session, normalized)
            return await self._snapshot(client, session)

    async def snapshot(
        self,
        *,
        find: str | None = None,
        screenshot: bool = False,
        max_nodes: int = MAX_NODES,
    ) -> PageSnapshot:
        async with self._operation():
            client, session = await self._ensure()
            return await self._snapshot(
                client, session, find=find, screenshot=screenshot, max_nodes=max_nodes
            )

    async def describe(self, ref: str | None) -> ElementInfo:
        async with self._operation():
            client, session = await self._ensure()
            url = await self._current_url(client, session)
            if ref is None:
                focused = await self._focused(client, session)
                if focused is None:
                    return ElementInfo(url, None)
                ref = ref_for(focused)
                self._known_refs.add(ref)
            backend, object_id = await self._resolve(client, session, ref)
            return ElementInfo(
                url, await self._node(client, session, backend, object_id)
            )

    async def act(
        self,
        ref: str | None,
        action: BrowserAction,
        *,
        text: str | None = None,
        downloads_to: str | None = None,
    ) -> BrowserActResult:
        async with self._operation():
            client, session = await self._ensure()
            await self._set_downloads(client, downloads_to)
            before = await self._current_url(client, session)
            if action == "back":
                return await self._back(client, session, before)
            started = client.expect(
                "Page.frameStartedLoading",
                session_id=session,
                predicate=lambda p: p.get("frameId") == self._target_id,
            )
            loaded = client.expect("Page.loadEventFired", session_id=session)
            try:
                message = await self._do(client, session, ref, action, text)
                await self._settle(started, loaded)
            finally:
                started.cancel()
                loaded.cancel()
            after = await self._current_url(client, session)
            navigated = after if after != before else None
            if navigated is not None:
                message += f" The page is now {after[:300]}."
            return BrowserActResult(True, message, navigated, self._take_notes())

    def stop(self) -> None:
        """Fail every command in flight now; the browser stays open."""

        client = self._client
        if client is not None:
            count = client.interrupt("Stopped by the user.")
            if count:
                logger.info("Flow's browser: stopped %d call(s) in flight", count)

    async def aclose(self) -> None:
        self.stop()
        self._cancel_idle()
        for task in list(self._tasks):
            task.cancel()
        await self._shutdown()

    # -- Starting, stopping, idling --------------------------------------------

    @property
    def running(self) -> bool:
        return self._process is not None and self._process.alive()

    @property
    def pid(self) -> int | None:
        return self._process.pid if self._process is not None else None

    async def _launch(self) -> BrowserProcess:
        from .launcher import launch

        return await launch(self._profile_dir)

    async def _ensure(self, *, start: bool = False) -> tuple[CdpClient, str]:
        """The connection and the tab's session, starting Edge when ``start``.

        Without ``start`` a browser that is not running is an error: a look
        or an act needs a page, and a new Edge has none.
        """

        async with self._start_lock:
            client = self._client
            if client is None or client.closed or not self.running:
                if not start:
                    await self._shutdown()
                    raise BrowserClosedError(
                        "No page is open in Flow's browser. Open one with browser_open."
                    )
                await self._shutdown()
                process = await self._start()
                self._process = process
                try:
                    client = await CdpClient.connect(
                        process.ws_url, default_timeout=self._command_timeout
                    )
                    self._client = client
                    self._subscribe_browser(client)
                    await client.send("Target.setDiscoverTargets", {"discover": True})
                    await self._set_downloads(client, None)
                except BaseException:
                    await self._shutdown()
                    raise
            if self._session_id is None:
                await self._attach(client)
            if self._session_id is None:
                raise BrowserClosedError("Flow's browser has no tab.")
            return client, self._session_id

    async def _attach(self, client: CdpClient) -> None:
        self._attaching = True
        try:
            targets = await client.send("Target.getTargets")
            pages = [
                info
                for info in targets.get("targetInfos") or []
                if isinstance(info, dict) and info.get("type") == "page"
            ]
            if pages:
                target_id = str(pages[0].get("targetId"))
            else:
                created = await client.send(
                    "Target.createTarget", {"url": "about:blank"}
                )
                target_id = str(created.get("targetId"))
            attached = await client.send(
                "Target.attachToTarget", {"targetId": target_id, "flatten": True}
            )
            session = attached.get("sessionId")
            if not isinstance(session, str):
                raise BrowserClosedError("Flow's browser did not open its tab.")
            self._subscribe_tab(client, session)
            await client.send("Page.enable", session_id=session)
            await client.send("DOM.enable", session_id=session)
            await client.send(
                "Fetch.enable",
                {
                    "patterns": [
                        {
                            "urlPattern": "*",
                            "resourceType": "Document",
                            "requestStage": "Request",
                        }
                    ]
                },
                session_id=session,
            )
            self._target_id, self._session_id = target_id, session
            self._known_refs.clear()
        finally:
            self._attaching = False

    async def _shutdown(self) -> None:
        """Close the connection and the browser, if they are open."""

        client, self._client = self._client, None
        process, self._process = self._process, None
        self._target_id = self._session_id = None
        self._known_refs.clear()
        self._downloads_set = False
        self._downloads_to = None
        offs, self._offs = self._offs, []
        for off in offs:
            off()
        if process is not None:
            ask: Callable[[], Awaitable[object]] | None = None
            if client is not None and not client.closed:
                live = client

                async def ask_to_close() -> object:
                    return await live.send("Browser.close", timeout_s=3.0)

                ask = ask_to_close
            try:
                await process.aclose(ask)
            except Exception:
                logger.warning("Flow's browser did not close cleanly", exc_info=True)
                process.kill()
        if client is not None:
            await client.close()

    @asynccontextmanager
    async def _operation(self) -> AsyncIterator[None]:
        """One call at a time; the idle clock stops while one runs."""

        async with self._op_lock:
            self._busy += 1
            self._cancel_idle()
            try:
                yield
            finally:
                self._busy -= 1
                self._arm_idle()

    def _cancel_idle(self) -> None:
        if self._idle is not None:
            self._idle.cancel()
            self._idle = None

    def _arm_idle(self) -> None:
        self._cancel_idle()
        if self._process is None or self._busy:
            return
        self._idle = asyncio.get_running_loop().call_later(
            self._idle_close_s, self._idle_fired
        )

    def _idle_fired(self) -> None:
        self._idle = None
        if not self._busy and self._process is not None:
            self._spawn(self._close_idle())

    async def _close_idle(self) -> None:
        async with self._op_lock:
            if self._process is not None:
                logger.info("Flow's browser closes after %g s idle", self._idle_close_s)
                await self._shutdown()

    def _spawn(self, work: Coroutine[Any, Any, None]) -> None:
        task = asyncio.get_running_loop().create_task(work)
        self._tasks.add(task)

        def done(finished: asyncio.Task[None]) -> None:
            self._tasks.discard(finished)
            if not finished.cancelled() and finished.exception() is not None:
                logger.warning(
                    "Flow's browser: background step failed",
                    exc_info=finished.exception(),
                )

        task.add_done_callback(done)

    # -- Events ----------------------------------------------------------------

    def _note(self, text: str) -> None:
        self._notes.append(clean(text, 300))
        del self._notes[:-MAX_NOTES]

    def _take_notes(self) -> tuple[str, ...]:
        notes, self._notes = tuple(self._notes), []
        return notes

    def _subscribe_browser(self, client: CdpClient) -> None:
        def created(params: dict[str, Any]) -> None:
            info = params.get("targetInfo") or {}
            if (
                info.get("type") == "page"
                and self._target_id is not None
                and not self._attaching
                and info.get("targetId") != self._target_id
                and info.get("openerId") == self._target_id
            ):
                target = str(info.get("targetId"))
                self._note(
                    "The page tried to open a new window "
                    f"({clean(info.get('url'), 200) or 'no address'}); Flow closed "
                    "it. Open the address with browser_open if it is needed."
                )
                self._spawn(self._close_target(client, target))

        def destroyed(params: dict[str, Any]) -> None:
            if params.get("targetId") == self._target_id:
                self._tab_lost("The tab was closed.")

        def detached(params: dict[str, Any]) -> None:
            if params.get("sessionId") == self._session_id:
                self._tab_lost("Flow lost the tab.")

        def download(params: dict[str, Any]) -> None:
            name = clean(params.get("suggestedFilename"), 120) or "a file"
            if self._downloads_to is None:
                self._note(
                    f"The page started a download of {name}; Flow refused it: "
                    "downloads go only to a folder the user granted."
                )
            else:
                self._note(f"Downloading {name} to {self._downloads_to}.")

        def progress(params: dict[str, Any]) -> None:
            if params.get("state") == "completed" and self._downloads_to is not None:
                self._note(f"A download finished in {self._downloads_to}.")

        self._offs += [
            client.on("Target.targetCreated", created),
            client.on("Target.targetDestroyed", destroyed),
            client.on("Target.detachedFromTarget", detached),
            client.on("Browser.downloadWillBegin", download),
            client.on("Browser.downloadProgress", progress),
        ]

    def _subscribe_tab(self, client: CdpClient, session: str) -> None:
        def dialog(params: dict[str, Any]) -> None:
            kind = str(params.get("type") or "alert")
            message = clean(params.get("message"), 200)
            # Leaving a page is allowed; anything a page asks to confirm is not.
            accept = kind in ("alert", "beforeunload")
            self._note(
                f'The page showed a {kind} dialog: "{message}". Flow '
                + ("closed it." if accept else "cancelled it.")
            )
            self._spawn(self._answer_dialog(client, session, accept))

        def paused(params: dict[str, Any]) -> None:
            self._spawn(self._check_request(client, session, params))

        def navigated(params: dict[str, Any]) -> None:
            frame = params.get("frame") or {}
            if not frame.get("parentId"):
                self._known_refs.clear()

        self._offs += [
            client.on("Page.javascriptDialogOpening", dialog, session_id=session),
            client.on("Fetch.requestPaused", paused, session_id=session),
            client.on("Page.frameNavigated", navigated, session_id=session),
        ]

    def _tab_lost(self, why: str) -> None:
        self._target_id = self._session_id = None
        self._known_refs.clear()
        self._note(why + " The next call opens a new one.")

    async def _close_target(self, client: CdpClient, target: str) -> None:
        with contextlib.suppress(BrowserError):
            await client.send("Target.closeTarget", {"targetId": target})

    async def _answer_dialog(
        self, client: CdpClient, session: str, accept: bool
    ) -> None:
        with contextlib.suppress(BrowserError):
            await client.send(
                "Page.handleJavaScriptDialog", {"accept": accept}, session_id=session
            )

    async def _check_request(
        self, client: CdpClient, session: str, params: dict[str, Any]
    ) -> None:
        """Let a paused page load go on only to a public address."""

        request_id = params.get("requestId")
        url = str((params.get("request") or {}).get("url") or "")
        if not isinstance(request_id, str):
            return
        try:
            await check_url(url, resolver=self._resolver, allowed_origins=self._allowed)
        except BlockedUrlError as exc:
            self._last_refusal = f"Flow's browser refused to load {url[:200]}: {exc}"
            self._note(self._last_refusal)
            with contextlib.suppress(BrowserError):
                await client.send(
                    "Fetch.failRequest",
                    {"requestId": request_id, "errorReason": "BlockedByClient"},
                    session_id=session,
                )
            return
        except NavigationError:
            # A name that does not resolve fails in the browser as well: let it
            # report that itself.
            logger.debug("Flow's browser could not resolve %s", url[:200])
        with contextlib.suppress(BrowserError):
            await client.send(
                "Fetch.continueRequest", {"requestId": request_id}, session_id=session
            )

    # -- Downloads -------------------------------------------------------------

    async def _set_downloads(self, client: CdpClient, folder: str | None) -> None:
        """Refuse downloads, or send them to ``folder`` (a granted folder)."""

        folder = download_folder(folder)
        if self._downloads_set and folder == self._downloads_to:
            return
        params: dict[str, Any] = {"behavior": "deny", "eventsEnabled": True}
        if folder is not None:
            params = {
                "behavior": "allow",
                "downloadPath": folder,
                "eventsEnabled": True,
            }
        await client.send("Browser.setDownloadBehavior", params)
        self._downloads_set, self._downloads_to = True, folder

    # -- Reading the page ------------------------------------------------------

    async def _navigate(self, client: CdpClient, session: str, url: str) -> None:
        self._last_refusal = None
        loaded = client.expect("Page.loadEventFired", session_id=session)
        try:
            result = await client.send(
                "Page.navigate",
                {"url": url},
                session_id=session,
                timeout_s=self._nav_timeout,
            )
            error = result.get("errorText")
            if error:
                if "BLOCKED_BY_CLIENT" in str(error) and self._last_refusal:
                    raise BlockedUrlError(self._last_refusal)
                raise NavigationError(f"{url[:300]} did not load ({error}).")
            if result.get("loaderId"):
                with contextlib.suppress(TimeoutError):
                    async with asyncio.timeout(self._nav_timeout):
                        await loaded
        finally:
            loaded.cancel()
        self._known_refs.clear()

    async def _snapshot(
        self,
        client: CdpClient,
        session: str,
        *,
        find: str | None = None,
        screenshot: bool = False,
        max_nodes: int = MAX_NODES,
    ) -> PageSnapshot:
        limit = max(1, min(max_nodes, MAX_NODES_CAP))
        tree = await client.send("Accessibility.getFullAXTree", session_id=session)
        parsed = parse_ax_tree(tree.get("nodes") or [], find=find, max_nodes=limit)
        secret = await self._password_fields(client, session, parsed.text_fields)
        nodes = tuple(
            replace(node, is_password=True, value="")
            if backend_id(node.ref) in secret
            else node
            for node in parsed.nodes
        )
        self._known_refs.update(node.ref for node in nodes)
        page = await self._evaluate(client, session, _JS_PAGE_TEXT)
        if not isinstance(page, dict):
            page = {}
        png: bytes | None = None
        if screenshot:
            shot = await client.send(
                "Page.captureScreenshot", {"format": "png"}, session_id=session
            )
            try:
                png = base64.b64decode(str(shot.get("data") or ""), validate=True)
            except (binascii.Error, ValueError):
                png = None
        return PageSnapshot(
            url=str(page.get("url") or await self._current_url(client, session)),
            title=clean(page.get("title"), 200),
            nodes=nodes,
            text_excerpt=page_text(page.get("text")),
            screenshot_png=png or None,
            truncated=parsed.truncated,
            notes=self._take_notes(),
        )

    async def _password_fields(
        self, client: CdpClient, session: str, backends: tuple[int, ...]
    ) -> set[int]:
        async def check(backend: int) -> bool:
            try:
                described = await client.send(
                    "DOM.describeNode", {"backendNodeId": backend}, session_id=session
                )
            except CdpError:
                return False
            return is_password_input(described)

        answers = await asyncio.gather(*(check(backend) for backend in backends))
        return {backend for backend, yes in zip(backends, answers, strict=True) if yes}

    async def _current_url(self, client: CdpClient, session: str) -> str:
        tree = await client.send("Page.getFrameTree", session_id=session)
        frame = (tree.get("frameTree") or {}).get("frame") or {}
        return str(frame.get("url") or "")

    async def _world(self, client: CdpClient, session: str) -> int:
        """An isolated world in the tab's main frame: the page's own scripts
        cannot change what runs there."""

        tree = await client.send("Page.getFrameTree", session_id=session)
        frame = (tree.get("frameTree") or {}).get("frame") or {}
        world = await client.send(
            "Page.createIsolatedWorld",
            {"frameId": frame.get("id") or self._target_id, "worldName": _WORLD},
            session_id=session,
        )
        context = world.get("executionContextId")
        if not isinstance(context, int):
            raise BrowserClosedError("Flow's browser could not read the page.")
        return context

    async def _evaluate(
        self, client: CdpClient, session: str, expression: str, *, by_value: bool = True
    ) -> Any:
        context = await self._world(client, session)
        answer = await client.send(
            "Runtime.evaluate",
            {
                "expression": expression,
                "contextId": context,
                "returnByValue": by_value,
            },
            session_id=session,
        )
        if answer.get("exceptionDetails"):
            return None
        result = answer.get("result") or {}
        return result.get("value") if by_value else result

    async def _focused(self, client: CdpClient, session: str) -> int | None:
        result = await self._evaluate(client, session, _JS_FOCUSED, by_value=False)
        object_id = result.get("objectId") if isinstance(result, dict) else None
        if not isinstance(object_id, str):
            return None
        try:
            described = await client.send(
                "DOM.describeNode", {"objectId": object_id}, session_id=session
            )
        except CdpError:
            return None
        node = described.get("node") or {}
        if str(node.get("nodeName", "")).upper() in ("BODY", "HTML", ""):
            return None
        backend = node.get("backendNodeId")
        return backend if isinstance(backend, int) and backend > 0 else None

    async def _resolve(
        self, client: CdpClient, session: str, ref: str
    ) -> tuple[int, str]:
        """The DOM node a ref names, as it is now, and a handle to it."""

        backend = backend_id(ref)
        if backend is None:
            raise StaleReferenceError(
                f"'{ref[:40]}' is not a ref. Refs come from browser_look and look "
                "like e12."
            )
        if ref.strip() not in self._known_refs:
            raise StaleReferenceError(
                f"{ref.strip()} is not on the page as Flow last saw it. Call "
                "browser_look for fresh refs."
            )
        context = await self._world(client, session)
        try:
            resolved = await client.send(
                "DOM.resolveNode",
                {"backendNodeId": backend, "executionContextId": context},
                session_id=session,
            )
        except CdpError as exc:
            self._known_refs.discard(ref.strip())
            raise StaleReferenceError(
                f"{ref.strip()} is no longer on the page. Call browser_look for "
                "fresh refs."
            ) from exc
        object_id = (resolved.get("object") or {}).get("objectId")
        if not isinstance(object_id, str):
            raise StaleReferenceError(
                f"{ref.strip()} is no longer on the page. Call browser_look."
            )
        return backend, object_id

    async def _call(
        self,
        client: CdpClient,
        session: str,
        object_id: str,
        declaration: str,
        *args: object,
    ) -> Any:
        answer = await client.send(
            "Runtime.callFunctionOn",
            {
                "objectId": object_id,
                "functionDeclaration": declaration,
                "arguments": [{"value": arg} for arg in args],
                "returnByValue": True,
            },
            session_id=session,
        )
        details = answer.get("exceptionDetails")
        if details:
            text = clean((details.get("exception") or {}).get("description"), 160)
            raise BrowserActionError(
                "The page did not let Flow do that" + (f": {text}" if text else ".")
            )
        return (answer.get("result") or {}).get("value")

    async def _node(
        self, client: CdpClient, session: str, backend: int, object_id: str
    ) -> PageNode:
        """One element as the policy needs it: role, name, password, its form."""

        described = await client.send(
            "DOM.describeNode", {"backendNodeId": backend}, session_id=session
        )
        password = is_password_input(described)
        base: PageNode | None = None
        with contextlib.suppress(CdpError):
            partial = await client.send(
                "Accessibility.getPartialAXTree",
                {"backendNodeId": backend, "fetchRelatives": False},
                session_id=session,
            )
            for ax in partial.get("nodes") or []:
                if isinstance(ax, dict) and ax.get("backendDOMNodeId") == backend:
                    base = node_from_ax(ax, is_password=password)
                    break
        if base is None:
            tag = str((described.get("node") or {}).get("nodeName", "")).lower()
            base = PageNode(ref_for(backend), tag, "", "", password)
        form = await self._call(client, session, object_id, _JS_FORM)
        if not isinstance(form, dict):
            form = {}
        return replace(
            base,
            form_submit=clean(form.get("submit"), 160),
            form_has_password=bool(form.get("hasPassword")),
            is_submit=bool(form.get("isSubmit")),
            multiline=bool(form.get("multiline")),
        )

    # -- Acting ----------------------------------------------------------------

    async def _do(
        self,
        client: CdpClient,
        session: str,
        ref: str | None,
        action: BrowserAction,
        text: str | None,
    ) -> str:
        if action == "scroll":
            return await self._scroll(client, session, ref, text)
        if action == "press":
            return await self._press(client, session, ref, text)
        if ref is None:
            raise BrowserActionError(f"{action} needs a ref from browser_look.")
        backend, object_id = await self._resolve(client, session, ref)
        name = ref.strip()
        if action in ("type", "select"):
            await self._refuse_password(client, session, backend, object_id)
        if action == "click":
            return await self._click(client, session, object_id, name)
        if action == "type":
            return await self._type(client, session, object_id, name, text or "")
        if action == "select":
            return await self._select(client, session, object_id, name, text or "")
        raise BrowserActionError(f"Flow's browser cannot {action}.")

    async def _refuse_password(
        self, client: CdpClient, session: str, backend: int, object_id: str
    ) -> None:
        node = await self._node(client, session, backend, object_id)
        if node.is_password or (
            node.role in ("textbox", "") and secret_label(node.name)
        ):
            raise PasswordFieldError(
                "Flow never types into a password field. The user can take over "
                "and sign in themselves."
            )

    async def _click(
        self, client: CdpClient, session: str, object_id: str, name: str
    ) -> str:
        box = await self._call(client, session, object_id, _JS_RECT)
        if (
            isinstance(box, dict)
            and box.get("hit")
            and float(box.get("w") or 0) > 0
            and float(box.get("h") or 0) > 0
        ):
            x, y = float(box["x"]), float(box["y"])
            for event in ("mouseMoved", "mousePressed", "mouseReleased"):
                params: dict[str, Any] = {"type": event, "x": x, "y": y}
                if event != "mouseMoved":
                    params |= {
                        "button": "left",
                        "buttons": 1 if event == "mousePressed" else 0,
                        "clickCount": 1,
                    }
                await client.send(
                    "Input.dispatchMouseEvent", params, session_id=session
                )
        else:
            # Hidden or covered by something else: click the element itself, so
            # the click lands on what was asked for and not on what lies on top.
            await self._call(client, session, object_id, _JS_CLICK)
        return f"Clicked {name}."

    async def _type(
        self, client: CdpClient, session: str, object_id: str, name: str, text: str
    ) -> str:
        kind = await self._call(client, session, object_id, _JS_FOCUS_AND_SELECT)
        if kind not in ("field", "editable"):
            raise BrowserActionError(f"{name} is not a field Flow can type into.")
        if text:
            await client.send("Input.insertText", {"text": text}, session_id=session)
            return f"Typed {len(text)} character(s) into {name}."
        for event in key_events("Delete"):
            await client.send("Input.dispatchKeyEvent", event, session_id=session)
        return f"Cleared {name}."

    async def _select(
        self, client: CdpClient, session: str, object_id: str, name: str, text: str
    ) -> str:
        if not text.strip():
            raise BrowserActionError("Say which option to choose, in text.")
        answer = await self._call(client, session, object_id, _JS_SELECT_OPTION, text)
        if not isinstance(answer, dict):
            raise BrowserActionError(f"{name} did not take the choice.")
        if answer.get("ok"):
            return f'Chose "{clean(answer.get("label"), 120)}" in {name}.'
        why = answer.get("why")
        if why == "not_a_list":
            raise BrowserActionError(
                f"{name} is not a drop-down list. Click it, then click the option."
            )
        options = ", ".join(clean(o, 60) for o in answer.get("options") or [])
        if why == "disabled":
            raise BrowserActionError(f"That option of {name} cannot be chosen now.")
        raise BrowserActionError(
            f"{name} has no option like '{text[:60]}'."
            + (f" Its options: {options}." if options else "")
        )

    async def _press(
        self, client: CdpClient, session: str, ref: str | None, text: str | None
    ) -> str:
        events = key_events(text or "")
        target = "the page"
        if ref is not None:
            backend, object_id = await self._resolve(client, session, ref)
            await self._refuse_password(client, session, backend, object_id)
            if not await self._call(client, session, object_id, _JS_FOCUS):
                raise BrowserActionError(f"{ref.strip()} cannot take the keyboard.")
            target = ref.strip()
        else:
            focused = await self._focused(client, session)
            if focused is not None:
                found = ref_for(focused)
                self._known_refs.add(found)
                _backend, object_id = await self._resolve(client, session, found)
                await self._refuse_password(client, session, focused, object_id)
        for event in events:
            await client.send("Input.dispatchKeyEvent", event, session_id=session)
        return f"Pressed {text} in {target}."

    async def _scroll(
        self, client: CdpClient, session: str, ref: str | None, text: str | None
    ) -> str:
        direction = (text or "down").strip().lower()
        if direction not in ("up", "down", "top", "bottom"):
            raise BrowserActionError("Scroll up, down, top or bottom.")
        if ref is not None:
            _backend, object_id = await self._resolve(client, session, ref)
            await self._call(client, session, object_id, _JS_SCROLL_INTO_VIEW)
            return f"Scrolled {ref.strip()} into view."
        where = await self._evaluate(
            client, session, f"({_JS_SCROLL_PAGE})({direction!r})"
        )
        if isinstance(where, dict) and where.get("max"):
            share = round(100 * float(where.get("y") or 0) / float(where["max"]))
            return (
                f"Scrolled {direction}; now {min(100, max(0, share))}% down the page."
            )
        return f"Scrolled {direction}."

    async def _back(
        self, client: CdpClient, session: str, before: str
    ) -> BrowserActResult:
        history = await client.send("Page.getNavigationHistory", session_id=session)
        index = history.get("currentIndex")
        entries = history.get("entries") or []
        if not isinstance(index, int) or index <= 0 or index > len(entries) - 1:
            return BrowserActResult(
                False,
                "There is no earlier page to go back to.",
                None,
                self._take_notes(),
            )
        entry = entries[index - 1]
        loaded = client.expect("Page.loadEventFired", session_id=session)
        try:
            await client.send(
                "Page.navigateToHistoryEntry",
                {"entryId": entry.get("id")},
                session_id=session,
            )
            with contextlib.suppress(TimeoutError):
                async with asyncio.timeout(self._nav_timeout):
                    await loaded
        finally:
            loaded.cancel()
        self._known_refs.clear()
        after = await self._current_url(client, session)
        return BrowserActResult(
            True,
            f"Went back to {after[:300]}.",
            after if after != before else None,
            self._take_notes(),
        )

    async def _settle(
        self,
        started: asyncio.Future[dict[str, Any]],
        loaded: asyncio.Future[dict[str, Any]],
    ) -> None:
        """Wait briefly for a page load the action started, then for its end."""

        try:
            async with asyncio.timeout(self._settle_s):
                await started
        except TimeoutError:
            return
        with contextlib.suppress(TimeoutError):
            async with asyncio.timeout(self._nav_timeout):
                await loaded


__all__ = [
    "BROWSER_NAME",
    "IDLE_CLOSE_S",
    "MAX_NODES_CAP",
    "NAVIGATION_TIMEOUT_S",
    "TEXT_CHARS",
    "BrowserProcess",
    "EdgeBrowser",
    "Starter",
    "download_folder",
    "key_events",
    "page_text",
]
