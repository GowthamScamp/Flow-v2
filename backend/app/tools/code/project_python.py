"""The Python a project's tests and checks run with.

``python`` on PATH is whatever was installed first. A project with an environment
of its own keeps its packages there, so run with that ``python`` its tests failed
on their imports, and the agent set out to fix what was not broken.
"""

from __future__ import annotations

import os
import re
from pathlib import Path

_ENVIRONMENTS = (".venv", "venv")
_PYTEST = re.compile(r"^(?:python(?:\.exe)?\s+-m\s+)?pytest(?=\s|$)", re.IGNORECASE)
_PYTHON = re.compile(r"^python(?:\.exe)?(?=\s)", re.IGNORECASE)


def project_python(folder: Path, workspace: Path, module: str | None = None) -> str:
    """How to start Python in ``folder``: its own environment's, else ``python``.

    The environment must really lie in the workspace, not behind a link to
    somewhere else. A Linux environment's ``python`` is itself a link to the
    system's, which is how every one is made, so that last step is not followed.

    With ``module``, only an environment that has it counts: a ruff installed for
    the user keeps working beside a project that has none.
    """

    windows = os.name == "nt"
    root = os.path.realpath(workspace)
    for name in _ENVIRONMENTS:
        environment = folder / name
        programs = "Scripts" if windows else "bin"
        program = "python.exe" if windows else "python"
        real = os.path.realpath(environment / programs)
        try:
            inside = os.path.commonpath((root, real)) == root
        except ValueError:  # another drive
            inside = False
        if (
            inside
            and (environment / "pyvenv.cfg").is_file()
            and (environment / programs / program).is_file()
            and (module is None or _has(environment, module, windows))
        ):
            return f"{name}/{programs}/{program}"
    return "python"


def _has(environment: Path, module: str, windows: bool) -> bool:
    pattern = "Lib/site-packages" if windows else "lib/python*/site-packages"
    return any((found / module).is_dir() for found in environment.glob(pattern))


def with_project_python(command: str, workspace: Path) -> str:
    """A plain test command, started with the project's own Python."""

    found = _PYTEST.match(command)
    if found is not None:
        python = project_python(workspace, workspace, "pytest")
        if python == "python":
            return command
        return f"{python} -m pytest{command[found.end() :]}"
    found = _PYTHON.match(command)
    if found is None:
        return command
    return project_python(workspace, workspace) + command[found.end() :]


__all__ = ["project_python", "with_project_python"]
