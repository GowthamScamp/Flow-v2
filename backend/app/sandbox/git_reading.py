"""Looking at a repository without running what it names.

A repository's own settings (``.git/config``) can name programs that Git runs just to
answer a question: a ``clean`` filter on ``git status`` and ``git diff``, a signature
checker on ``git log``, a hook when ``git diff`` tidies the index, a connection program
when ``git show`` finds something missing. Those settings do not come with a clone, but
they do come with a folder that was unzipped or shared, and Flow looks at a folder as
soon as it is opened. So whatever only reads gets this environment, in which the
repository names nothing to run. The user's own settings (global and system) are their
choice and stay.

It also reaches no network: what a partial clone left on the server is reported as
missing, not fetched.

A commit is another matter: it is approved first, and needs the filters to be right.
"""

from __future__ import annotations

import subprocess
from collections.abc import Mapping
from pathlib import Path

#: Also for a submodule, which Git would look into with that one's own settings.
IGNORE_SUBMODULE_CONTENT = "--ignore-submodules=dirty"

_ALWAYS = {
    "core.fsmonitor": "false",
    "log.showSignature": "false",
    # The project's own format can ask for a signature's state, which checks it.
    "format.pretty": "medium",
    # Writing the index back runs a hook, and ``git diff`` does that to save time.
    "core.hooksPath": "/dev/null",
    # "diff" would start Git again inside a submodule, under that one's settings.
    "diff.submodule": "short",
}
#: Something missing from a partial clone is fetched with the program, or over the
#: transport, that the repository names. The second is for a Git before 2.45.
_STAY_HERE = {"GIT_NO_LAZY_FETCH": "1", "GIT_ALLOW_PROTOCOL": "none"}
_FILTER_COMMANDS = ("clean", "smudge", "process")
#: Whose settings are the user's own. Everything else came with the folder.
_USERS_SCOPES = frozenset({"system", "global", "command"})
#: Git LFS sets itself up like this, sometimes in the repository.
_LFS = frozenset(
    {"git-lfs clean -- %f", "git-lfs smudge -- %f", "git-lfs filter-process"}
)


def _configured_filters(
    git: str, root: Path, env: Mapping[str, str]
) -> list[tuple[str, str, str]]:
    """``(scope, key, command)`` of every filter in force; asking runs nothing."""

    ask = [
        git,
        "-C",
        str(root),
        "config",
        "--includes",
        "-z",
        "--get-regexp",
        r"^filter\.",
    ]
    for scoped in (True, False):  # ``--show-scope`` needs Git 2.26
        command = [*ask[:5], "--show-scope", *ask[5:]] if scoped else ask
        done = subprocess.run(
            command,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="surrogateescape",
            timeout=10,
            env=dict(env),
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
            check=False,
        )
        if done.returncode in (0, 1):  # 1: there are none
            break
    fields = done.stdout.split("\0")[:-1]
    if not scoped:
        fields = [part for field in fields for part in ("unknown", field)]
    found = []
    for scope, entry in zip(fields[::2], fields[1::2], strict=False):
        key, _, value = entry.partition("\n")
        found.append((scope, key, value))
    return found


def reading_environment(git: str, root: Path, env: Mapping[str, str]) -> dict[str, str]:
    """``env`` with the settings under which Git only reads.

    Raises ``OSError`` or ``subprocess.SubprocessError`` when Git cannot be asked.
    """

    settings = dict(_ALWAYS)
    for scope, key, value in _configured_filters(git, root, env):
        name, _, setting = key.rpartition(".")
        if scope in _USERS_SCOPES or value in _LFS:
            continue
        if setting in _FILTER_COMMANDS:
            settings[key] = ""
            settings[f"{name}.required"] = "false"
    first = int(env.get("GIT_CONFIG_COUNT") or 0)
    result = {**env, **_STAY_HERE, "GIT_CONFIG_COUNT": str(first + len(settings))}
    # By environment, not ``-c``: a filter's name may hold "=", and ``-c`` would then
    # set something else.
    for number, (key, value) in enumerate(settings.items(), start=first):
        result[f"GIT_CONFIG_KEY_{number}"] = key
        result[f"GIT_CONFIG_VALUE_{number}"] = value
    return result


__all__ = ["IGNORE_SUBMODULE_CONTENT", "reading_environment"]
