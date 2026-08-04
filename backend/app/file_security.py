"""Best-effort private permissions for local runtime state.

Windows protects the per-user application data directory with its ACL. On
POSIX systems, explicitly narrow newly used directories/files so a permissive
umask cannot expose conversations, audit data, or credential references.
"""

from __future__ import annotations

import os
from pathlib import Path


def ensure_private_directory(path: str | Path) -> Path:
    target = Path(path)
    target.mkdir(parents=True, exist_ok=True)
    if os.name == "posix":
        try:
            target.chmod(0o700)
        except OSError:
            pass
    return target


def ensure_private_file(path: str | Path) -> Path:
    target = Path(path)
    if os.name == "posix" and target.exists():
        try:
            target.chmod(0o600)
        except OSError:
            pass
    return target


__all__ = ["ensure_private_directory", "ensure_private_file"]
