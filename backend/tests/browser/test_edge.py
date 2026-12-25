"""Flow's browser over CDP, against a fake Edge (3.0, PLAN §4).

No real browser and no network: fake_page.py answers what edge.py sends.
"""

from __future__ import annotations

import asyncio
import inspect
import os
from pathlib import Path
from typing import Any

import pytest

from app.browser import downloads
from app.browser import edge as edge_module
from app.browser.edge import EdgeBrowser, download_folder, key_events, page_text
from app.browser.errors import (
    BlockedUrlError,
    BrowserActionError,
    BrowserClosedError,
    BrowserLaunchError,
    BrowserStoppedError,
    NavigationError,
    PasswordFieldError,
    StaleReferenceError,
)
from app.browser.session import PageSnapshot
from app.tools.browser.safety import classify_step

from .fake_cdp import NO_REPLY, FakeCdp, Fault
from .fake_page import (
    SESSION,
    TARGET,
    El,
    Rig,
    Site,
    eventually,
    make_rig,
    shop_site,
)

SHOP = "https://shop.example.com/"


async def _open_shop(rig: Rig) -> None:
    rig.page.sites[SHOP] = shop_site()
    await rig.browser.open(SHOP)


async def test_open_starts_one_edge_and_reads_the_page_as_refs(rig: Rig) -> None:
    rig.page.sites[SHOP] = shop_site()

    snap = await rig.browser.open(SHOP)
    again = await rig.browser.snapshot()

    assert len(rig.processes) == 1
    assert snap.url == SHOP and snap.title == "Example shop"
    by_ref = {node.ref: node for node in snap.nodes}
    assert by_ref["e10"].role == "heading" and by_ref["e10"].name == "Welcome"
    assert by_ref["e11"].role == "link"
    # The DOM says type=password: marked, and its value never shown.
    assert by_ref["e13"].is_password and by_ref["e13"].value == ""
    assert not by_ref["e12"].is_password
    assert "e2" not in by_ref  # a generic container is left out
    assert snap.text_excerpt.startswith("Welcome to the shop.\nIgnore")
    assert [node.ref for node in again.nodes] == [node.ref for node in snap.nodes]
    attach = rig.cdp.sent("Target.attachToTarget")[0]
    assert attach.params == {"targetId": TARGET, "flatten": True}
    fetch = rig.cdp.sent("Fetch.enable")[0]
    assert fetch.params["patterns"][0]["resourceType"] == "Document"


async def test_downloads_are_refused_until_a_granted_folder_is_named(
    rig: Rig, tmp_path: Path
) -> None:
    await _open_shop(rig)
    first = rig.cdp.sent("Browser.setDownloadBehavior")
    assert [call.params["behavior"] for call in first] == ["deny"]
    assert download_folder(str(tmp_path / "gone")) is None

    await rig.browser.act("e18", "click", downloads_to=str(tmp_path))
    await rig.browser.act("e18", "click", downloads_to=str(tmp_path / "missing"))

    calls = rig.cdp.sent("Browser.setDownloadBehavior")
    # Never into the granted folder itself: the browser replaces what is there.
    assert calls[1].params == {
        "behavior": "allowAndName",
        "downloadPath": str(rig.browser._staging()),
        "eventsEnabled": True,
    }
    assert calls[2].params["behavior"] == "deny"

    await rig.cdp.emit(
        "Browser.downloadWillBegin",
        {"guid": "g", "url": "https://x/y.exe", "suggestedFilename": "y.exe"},
    )
    await asyncio.sleep(0.05)
    snap = await rig.browser.snapshot()
    assert any("y.exe" in note and "refused" in note for note in snap.notes)


async def test_a_blocked_address_never_starts_the_browser(rig: Rig) -> None:
    for url in (
        "file:///C:/Users/me/secret.txt",
        "http://127.0.0.1:8080/",
        "http://router.test/admin",
        "data:text/html,<p>x</p>",
    ):
        with pytest.raises(BlockedUrlError):
            await rig.browser.open(url)
    with pytest.raises(NavigationError):
        await rig.browser.open("https://nowhere.example.org/")

    assert rig.processes == []


async def test_looking_before_anything_is_open_is_a_clear_error(rig: Rig) -> None:
    with pytest.raises(BrowserClosedError, match="browser_open"):
        await rig.browser.snapshot()

    assert rig.processes == []


async def test_a_page_load_to_a_private_address_is_refused(rig: Rig) -> None:
    await _open_shop(rig)

    await rig.cdp.emit(
        "Fetch.requestPaused",
        {"requestId": "r1", "request": {"url": "http://router.test/"}},
        SESSION,
    )
    await rig.cdp.emit(
        "Fetch.requestPaused",
        {"requestId": "r2", "request": {"url": "https://example.com/next"}},
        SESSION,
    )
    await rig.until("Fetch.failRequest")
    await rig.until("Fetch.continueRequest")

    assert rig.cdp.sent("Fetch.failRequest")[0].params == {
        "requestId": "r1",
        "errorReason": "BlockedByClient",
    }
    assert rig.cdp.sent("Fetch.continueRequest")[0].params == {"requestId": "r2"}
    snap = await rig.browser.snapshot()
    assert any("router.test" in note for note in snap.notes)


async def test_a_navigation_the_browser_refused_says_why(rig: Rig) -> None:
    rig.page.navigate_errors["https://example.com/"] = "net::ERR_CONNECTION_REFUSED"

    with pytest.raises(NavigationError, match="ERR_CONNECTION_REFUSED"):
        await rig.browser.open("https://example.com/")


