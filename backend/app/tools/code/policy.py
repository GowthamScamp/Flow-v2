"""Central command policy shared by every shell-executing tool.

The policy is deliberately conservative. Catastrophic commands are denied,
destructive or opaque commands require approval, and likely network commands
are identified so callers can request a separate one-shot egress approval.
Docker remains the isolation boundary; this module is the human policy layer.
"""

from __future__ import annotations

import re
from collections.abc import Sequence
from dataclasses import dataclass
from enum import Enum


class Verdict(Enum):
    ALLOW = "allow"
    NEEDS_APPROVAL = "needs_approval"
    DENY = "deny"


@dataclass(frozen=True)
class PolicyResult:
    verdict: Verdict
    reason: str


# Windows commands and switches are case-insensitive, so all platforms use the
# same case-insensitive rules. DOTALL prevents a newline from hiding a payload.
_I = re.IGNORECASE | re.DOTALL

_DENY_PATTERNS: list[tuple[re.Pattern[str], str]] = [
    (
        re.compile(r"\brm\s+(-[a-z]*\s+)*(-rf|-fr|-r\s+-f)\s+/(\s|$)", _I),
        "recursive delete of the filesystem root",
    ),
    (
        re.compile(r"\brm\s+-rf\s+~(/|\s|$)", _I),
        "recursive delete of the home directory",
    ),
    (re.compile(r":\(\)\s*\{\s*:\s*\|\s*:\s*&\s*\}\s*;\s*:", _I), "fork bomb"),
    (re.compile(r"\bmkfs(\.\w+)?\b", _I), "filesystem format"),
    (
        re.compile(r"\bdd\b.*\bof=/dev/(sd|nvme|hd|disk)", _I),
        "raw write to a block device",
    ),
    (re.compile(r"\b(shutdown|reboot|halt|poweroff)\b", _I), "host power control"),
    (re.compile(r">\s*/dev/(sd|nvme|hd)\w*", _I), "redirect over a block device"),
    (
        re.compile(r"\bchmod\s+-R\s+0*000\s+/", _I),
        "stripping all permissions from root",
    ),
    (
        re.compile(r"\b(format-volume|clear-disk|initialize-disk)\b", _I),
        "Windows disk destruction",
    ),
    (
        re.compile(r"\b(stop-computer|restart-computer)\b", _I),
        "Windows host power control",
    ),
    (
        re.compile(
            r"\b(remove-item|del|erase|rd|rmdir)\b[^\r\n]*"
            r"(?:-recurse|-r\b|/s\b)[^\r\n]*"
            r"(?:[a-z]:[\\/](?:\s|['\"]?$)|\\\\[^\\\s]+\\[^\\\s]+(?:\s|['\"]?$))",
            _I,
        ),
        "recursive deletion of a Windows drive/share root",
    ),
    (
        re.compile(
            r"\bremove-item\b[^\r\n]*(?:-recurse|-r\b)[^\r\n]*"
            r"\$env:(?:userprofile|systemroot)\b",
            _I,
        ),
        "recursive deletion of a protected Windows directory",
    ),
    (
        re.compile(r"\b(diskpart|fdisk|sfdisk|parted|gdisk|wipefs)\b", _I),
        "disk partitioning",
    ),
    (re.compile(r"\bformat(?:\.com)?\s+[a-z]:", _I), "formatting a drive"),
    (re.compile(r"\b(bcdedit|bootrec)\b", _I), "boot configuration"),
    (
        re.compile(r"\bvssadmin\b[^\r\n]*\bdelete\b|\bwbadmin\b[^\r\n]*\bdelete\b", _I),
        "deleting backups or shadow copies",
    ),
    (re.compile(r"\bcipher\b[^\r\n]*\s/w\b", _I), "wiping free disk space"),
    (
        re.compile(
            r"\breg(?:\.exe)?\s+delete\b"
            r"|\bremove-item(?:property)?\b[^\r\n]*\b(?:hklm|hkcu|hkcr|hku|hkcc):",
            _I,
        ),
        "deleting Windows registry keys",
    ),
    (
        re.compile(
            r"\bcmdkey\b|\bvaultcmd\b"
            r"|\bsecurity\s+(?:find-(?:generic|internet)-password|dump-keychain|"
            r"delete-(?:generic|internet)-password|export)\b"
            r"|\bsecret-tool\b",
            _I,
        ),
        "reading or changing the system credential store",
    ),
    (
        re.compile(
            r"\b(?:curl|wget|invoke-webrequest|iwr|invoke-restmethod|irm)\b.*"
            r"\|\s*(?:sh|bash|zsh|powershell|pwsh|iex|invoke-expression|python3?)\b",
            _I,
        ),
        "running a download directly in a shell",
    ),
    (
        # Recursive deletes that climb out of the workspace or start at home.
        re.compile(
            r"\brm\s+(?:-[a-z]*\s+)*-[a-z]*r[a-z]*\s+(?:[^\r\n]*\s)?(?:\.\.(?:[\\/]|\s|$)|~)",
            _I,
        ),
        "recursive delete outside the workspace",
    ),
    (
        re.compile(
            r"\b(?:remove-item|rd|rmdir|del)\b[^\r\n]*(?:-recurse|-r\b|/s\b)"
            r"[^\r\n]*(?:\.\.(?:[\\/]|\s|['\"]|$)|\$home\b|~[\\/])",
            _I,
        ),
        "recursive delete outside the workspace",
    ),
]

