"""Finding Edge, and starting it with Flow's own profile (3.0, PLAN §4).

No real browser here: a stand-in script plays one, writing
``DevToolsActivePort`` into the profile folder it is given, as Edge does.
"""

from __future__ import annotations

import asyncio
import sys
from pathlib import Path

import pytest

from app.browser.errors import BrowserLaunchError, BrowserNotFoundError
from app.browser.launcher import (
    BROWSER_FLAGS,
    PORT_FILE,
    DevToolsEndpoint,
    find_browser,
    launch,
    parse_port_file,
    read_port_file,
)

_FAKE_BROWSER = """
import pathlib, sys, time
profile = next(a.split("=", 1)[1] for a in sys.argv if a.startswith("--user-data-dir="))
pathlib.Path(profile, "argv.txt").write_text("\\n".join(sys.argv[1:]), encoding="utf-8")
if "--exit-early" in sys.argv:
    sys.exit(3)
time.sleep(0.2)
pathlib.Path(profile, "DevToolsActivePort").write_text(
    "41234\\n/devtools/browser/0f1e2d3c\\n", encoding="utf-8"
)
time.sleep(60)
"""


def test_the_port_file_names_a_port_and_the_browser_endpoint() -> None:
    endpoint = parse_port_file("9222\n/devtools/browser/abc-123\n")

    assert endpoint == DevToolsEndpoint(9222, "/devtools/browser/abc-123")
    assert endpoint.ws_url == "ws://127.0.0.1:9222/devtools/browser/abc-123"


@pytest.mark.parametrize(
    "text",
    [
        "",
        "9222\n",
        "port\n/devtools/browser/x\n",
        "0\n/devtools/browser/x\n",
        "70000\n/devtools/browser/x\n",
        "9222\n/devtools/page/x\n",
        "9222\n/devtools/browser/x?y\n",
    ],
)
def test_a_port_file_that_is_not_complete_is_refused(text: str) -> None:
    with pytest.raises(ValueError):
        parse_port_file(text)


@pytest.mark.asyncio
async def test_the_port_file_is_waited_for_until_the_browser_writes_it(
    tmp_path: Path,
) -> None:
    async def write_later() -> None:
        await asyncio.sleep(0.1)
        (tmp_path / PORT_FILE).write_text("5555\n", encoding="utf-8")
        await asyncio.sleep(0.1)
        (tmp_path / PORT_FILE).write_text(
            "5555\n/devtools/browser/zz\n", encoding="utf-8"
        )

    writer = asyncio.create_task(write_later())
    endpoint = await read_port_file(tmp_path, timeout_s=5, poll=0.02)
    await writer

    assert endpoint.port == 5555 and endpoint.path == "/devtools/browser/zz"


@pytest.mark.asyncio
async def test_a_browser_that_never_writes_it_times_out(tmp_path: Path) -> None:
    with pytest.raises(BrowserLaunchError, match="did not get ready"):
        await read_port_file(tmp_path, timeout_s=0.15, poll=0.02)


@pytest.mark.asyncio
async def test_a_browser_that_exits_while_starting_says_so(tmp_path: Path) -> None:
    with pytest.raises(BrowserLaunchError, match="exited \\(code 21\\)"):
        await read_port_file(tmp_path, timeout_s=5, poll=0.02, exited=lambda: 21)


def test_flow_browser_wins_when_it_names_a_file() -> None:
    found = find_browser(
        {"FLOW_BROWSER": r"D:\Tools\edge\msedge.exe"},
        registry=lambda: [r"C:\Edge\msedge.exe"],
        is_file=lambda path: True,
        platform="win32",
    )

    assert found == Path(r"D:\Tools\edge\msedge.exe")


def test_flow_browser_that_names_nothing_is_an_error_not_a_fallback() -> None:
    with pytest.raises(BrowserNotFoundError, match="FLOW_BROWSER"):
        find_browser(
            {"FLOW_BROWSER": r"D:\missing.exe"},
            registry=lambda: [r"C:\Edge\msedge.exe"],
            is_file=lambda path: path == r"C:\Edge\msedge.exe",
            platform="win32",
        )


def test_app_paths_come_before_the_install_folders() -> None:
    env = {"ProgramFiles(x86)": r"C:\Program Files (x86)"}
    install = r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe"
    found = find_browser(
        env,
        registry=lambda: [r"C:\Gone\msedge.exe", r"C:\Edge\msedge.exe"],
        is_file=lambda path: path in {r"C:\Edge\msedge.exe", install},
        platform="win32",
    )

    assert found == Path(r"C:\Edge\msedge.exe")


def test_the_install_folders_are_the_last_resort() -> None:
    env = {"ProgramFiles(x86)": r"C:\PF86", "LOCALAPPDATA": r"C:\Users\u\AppData"}
    local = str(Path(r"C:\Users\u\AppData") / "Microsoft/Edge/Application/msedge.exe")
    found = find_browser(
        env, registry=lambda: [], is_file=lambda path: path == local, platform="win32"
    )

    assert found == Path(local)


def test_no_edge_is_a_clear_error() -> None:
    with pytest.raises(BrowserNotFoundError, match="Edge was not found"):
        find_browser({}, registry=lambda: [], is_file=lambda p: False, platform="win32")


def test_on_linux_a_chromium_on_path() -> None:
    found = find_browser(
        {},
        which=lambda name: "/usr/bin/chromium" if name == "chromium" else None,
        platform="linux",
    )

    assert found == Path("/usr/bin/chromium")


@pytest.mark.asyncio
async def test_launch_uses_flows_profile_and_reads_where_the_browser_listens(
    tmp_path: Path,
) -> None:
    script = tmp_path / "fake_browser.py"
    script.write_text(_FAKE_BROWSER, encoding="utf-8")
    profile = tmp_path / "data" / "browser" / "profile"
    profile.mkdir(parents=True)
    # A copy left by an earlier browser is never trusted.
    (profile / PORT_FILE).write_text("1111\n/devtools/browser/stale\n", "utf-8")

    browser = await launch(
        profile, command=[sys.executable, "-I", str(script)], timeout_s=20
    )
    try:
        assert browser.alive()
        assert browser.ws_url == "ws://127.0.0.1:41234/devtools/browser/0f1e2d3c"
        argv = (profile / "argv.txt").read_text(encoding="utf-8").splitlines()
        assert f"--user-data-dir={profile.resolve()}" in argv
        assert "--remote-debugging-port=0" in argv
        assert set(BROWSER_FLAGS) <= set(argv)
        assert argv[-1] == "about:blank"
    finally:
        await browser.aclose(timeout_s=5)

    assert not browser.alive()


def test_a_window_behind_another_keeps_drawing_and_running() -> None:
    # Tasks have a window each. Without these, Edge pauses the ones behind, and
    # a click or a screenshot in them can wait for a frame that never comes.
    assert {
        "--disable-backgrounding-occluded-windows",
        "--disable-renderer-backgrounding",
        "--disable-background-timer-throttling",
    } <= set(BROWSER_FLAGS)


@pytest.mark.asyncio
async def test_a_browser_that_exits_at_once_is_a_launch_error(tmp_path: Path) -> None:
    script = tmp_path / "fake_browser.py"
    script.write_text(_FAKE_BROWSER, encoding="utf-8")

    with pytest.raises(BrowserLaunchError, match="code 3"):
        await launch(
            tmp_path / "profile",
            command=[sys.executable, "-I", str(script)],
            extra_args=["--exit-early"],
            timeout_s=20,
        )