async def test_text_and_elements_are_capped(rig: Rig) -> None:
    many = [El(100 + i, "button", f"Button {i}") for i in range(200)]
    rig.page.sites[SHOP] = Site("Big", "word " * 5_000, many)

    snap = await rig.browser.open(SHOP)
    capped = await rig.browser.snapshot(max_nodes=1_000)
    found = await rig.browser.snapshot(find="button 19")

    assert len(snap.nodes) == 120 and snap.truncated
    assert len(capped.nodes) == 150 and capped.truncated
    assert len(snap.text_excerpt) <= 4_000 and snap.text_excerpt.endswith("…")
    assert [node.name for node in found.nodes][:2] == ["Button 19", "Button 190"]


async def test_a_ref_not_seen_or_gone_is_stale(rig: Rig) -> None:
    await _open_shop(rig)

    with pytest.raises(StaleReferenceError, match="browser_look"):
        await rig.browser.act("e999", "click")
    with pytest.raises(StaleReferenceError, match="not a ref"):
        await rig.browser.act("button", "click")
    rig.page.site.elements = [el for el in rig.page.site.elements if el.backend != 15]
    with pytest.raises(StaleReferenceError, match="no longer"):
        await rig.browser.act("e15", "click")

    # A navigation makes every ref of the old page stale, even where the new
    # page has an element the browser gives the same number.
    rig.page.sites["https://example.com/"] = shop_site()
    seen = await rig.browser.open("https://example.com/")
    with pytest.raises(StaleReferenceError):
        await rig.browser.act("e11", "click")
    fresh = {node.name: node.ref for node in seen.nodes}["More information"]
    await rig.browser.act(fresh, "click")
    await rig.page.cdp.emit(
        "Page.frameNavigated", {"frame": {"id": TARGET, "url": "x"}}, SESSION
    )
    await asyncio.sleep(0.05)
    with pytest.raises(StaleReferenceError):
        await rig.browser.act(fresh, "click")


async def test_a_click_lands_on_the_element_or_is_sent_to_it(rig: Rig) -> None:
    await _open_shop(rig)

    result = await rig.browser.act("e18", "click")
    mouse = rig.cdp.sent("Input.dispatchMouseEvent")
    assert result.ok and result.message == "Clicked e18."
    assert [call.params["type"] for call in mouse] == [
        "mouseMoved",
        "mousePressed",
        "mouseReleased",
    ]
    assert (mouse[1].params["x"], mouse[1].params["y"]) == (110.0, 220.0)

    # Covered by something else: the click goes to the element, not on top.
    rig.page.elements[18].hit = False
    await rig.browser.act("e18", "click")
    assert rig.page.js_clicks == [18]
    assert len(rig.cdp.sent("Input.dispatchMouseEvent")) == 3


async def test_typing_goes_into_a_field_and_never_into_a_password(rig: Rig) -> None:
    await _open_shop(rig)

    typed = await rig.browser.act("e12", "type", text="me@example.com")
    with pytest.raises(PasswordFieldError, match="take over"):
        await rig.browser.act("e13", "type", text="hunter2")
    with pytest.raises(PasswordFieldError):
        await rig.browser.act("e13", "press", text="Enter")
    with pytest.raises(BrowserActionError, match="not a field"):
        await rig.browser.act("e18", "type", text="x")

    assert typed.ok and rig.page.inserted == ["me@example.com"]


async def test_describe_tells_the_tools_about_the_form(rig: Rig) -> None:
    await _open_shop(rig)

    submit = await rig.browser.describe("e14")
    password = await rig.browser.describe("e13")
    rig.page.focused = 16
    focused = await rig.browser.describe(None)
    rig.page.focused = None
    nothing = await rig.browser.describe(None)

    assert submit.url == SHOP
    assert submit.node is not None and submit.node.is_submit
    assert submit.node.form_has_password and submit.node.form_submit == "Continue"
    assert password.node is not None and password.node.is_password
    assert focused.node is not None and focused.node.ref == "e16"
    assert focused.node.multiline
    assert nothing.node is None


async def test_select_press_scroll_and_back(rig: Rig) -> None:
    rig.page.sites["https://example.com/"] = Site("First")
    await rig.browser.open("https://example.com/")
    await _open_shop(rig)

    chosen = await rig.browser.act("e17", "select", text="large")
    with pytest.raises(BrowserActionError, match="not a drop-down"):
        await rig.browser.act("e18", "select", text="x")
    pressed = await rig.browser.act("e12", "press", text="Enter")
    scrolled = await rig.browser.act(None, "scroll", text="down")
    back = await rig.browser.act(None, "back")

    assert chosen.message == 'Chose "Large" in e17.'
    assert rig.page.selected == ["Large"]
    keys = rig.cdp.sent("Input.dispatchKeyEvent")
    assert keys[0].params["key"] == "Enter" and keys[0].params["text"] == "\r"
    assert keys[1].params["type"] == "keyUp"
    assert pressed.ok and "50% down" in scrolled.message
    assert back.ok and back.navigated_to == "https://example.com/"


def test_key_events_know_chords_and_refuse_unknown_keys() -> None:
    down, up = key_events("Ctrl+A")
    assert down["modifiers"] == 2 and "text" not in down
    assert down["type"] == "rawKeyDown" and up["type"] == "keyUp"
    shift_tab = key_events("Shift+Tab")[0]
    assert shift_tab["key"] == "Tab" and shift_tab["modifiers"] == 8
    assert key_events("F5")[0]["windowsVirtualKeyCode"] == 116
    with pytest.raises(BrowserActionError):
        key_events("Hyper+Q")
    with pytest.raises(BrowserActionError):
        key_events("Launch-the-missiles")


