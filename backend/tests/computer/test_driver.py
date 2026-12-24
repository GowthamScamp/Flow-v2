"""CuaDesktop over a fake Cua Driver: finding it, starting it, mapping its
windows, states and actions, and stopping it (3.0, PLAN §3).

The fake is a stdio MCP server (fake_cua.py) with the driver's real tool
names. Nothing here starts the real driver or touches the desktop.
"""

from __future__ import annotations

import asyncio
import json
import time
from pathlib import Path
from typing import Any

import pytest

from app.computer import desktop as desktop_module
from app.computer.desktop import WindowRef
from app.computer.driver import (
    EXE_NAME,
    WRAPPED_TOOLS,
    CuaDesktop,
    DriverError,
    capability_manifest,
    find_driver,
)

from .rig import DriverRig, element, window

NOTEPAD = window(4242, 100, "Notepad", "notes.txt - Notepad")


def _rig(tmp_path: Path, **options: Any) -> DriverRig:
    rig = DriverRig(tmp_path, **options)
    rig.scenario["windows"] = [
        NOTEPAD,
        window(5555, 200, "Paint", "Untitled", minimized=True),
        window(0, 0, "Broken", "?"),
    ]
    rig.scenario["elements"] = {
        "4242": [
            element(1, "Document", "Text editor", value="hello"),
            element(2, "Edit", "Password", value="secret", is_password=True),
            element(3, "Button", "Save", enabled=False),
            element(4, "Pane", "layout", actions=[]),
        ]
    }
    rig.save()
    return rig


def _read_json(path: str) -> Any:
    return json.loads(Path(path).read_text(encoding="utf-8"))


def _ref() -> WindowRef:
    return WindowRef("4242", 100, 4242, "Notepad", "notes.txt - Notepad")


def test_the_driver_is_found_by_env_then_bundle_never_on_path() -> None:
    # The bundled name: cua-driver.exe on Windows, cua-driver elsewhere.
    files = {rf"C:\flow\_internal\bin\{EXE_NAME}", r"D:\cua.exe"}
    # One the user installed, on PATH: never used.
    on_path = {rf"C:\tools\{EXE_NAME}", rf"C:\Windows\{EXE_NAME}"}

    def is_file(path: str) -> bool:
        return path.replace("/", "\\") in files | on_path

    found = find_driver({"FLOW_CUA_DRIVER": r"D:\cua.exe"}, is_file=is_file)
    bundled = find_driver(
        {}, frozen_dir=r"C:\flow\_internal", exe_dir=r"C:\x", is_file=is_file
    )
    assert str(found) == r"D:\cua.exe"
    assert str(bundled).replace("/", "\\") == rf"C:\flow\_internal\bin\{EXE_NAME}"
    with pytest.raises(DriverError, match="FLOW_CUA_DRIVER"):
        find_driver({"FLOW_CUA_DRIVER": r"D:\missing.exe"}, is_file=is_file)
    with pytest.raises(DriverError, match="not installed"):
        find_driver(
            {}, frozen_dir="", exe_dir=r"C:\Program Files\Flow", is_file=is_file
        )


async def test_it_starts_once_with_telemetry_off_a_private_home_and_bounded_mode(
    tmp_path: Path,
) -> None:
    rig = _rig(tmp_path)
    try:
        await rig.desktop.list_windows()
        await rig.desktop.list_windows()
    finally:
        await rig.desktop.aclose()

    (start,) = rig.starts()
    assert start["started"] == ["mcp", "--direct"]
    env = start["env"]
    home = str(tmp_path / "cua-home")
    assert env["CUA_DRIVER_HOME"] == home and env["CUA_DRIVER_RS_HOME"] == home
    assert env["CUA_TELEMETRY_ENABLED"] == "0"
    assert env["CUA_DRIVER_RS_TELEMETRY_ENABLED"] == "0"
    assert env["CUA_DRIVER_RS_UPDATE_CHECK"] == "0"
    assert env["CUA_DRIVER_DISABLE_RUN_SCRIPT"] == "1"
    assert env["CUA_DRIVER_DISABLE_UNRESTRICTED"] == "1"
    assert env["CUA_DRIVER_PERMISSION_MODE"] == "bounded"
    assert env["CUA_DRIVER_CAPABILITY_MANIFEST_APPROVED"] == "1"
    manifest = _read_json(env["CUA_DRIVER_CAPABILITY_MANIFEST_FILE"])
    assert manifest == capability_manifest()
    assert manifest["allow"]["tools"] == list(WRAPPED_TOOLS)
    assert "run_script" not in WRAPPED_TOOLS and "clipboard_read" not in WRAPPED_TOOLS
    assert start["cwd"] == home


