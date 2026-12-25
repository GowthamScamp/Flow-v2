"""Work's three browser tools: ``browser_open``, ``browser_look``, ``browser_act``.

They drive Flow's own browser (``ctx.browser``, app/browser), never the
user's. Each step goes through the permission rules in safety.py first:

- what a page says is spotlighted as untrusted data (render.py) and taints
  the chat (``ctx.taint.mark("page", url)``);
- a password field is never acted on: the user is offered **Take over**;
- a step that submits, buys, signs in or sends always asks;
- typing text the user did not write asks while the chat is tainted, and so does
  opening an address that takes something along (addresses.py);
- every open and act counts against the task's runaway limits.

Nothing from app/browser, access.risk or media is imported until a tool
runs, so starting Flow stays light.
"""

from __future__ import annotations

import contextlib
from typing import TYPE_CHECKING, Any, ClassVar, cast

from ..base import ApprovalMode, ApprovalRequest, Tool, ToolContext, ToolResult
from .addresses import carries_data
from .render import digest, render_page
from .safety import Ruling, classify_step, rule, user_wrote

if TYPE_CHECKING:
    from ...access.limits import ActionBudget
    from ...access.taint import Taint
    from ...browser.session import (
        BrowserAction,
        BrowserSession,
        ElementInfo,
        PageNode,
        PageSnapshot,
    )

#: Who the approval cards say acts.
TARGET_APP = "Flow's browser"
SOURCE = "browser"
CAPABILITY = "browser_automation"
#: The card's tag for an address that takes something along.
SENDS_DATA = "sends_data"
ACTIONS: tuple[str, ...] = ("click", "type", "select", "press", "scroll", "back")
#: The most text one ``type`` writes.
MAX_TYPED = 10_000
#: How many elements the look after an act shows: enough to go on with.
AFTER_ACT_NODES = 60


def _browser(ctx: ToolContext) -> BrowserSession | ToolResult:
    if ctx.browser is None:
        return ToolResult.failure(
            "Flow's browser is not available here. The user can turn it on in "
            "Settings → Browser. Or use web_search and fetch_page."
        )
    if ctx.permission(CAPABILITY) == "deny":
        return ToolResult.failure(
            "Flow's browser is turned off by this task's permissions."
        )
    return ctx.browser


def _task(ctx: ToolContext) -> str:
    """Whose page the tools work on: the task's own, never another task's."""

    return ctx.session_id or "flow"


async def _hand_over(ctx: ToolContext) -> None:
    """The user takes over: this task's page comes to the front, since another
    task may have one open too. What fails here does not stop the user."""

    from ...browser.errors import BrowserError

    if ctx.browser is not None:
        with contextlib.suppress(BrowserError):
            await ctx.browser.show(task=_task(ctx))


def _taint(ctx: ToolContext) -> Taint:
    if ctx.taint is None:
        from ...access.taint import Taint

        ctx.taint = Taint()
    return ctx.taint


def _budget(ctx: ToolContext) -> ActionBudget:
    if ctx.action_budget is None:
        from ...access.limits import ActionBudget

        ctx.action_budget = ActionBudget()
    return ctx.action_budget


async def _admit(ctx: ToolContext) -> ToolResult | None:
    from ...access.limits import LimitReached

    try:
        await _budget(ctx).admit()
    except LimitReached as exc:
        return ToolResult.failure(str(exc))
    return None


def _observe(ctx: ToolContext, snapshot: PageSnapshot) -> str | None:
    from ...access.limits import LimitReached

    try:
        _budget(ctx).observe(digest(snapshot))
    except LimitReached as exc:
        return str(exc)
    return None


def download_folder(ctx: ToolContext) -> str | None:
    """Where a download may go: a folder the user granted Edit for, or None.

    The conversation's own folder first, then the other granted folders.
    """

    grants = ctx.grants
    if grants is None:
        return None
    candidates = [ctx.workspace_dir] if ctx.workspace_dir else []
    candidates += [grant.target for grant in grants.folders()]
    for folder in candidates:
        if folder and grants.folder_level(folder) in ("edit", "edit_commands"):
            return folder
    return None


