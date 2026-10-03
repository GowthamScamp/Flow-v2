"""Reject whitespace defects and CRLF in tracked files before a commit."""

from __future__ import annotations

import subprocess
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent

if __name__ == "__main__":
    subprocess.run(["git", "diff", "--check"], cwd=ROOT, check=True)
    subprocess.run(["git", "diff", "--cached", "--check"], cwd=ROOT, check=True)
    endings = subprocess.check_output(
        ["git", "ls-files", "--eol"], cwd=ROOT, encoding="utf-8"
    )
    invalid = [
        line for line in endings.splitlines() if "i/crlf" in line or "w/crlf" in line
    ]
    if invalid:
        raise SystemExit("CRLF in tracked files:\n" + "\n".join(invalid))