async def test_standard_mode_when_asked_has_no_manifest(tmp_path: Path) -> None:
    rig = _rig(tmp_path, environ={"FLOW_CUA_PERMISSION_MODE": "standard"})
    try:
        await rig.desktop.list_windows()
    finally:
        await rig.desktop.aclose()

    env = rig.starts()[0]["env"]
    assert env["CUA_DRIVER_PERMISSION_MODE"] == "standard"
    assert "CUA_DRIVER_CAPABILITY_MANIFEST_FILE" not in env


async def test_windows_are_mapped_and_minimised_or_broken_ones_left_out(
    tmp_path: Path,
) -> None:
    rig = _rig(tmp_path)
    try:
        windows = await rig.desktop.list_windows()
    finally:
        await rig.desktop.aclose()

    assert [(w.window_id, w.pid, w.app_name, w.title) for w in windows] == [
        ("4242", 100, "Notepad", "notes.txt - Notepad")
    ]
    assert rig.calls() == [("list_windows", {"on_screen_only": True})]


async def test_a_state_lists_actionable_elements_and_hides_password_values(
    tmp_path: Path,
) -> None:
    rig = _rig(tmp_path)
    try:
        state = await rig.desktop.window_state(_ref(), find="save", screenshot=True)
    finally:
        await rig.desktop.aclose()

    assert state.state_id == "s00000001"
    assert [e.index for e in state.elements] == [1, 2, 3]
    password = state.elements[1]
    assert password.is_password and password.value == ""
    assert not state.elements[2].enabled
    assert state.text.splitlines() == [
        '[1] Document "Text editor" = hello',
        '[2] Edit "Password" [password]',
        '[3] Button "Save" (disabled)',
    ]
    assert "secret" not in state.text
    assert state.screenshot_png is not None and state.screenshot_png[:4] == b"\x89PNG"
    name, args = rig.calls()[0]
    assert name == "get_window_state"
    assert args["pid"] == 100 and args["window_id"] == 4242
    assert args["tree_format"] == "elements" and args["query"] == "save"
    assert args["include_screenshot"] is True


async def test_elements_are_capped(tmp_path: Path) -> None:
    rig = _rig(tmp_path)
    rig.scenario["elements"]["4242"] = [
        element(i, "Button", f"B{i}") for i in range(1, 200)
    ]
    rig.save()
    try:
        state = await rig.desktop.window_state(_ref(), max_elements=500)
    finally:
        await rig.desktop.aclose()

    assert len(state.elements) == 120 and state.truncated