def _failure(exc: Exception) -> ToolResult:
    """A browser error as the model should read it."""

    from ...browser.errors import BrowserStoppedError, CdpTimeoutError

    if isinstance(exc, BrowserStoppedError):
        return ToolResult.failure("Stopped: the user pressed Stop.")
    if isinstance(exc, CdpTimeoutError):
        return ToolResult.failure(f"Flow's browser did not answer in time ({exc}).")
    return ToolResult.failure(str(exc) or type(exc).__name__)


async def _screenshot(
    ctx: ToolContext, png: bytes | None
) -> tuple[tuple[str, ...], str]:
    """The screenshot as an attachment, and a line about it for the model."""

    if png is None:
        return (), "(No screenshot could be taken.)"
    if ctx.store_image is None:
        return (), "(The screenshot was left out: this chat cannot keep images.)"
    from ...media.screens import prepare_screenshot

    try:
        jpeg, width, height = prepare_screenshot(png)
    except ValueError:
        return (), "(The screenshot could not be read.)"
    image_id = await ctx.store_image(jpeg, "image/jpeg")
    return (image_id,), f"(Screenshot of the page attached, {width}x{height}.)"


def _decided(ctx: ToolContext, approved: bool, timed_out: bool = False) -> None:
    ctx.current_decided_by = "timeout" if timed_out else "user"
    if approved:
        ctx.current_decision = "approved"
    else:
        ctx.current_decision = "timed_out" if timed_out else "rejected"


def _took_over(what: str) -> ToolResult:
    """The user does this step themselves: the turn ends so they can."""

    return ToolResult(
        ok=True,
        output=(
            f"The user is taking over to {what} themselves in Flow's browser. "
            "Do not do it for them. Stop here; when the user says they are done, "
            "call browser_look and go on."
        ),
        terminate=True,
    )


def _saw(ctx: ToolContext, snapshot: PageSnapshot) -> None:
    """The chat has read this page, and the addresses it shows."""

    taint = _taint(ctx)
    taint.mark("page", snapshot.url)
    taint.saw_links(
        "\n".join(
            (
                snapshot.url,
                snapshot.text_excerpt,
                *(f"{node.name}\n{node.value}" for node in snapshot.nodes),
            )
        )
    )


async def _may_open(ctx: ToolContext, url: str) -> ToolResult | None:
    """Ask before an address takes along what the chat has read. None: open it."""

    from ...browser.urls import host_of

    taint = _taint(ctx)
    if not taint.tainted:
        return None
    # What a page was marked with is an address the chat was shown as well.
    links = taint.links | {detail for _source, detail in taint.sources}
    taken = carries_data(
        url, user_text=ctx.user_text, links=links, private=taint.private
    )
    if taken is None:
        return None
    where = host_of(url) or "this site"
    answer = await ctx.approve(
        ApprovalRequest(
            kind=CAPABILITY,
            summary=f"Open a page of {where[:80]}, and send it what is in the address",
            detail="\n\n".join(
                (
                    f"This address takes along {taken}, which you did not write and no "
                    "page gave. Opening it gives that to the site.",
                    taint.describe(),
                    f"Address:\n    {url[:2_000]}",
                )
            ),
            tool_call_id=ctx.current_tool_call_id,
            tool_name=BrowserOpenTool.name,
            risk_tags=(SENDS_DATA,),
            target_app=TARGET_APP,
            source=SOURCE,
        )
    )
    _decided(ctx, answer.approved, answer.timed_out)
    if answer.approved:
        return None
    note = f" The user said: {answer.note}" if answer.note else ""
    return ToolResult.failure(
        "The user did not allow opening that address, because of what it takes along. "
        f"Open the site's plain address instead, or go on without it.{note}"
    )


