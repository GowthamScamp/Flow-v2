"""
Path jail: resolve a model-supplied path against the workspace root and refuse
anything that escapes it. This is the first line of the sandbox story — a
hallucinated ``../../etc/passwd`` or an absolute ``/etc/shadow`` from the model
must never reach the filesystem, whether or not the Docker sandbox is active.

We resolve symlinks too, so a link *inside* the workspace pointing *outside* it
can't be used to break out.
"""

from __future__ import annotations

import os
from pathlib import Path


class JailError(Exception):
    """Raised when a requested path resolves outside the workspace root."""


def resolve_in_jail(workspace_root: str | os.PathLike[str], requested: str) -> Path:
    """Return the absolute, real path for ``requested`` inside the workspace,
    or raise ``JailError`` if it would escape.

    An absolute ``requested`` is treated as workspace-relative (its leading slash
    is stripped) rather than honored as a host absolute path — the model only
    ever addresses the workspace.
    """
    root = Path(workspace_root).resolve()

    # Treat an absolute request as relative to the workspace, not the host FS.
    req = str(requested).replace("\\", "/").lstrip("/")
    candidate = (root / req)

    # Resolve without requiring existence (strict=False) so writes to new files
    # still get jailed. os.path.realpath collapses .. and follows symlinks.
    resolved = Path(os.path.realpath(candidate))
    resolved_root = Path(os.path.realpath(root))

    if resolved != resolved_root and resolved_root not in resolved.parents:
        raise JailError(
            f'Path "{requested}" resolves outside the workspace root and was refused.'
        )
    return resolved
