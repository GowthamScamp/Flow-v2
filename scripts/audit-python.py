"""Audit the reviewed Python locks without adding scanner packages to the app."""

from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
AUDIT = ROOT / ".test-runtime" / "security-audit"

if __name__ == "__main__":
    python = AUDIT / ("Scripts/python.exe" if os.name == "nt" else "bin/python")
    if not python.is_file():
        subprocess.run([sys.executable, "-m", "venv", str(AUDIT)], check=True)
    subprocess.run(
        [str(python), "-m", "pip", "install", "pip-audit==2.10.1"], check=True
    )
    lock = (
        "requirements-ubuntu.txt"
        if sys.platform == "linux"
        else "requirements-dev.lock"
    )
    subprocess.run(
        [str(python), "-m", "pip_audit", "--skip-editable", "-r", lock],
        cwd=ROOT / "backend",
        check=True,
    )
