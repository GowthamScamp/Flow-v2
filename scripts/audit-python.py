"""Audit the reviewed Python locks without adding scanner packages to the app."""

from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
AUDIT = ROOT / ".test-runtime" / "security-audit"

#: Reviewed exceptions, each listed by ID so a new advisory still fails the
#: audit, with why it cannot reach Flow written here beside it.
ACCEPTED: list[str] = [
    # Pillow 13.0.0, no fixed release yet (AUDIT B-261, 2026-12-24): dividing by
    # -1 in ImageMath crashes the process. Neither Flow nor a package it ships
    # uses ImageMath.
    "CVE-2026-137940",
]

if __name__ == "__main__":
    python = AUDIT / ("Scripts/python.exe" if os.name == "nt" else "bin/python")
    if not python.is_file():
        subprocess.run([sys.executable, "-m", "venv", str(AUDIT)], check=True)
    subprocess.run(
        [str(python), "-m", "pip", "install", "pip-audit==2.10.1"], check=True
    )
    # What ships, by name: a lock that only refers to it (`-r requirements.lock`)
    # was scanned without it, and advisories in shipped packages went unseen
    # (AUDIT B-213, B-261). Every version is pinned, so nothing is resolved.
    locks = [
        "requirements.lock",
        "requirements-dev.lock",
        *(["requirements-ubuntu.txt"] if sys.platform == "linux" else []),
    ]
    subprocess.run(
        [
            str(python),
            "-m",
            "pip_audit",
            "--skip-editable",
            "--no-deps",
            "--disable-pip",
            *(arg for lock in locks for arg in ("-r", lock)),
            *(arg for known in ACCEPTED for arg in ("--ignore-vuln", known)),
        ],
        cwd=ROOT / "backend",
        check=True,
    )
