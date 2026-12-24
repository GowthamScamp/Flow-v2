"""Apps Flow never touches, and apps where it always asks first (3.0).

This list is built in and is not a setting. Each entry exists because the app
gets around a boundary that Flow enforces elsewhere:

- terminals and code editors run commands outside the command policy;
- File Explorer, the Run dialog and Start reach files outside the folders the
  user granted;
- password managers, security tools and remote-control apps hold secrets or
  guard the machine;
- the user's own browsers are signed in as the user, while Flow has a browser
  of its own for websites;
- Flow's own windows are where the user approves and stops actions, so the agent
  must never be able to click them.

The whole policy is the ``APP_RULES`` table below, so it can be read and reviewed
in one place. Names are compared case-insensitively, and packaged apps are also
matched by the start of their AppUserModelID. A window that runs with more rights
than Flow (elevated) is refused whatever app it is, and so is a window whose app
Flow could not name.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Literal

from .apps import AppIdentity

VerdictLevel = Literal["refuse", "ask", "normal"]


@dataclass(frozen=True, slots=True)
class Verdict:
    """Whether Flow may work in an app at all, with a sentence for the UI."""

    level: VerdictLevel
    reason: str


@dataclass(frozen=True, slots=True)
class AppRule:
    """One row of the table: a kind of app, what Flow does with it, and why.

    ``exe_names`` are executables without ``.exe``; a trailing ``*`` matches
    every name that starts with it. ``aumid_prefixes`` match the start of a
    packaged app's AppUserModelID.
    """

    level: Literal["refuse", "ask"]
    kind: str
    reason: str
    exe_names: tuple[str, ...]
    aumid_prefixes: tuple[str, ...] = ()


FLOW_ITSELF = "Flow itself"
UNKNOWN_APP_REASON = (
    "Flow could not tell which app this window belongs to, so it will not touch it."
)
ELEVATED_REASON = (
    "This app runs as administrator, with more rights than Flow, "
    "so Flow will not control it."
)
NORMAL_REASON = "Flow can work in this app once you allow it for the task."

# fmt: off
APP_RULES: tuple[AppRule, ...] = (
    # --- Refused: Flow will not look at or control these ---------------------
    AppRule(
        "refuse", FLOW_ITSELF,
        "This is Flow itself, where you approve and stop actions, "
        "so Flow never controls it.",
        ("flow", "flow-server", "cua-driver"),
        # Electron sets the window's AUMID to the app id (desktop/electron-builder.yml).
        ("com.gowtham.flow",),
    ),
    AppRule(
        "refuse", "Terminals and shells",
        "Terminals can run any command outside Flow's command rules, "
        "so Flow never types into them.",
        ("windowsterminal", "wt", "openconsole", "conhost", "cmd", "powershell",
         "pwsh", "powershell_ise", "wsl", "wslhost", "bash", "mintty",
         "alacritty", "wezterm-gui", "putty", "kitty", "conemu", "conemu64",
         "cmder", "hyper", "tabby", "warp", "termius", "mobaxterm*", "securecrt",
         "xshell"),
        ("Microsoft.WindowsTerminal",),
    ),
    AppRule(
        "refuse", "Password managers",
        "Password managers hold your secrets, so Flow never looks at or controls them.",
        ("1password", "keepass", "keepassxc", "bitwarden", "dashlane", "keeper*",
         "lastpass*", "enpass", "roboform*", "robotaskbaricon", "nordpass",
         "protonpass", "proton pass"),
        ("8bitSolutionsLLC.bitwardendesktop_",),
    ),
    AppRule(
        "refuse", "Windows security and system tools",
        "Security and system tools change how Windows protects you, "
        "so Flow leaves them to you.",
        # gpedit and services are MMC snap-ins, so their windows belong to mmc;
        # the names stay in the table so it reads as the policy it is.
        ("sechealthui", "regedit", "regedt32", "mmc", "taskmgr", "consent",
         "credentialuibroker", "logonui", "msiexec", "control", "gpedit",
         "services"),
        ("Microsoft.SecHealthUI_",),
    ),
    AppRule(
        "refuse", "Remote control",
        "Remote-control apps reach other computers or let others reach this one, "
        "so Flow never controls them.",
        ("teamviewer", "anydesk", "rustdesk", "mstsc", "msrdc", "msra",
         "quickassist"),
        ("MicrosoftCorporationII.QuickAssist_", "Microsoft.RemoteDesktop_"),
    ),
    AppRule(
        "refuse", "Unresolved app frames",
        # identify() leaves a UWP frame as ApplicationFrameHost only when it
        # could not find the app inside, which may be anything, even Windows
        # Security.
        UNKNOWN_APP_REASON,
        ("applicationframehost",),
    ),
    # --- Ask-only: every action asks, even with a grant ---------------------
    AppRule(
        "ask", "File Explorer and the Run dialog",
        "File Explorer and the Run dialog reach files outside the folders "
        "you granted, so Flow asks before each step.",
        # The Run dialog, the desktop and the taskbar are explorer's windows.
        ("explorer",),
    ),
    AppRule(
        "ask", "Start and Search",
        "Start and Search can open any app or file, so Flow asks before each step.",
        ("searchhost", "searchapp", "startmenuexperiencehost"),
    ),
    AppRule(
        "ask", "Your browsers",
        "This is your own browser, signed in as you, so Flow asks before each step: "
        "use Flow's browser for websites.",
        ("msedge", "chrome", "firefox", "brave", "opera", "vivaldi", "chromium",
         "librewolf", "waterfox", "zen", "arc", "iexplore"),
    ),
    AppRule(
        "ask", "Code editors",
        "Code editors contain terminals that can run any command, "
        "so Flow asks before each step.",
        ("code", "code - insiders", "vscodium", "cursor", "windsurf", "antigravity",
         "kiro", "trae", "devenv", "idea64", "pycharm64", "webstorm64", "rider64",
         "goland64", "clion64", "phpstorm64", "rubymine64", "rustrover64",
         "studio64", "eclipse", "zed"),
    ),
)
# fmt: on


def _rule_for(app: AppIdentity, level: Literal["refuse", "ask"]) -> AppRule | None:
    for rule in APP_RULES:
        if rule.level == level and app.is_one_of(rule.exe_names, rule.aumid_prefixes):
            return rule
    return None


def verdict_for(app: AppIdentity, flow_pids: frozenset[int] = frozenset()) -> Verdict:
    """Whether Flow may work in ``app``: refuse, ask before every step, or normal.

    ``flow_pids`` are Flow's own processes, including the browser Flow starts,
    which shares its executable with the user's Edge and can only be told apart
    by process id. Refusals win over ask-only, so an elevated code editor is
    refused.
    """

    if app.pid in flow_pids:
        return Verdict("refuse", _rule_reason(FLOW_ITSELF))
    refused = _rule_for(app, "refuse")
    if refused is not None:
        return Verdict("refuse", refused.reason)
    if not app.exe_name:
        return Verdict("refuse", UNKNOWN_APP_REASON)
    if app.elevated:
        return Verdict("refuse", ELEVATED_REASON)
    asked = _rule_for(app, "ask")
    if asked is not None:
        return Verdict("ask", asked.reason)
    return Verdict("normal", NORMAL_REASON)


def _rule_reason(kind: str) -> str:
    return next(rule.reason for rule in APP_RULES if rule.kind == kind)


__all__ = [
    "APP_RULES",
    "ELEVATED_REASON",
    "NORMAL_REASON",
    "UNKNOWN_APP_REASON",
    "AppRule",
    "Verdict",
    "VerdictLevel",
    "verdict_for",
]