class BrowserOpenTool(Tool):
    name = "browser_open"
    description = (
        "Open a web page in Flow's own browser (not the user's). Returns the "
        "page's elements with refs, and its text."
    )
    parameters: ClassVar[dict[str, object]] = {
        "type": "object",
        "properties": {
            "url": {"type": "string", "description": "An http or https address."}
        },
        "required": ["url"],
    }

    def asks_first(self, args: dict[str, Any], ctx: ToolContext) -> bool:
        # It may ask about the address (_may_open): never beside another call.
        return ctx.taint is not None and ctx.taint.tainted

    async def execute(self, args: dict[str, Any], ctx: ToolContext) -> ToolResult:
        browser = _browser(ctx)
        if isinstance(browser, ToolResult):
            return browser
        url = str(args.get("url") or "").strip()
        if not url:
            return ToolResult.failure("Give the address to open, e.g. https://…")
        refused = await _may_open(ctx, url) or await _admit(ctx)
        if refused is not None:
            return refused
        from ...browser.errors import BrowserError

        try:
            snapshot = await browser.open(
                url, downloads_to=download_folder(ctx), task=_task(ctx)
            )
        except BrowserError as exc:
            return _failure(exc)
        _saw(ctx, snapshot)
        return ToolResult(
            ok=True,
            output=render_page(snapshot),
            details={"url": snapshot.url, "title": snapshot.title},
        )


class BrowserLookTool(Tool):
    name = "browser_look"
    description = (
        "Look at the page in Flow's browser again: its elements with refs, URL, "
        "title and text. find keeps matching elements; screenshot adds an image."
    )
    parameters: ClassVar[dict[str, object]] = {
        "type": "object",
        "properties": {
            "find": {
                "type": "string",
                "description": "Only elements whose role, name or value has this.",
            },
            "screenshot": {"type": "boolean", "description": "Add a screenshot."},
        },
    }

    async def execute(self, args: dict[str, Any], ctx: ToolContext) -> ToolResult:
        browser = _browser(ctx)
        if isinstance(browser, ToolResult):
            return browser
        find = str(args.get("find") or "").strip() or None
        screenshot = bool(args.get("screenshot"))
        from ...browser.errors import BrowserError

        try:
            snapshot = await browser.snapshot(
                find=find, screenshot=screenshot, task=_task(ctx)
            )
        except BrowserError as exc:
            return _failure(exc)
        _saw(ctx, snapshot)
        output = render_page(snapshot)
        images: tuple[str, ...] = ()
        if screenshot:
            images, line = await _screenshot(ctx, snapshot.screenshot_png)
            output += "\n" + line
        return ToolResult(
            ok=True,
            output=output,
            images=images,
            details={"url": snapshot.url, "title": snapshot.title},
        )


