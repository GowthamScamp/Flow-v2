"""Flow's browser over CDP, against a fake Edge (3.0, PLAN §4).

No real browser and no network: fake_page.py answers what edge.py sends.
"""

from __future__ import annotations

import asyncio
from pathlib import Path
from typing import Any

import pytest

from app.browser.edge import EdgeBrowser, download_folder, key_events, page_text
from app.browser.errors import (
    BlockedUrlError,
    BrowserActionError,
    BrowserClosedError,
    BrowserStoppedError,
    NavigationError,
    PasswordFieldError,
    StaleReferenceError,
)

from .fake_cdp import NO_REPLY, FakeCdp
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
    granted = download_folder(str(tmp_path))
    assert granted is not None and download_folder(str(tmp_path / "gone")) is None

    await rig.browser.act("e18", "click", downloads_to=str(tmp_path))
    await rig.browser.act("e18", "click", downloads_to=str(tmp_path / "missing"))

    calls = rig.cdp.sent("Browser.setDownloadBehavior")
    assert calls[1].params == {
        "behavior": "allow",
        "downloadPath": granted,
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

    # A navigation makes every ref of the old page stale.
    rig.page.sites["https://example.com/"] = shop_site()
    await rig.browser.open("https://example.com/")
    await rig.browser.act("e11", "click")
    await rig.page.cdp.emit(
        "Page.frameNavigated", {"frame": {"id": TARGET, "url": "x"}}, SESSION
    )
    await asyncio.sleep(0.05)
    with pytest.raises(StaleReferenceError):
        await rig.browser.act("e11", "click")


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
