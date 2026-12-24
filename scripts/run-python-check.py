"""Run local quality tools through the checkout's reproducible environment."""

from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
PYTHON = (
    ROOT
    / "backend"
    / ".venv"
    / ("Scripts/python.exe" if os.name == "nt" else "bin/python")
)
TARGETS = [
    "backend/app",
    "backend/evals",
    "backend/scripts",
    "backend/tests",
    "backend/live_tests",
    "scripts",
]
TASKS = {
    "ruff": ["-m", "ruff", "check", *TARGETS],
    "ruff-format": ["-m", "ruff", "format", "--check", *TARGETS],
    "mypy": ["-m", "mypy", "--config-file", "backend/pyproject.toml", "backend/app"],
    "secrets": ["backend/scripts/check-secrets.py"],
}

if __name__ == "__main__":
    if len(sys.argv) != 2 or sys.argv[1] not in TASKS:
        raise SystemExit("Expected ruff, ruff-format, mypy or secrets")
    if not PYTHON.is_file():
        raise SystemExit("Run scripts/setup.ps1 or scripts/setup.sh first")
    raise SystemExit(subprocess.call([str(PYTHON), *TASKS[sys.argv[1]]], cwd=ROOT))