_DESTRUCTIVE_PATTERNS: list[tuple[re.Pattern[str], str]] = [
    (re.compile(r"\brm\s+(-[a-z]*\s+)*", _I), "deletes files"),
    (re.compile(r"\brmdir\b", _I), "removes a directory"),
    (
        re.compile(r"\b(remove-item|del|erase|clear-content)\b", _I),
        "deletes Windows files/content",
    ),
    (re.compile(r"\b(move-item|rename-item)\b", _I), "moves/renames Windows files"),
    (re.compile(r"\bgit\s+push\b", _I), "pushes to a remote"),
    (re.compile(r"\bgit\s+reset\s+--hard\b", _I), "discards local changes"),
    (re.compile(r"\bgit\s+clean\b", _I), "deletes untracked files"),
    (
        re.compile(r"\bgit\s+(?:checkout|restore)\s+--\s", _I),
        "discards changes to files",
    ),
    (re.compile(r"\bdd\b", _I), "raw disk write"),
    (re.compile(r"\bmv\b", _I), "moves/overwrites files"),
    (re.compile(r"\b(npm|pnpm|yarn)\s+publish\b", _I), "publishes a package"),
    (
        re.compile(r"\b(?:pip|python\s+-m\s+pip)\s+.*\buninstall\b", _I),
        "uninstalls packages",
    ),
    (re.compile(r"\b(sudo|runas)\b", _I), "runs with elevated privileges"),
    (
        re.compile(
            r"\b(?:powershell|pwsh)(?:\.exe)?\b[^\r\n]*"
            r"(?:-enc|-encodedcommand)\b",
            _I,
        ),
        "runs opaque encoded PowerShell",
    ),
]

_NETWORK_PATTERNS: list[re.Pattern[str]] = [
    re.compile(r"\b(curl|wget|invoke-webrequest|iwr|invoke-restmethod|irm)\b", _I),
    re.compile(r"\b(git\s+(clone|fetch|pull|ls-remote)|ssh|scp|sftp|ftp|telnet)\b", _I),
    re.compile(
        r"\b(pip|pip3|npm|pnpm|yarn|cargo|go)\s+(install|add|download|get)\b", _I
    ),
    re.compile(r"\bpython\s+-m\s+pip\s+(install|download)\b", _I),
    re.compile(r"\b(npx|docker\s+(pull|login|push)|winget|choco)\b", _I),
]

