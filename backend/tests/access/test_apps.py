"""Which app owns a window, and whether Flow may work in it (3.0, PLAN D4).

The operating system is a fake WindowInfo here: every decision is plain code.
One test reads Flow's own process through the real Windows calls.
"""

from __future__ import annotations

import os
import sys
from collections.abc import Sequence
from dataclasses import dataclass, field

import pytest

from app.access.apps import (
    HIGH_INTEGRITY,
    MEDIUM_INTEGRITY,
    SYSTEM_INTEGRITY,
    AppIdentity,
    TokenInfo,
    WindowGone,
    identify,
    outranks,
)
from app.access.blocklist import (
    APP_RULES,
    ELEVATED_REASON,
    UNKNOWN_APP_REASON,
    verdict_for,
)

NORMAL = TokenInfo(integrity=MEDIUM_INTEGRITY, elevated=False)
ADMIN = TokenInfo(integrity=HIGH_INTEGRITY, elevated=True)


@dataclass
class _Window:
    pid: int
    title: str = ""
    aumid: str | None = None
    children: list[int] = field(default_factory=list)


@dataclass
class FakeWindows:
    """A desktop: windows by handle, and processes by id."""

    windows: dict[int, _Window] = field(default_factory=dict)
    paths: dict[int, str] = field(default_factory=dict)
    tokens: dict[int, TokenInfo] = field(default_factory=dict)
    own: TokenInfo | None = NORMAL

    def window_pid(self, hwnd: int) -> int | None:
        window = self.windows.get(hwnd)
        return window.pid if window else None

    def image_path(self, pid: int) -> str | None:
        return self.paths.get(pid)

    def token(self, pid: int) -> TokenInfo | None:
        return self.tokens.get(pid)

    def own_token(self) -> TokenInfo | None:
        return self.own

    def window_aumid(self, hwnd: int) -> str | None:
        window = self.windows.get(hwnd)
        return window.aumid if window else None

    def window_title(self, hwnd: int) -> str:
        window = self.windows.get(hwnd)
        return window.title if window else ""

    def child_windows(self, hwnd: int) -> Sequence[tuple[int, int]]:
        window = self.windows.get(hwnd)
        if window is None:
            return []
        return [(child, self.windows[child].pid) for child in window.children]


def _desktop(
    exe: str, *, token: TokenInfo | None = NORMAL, title: str = "Untitled"
) -> FakeWindows:
    windows = FakeWindows()
    windows.windows[1] = _Window(pid=100, title=title)
    windows.paths[100] = rf"C:\Program Files\App\{exe}"
    if token is not None:
        windows.tokens[100] = token
    return windows


def _app(
    exe: str, *, pid: int = 100, aumid: str | None = None, elevated: bool = False
) -> AppIdentity:
    return AppIdentity(
        pid=pid,
        exe_path=rf"C:\Apps\{exe}",
        exe_name=exe,
        aumid=aumid,
        window_title="",
        elevated=elevated,
        is_uwp=False,
    )


# ---- identify -----------------------------------------------------------------


def test_a_window_is_named_by_its_process() -> None:
    app = identify(1, _desktop("Notepad.EXE", title="notes.txt - Notepad"))

    assert app.pid == 100
    assert app.exe_name == "notepad.exe"
    assert app.label == "Notepad"
    assert app.window_title == "notes.txt - Notepad"
    assert not app.elevated and not app.is_uwp


def test_a_closed_window_has_no_app() -> None:
    with pytest.raises(WindowGone):
        identify(99, FakeWindows())


def test_a_universal_app_is_followed_into_its_frame() -> None:
    windows = FakeWindows()
    windows.windows[1] = _Window(pid=10, title="Calculator", children=[2])
    windows.windows[2] = _Window(pid=20, aumid="Microsoft.WindowsCalculator_8wekyb!App")
    windows.paths[10] = r"C:\Windows\System32\ApplicationFrameHost.exe"
    windows.paths[20] = r"C:\Program Files\WindowsApps\Calc\CalculatorApp.exe"
    windows.tokens[20] = NORMAL

    app = identify(1, windows)

    assert app.is_uwp and app.pid == 20
    assert app.exe_name == "calculatorapp.exe"
    assert app.aumid == "Microsoft.WindowsCalculator_8wekyb!App"
    assert app.window_title == "Calculator"


def test_a_frame_whose_app_is_not_found_stays_the_host_and_is_refused() -> None:
    windows = FakeWindows()
    windows.windows[1] = _Window(pid=10, title="Settings")
    windows.paths[10] = r"C:\Windows\System32\ApplicationFrameHost.exe"
    windows.tokens[10] = NORMAL

    app = identify(1, windows)

    assert app.exe_name == "applicationframehost.exe"
    assert verdict_for(app).level == "refuse"


def test_a_process_windows_will_not_describe_counts_as_elevated() -> None:
    app = identify(1, _desktop("tool.exe", token=None))

    assert app.elevated
    assert verdict_for(app).reason == ELEVATED_REASON


