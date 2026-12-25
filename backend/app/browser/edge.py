"""Flow's browser: the Edge Flow started, driven over CDP (3.0, PLAN §4).

``EdgeBrowser`` is the ``BrowserSession`` the browser tools use. It is cheap to
make: Edge starts on the first call that needs a page, and closes again after
ten idle minutes.

- **Only its own Edge.** It connects to the endpoint that the Edge it started
  wrote into Flow's own profile folder (launcher.py), never to a browser that
  was already running.
- **One tab for each task.** Every call names its task and reaches only that
  task's page, so two tasks that browse at once never see or act on each
  other's. A window a page opens is closed and noted, so the model never acts
  in a tab it did not choose. A task's page stays when its run ends, so the
  user can take over in it and the task can go on.
- **Every page load is checked.** ``Fetch`` pauses each document request (a
  link, a redirect, a frame) and lets it go on only to a public http or https
  address (urls.py).
- **Downloads are refused** unless the tool names a folder the user granted;
  then they go there and nowhere else, and never over a file that is there
  (downloads.py).
- **Dialogs** a page shows are dismissed and noted.
- **Refs** (``e12``) belong to one page of one task and are never given out
  twice. An act names one from a look since the page last navigated; the
  element is found again in the DOM each time, so a ref to something that has
  gone, or that is another task's, is refused, not guessed.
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
from dataclasses import dataclass, field, replace
from pathlib import Path
from typing import Any, Protocol

from . import downloads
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
    SHARED_TASK,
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
from .urls import Resolver, check_url, host_of, resolve_host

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
#: How often a page that moves on while Flow reads it is read again.
READ_TRIES = 3
#: How many tasks may have a page open; the one unused longest makes room.
MAX_TABS = 8
#: Pages nobody has gone anywhere with: what a new window shows.
_EMPTY_PAGES = frozenset(
    {"", "about:blank", "edge://newtab/", "chrome://newtab/", "chrome://new-tab-page/"}
)
_NO_PAGE = "No page is open in Flow's browser. Open one with browser_open."
#: How long after a click a page may still open a window because of it.
ACTIVATION_S = 5.0
#: How soon a new tab follows the page's asking for it.
ASKED_FOR_S = 2.0
#: How long a step that began a download waits for it: most are small, and only a
#: finished one has its name.
DOWNLOAD_WAIT_S = 5.0
#: How long closing waits for a finished download to reach the user's folder.
SAVE_TIMEOUT_S = 10.0
#: A note on a download holds names and a folder, which must not be cut.
_DOWNLOAD_NOTE_CHARS = 1_000
#: The most notes kept between looks.
MAX_NOTES = 10
#: Who the approval cards say acts.
BROWSER_NAME = "Flow's browser"

_SEARCH_ROLES = frozenset({"combobox", "searchbox"})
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
          textarea: tag === 'textarea', submit: submit,
          hasPassword: hasPassword, inForm: !!form};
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


@dataclass
class _Download:
    """One download Flow allowed, from its start to the user's folder."""

    tab: _Tab
    folder: str
    #: The page's name for it.
    suggested: str
    #: When it last got any further, and how far it was then.
    moved_at: float
    received: float = 0.0
    #: Whether the model has been told of it.
    told: bool = False
    #: The step from Flow's folder to the user's, once it runs.
    saving: asyncio.Task[None] | None = None
    #: Set when it is in the user's folder, or never will be.
    over: asyncio.Event = field(default_factory=asyncio.Event)

    @property
    def name(self) -> str:
        return clean(self.suggested, 120) or "a file"


