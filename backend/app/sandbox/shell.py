"""The shell the agent's commands run in on this machine.

Models write POSIX: ``cd x && pytest``, ``head -20``, ``mkdir -p``. In Windows
PowerShell 5.1 none of that works, ``&&`` is not even valid syntax, and failed
shell commands were most of the wasted steps in the first evaluation
(docs/evals/). Git Bash comes with Git for Windows, which a developer here
almost always has, so commands run there when it is installed and in PowerShell
when it is not. The prompt says which (prompts/coding.py).
"""

from __future__ import annotations

import functools
import os
import platform
import shutil
import sys
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path

#: Input closed for the whole command, so a program asking a question ends with
#: an error at once instead of waiting out its timeout. A terminal has to stay
#: attached for line-by-line output, so closing it at the process is not enough.
_NO_INPUT = "exec </dev/null\n"

#: Windows PowerShell 5.1 writes in the console's OEM code page, so a name with
#: an accent, or any non-Latin text, came back garbled (3.0, after Pi's
#: PowerShell tool). Only the process sees this: the policy reads the command.
_UTF8 = (
    "[Console]::OutputEncoding = [System.Text.Encoding]::UTF8; "
    "$OutputEncoding = [System.Text.Encoding]::UTF8; "
)


@dataclass(frozen=True)
class Shell:
    #: "bash" or "powershell".
    kind: str
    program: str

    def argv(self, command: str) -> list[str]:
        if self.kind == "powershell":
            return [
                self.program,
                "-NoProfile",
                "-NonInteractive",
                "-Command",
                _UTF8 + command,
            ]
        return [self.program, "-c", _NO_INPUT + command]


POWERSHELL = Shell("powershell", "powershell.exe")


def git_bash_candidates(git: str | None, env: Mapping[str, str]) -> list[Path]:
    """Where Git Bash may be, best first.

    Beside ``git`` and then under the usual install folders, and never by looking
    up ``bash`` on PATH: System32's ``bash.exe`` starts WSL, a different machine
    whose paths and programs are not this workspace's.
    """

    candidates: list[Path] = []
    if git:
        # <root>\cmd\git.exe, <root>\bin\git.exe or <root>\mingw64\bin\git.exe.
        for parent in list(Path(git).parents)[1:3]:
            candidates.append(parent / "bin" / "bash.exe")
    for variable in ("ProgramFiles", "ProgramW6432", "ProgramFiles(x86)"):
        root = env.get(variable)
        if root:
            candidates.append(Path(root) / "Git" / "bin" / "bash.exe")
    local = env.get("LOCALAPPDATA")
    if local:
        candidates.append(Path(local) / "Programs" / "Git" / "bin" / "bash.exe")
    return candidates


@functools.cache
def find_git_bash() -> str | None:
    for candidate in git_bash_candidates(shutil.which("git"), os.environ):
        if candidate.is_file():
            return str(candidate)
    return None


def host_shell() -> Shell:
    if sys.platform != "win32":
        return Shell("bash", "bash")
    bash = find_git_bash()
    return Shell("bash", bash) if bash else POWERSHELL


def host_platform() -> str:
    """This machine's operating system, in the words a person would use."""

    name = platform.system()
    return "macOS" if name == "Darwin" else name or "Linux"


__all__ = [
    "POWERSHELL",
    "Shell",
    "find_git_bash",
    "git_bash_candidates",
    "host_platform",
    "host_shell",
]