def test_an_unreadable_executable_is_refused_as_unknown() -> None:
    windows = _desktop("x.exe")
    windows.paths.clear()

    app = identify(1, windows)

    assert app.exe_name == ""
    assert verdict_for(app).reason == UNKNOWN_APP_REASON


@pytest.mark.parametrize(
    ("target", "own", "higher"),
    [
        (NORMAL, NORMAL, False),
        (ADMIN, NORMAL, True),
        (TokenInfo(SYSTEM_INTEGRITY, False), NORMAL, True),
        (TokenInfo(MEDIUM_INTEGRITY, True), NORMAL, True),
        (ADMIN, ADMIN, False),
        (None, NORMAL, True),
        (TokenInfo(None, None), NORMAL, True),
        # Flow cannot read its own token: it assumes the ordinary case.
        (TokenInfo(HIGH_INTEGRITY, None), None, True),
        (NORMAL, None, False),
    ],
)
def test_which_processes_outrank_flow(
    target: TokenInfo | None, own: TokenInfo | None, higher: bool
) -> None:
    assert outranks(target, own) is higher


def test_names_match_without_case_and_with_a_trailing_star() -> None:
    app = _app("KeeperPasswordManager.EXE")

    assert app.exe_name == "keeperpasswordmanager.exe"
    assert app.is_one_of(("keeper*",))
    assert not app.is_one_of(("keeper",))
    assert _app("x.exe", aumid="Microsoft.WindowsTerminal_8wekyb!App").is_one_of(
        (), ("microsoft.windowsterminal",)
    )


# ---- the blocklist ------------------------------------------------------------


@pytest.mark.parametrize(
    "exe",
    [
        "flow.exe",
        "cua-driver.exe",
        "WindowsTerminal.exe",
        "powershell.exe",
        "cmd.exe",
        "1Password.exe",
        "KeePassXC.exe",
        "regedit.exe",
        "Taskmgr.exe",
        "mmc.exe",
        "consent.exe",
        "TeamViewer.exe",
        "mstsc.exe",
        "wscript.exe",
        "mshta.exe",
        "pythonw.exe",
        "python3.12.exe",
        "git-bash.exe",
        "ubuntu2204.exe",
        "AutoHotkey64.exe",
    ],
)
def test_refused_apps(exe: str) -> None:
    assert verdict_for(_app(exe)).level == "refuse"


@pytest.mark.parametrize(
    "exe",
    [
        "explorer.exe",
        "msedge.exe",
        "chrome.exe",
        "Code.exe",
        "SearchHost.exe",
        "SystemSettings.exe",
        "WinStore.App.exe",
        "PowerToys.PowerLauncher.exe",
        "Everything.exe",
        "TOTALCMD64.EXE",
        "WinSCP.exe",
        "Exodus.exe",
        "electrum-4.5.exe",
        "Ledger Live.exe",
    ],
)
def test_ask_only_apps(exe: str) -> None:
    assert verdict_for(_app(exe)).level == "ask"


@pytest.mark.parametrize("exe", ["notepad.exe", "calc.exe", "WINWORD.EXE"])
def test_ordinary_apps(exe: str) -> None:
    assert verdict_for(_app(exe)).level == "normal"


def test_windows_settings_asks_by_its_app_id_too() -> None:
    settings = "windows.immersivecontrolpanel_cw5n1h2txyewy!microsoft.windows"
    assert verdict_for(_app("host.exe", aumid=settings)).level == "ask"


def test_an_elevated_code_editor_is_refused_not_asked() -> None:
    assert verdict_for(_app("code.exe", elevated=True)).reason == ELEVATED_REASON


def test_flows_own_browser_is_flow_whatever_its_name() -> None:
    edge = _app("msedge.exe", pid=4242)

    assert verdict_for(edge).level == "ask"
    assert verdict_for(edge, frozenset({4242})).level == "refuse"


def test_flows_window_is_refused_by_its_app_id() -> None:
    app = _app("electron.exe", aumid="com.gowtham.flow")

    assert verdict_for(app).level == "refuse"


@pytest.mark.parametrize("exe", ["ConEmu64.exe", "Tabby.exe", "MobaXterm_Personal.exe"])
def test_other_terminals_are_refused_too(exe: str) -> None:
    assert verdict_for(_app(exe)).level == "refuse"


@pytest.mark.parametrize(
    "exe", ["Code - Insiders.exe", "goland64.exe", "librewolf.exe"]
)
def test_other_editors_and_browsers_ask_first(exe: str) -> None:
    assert verdict_for(_app(exe)).level == "ask"


def test_every_rule_says_why_in_a_sentence() -> None:
    for rule in APP_RULES:
        assert rule.reason.endswith(".")
        assert rule.exe_names


# ---- the real Windows calls ---------------------------------------------------


@pytest.mark.skipif(sys.platform != "win32", reason="Windows only")
def test_flows_own_process_reads_through_windows() -> None:
    from app.access.apps import Win32WindowInfo

    info = Win32WindowInfo()
    path = info.image_path(os.getpid())

    assert path is not None and path.lower().endswith(".exe")
    assert info.own_token() is not None
    assert info.window_pid(0) is None