class _Tab:
    """One task's page: where it is, and what Flow has seen of it."""

    def __init__(self, task: str) -> None:
        self.task = task
        self.target_id: str | None = None
        self.session_id: str | None = None
        #: The refs of the page as last seen -> its DOM nodes, and back. Empty
        #: once the page has gone, so a ref from it names nothing.
        self.refs: dict[str, int] = {}
        self.ref_of: dict[int, str] = {}
        #: Counts the pages the tab has shown, so a read can tell that the
        #: page changed under it.
        self.page_no = 0
        self.notes: list[str] = []
        self.last_refusal: str | None = None
        #: The address of the window the page is about to open: the new target
        #: itself has none yet.
        self.opening: str | None = None
        #: The address of a new tab the page asked for as Ctrl+click does, and
        #: when. Such a tab does not say who opened it.
        self.asked_for: tuple[str, float] | None = None
        #: When Flow last did something in the page: infinity while it does.
        self.acted_at = float("-inf")
        #: The user has taken over, until the task's next call.
        self.with_user = False
        self.download_began = False
        #: The frames in the page, so that what one of them starts is known to be
        #: this tab's.
        self.frames: set[str] = set()
        self.used_at = 0.0
        self.offs: list[Callable[[], None]] = []

    @property
    def session(self) -> str:
        """Its DevTools session. Never None in a command: without a session a
        command would go to the browser itself."""

        if self.session_id is None:
            raise BrowserClosedError("The tab was closed. Look again, or open a page.")
        return self.session_id

    def forget_page(self) -> None:
        self.refs.clear()
        self.ref_of.clear()

    def lost(self) -> None:
        self.target_id = self.session_id = None
        self.forget_page()
        offs, self.offs = self.offs, []
        for off in offs:
            off()

    def note(self, text: str, limit: int = 300) -> None:
        self.notes.append(clean(text, limit))
        del self.notes[:-MAX_NOTES]

    def take_notes(self) -> tuple[str, ...]:
        notes, self.notes = tuple(self.notes), []
        return notes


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
        download_wait_s: float = DOWNLOAD_WAIT_S,
        command_timeout_s: float = DEFAULT_TIMEOUT_S,
    ) -> None:
        self._profile_dir = profile_dir
        self._start: Starter = start or self._launch
        self._resolver = resolver
        self._allowed = tuple(allowed_origins)
        self._idle_close_s = idle_close_s
        self._nav_timeout = navigation_timeout_s
        self._settle_s = settle_s
        self._download_wait_s = download_wait_s
        self._command_timeout = command_timeout_s
        self._process: BrowserProcess | None = None
        self._client: CdpClient | None = None
        #: Each task's own tab. A task is never given another's.
        self._tabs: dict[str, _Tab] = {}
        #: Refs only count up, over every tab and page: one that has been given
        #: out never comes to mean anything else.
        self._highest_ref = 0
        self._start_lock = asyncio.Lock()
        self._op_lock = asyncio.Lock()
        self._busy = 0
        self._idle: asyncio.TimerHandle | None = None
        self._downloads_set = False
        self._downloads_to: str | None = None
        #: The tab ``_downloads_to`` was granted for: no other may use it.
        self._downloads_for: _Tab | None = None
        #: Each download that is not yet in the user's folder.
        self._downloading: dict[str, _Download] = {}
        self._offs: list[Callable[[], None]] = []
        self._tasks: set[asyncio.Task[None]] = set()

    # -- The contract (session.BrowserSession) ---------------------------------

    async def open(
        self, url: str, *, downloads_to: str | None = None, task: str = SHARED_TASK
    ) -> PageSnapshot:
        async with self._operation():
            normalized = await check_url(
                url, resolver=self._resolver, allowed_origins=self._allowed
            )
            client, tab = await self._ensure(task, start=True)
            await self._set_downloads(client, tab, downloads_to)
            known = set(self._downloading)
            await self._navigate(client, tab, normalized)
            await self._wait_for_downloads(tab, known)
            return await self._snapshot(client, tab)

    async def snapshot(
        self,
        *,
        find: str | None = None,
        screenshot: bool = False,
        max_nodes: int = MAX_NODES,
        task: str = SHARED_TASK,
    ) -> PageSnapshot:
        async with self._operation():
            client, tab = await self._ensure(task)
            return await self._snapshot(
                client, tab, find=find, screenshot=screenshot, max_nodes=max_nodes
            )

    async def describe(
        self, ref: str | None, *, task: str = SHARED_TASK
    ) -> ElementInfo:
        async with self._operation():
            client, tab = await self._ensure(task)
            url = await self._current_url(client, tab)
            if ref is None:
                focused = await self._focused(client, tab)
                if focused is None:
                    return ElementInfo(url, None)
                ref = self._ref(tab, focused)
            backend, object_id = await self._resolve(client, tab, ref)
            node = await self._node(client, tab, backend, object_id)
            return ElementInfo(url, replace(node, ref=ref.strip()))

    async def act(
        self,
        ref: str | None,
        action: BrowserAction,
        *,
        text: str | None = None,
        downloads_to: str | None = None,
        task: str = SHARED_TASK,
    ) -> BrowserActResult:
        async with self._operation():
            client, tab = await self._ensure(task)
            await self._set_downloads(client, tab, downloads_to)
            before = await self._current_url(client, tab)
            if action == "back":
                return await self._back(client, tab, before)
            started = client.expect(
                "Page.frameStartedLoading",
                session_id=tab.session,
                predicate=lambda p: p.get("frameId") == tab.target_id,
            )
            loaded = client.expect("Page.loadEventFired", session_id=tab.session)
            tab.acted_at = float("inf")
            tab.download_began = False
            known = set(self._downloading)
            try:
                message = await self._do(client, tab, ref, action, text)
                await self._settle(tab, started, loaded)
                await self._wait_for_downloads(tab, known)
            finally:
                tab.acted_at = asyncio.get_running_loop().time()
                started.cancel()
                loaded.cancel()
            after = await self._current_url(client, tab)
            navigated = after if after != before else None
            if navigated is not None:
                message += f" The page is now {after[:300]}."
            return BrowserActResult(True, message, navigated, self._notes(tab))

    async def show(self, *, task: str = SHARED_TASK) -> None:
        """Bring the task's page to the front, for the user to go on in it."""

        async with self._operation():
            client, tab = await self._ensure(task)
            await client.send("Page.bringToFront", session_id=tab.session)
            tab.with_user = True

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
        for task in self._tasks - self._saving():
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

    async def _ensure(
        self, task: str, *, start: bool = False
    ) -> tuple[CdpClient, _Tab]:
        """The connection and the task's own tab, starting Edge when ``start``.

        Without ``start`` a task with no page is an error, whatever pages other
        tasks have open: a look or an act needs a page of its own.
        """

        async with self._start_lock:
            client = self._client
            if client is None or client.closed or not self.running:
                await self._shutdown()
                if not start:
                    raise BrowserClosedError(_NO_PAGE)
                process = await self._start()
                self._process = process
                try:
                    # Not before: until it has started, this folder may be in use by
                    # the browser of another Flow.
                    await asyncio.to_thread(downloads.clear, self._staging())
                    client = await CdpClient.connect(
                        process.ws_url, default_timeout=self._command_timeout
                    )
                    self._client = client
                    self._subscribe_browser(client)
                    await client.send("Target.setDiscoverTargets", {"discover": True})
                    await self._set_downloads(client, None, None)
                except BaseException:
                    await self._shutdown()
                    raise
            tab = self._tabs.get(task)
            if tab is None:
                if not start:
                    raise BrowserClosedError(_NO_PAGE)
                await self._make_room(client)
                tab = self._tabs[task] = _Tab(task)
            tab.used_at = asyncio.get_running_loop().time()
            tab.with_user = False
            if tab.session_id is None:
                await self._attach(client, tab)
            return client, tab

    async def _make_room(self, client: CdpClient) -> None:
        """Close the tabs of tasks that have not used them for as long as the
        browser itself stays open unused, and the oldest when there are many."""

        now = asyncio.get_running_loop().time()
        by_age = sorted(self._tabs.values(), key=lambda tab: tab.used_at)
        spare = len(by_age) - MAX_TABS + 1
        for index, tab in enumerate(by_age):
            if index >= spare and now - tab.used_at < self._idle_close_s:
                break
            del self._tabs[tab.task]
            target = tab.target_id
            tab.lost()
            if target is not None:
                await self._close_target(client, target)

    async def _attach(self, client: CdpClient, tab: _Tab) -> None:
        """Give the task a tab: the empty one Edge started with, else a new one
        in a window of its own. Never a page of another task or of the user."""

        targets = await client.send("Target.getTargets")
        taken = {other.target_id for other in self._tabs.values()}
        target_id = next(
            (
                str(info.get("targetId"))
                for info in targets.get("targetInfos") or []
                if isinstance(info, dict)
                and info.get("type") == "page"
                and info.get("targetId") not in taken
                and str(info.get("url") or "") in _EMPTY_PAGES
            ),
            None,
        )
        if target_id is None:
            created = await client.send(
                "Target.createTarget",
                {"url": "about:blank", "newWindow": True, "background": True},
            )
            target_id = str(created.get("targetId"))
        attached = await client.send(
            "Target.attachToTarget", {"targetId": target_id, "flatten": True}
        )
        session = attached.get("sessionId")
        if not isinstance(session, str):
            raise BrowserClosedError("Flow's browser did not open its tab.")
        self._subscribe_tab(client, tab, session)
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
        tab.forget_page()
        tab.target_id, tab.session_id = target_id, session

    async def _shutdown(self) -> None:
        """Close the connection and the browser, if they are open."""

        client, self._client = self._client, None
        process, self._process = self._process, None
        tabs, self._tabs = self._tabs, {}
        for tab in tabs.values():
            tab.lost()
        self._downloads_set = False
        self._downloads_to = self._downloads_for = None
        saving = self._saving()
        self._downloading.clear()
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
            if saving:
                await asyncio.wait(saving, timeout=SAVE_TIMEOUT_S)
            await asyncio.to_thread(downloads.clear, self._staging())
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
        if self._busy or self._process is None:
            return
        # Closing ends a download under way. One that gets no further does not
        # keep the browser open.
        lately = asyncio.get_running_loop().time() - self._idle_close_s
        if any(
            item.saving is not None or item.moved_at > lately
            for item in self._downloading.values()
        ):
            self._arm_idle()
        else:
            self._spawn(self._close_idle())

    async def _close_idle(self) -> None:
        async with self._op_lock:
            if self._process is not None:
                logger.info("Flow's browser closes after %g s idle", self._idle_close_s)
                await self._shutdown()

    def _spawn(self, work: Coroutine[Any, Any, None]) -> asyncio.Task[None]:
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
        return task

    # -- Events ----------------------------------------------------------------

    def _tab_with(
        self, *, target: object = None, session: object = None
    ) -> _Tab | None:
        for tab in self._tabs.values():
            if (target is not None and tab.target_id == target) or (
                session is not None and tab.session_id == session
            ):
                return tab
        return None

    def _tab_that_asked(self, url: str) -> _Tab | None:
        """The tab whose page has just asked for a new one at ``url``.

        Ctrl+Enter on a link opens a tab that names no opener, and a page can
        fake it when Flow clicks. One the user opens by hand is not matched.
        """

        now = asyncio.get_running_loop().time()
        for tab in self._tabs.values():
            if (
                url
                and tab.asked_for is not None
                and tab.asked_for[0] == url
                and now - tab.asked_for[1] < ASKED_FOR_S
            ):
                tab.asked_for = None
                return tab
        return None

    def _subscribe_browser(self, client: CdpClient) -> None:
        def created(params: dict[str, Any]) -> None:
            info = params.get("targetInfo") or {}
            if info.get("type") != "page":
                return
            tab = self._tab_with(target=info.get("openerId"))
            if tab is None and not info.get("openerId"):
                tab = self._tab_that_asked(str(info.get("url") or ""))
            if tab is None or tab.with_user:
                # The user's own window, or one of the sign-in they do now.
                return
            opening, tab.opening = tab.opening, None
            address = clean(opening or info.get("url"), 1_000)
            tab.note(
                f"The page tried to open a new window ({address or 'no address'}); "
                "Flow closed it. Open the address with browser_open if it is needed."
            )
            self._spawn(self._close_target(client, str(info.get("targetId"))))

        def destroyed(params: dict[str, Any]) -> None:
            self._tab_lost(
                self._tab_with(target=params.get("targetId")), "The tab was closed."
            )

        def detached(params: dict[str, Any]) -> None:
            self._tab_lost(
                self._tab_with(session=params.get("sessionId")), "Flow lost the tab."
            )

        def download(params: dict[str, Any]) -> None:
            frame = params.get("frameId")
            tab = self._tab_with(target=frame) or next(
                (tab for tab in self._tabs.values() if frame in tab.frames), None
            )
            if tab is None and len(self._tabs) == 1:
                # A frame Flow did not see made, in the only page there is.
                tab = next(iter(self._tabs.values()))
            suggested = str(params.get("suggestedFilename") or "")
            name = clean(suggested, 120) or "a file"
            guid = str(params.get("guid") or "")
            folder = self._downloads_to
            if tab is not None:
                tab.download_began = True
            if folder is not None and tab is not None and tab is self._downloads_for:
                now = asyncio.get_running_loop().time()
                self._downloading[guid] = _Download(tab, folder, suggested, now)
                return
            if folder is not None and guid:
                # Another task's page, or one that cannot be told: the folder
                # was not granted for it.
                self._spawn(self._cancel_download(client, guid))
            if tab is not None:
                tab.note(
                    f"The page started a download of {name}; Flow refused it: "
                    "downloads go only to a folder the user granted."
                )
            elif folder is not None and self._downloads_for is not None:
                # Without its name, which may be another task's business.
                self._downloads_for.note(
                    "A download began and was refused: with several pages open, "
                    "Flow could not tell which of them started it. Open the file's "
                    "own address with browser_open."
                )

        def progress(params: dict[str, Any]) -> None:
            state = params.get("state")
            guid = str(params.get("guid") or "")
            known = self._downloading.get(guid)
            if state == "completed" and known is not None:
                if known.saving is None:
                    known.saving = self._spawn(self._save_download(guid, known))
            elif state in ("completed", "canceled"):
                if known is not None:
                    del self._downloading[guid]
                    known.over.set()
                    known.tab.note(
                        f"The download of {known.name} stopped before it was "
                        "finished; nothing was saved."
                    )
                if guid:
                    self._spawn(self._drop_download(guid))
            elif known is not None:
                received = float(params.get("receivedBytes") or 0)
                if received > known.received:
                    known.received = received
                    known.moved_at = asyncio.get_running_loop().time()

        self._offs += [
            client.on("Target.targetCreated", created),
            client.on("Target.targetDestroyed", destroyed),
            client.on("Target.detachedFromTarget", detached),
            client.on("Browser.downloadWillBegin", download),
            client.on("Browser.downloadProgress", progress),
        ]

    def _subscribe_tab(self, client: CdpClient, tab: _Tab, session: str) -> None:
        def dialog(params: dict[str, Any]) -> None:
            kind = str(params.get("type") or "alert")
            message = clean(params.get("message"), 200)
            # Leaving a page is allowed; anything a page asks to confirm is not.
            accept = kind in ("alert", "beforeunload")
            tab.note(
                f'The page showed a {kind} dialog: "{message}". Flow '
                + ("closed it." if accept else "cancelled it.")
            )
            self._spawn(self._answer_dialog(client, session, accept))

        def paused(params: dict[str, Any]) -> None:
            self._spawn(self._check_request(client, tab, session, params))

        def navigated(params: dict[str, Any]) -> None:
            frame = params.get("frame") or {}
            if frame.get("parentId"):
                tab.frames.add(str(frame.get("id")))
            else:
                tab.page_no += 1
                tab.forget_page()
                tab.frames.clear()

        def framed(params: dict[str, Any]) -> None:
            tab.frames.add(str(params.get("frameId")))

        def opening(params: dict[str, Any]) -> None:
            tab.opening = str(params.get("url") or "") or None

        def requested(params: dict[str, Any]) -> None:
            now = asyncio.get_running_loop().time()
            if (
                params.get("disposition") in ("newTab", "newWindow")
                and now - tab.acted_at < ACTIVATION_S
            ):
                tab.asked_for = (str(params.get("url") or ""), now)

        tab.offs += [
            client.on("Page.windowOpen", opening, session_id=session),
            client.on("Page.frameRequestedNavigation", requested, session_id=session),
            client.on("Page.javascriptDialogOpening", dialog, session_id=session),
            client.on("Fetch.requestPaused", paused, session_id=session),
            client.on("Page.frameNavigated", navigated, session_id=session),
            client.on("Page.frameAttached", framed, session_id=session),
        ]

    def _tab_lost(self, tab: _Tab | None, why: str) -> None:
        if tab is not None:
            tab.lost()
            tab.note(why + " The next call opens a new one.")

    async def _cancel_download(self, client: CdpClient, guid: str) -> None:
        with contextlib.suppress(BrowserError):
            await client.send("Browser.cancelDownload", {"guid": guid})

    def _staging(self) -> Path:
        """Flow's own folder for downloads under way, beside the profile."""

        from .launcher import default_profile_dir

        return (self._profile_dir or default_profile_dir()).parent / "downloads"

    async def _save_download(self, guid: str, item: _Download) -> None:
        file = downloads.staged(self._staging(), guid)
        try:
            saved = await asyncio.to_thread(
                downloads.move_in, file, item.folder, item.suggested
            )
        except OSError as exc:
            logger.warning("Flow's browser: a download was not saved: %s", exc)
            item.tab.note(
                f"The download of {item.name} finished, but it could not be saved in "
                f"{item.folder}. The disk may be full, or the folder may not allow it.",
                _DOWNLOAD_NOTE_CHARS,
            )
        else:
            wanted = downloads.file_name(item.suggested)
            item.tab.note(
                f"A download finished: {saved.name} in {item.folder}."
                + (
                    f" It is not {wanted}, which was there already."
                    if saved.name != wanted
                    else ""
                ),
                _DOWNLOAD_NOTE_CHARS,
            )
        finally:
            self._downloading.pop(guid, None)
            item.over.set()

    def _saving(self) -> set[asyncio.Task[None]]:
        """The finished downloads on their way to the user's folder."""

        items = self._downloading.values()
        return {item.saving for item in items if item.saving is not None}

    async def _wait_for_downloads(self, tab: _Tab, known: Collection[str]) -> None:
        """Give what this step began to download, all but ``known``, a moment.

        Until it has finished nobody knows its name, and the one the page gives it
        may be that of an older file of the user's.
        """

        begun = [
            item
            for guid, item in self._downloading.items()
            if item.tab is tab and guid not in known
        ]
        with contextlib.suppress(TimeoutError):
            async with asyncio.timeout(self._download_wait_s):
                for item in begun:
                    await item.over.wait()

    def _notes(self, tab: _Tab) -> tuple[str, ...]:
        """What to tell the task now, a download still under way included."""

        for item in self._downloading.values():
            if item.tab is tab and not item.told:
                item.told = True
                tab.note(
                    f"Downloading {item.name} to {item.folder}. It is not there yet, "
                    "and may get another name: call browser_look in a while, which "
                    "says when it has finished and what it is called.",
                    _DOWNLOAD_NOTE_CHARS,
                )
        return tab.take_notes()

    async def _drop_download(self, guid: str) -> None:
        file = downloads.staged(self._staging(), guid)
        with contextlib.suppress(OSError):
            await asyncio.to_thread(file.unlink, missing_ok=True)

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
        self, client: CdpClient, tab: _Tab, session: str, params: dict[str, Any]
    ) -> None:
        """Let a paused page load go on only to a public address."""

        request_id = params.get("requestId")
        url = str((params.get("request") or {}).get("url") or "")
        if not isinstance(request_id, str):
            return
        try:
            await check_url(url, resolver=self._resolver, allowed_origins=self._allowed)
        except BlockedUrlError as exc:
            tab.last_refusal = f"Flow's browser refused to load {url[:200]}: {exc}"
            tab.note(tab.last_refusal)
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
            # The host alone: an address carries what was searched for.
            logger.debug("Flow's browser could not resolve %s", host_of(url))
        with contextlib.suppress(BrowserError):
            await client.send(
                "Fetch.continueRequest", {"requestId": request_id}, session_id=session
            )

    # -- Downloads -------------------------------------------------------------

    async def _set_downloads(
        self, client: CdpClient, tab: _Tab | None, folder: str | None
    ) -> None:
        """Refuse downloads, or take ``tab``'s, for ``folder`` (a granted folder).

        The browser has one such setting for every tab, so whose it is is kept
        beside it, and another tab's download is cancelled as it begins.
        """

        folder = download_folder(folder)
        self._downloads_for = tab
        if self._downloads_set and folder == self._downloads_to:
            return
        params: dict[str, Any] = {"behavior": "deny", "eventsEnabled": True}
        if folder is not None:
            from ..file_security import ensure_private_directory

            staging = await asyncio.to_thread(ensure_private_directory, self._staging())
            # Under a name of its own: given the folder itself, the browser would
            # replace a file of the same name there.
            params = {
                "behavior": "allowAndName",
                "downloadPath": str(staging),
                "eventsEnabled": True,
            }
        await client.send("Browser.setDownloadBehavior", params)
        self._downloads_set, self._downloads_to = True, folder

    # -- Reading the page ------------------------------------------------------

    def _ref(self, tab: _Tab, backend: int) -> str:
        """The ref of one element of the tab's page: the same for as long as
        the page is there, and never one that was given out before."""

        known = tab.ref_of.get(backend)
        if known is not None:
            return known
        # The browser numbers each site's elements from 1, so two pages have
        # an "e12" each; here only the first of them gets that name.
        self._highest_ref = max(self._highest_ref + 1, backend)
        ref = ref_for(self._highest_ref)
        tab.refs[ref], tab.ref_of[backend] = backend, ref
        return ref

    async def _navigate(self, client: CdpClient, tab: _Tab, url: str) -> None:
        tab.last_refusal = None
        tab.download_began = False
        loaded = client.expect("Page.loadEventFired", session_id=tab.session)
        try:
            result = await client.send(
                "Page.navigate",
                {"url": url},
                session_id=tab.session,
                timeout_s=self._nav_timeout,
            )
            error = result.get("errorText")
            if error:
                if "BLOCKED_BY_CLIENT" in str(error) and tab.last_refusal:
                    raise BlockedUrlError(tab.last_refusal)
                if "ERR_ABORTED" in str(error) and await self._is_download(tab):
                    # The address is a file: the tab stays on the page it had,
                    # and the notes say where the file went or why not.
                    return
                raise NavigationError(f"{url[:300]} did not load ({error}).")
            if result.get("loaderId"):
                with contextlib.suppress(TimeoutError):
                    async with asyncio.timeout(self._nav_timeout):
                        await loaded
        finally:
            loaded.cancel()
        tab.forget_page()

    async def _is_download(self, tab: _Tab) -> bool:
        """Whether the page load that just ended was a download starting."""

        for _ in range(10):
            if tab.download_began:
                return True
            await asyncio.sleep(self._settle_s / 10)
        return tab.download_began

    async def _snapshot(
        self,
        client: CdpClient,
        tab: _Tab,
        *,
        find: str | None = None,
        screenshot: bool = False,
        max_nodes: int = MAX_NODES,
    ) -> PageSnapshot:
        """Look at the page: one page, whole.

        Many pages send the tab on the moment they have loaded (a sign-in, a
        consent page). A look that spans that would show one page's elements
        under another's title, so it is taken again.
        """

        for left in range(READ_TRIES - 1, -1, -1):
            page_no = tab.page_no
            try:
                seen = await self._read_page(
                    client,
                    tab,
                    find=find,
                    screenshot=screenshot,
                    max_nodes=max_nodes,
                )
            except (CdpError, BrowserClosedError):
                if client.closed or not left:
                    raise
                # The page's end can be told after the error it caused.
                await asyncio.sleep(self._settle_s / 4)
                if page_no == tab.page_no:
                    raise
            else:
                if page_no == tab.page_no:
                    # Refs are given out here, for a page that is still there.
                    nodes = tuple(
                        replace(node, ref=self._ref(tab, backend_id(node.ref) or 0))
                        for node in seen.nodes
                    )
                    return replace(seen, nodes=nodes, notes=self._notes(tab))
            with contextlib.suppress(TimeoutError):
                await client.wait_for(
                    "Page.loadEventFired",
                    session_id=tab.session,
                    timeout_s=self._settle_s,
                )
        raise NavigationError(
            "The page keeps moving on to another one. Call browser_look in a moment."
        )

    async def _read_page(
        self,
        client: CdpClient,
        tab: _Tab,
        *,
        find: str | None,
        screenshot: bool,
        max_nodes: int,
    ) -> PageSnapshot:
        limit = max(1, min(max_nodes, MAX_NODES_CAP))
        tree = await client.send("Accessibility.getFullAXTree", session_id=tab.session)
        parsed = parse_ax_tree(tree.get("nodes") or [], find=find, max_nodes=limit)
        secret = await self._password_fields(client, tab, parsed.text_fields)
        nodes = tuple(
            replace(node, is_password=True, value="")
            if backend_id(node.ref) in secret
            else node
            for node in parsed.nodes
        )
        page = await self._evaluate(client, tab, _JS_PAGE_TEXT)
        if not isinstance(page, dict):
            page = {}
        png: bytes | None = None
        if screenshot:
            shot = await client.send(
                "Page.captureScreenshot", {"format": "png"}, session_id=tab.session
            )
            try:
                png = base64.b64decode(str(shot.get("data") or ""), validate=True)
            except (binascii.Error, ValueError):
                png = None
        return PageSnapshot(
            url=str(page.get("url") or await self._current_url(client, tab)),
            title=clean(page.get("title"), 200),
            nodes=nodes,
            text_excerpt=page_text(page.get("text")),
            screenshot_png=png or None,
            truncated=parsed.truncated,
        )

    async def _password_fields(
        self, client: CdpClient, tab: _Tab, backends: tuple[int, ...]
    ) -> set[int]:
        async def check(backend: int) -> bool:
            try:
                described = await client.send(
                    "DOM.describeNode",
                    {"backendNodeId": backend},
                    session_id=tab.session,
                )
            except CdpError:
                return False
            return is_password_input(described)

        answers = await asyncio.gather(*(check(backend) for backend in backends))
        return {backend for backend, yes in zip(backends, answers, strict=True) if yes}

    async def _current_url(self, client: CdpClient, tab: _Tab) -> str:
        tree = await client.send("Page.getFrameTree", session_id=tab.session)
        frame = (tree.get("frameTree") or {}).get("frame") or {}
        return str(frame.get("url") or "")

    async def _world(self, client: CdpClient, tab: _Tab) -> int:
        """An isolated world in the tab's main frame: the page's own scripts
        cannot change what runs there."""

        tree = await client.send("Page.getFrameTree", session_id=tab.session)
        frame = (tree.get("frameTree") or {}).get("frame") or {}
        world = await client.send(
            "Page.createIsolatedWorld",
            {"frameId": frame.get("id") or tab.target_id, "worldName": _WORLD},
            session_id=tab.session,
        )
        context = world.get("executionContextId")
        if not isinstance(context, int):
            raise BrowserClosedError("Flow's browser could not read the page.")
        return context

    async def _evaluate(
        self, client: CdpClient, tab: _Tab, expression: str, *, by_value: bool = True
    ) -> Any:
        context = await self._world(client, tab)
        answer = await client.send(
            "Runtime.evaluate",
            {
                "expression": expression,
                "contextId": context,
                "returnByValue": by_value,
            },
            session_id=tab.session,
        )
        if answer.get("exceptionDetails"):
            return None
        result = answer.get("result") or {}
        return result.get("value") if by_value else result

    async def _focused(self, client: CdpClient, tab: _Tab) -> int | None:
        result = await self._evaluate(client, tab, _JS_FOCUSED, by_value=False)
        object_id = result.get("objectId") if isinstance(result, dict) else None
        if not isinstance(object_id, str):
            return None
        try:
            described = await client.send(
                "DOM.describeNode", {"objectId": object_id}, session_id=tab.session
            )
        except CdpError:
            return None
        node = described.get("node") or {}
        if str(node.get("nodeName", "")).upper() in ("BODY", "HTML", ""):
            return None
        backend = node.get("backendNodeId")
        return backend if isinstance(backend, int) and backend > 0 else None

    async def _resolve(self, client: CdpClient, tab: _Tab, ref: str) -> tuple[int, str]:
        """The DOM node a ref names, as it is now, and a handle to it."""

        name = ref.strip()
        if backend_id(name) is None:
            raise StaleReferenceError(
                f"'{ref[:40]}' is not a ref. Refs come from browser_look and look "
                "like e12."
            )
        backend = tab.refs.get(name)
        if backend is None:
            # Of a page that has gone, or of another task's.
            raise StaleReferenceError(
                f"{name} is not on the page as Flow last saw it. Call "
                "browser_look for fresh refs."
            )
        context = await self._world(client, tab)
        try:
            resolved = await client.send(
                "DOM.resolveNode",
                {"backendNodeId": backend, "executionContextId": context},
                session_id=tab.session,
            )
        except CdpError as exc:
            tab.refs.pop(name, None)
            tab.ref_of.pop(backend, None)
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
        tab: _Tab,
        object_id: str,
        declaration: str,
        *args: object,
    ) -> Any:
        try:
            answer = await client.send(
                "Runtime.callFunctionOn",
                {
                    "objectId": object_id,
                    "functionDeclaration": declaration,
                    "arguments": [{"value": arg} for arg in args],
                    "returnByValue": True,
                },
                session_id=tab.session,
            )
        except CdpError as exc:
            raise StaleReferenceError(
                "The page changed before Flow could do that. Call browser_look "
                "for fresh refs."
            ) from exc
        details = answer.get("exceptionDetails")
        if details:
            text = clean((details.get("exception") or {}).get("description"), 160)
            raise BrowserActionError(
                "The page did not let Flow do that" + (f": {text}" if text else ".")
            )
        return (answer.get("result") or {}).get("value")

    async def _node(
        self, client: CdpClient, tab: _Tab, backend: int, object_id: str
    ) -> PageNode:
        """One element as the policy needs it: role, name, password, its form."""

        described = await client.send(
            "DOM.describeNode", {"backendNodeId": backend}, session_id=tab.session
        )
        password = is_password_input(described)
        base: PageNode | None = None
        with contextlib.suppress(CdpError):
            partial = await client.send(
                "Accessibility.getPartialAXTree",
                {"backendNodeId": backend, "fetchRelatives": False},
                session_id=tab.session,
            )
            for ax in partial.get("nodes") or []:
                if isinstance(ax, dict) and ax.get("backendDOMNodeId") == backend:
                    base = node_from_ax(ax, is_password=password)
                    break
        if base is None:
            tag = str((described.get("node") or {}).get("nodeName", "")).lower()
            base = PageNode(ref_for(backend), tag, "", "", password)
        form = await self._call(client, tab, object_id, _JS_FORM)
        if not isinstance(form, dict):
            form = {}
        return replace(
            base,
            form_submit=clean(form.get("submit"), 160),
            form_has_password=bool(form.get("hasPassword")),
            is_submit=bool(form.get("isSubmit")),
            # Search engines search from a textarea that offers suggestions, where
            # Enter searches. An editable area may be a chat, whatever its role.
            multiline=bool(form.get("multiline"))
            and not (form.get("textarea") and base.role in _SEARCH_ROLES),
        )

    # -- Acting ----------------------------------------------------------------

    async def _do(
        self,
        client: CdpClient,
        tab: _Tab,
        ref: str | None,
        action: BrowserAction,
        text: str | None,
    ) -> str:
        if action == "scroll":
            return await self._scroll(client, tab, ref, text)
        if action == "press":
            return await self._press(client, tab, ref, text)
        if ref is None:
            raise BrowserActionError(f"{action} needs a ref from browser_look.")
        backend, object_id = await self._resolve(client, tab, ref)
        name = ref.strip()
        if action in ("type", "select"):
            await self._refuse_password(client, tab, backend, object_id)
        if action == "click":
            return await self._click(client, tab, object_id, name)
        if action == "type":
            return await self._type(client, tab, object_id, name, text or "")
        if action == "select":
            return await self._select(client, tab, object_id, name, text or "")
        raise BrowserActionError(f"Flow's browser cannot {action}.")

    async def _refuse_password(
        self, client: CdpClient, tab: _Tab, backend: int, object_id: str
    ) -> None:
        node = await self._node(client, tab, backend, object_id)
        if node.is_password or (
            node.role in ("textbox", "") and secret_label(node.name)
        ):
            raise PasswordFieldError(
                "Flow never types into a password field. The user can take over "
                "and sign in themselves."
            )

    async def _click(
        self, client: CdpClient, tab: _Tab, object_id: str, name: str
    ) -> str:
        box = await self._call(client, tab, object_id, _JS_RECT)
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
                    "Input.dispatchMouseEvent", params, session_id=tab.session
                )
        else:
            # Hidden or covered by something else: click the element itself, so
            # the click lands on what was asked for and not on what lies on top.
            await self._call(client, tab, object_id, _JS_CLICK)
        return f"Clicked {name}."

    async def _type(
        self, client: CdpClient, tab: _Tab, object_id: str, name: str, text: str
    ) -> str:
        kind = await self._call(client, tab, object_id, _JS_FOCUS_AND_SELECT)
        if kind not in ("field", "editable"):
            raise BrowserActionError(f"{name} is not a field Flow can type into.")
        if text:
            await client.send(
                "Input.insertText", {"text": text}, session_id=tab.session
            )
            return f"Typed {len(text)} character(s) into {name}."
        for event in key_events("Delete"):
            await client.send("Input.dispatchKeyEvent", event, session_id=tab.session)
        return f"Cleared {name}."

    async def _select(
        self, client: CdpClient, tab: _Tab, object_id: str, name: str, text: str
    ) -> str:
        if not text.strip():
            raise BrowserActionError("Say which option to choose, in text.")
        answer = await self._call(client, tab, object_id, _JS_SELECT_OPTION, text)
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
        self, client: CdpClient, tab: _Tab, ref: str | None, text: str | None
    ) -> str:
        events = key_events(text or "")
        target = "the page"
        if ref is not None:
            backend, object_id = await self._resolve(client, tab, ref)
            await self._refuse_password(client, tab, backend, object_id)
            if not await self._call(client, tab, object_id, _JS_FOCUS):
                raise BrowserActionError(f"{ref.strip()} cannot take the keyboard.")
            target = ref.strip()
        else:
            focused = await self._focused(client, tab)
            if focused is not None:
                _backend, object_id = await self._resolve(
                    client, tab, self._ref(tab, focused)
                )
                await self._refuse_password(client, tab, focused, object_id)
        for event in events:
            await client.send("Input.dispatchKeyEvent", event, session_id=tab.session)
        return f"Pressed {text} in {target}."

    async def _scroll(
        self, client: CdpClient, tab: _Tab, ref: str | None, text: str | None
    ) -> str:
        direction = (text or "down").strip().lower()
        if direction not in ("up", "down", "top", "bottom"):
            raise BrowserActionError("Scroll up, down, top or bottom.")
        if ref is not None:
            _backend, object_id = await self._resolve(client, tab, ref)
            await self._call(client, tab, object_id, _JS_SCROLL_INTO_VIEW)
            return f"Scrolled {ref.strip()} into view."
        where = await self._evaluate(client, tab, f"({_JS_SCROLL_PAGE})({direction!r})")
        if isinstance(where, dict) and where.get("max"):
            share = round(100 * float(where.get("y") or 0) / float(where["max"]))
            return (
                f"Scrolled {direction}; now {min(100, max(0, share))}% down the page."
            )
        return f"Scrolled {direction}."

    async def _back(
        self, client: CdpClient, tab: _Tab, before: str
    ) -> BrowserActResult:
        history = await client.send("Page.getNavigationHistory", session_id=tab.session)
        index = history.get("currentIndex")
        entries = history.get("entries") or []
        if not isinstance(index, int) or index <= 0 or index > len(entries) - 1:
            return BrowserActResult(
                False,
                "There is no earlier page to go back to.",
                None,
                self._notes(tab),
            )
        entry = entries[index - 1]
        loaded = client.expect("Page.loadEventFired", session_id=tab.session)
        try:
            await client.send(
                "Page.navigateToHistoryEntry",
                {"entryId": entry.get("id")},
                session_id=tab.session,
            )
            with contextlib.suppress(TimeoutError):
                async with asyncio.timeout(self._nav_timeout):
                    await loaded
        finally:
            loaded.cancel()
        tab.forget_page()
        after = await self._current_url(client, tab)
        return BrowserActResult(
            True,
            f"Went back to {after[:300]}.",
            after if after != before else None,
            self._notes(tab),
        )

    async def _settle(
        self,
        tab: _Tab,
        started: asyncio.Future[dict[str, Any]],
        loaded: asyncio.Future[dict[str, Any]],
    ) -> None:
        """Wait briefly for a page load the action started, then for its end.

        An address that is a file starts a load that never ends: the page stays.
        """

        try:
            async with asyncio.timeout(self._settle_s):
                await started
        except TimeoutError:
            return
        with contextlib.suppress(TimeoutError):
            async with asyncio.timeout(self._nav_timeout):
                while not loaded.done() and not tab.download_began:
                    await asyncio.wait({loaded}, timeout=self._settle_s / 4)
        if loaded.done():
            loaded.result()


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