class BrowserActTool(Tool):
    name = "browser_act"
    description = (
        "Act on the page in Flow's browser, by a ref from the last look: click, "
        "type (text), select (text: the option), press (text: a key, e.g. "
        "Enter), scroll (text: up or down), back."
    )
    parameters: ClassVar[dict[str, object]] = {
        "type": "object",
        "properties": {
            "ref": {"type": "string", "description": "An element's ref, e.g. e12."},
            "action": {"type": "string", "enum": list(ACTIONS)},
            "text": {"type": "string", "description": "What to type, choose or press."},
        },
        "required": ["action"],
    }

    def asks_first(self, args: dict[str, Any], ctx: ToolContext) -> bool:
        # Some steps ask (R2, R3, a password field): never run one alongside others.
        return True

    async def execute(self, args: dict[str, Any], ctx: ToolContext) -> ToolResult:
        browser = _browser(ctx)
        if isinstance(browser, ToolResult):
            return browser
        action_name = str(args.get("action") or "")
        if action_name not in ACTIONS:
            return ToolResult.failure(f"action must be one of {', '.join(ACTIONS)}.")
        action = cast("BrowserAction", action_name)
        ref = str(args.get("ref") or "").strip() or None
        raw_text = args.get("text")
        text = None if raw_text is None else str(raw_text)
        problem = _check_arguments(action, ref, text)
        if problem is not None:
            return ToolResult.failure(problem)
        refused = await _admit(ctx)
        if refused is not None:
            return refused

        from ...browser.errors import BrowserError, PasswordFieldError

        info: ElementInfo | None = None
        try:
            # The element as it is now (press without a ref: the focused one),
            # so the rules judge what will really be acted on.
            if action != "back" and (ref is not None or action == "press"):
                info = await browser.describe(ref, task=_task(ctx))
            node = info.node if info is not None else None
            taint = _taint(ctx)
            ruling = rule(
                classify_step(action, node, text),
                tainted=taint.tainted,
                user_wrote_text=user_wrote(text or "", ctx.user_text),
                read_only=ctx.approval_mode == ApprovalMode.READ_ONLY,
                taint_note=taint.describe(),
            )
            blocked = await self._gate(ctx, ruling, action, node, info, text)
            if blocked is not None:
                return blocked
            result = await browser.act(
                ref,
                action,
                text=text,
                downloads_to=download_folder(ctx),
                task=_task(ctx),
            )
        except PasswordFieldError:
            return await self._password(ctx, info.url if info else "")
        except BrowserError as exc:
            return _failure(exc)

        lines = [result.message or ("Done." if result.ok else "That did not work.")]
        lines += [f"Note: {note}" for note in result.notes]
        try:
            snapshot = await browser.snapshot(task=_task(ctx))
        except BrowserError as exc:
            lines.append(f"(Could not look at the page afterwards: {exc})")
            if result.ok:
                return ToolResult.success("\n".join(lines))
            return ToolResult(ok=False, error="\n".join(lines), ran=True)
        _saw(ctx, snapshot)
        stuck = _observe(ctx, snapshot)
        lines.append(render_page(snapshot, max_nodes=AFTER_ACT_NODES))
        output = "\n".join(lines)
        if stuck is not None:
            return ToolResult(ok=False, error=f"{output}\n\n{stuck}", ran=True)
        if not result.ok:
            return ToolResult(ok=False, error=output, ran=True)
        return ToolResult(
            ok=True,
            output=output,
            details={
                "url": snapshot.url,
                "action": action,
                "ref": ref,
                "navigated_to": result.navigated_to,
            },
        )

    async def _gate(
        self,
        ctx: ToolContext,
        ruling: Ruling,
        action: BrowserAction,
        node: PageNode | None,
        info: ElementInfo | None,
        text: str | None,
    ) -> ToolResult | None:
        """None when the step may run; else what to answer instead."""

        from ...access.risk import PASSWORD_FIELD

        url = info.url if info is not None else ""
        if ruling.verdict == "deny":
            if PASSWORD_FIELD in ruling.step.tags:
                return await self._password(ctx, url)
            ctx.current_decision = "denied"
            return ToolResult.failure(ruling.reason or "Flow does not do that.")
        if ruling.verdict == "allow":
            return None
        answer = await ctx.approve(
            ApprovalRequest(
                kind=CAPABILITY,
                summary=_summary(action, node, text),
                detail=_detail(ruling, url, node, action, text),
                tool_call_id=ctx.current_tool_call_id,
                tool_name=self.name,
                risk_tags=ruling.step.tags,
                target_app=TARGET_APP,
                source=SOURCE,
                offers=("take_over",),
            )
        )
        if answer.take_over or answer.grant == "take_over":
            _decided(ctx, approved=False)
            await _hand_over(ctx)
            return _took_over("do this step")
        _decided(ctx, answer.approved, answer.timed_out)
        if answer.approved:
            return None
        note = f" The user said: {answer.note}" if answer.note else ""
        if answer.timed_out:
            return ToolResult.failure(f"No answer came, so Flow did not do it.{note}")
        return ToolResult.failure(f"The user did not approve this step.{note}")

    async def _password(self, ctx: ToolContext, url: str) -> ToolResult:
        """A password field: offer Take over, never type."""

        from ...access.risk import PASSWORD_FIELD
        from ...browser.urls import host_of

        where = host_of(url) or "this site"
        answer = await ctx.approve(
            ApprovalRequest(
                kind=CAPABILITY,
                summary=f"Sign in to {where} yourself",
                detail=(
                    "Flow never types into a password field. Choose Take over to "
                    "sign in yourself in Flow's browser window, then tell Flow "
                    "when you are done." + (f"\n\nPage: {url[:300]}" if url else "")
                ),
                tool_call_id=ctx.current_tool_call_id,
                tool_name=self.name,
                risk_tags=(PASSWORD_FIELD,),
                target_app=TARGET_APP,
                source=SOURCE,
                offers=("take_over",),
            )
        )
        if answer.take_over or answer.grant == "take_over":
            _decided(ctx, approved=False)
            await _hand_over(ctx)
            return _took_over(f"sign in to {where}")
        ctx.current_decision = "denied"
        return ToolResult.failure(
            "Flow never types into a password field, and the user did not take "
            "over. Ask the user to sign in themselves (Take over), or go on "
            "without signing in."
        )