def test_page_text_collapses_space_and_cuts() -> None:
    assert page_text("  a   b \n\n\n c \n c\n") == "a b\nc"
    assert page_text("x" * 50, limit=10) == "x" * 9 + "…"


async def test_stop_fails_what_is_in_flight_at_once(rig: Rig) -> None:
    await _open_shop(rig)
    tree = rig.cdp.handlers["Accessibility.getFullAXTree"]
    rig.cdp.handlers["Accessibility.getFullAXTree"] = lambda p, s: NO_REPLY

    look = asyncio.create_task(rig.browser.snapshot())
    await rig.until("Accessibility.getFullAXTree", count=2)
    started = asyncio.get_running_loop().time()
    rig.browser.stop()
    with pytest.raises(BrowserStoppedError):
        await look

    assert asyncio.get_running_loop().time() - started < 0.5
    rig.cdp.handlers["Accessibility.getFullAXTree"] = tree
    assert (await rig.browser.snapshot()).title == "Example shop"


async def test_a_window_the_page_opens_is_closed_and_noted(rig: Rig) -> None:
    await _open_shop(rig)

    await rig.cdp.emit(
        "Target.targetCreated",
        {
            "targetInfo": {
                "targetId": "T2",
                "type": "page",
                "url": "https://ads.example.com/",
                "openerId": TARGET,
            }
        },
    )
    await rig.until("Target.closeTarget")
    await rig.cdp.emit(
        "Page.javascriptDialogOpening",
        {"type": "confirm", "message": "Really leave?", "url": SHOP},
        SESSION,
    )
    await rig.until("Page.handleJavaScriptDialog")

    assert rig.cdp.sent("Target.closeTarget")[0].params == {"targetId": "T2"}
    assert rig.cdp.sent("Page.handleJavaScriptDialog")[0].params == {"accept": False}
    notes = (await rig.browser.snapshot()).notes
    assert any("ads.example.com" in note for note in notes)
    assert any("Really leave?" in note for note in notes)


async def test_a_closed_tab_is_replaced_on_the_next_call(rig: Rig) -> None:
    await _open_shop(rig)

    await rig.cdp.emit("Target.targetDestroyed", {"targetId": TARGET})
    await asyncio.sleep(0.05)
    snap = await rig.browser.snapshot()

    assert len(rig.cdp.sent("Target.attachToTarget")) == 2
    assert any("tab was closed" in note for note in snap.notes)


async def test_edge_closes_after_idling_and_starts_again_when_needed() -> None:
    cdp = FakeCdp()
    ws_url = await cdp.start()
    rig = make_rig(cdp, ws_url, idle_close_s=0.1)
    try:
        await _open_shop(rig)
        first = rig.processes[0]
        await eventually(lambda: not first.alive(), within_s=3.0)

        assert first.asked_to_close
        assert rig.cdp.sent("Browser.close")
        with pytest.raises(BrowserClosedError):
            await rig.browser.snapshot()
        await rig.browser.open(SHOP)
        assert len(rig.processes) == 2 and rig.processes[1].alive()
    finally:
        await rig.browser.aclose()
        await cdp.stop()