_PACKAGE_INSTALL_PATTERN = re.compile(
    r"\b(?:pip|pip3|npm|pnpm|yarn|cargo|go)\s+(?:install|add|get)\b"
    r"|\bpython\s+-m\s+pip\s+install\b"
    r"|\b(?:npx|winget|choco)\b",
    _I,
)
_GIT_REMOTE_PATTERN = re.compile(r"\bgit\s+(?:clone|fetch|pull|push|ls-remote)\b", _I)
_GIT_WRITE_PATTERN = re.compile(
    r"\bgit\s+(?:add|commit|checkout|switch|reset|clean|merge|rebase|"
    r"cherry-pick|revert|tag|stash|rm|mv)\b",
    _I,
)
_FILESYSTEM_DELETE_PATTERN = re.compile(
    r"\b(?:rm|rmdir|remove-item|del|erase|clear-content|move-item|"
    r"rename-item|mv)\b",
    _I,
)


def evaluate_command(command: str, allowlist: Sequence[str] = ()) -> PolicyResult:
    """Block, ask about, or allow one command.

    The built-in denylist always wins. ``allowlist`` is the user's Full-auto
    list of command prefixes: when it is non-empty, anything not on it asks
    first instead of running unattended.
    """

    text = command.strip()
    if not text:
        return PolicyResult(Verdict.DENY, "empty command")
    for pattern, why in _DENY_PATTERNS:
        if pattern.search(text):
            return PolicyResult(Verdict.DENY, f"blocked: {why}")
    for pattern, why in _DESTRUCTIVE_PATTERNS:
        if pattern.search(text):
            return PolicyResult(Verdict.NEEDS_APPROVAL, f"destructive: {why}")
    if allowlist and not command_allowlisted(text, allowlist):
        return PolicyResult(
            Verdict.NEEDS_APPROVAL, "not on this workspace's command allowlist"
        )
    return PolicyResult(Verdict.ALLOW, "ordinary command")


def command_allowlisted(command: str, allowlist: Sequence[str]) -> bool:
    """Whether every part of a command chain starts with an allowed prefix.

    ``npm test && rm x`` is two commands; allowing ``npm test`` must not allow
    what is chained after it.
    """

    parts = [
        part.strip() for part in re.split(r"&&|\|\||;|\||\n", command) if part.strip()
    ]
    prefixes = [item.strip().lower() for item in allowlist if item.strip()]
    return bool(parts) and all(
        any(
            part.lower() == prefix or part.lower().startswith(prefix + " ")
            for prefix in prefixes
        )
        for part in parts
    )


def review_detail(result: PolicyResult) -> str:
    """What the approval dialog says about a command, in plain words.

    The dialog used to show the policy's internal label -- "ordinary command"
    -- as its only explanation of what was being asked.
    """

    if result.verdict is Verdict.NEEDS_APPROVAL:
        return (
            f"The command policy flags this as {result.reason}. "
            "Check what it will change before allowing it."
        )
    return (
        "Runs in the workspace folder. The "
        "command policy did not flag it as "
        "destructive."
    )


def command_requests_network(command: str) -> bool:
    """Return whether a command's ordinary purpose involves network egress.

    This closes the obvious ``network=false`` bypass. Arbitrary trusted host
    programs can still open sockets, which is why local execution is not treated
    as an isolation boundary.
    """
    text = command.strip()
    return any(pattern.search(text) is not None for pattern in _NETWORK_PATTERNS)


def command_capabilities(command: str) -> tuple[str, ...]:
    """Return extra granular capabilities required by a shell command."""
    text = command.strip()
    capabilities: list[str] = []
    if _PACKAGE_INSTALL_PATTERN.search(text):
        capabilities.append("package_installation")
    if _GIT_REMOTE_PATTERN.search(text):
        capabilities.append("git_remote")
    elif _GIT_WRITE_PATTERN.search(text):
        capabilities.append("git_write")
    elif re.search(r"\bgit\b", text, _I):
        capabilities.append("git_read")
    if _FILESYSTEM_DELETE_PATTERN.search(text):
        capabilities.append("filesystem_delete")
    return tuple(capabilities)
