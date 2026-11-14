"""Audit the reviewed Python locks without adding scanner packages to the app."""

from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
AUDIT = ROOT / ".test-runtime" / "security-audit"

#: Reviewed exceptions (AUDIT B-114), each listed by ID so a new advisory still
#: fails the audit. Pillow 12.3.0: every one is fixed only in 13.0, which
#: fastembed (0.8 and 0.9 alike) does not allow. No user's image reaches Pillow:
#: no Flow module imports it, fastembed's image models are unused, and the PDF
#: export escapes all text, so no `<img>` reaches reportlab. The two added on
#: 2026-10-31 (PYSEC-2026-4327, raw P;2L/P;4L decoding; PYSEC-2026-4332, JPEG
#: draft scaling) are image decoders too (B-145). The three added on 2026-11-14
#: (PYSEC-2026-4363 and CVE-2026-128067, the libtiff TIFF encoder;
#: CVE-2026-128066, TIFF and EXIF directory parsing) need Pillow to save or open
#: a TIFF: attachments accept only PNG, JPEG, GIF and WebP by signature and send
#: them to the model undecoded, and PDFs are read for their text alone. Drop
#: these when fastembed allows Pillow 13.
ACCEPTED = [
    "CVE-2026-112390",
    "CVE-2026-112391",
    "CVE-2026-112392",
    "CVE-2026-112393",
    "CVE-2026-112395",
    "CVE-2026-112396",
    "CVE-2026-112397",
    "CVE-2026-112398",
    "CVE-2026-112399",
    "CVE-2026-112400",
    "CVE-2026-112401",
    "CVE-2026-112402",
    "CVE-2026-112404",
    "CVE-2026-112405",
    "CVE-2026-112406",
    "CVE-2026-112891",
    "CVE-2026-112892",
    "CVE-2026-112893",
    "CVE-2026-112894",
    "CVE-2026-112895",
    "CVE-2026-112896",
    "CVE-2026-112897",
    "CVE-2026-112899",
    "CVE-2026-112900",
    "CVE-2026-112901",
    "CVE-2026-114501",
    "CVE-2026-96636",
    "CVE-2026-96637",
    "CVE-2026-96638",
    "CVE-2026-96639",
    "CVE-2026-96640",
    "CVE-2026-96641",
    "CVE-2026-96642",
    "CVE-2026-96643",
    "CVE-2026-96644",
    "CVE-2026-96778",
    "GHSA-78g4-xqwv-q3g8",
    "PYSEC-2026-4327",
    "PYSEC-2026-4332",
    "PYSEC-2026-4363",
    "CVE-2026-128066",
    "CVE-2026-128067",
]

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