async def test_get_browser_is_one_browser_with_a_stop_hook(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from app.browser import session
    from app.stop_all import stop_all

    monkeypatch.setattr(session, "_BROWSER", None)
    monkeypatch.setattr(session, "_UNREGISTER", None)
    stopped: list[str] = []
    monkeypatch.setattr(EdgeBrowser, "stop", lambda self: stopped.append("stop"))
    before: dict[str, Any] = await stop_all()

    browser = session.get_browser()
    assert session.get_browser() is browser
    assert isinstance(browser, EdgeBrowser) and not browser.running
    during = await stop_all()
    await session.shutdown_browser()
    after = await stop_all()

    assert during["hooks"] == before["hooks"] + 1
    assert after["hooks"] == before["hooks"]
    assert stopped == ["stop", "stop"]  # the stop key, then the shutdown's own


async def test_a_look_never_shows_one_page_under_anothers_name(rig: Rig) -> None:
    # A page that sends the tab on as soon as it has loaded, as sign-ins do.
    final = Site(title="Final", elements=[El(90, "button", "Arrived")])
    rig.page.sites["https://example.com/final"] = final
    tree = rig.cdp.handlers["Accessibility.getFullAXTree"]
    moved: list[int] = []

    async def moves_on(params: dict[str, Any], session: str | None) -> Any:
        answer = tree(params, session)
        if not moved:
            moved.append(1)
            rig.page.load("https://example.com/final")
            await rig.page._loaded()
        return answer

    rig.cdp.handlers["Accessibility.getFullAXTree"] = moves_on
    rig.page.sites[SHOP] = shop_site()

    seen = await rig.browser.open(SHOP)

    assert seen.title == "Final"
    assert [node.name for node in seen.nodes] == ["Arrived"]
    # Its elements can be acted on, and the page before's cannot.
    assert (await rig.browser.act("e90", "click")).ok
    with pytest.raises(StaleReferenceError):
        await rig.browser.act("e11", "click")


async def test_a_read_the_next_page_broke_is_tried_again(rig: Rig) -> None:
    await _open_shop(rig)
    evaluate = rig.cdp.handlers["Runtime.evaluate"]
    broken: list[int] = []

    async def context_gone(params: dict[str, Any], session: str | None) -> Any:
        if not broken:
            broken.append(1)
            rig.page.load("https://example.com/next")
            await rig.page._loaded()
            raise Fault("Cannot find context with specified id")
        return evaluate(params, session)

    rig.cdp.handlers["Runtime.evaluate"] = context_gone

    assert (await rig.browser.snapshot()).url == "https://example.com/next"


async def test_a_page_that_never_settles_is_an_error_not_a_loop(rig: Rig) -> None:
    await _open_shop(rig)
    tree = rig.cdp.handlers["Accessibility.getFullAXTree"]

    async def restless(params: dict[str, Any], session: str | None) -> Any:
        await rig.page._loaded()
        return tree(params, session)

    rig.cdp.handlers["Accessibility.getFullAXTree"] = restless

    with pytest.raises(NavigationError, match="keeps moving"):
        await rig.browser.snapshot()


async def test_an_element_whose_page_went_is_stale_not_a_protocol_error(
    rig: Rig,
) -> None:
    await _open_shop(rig)

    def gone(params: dict[str, Any], session: str | None) -> dict[str, Any]:
        raise Fault("Cannot find context with specified id")

    rig.cdp.handlers["Runtime.callFunctionOn"] = gone

    with pytest.raises(StaleReferenceError, match="browser_look"):
        await rig.browser.act("e11", "click")


async def test_a_link_to_a_new_window_gives_its_address(rig: Rig) -> None:
    # Edge names a new window before it has an address (seen with a real one).
    await _open_shop(rig)
    await rig.cdp.emit(
        "Page.windowOpen", {"url": "https://example.com/terms?x=1"}, SESSION
    )
    await rig.cdp.emit(
        "Target.targetCreated",
        {
            "targetInfo": {
                "targetId": "T2",
                "type": "page",
                "url": "",
                "openerId": TARGET,
            }
        },
    )
    await rig.until("Target.closeTarget")

    [note] = (await rig.browser.snapshot()).notes
    assert "https://example.com/terms?x=1" in note and "browser_open" in note


async def test_an_address_that_is_a_download_is_not_a_failed_page(
    rig: Rig, tmp_path: Path
) -> None:
    await _open_shop(rig)
    url = "https://example.com/report.pdf"
    rig.page.navigate_errors[url] = "net::ERR_ABORTED"
    navigate = rig.cdp.handlers["Page.navigate"]

    async def begins(params: dict[str, Any], session: str | None) -> Any:
        await rig.cdp.emit(
            "Browser.downloadWillBegin", {"suggestedFilename": "report.pdf"}
        )
        answer = navigate(params, session)
        return await answer if inspect.isawaitable(answer) else answer

    rig.cdp.handlers["Page.navigate"] = begins

    seen = await rig.browser.open(url, downloads_to=str(tmp_path))
    assert seen.url == SHOP
    assert any("Downloading report.pdf" in note for note in seen.notes)
    refused = await rig.browser.open(url)
    assert any("Flow refused it" in note for note in refused.notes)

    # Aborted for any other reason, it is still a page that did not load.
    rig.cdp.handlers["Page.navigate"] = navigate
    with pytest.raises(NavigationError, match="ERR_ABORTED"):
        await rig.browser.open(url)


# ---- several tasks at once --------------------------------------------------------

BANK = "https://example.com/bank"


def _bank() -> Site:
    """Another site, whose elements the browser numbers just as the shop's."""

    return Site(title="Bank", elements=[El(11, "button", "Pay everything")])


async def _two_tasks(rig: Rig) -> tuple[PageSnapshot, PageSnapshot]:
    rig.page.sites[SHOP] = shop_site()
    rig.page.sites[BANK] = _bank()
    shop = await rig.browser.open(SHOP, task="a")
    return shop, await rig.browser.open(BANK, task="b")


def _ref_of(snap: PageSnapshot, name: str) -> str:
    return {node.name: node.ref for node in snap.nodes}[name]


async def test_two_tasks_each_have_their_own_page(rig: Rig) -> None:
    shop, bank = await _two_tasks(rig)
    other = rig.page.others["S2"]

    looked = await asyncio.gather(
        *(rig.browser.snapshot(task=task) for task in ("a", "b", "a", "b"))
    )
    assert [snap.title for snap in looked] == ["Example shop", "Bank"] * 2
    # What one task does lands in its own page only.
    await rig.browser.act(_ref_of(shop, "Email"), "type", text="mine", task="a")
    await rig.browser.act(_ref_of(bank, "Pay everything"), "press", text="x", task="b")
    assert rig.page.inserted == ["mine"] and other.inserted == []
    assert rig.page.url == SHOP and other.url == BANK
    keys = rig.cdp.sent("Input.dispatchKeyEvent")
    assert {call.session_id for call in keys} == {"S2"}
    # Its new page is a window of its own, not one of the first task's tabs.
    [made] = rig.cdp.sent("Target.createTarget")
    assert made.params["newWindow"] is True


async def test_a_ref_of_another_tasks_page_is_refused(rig: Rig) -> None:
    shop, bank = await _two_tasks(rig)

    # Both sites number an element 11: a link here, a payment there.
    assert not {n.ref for n in shop.nodes} & {n.ref for n in bank.nodes}
    for ref, task in (
        (_ref_of(shop, "More information"), "b"),
        (_ref_of(bank, "Pay everything"), "a"),
    ):
        with pytest.raises(StaleReferenceError):
            await rig.browser.act(ref, "click", task=task)
        with pytest.raises(StaleReferenceError):
            await rig.browser.describe(ref, task=task)
    assert rig.cdp.sent("Input.dispatchMouseEvent") == []


async def test_a_ref_never_comes_to_mean_another_pages_element(rig: Rig) -> None:
    rig.page.sites[SHOP] = shop_site()
    rig.page.sites[BANK] = _bank()
    before = _ref_of(await rig.browser.open(SHOP), "More information")
    bank = await rig.browser.open(BANK)

    # The same tab, another page: the old look's ref does not press "Pay".
    with pytest.raises(StaleReferenceError):
        await rig.browser.act(before, "click")
    # Looking again at a page that is still there gives the same refs.
    assert (await rig.browser.snapshot()).nodes == bank.nodes


async def test_a_task_without_a_page_is_not_given_anothers(rig: Rig) -> None:
    await _open_shop(rig)

    for call in (
        rig.browser.snapshot(task="b"),
        rig.browser.describe(None, task="b"),
        rig.browser.act(None, "press", text="Enter", task="b"),
        rig.browser.show(task="b"),
    ):
        with pytest.raises(BrowserClosedError, match="browser_open"):
            await call


async def test_stop_and_errors_leave_the_other_tasks_page_usable(rig: Rig) -> None:
    await _two_tasks(rig)
    tree = rig.cdp.handlers["Accessibility.getFullAXTree"]

    def hangs(params: dict[str, Any], session: str | None) -> Any:
        return NO_REPLY if session == SESSION else tree(params, session)

    # A run stopped in the middle of a step lets go of the browser at once.
    rig.cdp.handlers["Accessibility.getFullAXTree"] = hangs
    look = asyncio.create_task(rig.browser.snapshot(task="a"))
    await asyncio.sleep(0.05)
    waiting = asyncio.create_task(rig.browser.snapshot(task="b"))
    look.cancel()
    with pytest.raises(asyncio.CancelledError):
        await look
    assert (await asyncio.wait_for(waiting, 1)).title == "Bank"

    # So does the stop key, and a step that fails.
    look = asyncio.create_task(rig.browser.snapshot(task="a"))
    await asyncio.sleep(0.05)
    rig.browser.stop()
    with pytest.raises(BrowserStoppedError):
        await look
    with pytest.raises(StaleReferenceError):
        await rig.browser.act("e999", "click", task="a")
    assert (await rig.browser.snapshot(task="b")).title == "Bank"
    # The stopped task finds its own page where it left it.
    rig.cdp.handlers["Accessibility.getFullAXTree"] = tree
    assert (await rig.browser.snapshot(task="a")).title == "Example shop"


async def test_a_tab_the_user_closes_is_only_its_own_tasks_loss(rig: Rig) -> None:
    await _two_tasks(rig)
    rig.page.others["S2"].open = False
    await rig.cdp.emit("Target.targetDestroyed", {"targetId": "T2"})
    await asyncio.sleep(0.05)

    assert (await rig.browser.snapshot(task="a")).title == "Example shop"
    again = await rig.browser.snapshot(task="b")
    assert any("tab was closed" in note for note in again.notes)
    assert again.url != SHOP


async def test_a_page_the_user_opened_is_never_taken(rig: Rig) -> None:
    # A tab the user made in Flow's Edge, with something of theirs in it.
    rig.page.url = "https://mail.example.com/inbox"
    rig.page.sites[SHOP] = shop_site()

    await rig.browser.open(SHOP)

    assert rig.page.url == "https://mail.example.com/inbox"
    assert rig.page.others["S2"].url == SHOP


async def test_a_download_never_replaces_the_users_file(
    rig: Rig, tmp_path: Path
) -> None:
    # The browser replaced it without a word (seen with a real Edge, 2026-12-24).
    (tmp_path / "Budget.xlsx").write_bytes(b"the user's own")
    await _open_shop(rig)
    await rig.browser.act("e18", "click", downloads_to=str(tmp_path))
    staging = rig.browser._staging()

    for guid in ("g1", "g2"):
        await rig.cdp.emit(
            "Browser.downloadWillBegin",
            {"guid": guid, "frameId": TARGET, "suggestedFilename": "Budget.xlsx"},
        )
        (staging / guid).write_bytes(guid.encode())
        await rig.cdp.emit(
            "Browser.downloadProgress", {"guid": guid, "state": "completed"}
        )
        number = guid[1]
        await eventually((tmp_path / f"Budget ({number}).xlsx").exists)
        await eventually(lambda: not list(staging.iterdir()))

    assert (tmp_path / "Budget.xlsx").read_bytes() == b"the user's own"
    assert (tmp_path / "Budget (1).xlsx").read_bytes() == b"g1"
    assert (tmp_path / "Budget (2).xlsx").read_bytes() == b"g2"
    notes = (await rig.browser.snapshot()).notes
    assert any("finished: Budget (2).xlsx in" in note for note in notes)


async def test_a_click_that_downloads_does_not_wait_for_a_page(
    rig: Rig, tmp_path: Path
) -> None:
    # It waited for a page to load, 30 seconds, and none was coming.
    await _open_shop(rig)
    rig.browser._nav_timeout = 30.0

    async def downloads_a_file(params: dict[str, Any], _session: str | None) -> Any:
        if params["type"] == "mouseReleased":
            await rig.cdp.emit("Page.frameStartedLoading", {"frameId": TARGET}, SESSION)
            await rig.cdp.emit(
                "Browser.downloadWillBegin",
                {"guid": "g1", "frameId": TARGET, "suggestedFilename": "a.zip"},
            )
        return {}

    rig.cdp.handlers["Input.dispatchMouseEvent"] = downloads_a_file

    result = await asyncio.wait_for(
        rig.browser.act("e18", "click", downloads_to=str(tmp_path)), 5
    )

    assert result.navigated_to is None
    assert any("Downloading a.zip" in note for note in result.notes)


@pytest.mark.parametrize(
    ("role", "textarea", "chat"),
    [
        # Google and Bing search from a textarea with suggestions.
        ("combobox", True, False),
        ("searchbox", True, False),
        ("textbox", True, True),
        # An editable area with suggestions is how some chats take a message.
        ("combobox", False, True),
    ],
)
async def test_enter_in_a_search_box_of_several_lines_does_not_count_as_sending(
    rig: Rig, role: str, textarea: bool, chat: bool
) -> None:
    box = El(
        20,
        role,
        "Search",
        tag="textarea" if textarea else "div",
        form={"multiline": True, "textarea": textarea, "submit": "Web search"},
    )
    rig.page.sites[SHOP] = Site("Search", elements=[box])
    await rig.browser.open(SHOP)

    node = (await rig.browser.describe("e20")).node

    assert node is not None and node.multiline is chat
    step = classify_step("press", node, "Enter")
    assert (step.level == "consequential") is chat


async def _starts(rig: Rig, name: str = "Budget.xlsx", guid: str = "g1") -> None:
    """The shop's page starts a download, as a click on a link does."""

    await rig.cdp.emit(
        "Browser.downloadWillBegin",
        {"guid": guid, "frameId": TARGET, "suggestedFilename": name},
    )


async def test_a_step_that_downloads_answers_with_the_name_the_file_got(
    rig: Rig, tmp_path: Path
) -> None:
    # It named Budget.xlsx, the user's old file, and the new one was Budget (1).xlsx.
    (tmp_path / "Budget.xlsx").write_bytes(b"the user's own")
    await _open_shop(rig)
    rig.browser._download_wait_s = 5.0

    async def downloads_a_file(params: dict[str, Any], _session: str | None) -> Any:
        if params["type"] == "mouseReleased":
            await _starts(rig)

            async def finish() -> None:
                await asyncio.sleep(0.5)
                (rig.browser._staging() / "g1").write_bytes(b"new")
                await rig.cdp.emit(
                    "Browser.downloadProgress", {"guid": "g1", "state": "completed"}
                )

            later.append(asyncio.create_task(finish()))
        return {}

    later: list[asyncio.Task[None]] = []
    rig.cdp.handlers["Input.dispatchMouseEvent"] = downloads_a_file

    result = await rig.browser.act("e18", "click", downloads_to=str(tmp_path))

    (note,) = result.notes
    assert note.startswith(f"A download finished: Budget (1).xlsx in {tmp_path}")
    assert "not Budget.xlsx, which was there already" in note
    assert (tmp_path / "Budget (1).xlsx").read_bytes() == b"new"


async def test_a_download_still_under_way_is_not_called_there(
    rig: Rig, tmp_path: Path
) -> None:
    await _open_shop(rig)
    await rig.browser.act("e18", "click", downloads_to=str(tmp_path))
    await _starts(rig)
    await eventually(lambda: bool(rig.browser._downloading))

    (note,) = (await rig.browser.snapshot()).notes
    assert "It is not there yet" in note and "browser_look" in note
    # Said once.
    assert (await rig.browser.snapshot()).notes == ()


async def test_a_download_that_stops_is_reported(rig: Rig, tmp_path: Path) -> None:
    await _open_shop(rig)
    await rig.browser.act("e18", "click", downloads_to=str(tmp_path))
    await _starts(rig)
    await eventually(lambda: bool(rig.browser._downloading))
    await rig.browser.snapshot()

    await rig.cdp.emit("Browser.downloadProgress", {"guid": "g1", "state": "canceled"})
    await eventually(lambda: not rig.browser._downloading)

    (note,) = (await rig.browser.snapshot()).notes
    assert "Budget.xlsx stopped before it was finished; nothing was saved" in note


async def test_a_browser_left_alone_stays_open_while_a_download_moves(
    rig: Rig, tmp_path: Path
) -> None:
    # Ten minutes without a call closed the browser, and the download with it.
    await _open_shop(rig)
    rig.browser._idle_close_s = 0.2
    await rig.browser.act("e18", "click", downloads_to=str(tmp_path))
    await _starts(rig)
    for received in range(1, 8):
        await rig.cdp.emit(
            "Browser.downloadProgress",
            {"guid": "g1", "state": "inProgress", "receivedBytes": received},
        )
        await asyncio.sleep(0.1)
        assert rig.browser.running

    # One that gets no further does not keep it open for good.
    await eventually(lambda: not rig.browser.running, 3.0)


async def test_a_frames_download_is_its_pages_with_several_pages_open(
    rig: Rig, tmp_path: Path
) -> None:
    await _two_tasks(rig)
    await rig.browser.act(None, "scroll", downloads_to=str(tmp_path), task="b")
    await rig.cdp.emit(
        "Page.frameAttached", {"frameId": "F1", "parentFrameId": "T2"}, "S2"
    )
    await rig.cdp.emit(
        "Browser.downloadWillBegin",
        {"guid": "g1", "frameId": "F1", "suggestedFilename": "a.zip"},
    )
    await eventually(lambda: bool(rig.browser._downloading))

    assert not rig.cdp.sent("Browser.cancelDownload")


async def test_a_browser_that_cannot_start_leaves_the_downloads_alone(
    tmp_path: Path,
) -> None:
    # The folder may be in use: by the browser of another Flow, which is why this
    # one cannot start.
    running = tmp_path / "downloads" / "g1.crdownload"
    running.parent.mkdir()
    running.write_bytes(b"half")

    async def held() -> Any:
        raise BrowserLaunchError("Another Flow holds the profile.")

    async def resolver(_host: str) -> list[str]:
        return ["93.184.216.34"]

    browser = EdgeBrowser(
        profile_dir=tmp_path / "profile", start=held, resolver=resolver
    )
    with pytest.raises(BrowserLaunchError):
        await browser.open("https://example.com/")
    await browser.aclose()

    assert running.exists()


async def test_a_download_that_did_not_finish_leaves_nothing_behind(
    rig: Rig, tmp_path: Path
) -> None:
    await _open_shop(rig)
    await rig.browser.act("e18", "click", downloads_to=str(tmp_path))
    staging = rig.browser._staging()
    await rig.cdp.emit(
        "Browser.downloadWillBegin",
        {"guid": "g1", "frameId": TARGET, "suggestedFilename": "a.zip"},
    )
    (staging / "g1").write_bytes(b"half")
    await rig.cdp.emit("Browser.downloadProgress", {"guid": "g1", "state": "canceled"})
    await eventually(lambda: not (staging / "g1").exists())

    # One still under way when the browser closes.
    (staging / "g2").write_bytes(b"half")
    await rig.browser.aclose()

    assert os.listdir(staging) == os.listdir(tmp_path) == []


async def test_a_download_that_cannot_be_saved_says_so(
    rig: Rig, tmp_path: Path
) -> None:
    await _open_shop(rig)
    folder = tmp_path / "granted"
    folder.mkdir()
    await rig.browser.act("e18", "click", downloads_to=str(folder))
    await rig.cdp.emit(
        "Browser.downloadWillBegin",
        {"guid": "g1", "frameId": TARGET, "suggestedFilename": "a.zip"},
    )
    (rig.browser._staging() / "g1").write_bytes(b"whole")
    folder.rmdir()
    await rig.cdp.emit("Browser.downloadProgress", {"guid": "g1", "state": "completed"})
    await eventually(lambda: not rig.browser._downloading)

    notes = (await rig.browser.snapshot()).notes
    assert any("could not be saved" in note for note in notes)


@pytest.mark.parametrize(
    ("suggested", "name"),
    [
        ("Budget.xlsx", "Budget.xlsx"),
        ("..\\..\\Start Menu\\run.bat", "_.._Start Menu_run.bat"),
        ("../x/.env", "_x_.env"),
        ("a:b.txt", "a_b.txt"),
        ("NUL.txt", "_NUL.txt"),
        ("nul .txt", "_nul.txt"),
        # A device's name only once it is cut.
        ("nul" + " " * 160 + "x", "nul x"),
        ("con." + "." * 200 + "x", "_con.x"),
        ("COM¹.txt", "_COM¹.txt"),
        ("My  report .pdf", "My report.pdf"),
        ("a." + "y" * 300, "a." + "y" * 148),
        ("trailing. ", "trailing"),
        ("", "download"),
        ("...", "download"),
        ("x" * 300 + ".pdf", "x" * 146 + ".pdf"),
    ],
)
def test_a_page_names_a_file_and_nothing_else(suggested: str, name: str) -> None:
    assert downloads.file_name(suggested) == name


def _on_another_drive(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """Where a finished download is, on a drive no file can be moved from."""

    file = tmp_path / "g1"
    move = os.replace

    def elsewhere(source: Path, target: Path) -> None:
        if source == file:
            raise OSError(17, "The system cannot move the file to a different drive")
        move(source, target)

    monkeypatch.setattr(downloads.os, "replace", elsewhere)
    return file


def test_another_drive_is_copied_to(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    file = _on_another_drive(tmp_path, monkeypatch)
    file.write_bytes(b"whole")
    folder = tmp_path / "granted"
    folder.mkdir()

    saved = downloads.move_in(file, str(folder), "a.zip")

    assert saved.read_bytes() == b"whole" and saved.name == "a.zip"
    assert not file.exists()
    assert os.listdir(folder) == ["a.zip"]


def test_a_copy_cut_off_never_has_the_files_name(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # Flow ended halfway through: the user had a Report.zip of the right size with
    # most of it missing.
    file = _on_another_drive(tmp_path, monkeypatch)
    file.write_bytes(b"whole")
    folder = tmp_path / "granted"
    folder.mkdir()
    seen: list[list[str]] = []

    def cut_off(_from: Path, to: Path) -> None:
        Path(to).write_bytes(b"who")
        seen.append(os.listdir(folder))
        raise SystemExit

    monkeypatch.setattr(downloads.shutil, "copy2", cut_off)
    with pytest.raises(SystemExit):
        downloads.move_in(file, str(folder), "Report.zip")

    assert seen == [["Report.zip.part"]]
    assert os.listdir(folder) == ["Report.zip.part"]


def test_a_copy_that_fails_leaves_nothing(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    file = _on_another_drive(tmp_path, monkeypatch)
    file.write_bytes(b"whole")
    folder = tmp_path / "granted"
    folder.mkdir()

    def full(*_args: object) -> None:
        raise OSError(28, "No space left on device")

    monkeypatch.setattr(downloads.shutil, "copy2", full)
    with pytest.raises(OSError, match="No space"):
        downloads.move_in(file, str(folder), "Report.zip")

    assert os.listdir(folder) == []


def test_a_folder_of_that_name_counts_as_taken(tmp_path: Path) -> None:
    file = tmp_path / "g1"
    file.write_bytes(b"whole")
    folder = tmp_path / "granted"
    (folder / "a.zip").mkdir(parents=True)

    assert downloads.move_in(file, str(folder), "a.zip").name == "a (1).zip"


def test_a_name_in_any_script_can_be_saved(tmp_path: Path) -> None:
    for suggested in ("\U0001f600" * 200 + ".zip", "க" * 200 + ".zip", "\ud800.zip"):
        file = tmp_path / "g1"
        file.write_bytes(b"whole")
        saved = downloads.move_in(file, str(tmp_path), suggested)
        assert saved.read_bytes() == b"whole"
        assert saved.suffix == ".zip"


async def test_a_download_goes_only_to_the_folder_of_the_task_that_has_it(
    rig: Rig, tmp_path: Path
) -> None:
    await _two_tasks(rig)
    # b was granted a folder; a's page starts a download on its own meanwhile.
    await rig.browser.act(None, "scroll", downloads_to=str(tmp_path), task="b")
    for guid, frame in (("g1", TARGET), ("g2", "T2"), ("g3", "a frame of either")):
        await rig.cdp.emit(
            "Browser.downloadWillBegin",
            {"guid": guid, "frameId": frame, "suggestedFilename": f"{guid}.exe"},
        )
        # One may be whole before Flow's refusal reaches the browser.
        (rig.browser._staging() / guid).write_bytes(b"x")
        await rig.cdp.emit(
            "Browser.downloadProgress", {"guid": guid, "state": "completed"}
        )
    await rig.until("Browser.cancelDownload", count=2)
    await eventually(lambda: not list(rig.browser._staging().iterdir()))
    await eventually(lambda: not rig.browser._downloading)

    cancelled = [c.params["guid"] for c in rig.cdp.sent("Browser.cancelDownload")]
    assert cancelled == ["g1", "g3"]
    a, b = [(await rig.browser.snapshot(task=task)).notes for task in ("a", "b")]
    assert any("g1.exe" in note and "refused" in note for note in a)
    # Whose the third was cannot be told, so it is said without its name.
    assert any("could not tell which" in note for note in b)
    assert not any("g3" in note for note in (*a, *b))
    assert any("download finished" in note for note in b)
    assert not any("finished" in note for note in a)
    assert os.listdir(tmp_path) == ["g2.exe"]


async def test_the_page_unused_longest_makes_room(
    rig: Rig, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(edge_module, "MAX_TABS", 2)
    await _two_tasks(rig)
    await rig.browser.snapshot(task="a")

    await rig.browser.open(SHOP, task="c")

    assert [c.params["targetId"] for c in rig.cdp.sent("Target.closeTarget")] == ["T2"]
    assert (await rig.browser.snapshot(task="a")).title == "Example shop"
    with pytest.raises(BrowserClosedError, match="browser_open"):
        await rig.browser.snapshot(task="b")


# ---- tabs that do not say who opened them ------------------------------------------

CTRL_LINK = "https://example.com/linked"


async def _new_tab(rig: Rig, url: str, **info: Any) -> None:
    await rig.cdp.emit(
        "Target.targetCreated",
        {"targetInfo": {"targetId": "T9", "type": "page", "url": url, **info}},
    )
    await asyncio.sleep(0.05)


async def _asks_for_tab(rig: Rig, url: str, disposition: str = "newTab") -> None:
    """What Edge says when a link is opened with Ctrl, by a key or by a page's
    script: no windowOpen, and a tab without an opener (seen in a real one)."""

    await rig.cdp.emit(
        "Page.frameRequestedNavigation",
        {"frameId": TARGET, "url": url, "disposition": disposition},
        SESSION,
    )


async def test_a_tab_opened_as_ctrl_click_does_is_closed_too(rig: Rig) -> None:
    await _open_shop(rig)
    keys = rig.cdp.handlers["Input.dispatchKeyEvent"]
    asked: list[int] = []

    async def opens_a_tab(params: dict[str, Any], session: str | None) -> Any:
        if not asked:
            asked.append(1)
            await _asks_for_tab(rig, CTRL_LINK)
            await _new_tab(rig, CTRL_LINK)
        return keys(params, session)

    rig.cdp.handlers["Input.dispatchKeyEvent"] = opens_a_tab

    result = await rig.browser.act("e11", "press", text="Ctrl+Enter")
    await rig.until("Target.closeTarget")

    assert rig.cdp.sent("Target.closeTarget")[0].params == {"targetId": "T9"}
    notes = (*result.notes, *(await rig.browser.snapshot()).notes)
    assert any(CTRL_LINK in note and "browser_open" in note for note in notes)


async def test_a_tab_the_user_opens_by_hand_is_left_alone(
    rig: Rig, monkeypatch: pytest.MonkeyPatch
) -> None:
    await _open_shop(rig)
    await rig.browser.act("e18", "click")

    # Ctrl+T, just after Flow did something.
    await _new_tab(rig, "edge://newtab/")
    # A page asked for a tab, and the user opened another one.
    await _asks_for_tab(rig, CTRL_LINK)
    await _new_tab(rig, "https://mail.example.com/")
    # Asked for in the tab itself: no new tab is to be expected.
    await _asks_for_tab(rig, "https://example.com/here", "currentTab")
    await _new_tab(rig, "https://example.com/here")
    # Ctrl+click by the user, when Flow has done nothing for a while.
    monkeypatch.setattr(edge_module, "ACTIVATION_S", 0.0)
    await _asks_for_tab(rig, "https://example.com/mine")
    await _new_tab(rig, "https://example.com/mine")

    assert rig.cdp.sent("Target.closeTarget") == []


async def test_a_sign_in_window_stays_while_the_user_has_taken_over(rig: Rig) -> None:
    await _open_shop(rig)
    popup = "https://login.example.com/"

    await rig.browser.show()
    await _new_tab(rig, popup, openerId=TARGET)
    assert rig.cdp.sent("Target.closeTarget") == []

    # The user is done and the task goes on: the rule holds again.
    await rig.browser.snapshot()
    await _new_tab(rig, popup, openerId=TARGET)
    await rig.until("Target.closeTarget")