async def test_actions_map_onto_the_drivers_tools_and_states_go_stale(
    tmp_path: Path,
) -> None:
    rig = _rig(tmp_path)
    d = rig.desktop
    ref = _ref()
    try:
        state = await d.window_state(ref)
        clicked = await d.act(ref, "click", state_id=state.state_id, element=3)
        again = await d.act(ref, "click", state_id=state.state_id, element=3)
        s2 = (await d.window_state(ref)).state_id
        await d.act(ref, "type", state_id=s2, element=1, text="hi")
        s3 = (await d.window_state(ref)).state_id
        await d.act(ref, "key", state_id=s3, keys="Ctrl+S")
        s4 = (await d.window_state(ref)).state_id
        await d.act(ref, "key", state_id=s4, keys="Enter")
        s5 = (await d.window_state(ref)).state_id
        await d.act(ref, "scroll", state_id=s5, direction="up")
        s6 = (await d.window_state(ref)).state_id
        await d.act(ref, "focus", state_id=s6, foreground=True)
    finally:
        await d.aclose()

    assert clicked.ok and clicked.message == "click done"
    assert again.stale and not again.ok
    acted = [(n, a) for n, a in rig.calls() if n != "get_window_state"]
    assert acted == [
        ("click", {"element_token": "s00000001:3", "delivery_mode": "background"}),
        (
            "type_text",
            {
                "pid": 100,
                "window_id": 4242,
                "element_token": "s00000002:1",
                "text": "hi",
                "delivery_mode": "background",
            },
        ),
        (
            "hotkey",
            {
                "pid": 100,
                "window_id": 4242,
                "keys": ["ctrl", "s"],
                "delivery_mode": "background",
            },
        ),
        (
            "press_key",
            {
                "pid": 100,
                "window_id": 4242,
                "key": "return",
                "delivery_mode": "background",
            },
        ),
        (
            "scroll",
            {
                "pid": 100,
                "window_id": 4242,
                "direction": "up",
                "delivery_mode": "background",
            },
        ),
        (
            "bring_to_front",
            {"pid": 100, "window_id": 4242, "delivery_mode": "foreground"},
        ),
    ]


async def test_background_unavailable_is_reported_as_such(tmp_path: Path) -> None:
    rig = _rig(tmp_path)
    rig.scenario["results"] = {
        "click": {
            "effect": "refused",
            "summary": "Chromium drops posted input.",
            "error": {"code": "background_unavailable", "hint": None},
        }
    }
    rig.save()
    try:
        state = await rig.desktop.window_state(_ref())
        result = await rig.desktop.act(
            _ref(), "click", state_id=state.state_id, element=1
        )
    finally:
        await rig.desktop.aclose()

    assert not result.ok and result.background_unavailable
    assert result.message == "Chromium drops posted input."


async def test_a_bounded_mode_refusal_says_how_to_go_on(tmp_path: Path) -> None:
    rig = _rig(tmp_path)
    rig.scenario["errors"] = {
        "list_windows": "capability manifest denies tool 'list_windows'"
    }
    rig.save()
    try:
        with pytest.raises(DriverError, match="FLOW_CUA_PERMISSION_MODE=standard"):
            await rig.desktop.list_windows()
    finally:
        await rig.desktop.aclose()


async def test_stop_kills_the_driver_at_once_and_the_next_call_starts_it_again(
    tmp_path: Path,
) -> None:
    rig = _rig(tmp_path)
    rig.scenario["hang"] = ["get_window_state"]
    rig.save()
    d = rig.desktop
    try:
        await d.list_windows()
        look = asyncio.create_task(d.window_state(_ref()))
        for _ in range(200):
            if any(name == "get_window_state" for name, _ in rig.calls()):
                break
            await asyncio.sleep(0.02)
        started = time.monotonic()
        d.stop()
        with pytest.raises(DriverError, match="stopped"):
            await look
        assert time.monotonic() - started < 1.0
        assert not d.running
        rig.scenario["hang"] = []
        rig.save()
        await d.list_windows()
    finally:
        await d.aclose()

    assert len(rig.starts()) == 2


async def test_the_driver_stops_when_idle(tmp_path: Path) -> None:
    rig = _rig(tmp_path, idle_s=0.2)
    try:
        await rig.desktop.list_windows()
        assert rig.desktop.running
        for _ in range(100):
            if not rig.desktop.running:
                break
            await asyncio.sleep(0.05)
        assert not rig.desktop.running
    finally:
        await rig.desktop.aclose()