def _check_arguments(action: str, ref: str | None, text: str | None) -> str | None:
    if action in ("click", "type", "select") and ref is None:
        return f"{action} needs a ref from browser_look, e.g. e12."
    if action in ("type", "select", "press") and text is None:
        what = {"type": "the text to type", "select": "the option", "press": "a key"}
        return f"{action} needs text: {what[action]}."
    if text is not None and len(text) > MAX_TYPED:
        return f"text is too long ({len(text)} characters; at most {MAX_TYPED})."
    return None


def _label(node: PageNode | None) -> str:
    if node is None:
        return "the page"
    name = " ".join(node.name.split())[:80]
    return f'the {node.role} "{name}"' if name else f"the {node.role or 'element'}"


def _key(text: str | None) -> str:
    """The key as the card names it: spaces around a "+" count for nothing, and
    enough of them would push the key itself out of the title."""

    return "+".join(" ".join(part.split()) for part in (text or "").split("+"))


def _summary(action: BrowserAction, node: PageNode | None, text: str | None) -> str:
    what = _label(node)
    if action == "click":
        return f"Click {what} in Flow's browser"
    if action == "type":
        return f"Type into {what} in Flow's browser"
    if action == "select":
        return f'Choose "{(text or "")[:60]}" in {what}'
    if action == "press":
        return f"Press {_key(text)[:40]} in {what}"
    return f"{action.capitalize()} in Flow's browser"


def _detail(
    ruling: Ruling,
    url: str,
    node: PageNode | None,
    action: BrowserAction,
    text: str | None,
) -> str:
    parts = [ruling.reason] if ruling.reason else []
    if url:
        parts.append(f"Page: {url[:300]}")
    if node is not None and node.form_submit:
        parts.append(f"Form buttons: {node.form_submit[:160]}")
    # All of it, and last: MAX_TYPED is what keeps it short enough to show.
    if text is not None and action == "press":
        parts.append(f"Key: {_key(text)}")
    elif text is not None and action in ("type", "select"):
        from ...access.risk import typed_text

        title = "Text to type" if action == "type" else "Option"
        parts.append(typed_text(text, title))
    return "\n\n".join(parts)


def browser_tools() -> list[Tool]:
    """Work's browser group: open, look, act."""

    return [BrowserOpenTool(), BrowserLookTool(), BrowserActTool()]


__all__ = [
    "ACTIONS",
    "CAPABILITY",
    "TARGET_APP",
    "BrowserActTool",
    "BrowserLookTool",
    "BrowserOpenTool",
    "browser_tools",
    "download_folder",
]
