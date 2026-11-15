"""Audit the reviewed Python locks without adding scanner packages to the app."""

from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
AUDIT = ROOT / ".test-runtime" / "security-audit"

#: Reviewed exceptions, each listed by ID so a new advisory still fails the
#: audit, with why it cannot reach Flow written here beside it. None at present:
#: the 42 Pillow 12.3.0 advisories once listed (AUDIT B-114, B-145, B-204) are
#: fixed by Pillow 13.0.0, which FastEmbed 0.9.1 allows (2026-11-14).
ACCEPTED: list[str] = []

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
    ignored = [arg for vuln in ACCEPTED for arg in ("--ignore-vuln", vuln)]
    subprocess.run(
        [str(python), "-m", "pip_audit", "--skip-editable", "-r", lock, *ignored],
        cwd=ROOT / "backend",
        check=True,
    )