async def test_get_desktop_is_one_driver_with_a_stop_hook(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from app.stop_all import stop_all

    monkeypatch.setattr(desktop_module, "_DESKTOP", None)
    monkeypatch.setattr(desktop_module, "_UNREGISTER", None)
    stopped: list[str] = []
    monkeypatch.setattr(CuaDesktop, "stop", lambda self: stopped.append("stop"))
    before = await stop_all()

    made = desktop_module.get_desktop()
    assert desktop_module.get_desktop() is made
    assert isinstance(made, CuaDesktop) and not made.running
    during = await stop_all()
    await desktop_module.shutdown_desktop()
    after = await stop_all()

    assert during["hooks"] == before["hooks"] + 1
    assert after["hooks"] == before["hooks"]
    assert stopped == ["stop"]


@pytest.mark.parametrize(
    ("keys", "name", "sent"),
    [
        ("ctrl+s", "hotkey", {"keys": ["ctrl", "s"]}),
        ("Ctrl-S", "hotkey", {"keys": ["ctrl", "s"]}),
        ("ctrl+-", "hotkey", {"keys": ["ctrl", "-"]}),
        ("ctrl++", "hotkey", {"keys": ["ctrl", "+"]}),
        ("-", "press_key", {"key": "-"}),
        ("page-down", "press_key", {"key": "pagedown"}),
        ("Enter", "press_key", {"key": "return"}),
    ],
)
def test_keys_are_the_ones_asked_for(
    keys: str, name: str, sent: dict[str, Any]
) -> None:
    # "ctrl+-" pressed ctrl alone, and "page-down" the down arrow.
    called, args = CuaDesktop()._action(_ref(), "key", "s1", None, None, keys, None)

    assert called == name
    assert {key: args[key] for key in sent} == sent


def test_two_keys_at_once_are_refused_not_half_pressed() -> None:
    with pytest.raises(DriverError, match="more than one key"):
        CuaDesktop()._action(_ref(), "key", "s1", None, None, "a+b", None)


async def test_a_run_stopped_while_the_driver_starts_leaves_no_driver(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from app.mcp.stdio import StdioTransport

    made: list[StdioTransport] = []
    begun = asyncio.Event()
    start = StdioTransport.start

    async def noted(self: StdioTransport) -> None:
        await start(self)
        made.append(self)
        begun.set()
        await asyncio.sleep(30)

    monkeypatch.setattr(StdioTransport, "start", noted)
    rig = _rig(tmp_path)
    look = asyncio.create_task(rig.desktop.list_windows())
    await asyncio.wait_for(begun.wait(), 10)
    process = made[0]._process
    assert process is not None and process.returncode is None

    look.cancel()
    with pytest.raises(asyncio.CancelledError):
        await look
    await asyncio.wait_for(process.wait(), 10)

    await rig.desktop.aclose()
    assert made[0].pid is None and not rig.desktop.running


async def test_stop_pressed_while_the_driver_starts_ends_it(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from app.mcp.stdio import StdioTransport

    rig = _rig(tmp_path)
    start = StdioTransport.start

    async def stopped_first(self: StdioTransport) -> None:
        # Before there is a process to kill.
        rig.desktop.stop()
        await start(self)

    monkeypatch.setattr(StdioTransport, "start", stopped_first)
    with pytest.raises(DriverError, match="Stopped"):
        await rig.desktop.list_windows()
    await rig.desktop.aclose()

    assert not rig.desktop.running and rig.calls() == []


async def test_closing_when_idle_does_not_wait_for_itself(tmp_path: Path) -> None:
    rig = _rig(tmp_path, idle_s=0.05)
    await rig.desktop.list_windows()
    for _ in range(100):
        if not rig.desktop.running:
            break
        await asyncio.sleep(0.02)
    # Closing is one of the tasks it waits for: it used to take those 5 s.
    await asyncio.wait_for(asyncio.gather(*rig.desktop._tasks), 4)
