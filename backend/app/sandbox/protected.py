"""Paths in a workspace the agent may not write, or must ask about first.

The jail keeps the agent inside the workspace; this is about what is inside it.
``.git/hooks/pre-commit`` runs at the next commit even in a workspace where commands
are off, and what the agent reads goes into the prompt, the stored history and, on a
cloud model, off this machine. These rules hold in every permission mode.

Paths are judged after the jail has resolved them, so a link, a different case or a
Windows short name cannot spell its way around a rule.
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path, PurePosixPath

from ..config import config as default_config
from .jail import _real

#: Version control internals. Hooks and config in here run code.
_VCS_DIRS = frozenset({".git", ".hg", ".svn"})

_SECRET_NAMES = frozenset(
    {
        ".dockercfg",
        ".env",
        ".envrc",
        ".git-credentials",
        ".htpasswd",
        ".netrc",
        ".npmrc",
        ".pgpass",
        ".pypirc",
        "credentials.json",
        "id_dsa",
        "id_ecdsa",
        "id_ed25519",
        "id_rsa",
        "secrets.json",
        "secrets.toml",
        "secrets.yaml",
        "secrets.yml",
        "terraform.tfvars",
    }
)
_SECRET_SUFFIXES = (".env", ".jks", ".key", ".keystore", ".p12", ".pem", ".pfx", ".ppk")
_SECRET_DIRS = frozenset({".aws", ".azure", ".gnupg", ".kube", ".ssh"})
#: Templates for a ``.env`` file, written to be read and committed.
_ENV_TEMPLATES = frozenset(
    {".env.defaults", ".env.dist", ".env.example", ".env.sample", ".env.template"}
)

_LOCKFILES = frozenset(
    {
        "bun.lock",
        "bun.lockb",
        "cargo.lock",
        "composer.lock",
        "gemfile.lock",
        "go.sum",
        "npm-shrinkwrap.json",
        "package-lock.json",
        "pdm.lock",
        "pipfile.lock",
        "pnpm-lock.yaml",
        "poetry.lock",
        "uv.lock",
        "yarn.lock",
    }
)
#: Settings a tool acts on by itself: hooks, tasks run when a folder opens.
_RUNS_CODE_DIRS = frozenset({".claude", ".codechat", ".husky", ".idea", ".vscode"})
_RUNS_CODE_FILES = frozenset({".pre-commit-config.yaml"})
#: What every later run of the agent is told to do.
_RULES_FILES = frozenset({"agents.md", "claude.md", "code_chat.md"})


@dataclass(frozen=True)
class PathRule:
    #: True: never written. False: written only after the user has been asked.
    refuse: bool
    #: Finishes the sentence "write <path>: ...".
    reason: str


def _data_dir() -> Path:
    return default_config.data_dir


def _parts(path: str | PurePosixPath) -> list[str]:
    """Lower-case path parts, as Windows sees them: no trailing dots or spaces."""

    text = str(path).replace("\\", "/")
    return [part.rstrip(" .").lower() for part in text.split("/") if part]


def is_secret_path(path: str | PurePosixPath) -> bool:
    """Whether a workspace path looks like a file holding credentials."""

    parts = _parts(path)
    if not parts:
        return False
    name = parts[-1]
    if name in _ENV_TEMPLATES:
        return False
    return (
        name in _SECRET_NAMES
        or name.startswith(".env.")
        or name.endswith(_SECRET_SUFFIXES)
        or bool(_SECRET_DIRS.intersection(parts[:-1]))
    )


def _relative(path: Path, root: Path) -> str:
    try:
        return _real(path).relative_to(_real(root)).as_posix()
    except ValueError:
        return path.as_posix()


def read_refusal_reason(path: Path, root: Path) -> str | None:
    """Why reading this needs the user's word first, or None when it does not."""

    return "it may hold secrets" if is_secret_path(_relative(path, root)) else None


def ask_before_write(path: str | PurePosixPath) -> str | None:
    """Why writing a file of this name needs the user's word first, or None."""

    parts = _parts(path)
    if not parts:
        return None
    if is_secret_path("/".join(parts)):
        return "it may hold secrets"
    name = parts[-1]
    if name in _LOCKFILES:
        return "a lockfile, normally written by its package manager"
    if name in _RUNS_CODE_FILES or _RUNS_CODE_DIRS.intersection(parts[:-1]):
        return "settings that can run commands"
    if name in _RULES_FILES:
        return "instructions every later agent run will follow"
    return None


def write_rule(path: Path, root: Path) -> PathRule | None:
    """What stands in the way of writing ``path``, or None when nothing does."""

    parts = _parts(_relative(path, root))
    if _VCS_DIRS.intersection(parts):
        return PathRule(
            True,
            "version control's own files, whose hooks run code at the next commit. "
            "Use the git tool",
        )
    data = _real(_data_dir())
    real_root = _real(root)
    # A workspace inside the data folder stays writable: the default one can be.
    if data.is_relative_to(real_root) and _real(path).is_relative_to(data):
        return PathRule(True, "Flow's own data, which it keeps for itself")
    reason = ask_before_write("/".join(parts))
    return PathRule(False, reason) if reason else None


__all__ = [
    "PathRule",
    "ask_before_write",
    "is_secret_path",
    "read_refusal_reason",
    "write_rule",
]
