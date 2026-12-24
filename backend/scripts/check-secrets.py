"""Fail CI when tracked source contains a high-confidence credential pattern."""

from __future__ import annotations

import re
import subprocess
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
PATTERNS = {
    "private key": re.compile(
        rb"-----BEGIN (?:RSA |EC |DSA |OPENSSH |ENCRYPTED )?PRIVATE KEY-----"
    ),
    "OpenRouter key": re.compile(rb"\bsk-or-v1-[A-Za-z0-9_-]{32,}\b"),
    "Tavily key": re.compile(rb"\btvly-[A-Za-z0-9_-]{24,}\b"),
    "AWS access key": re.compile(rb"\b(?:AKIA|ASIA)[A-Z0-9]{16}\b"),
    "GitHub token": re.compile(
        rb"\b(?:gh[oprsu]_[A-Za-z0-9]{36,}|github_pat_[A-Za-z0-9_]{60,})\b"
    ),
    "Anthropic key": re.compile(rb"\bsk-ant-[A-Za-z0-9_-]{32,}\b"),
    "OpenAI key": re.compile(rb"\bsk-(?:proj|svcacct)-[A-Za-z0-9_-]{32,}\b"),
    "Slack token": re.compile(rb"\bxox[abeprs]-[A-Za-z0-9-]{24,}\b"),
    "Google API key": re.compile(rb"\bAIza[A-Za-z0-9_-]{35}\b"),
}
MAX_FILE_BYTES = 5_000_000


def source_files() -> list[Path]:
    result = subprocess.run(
        ["git", "ls-files", "-z", "--cached", "--others", "--exclude-standard"],
        cwd=ROOT,
        check=True,
        capture_output=True,
    )
    return [ROOT / item.decode("utf-8") for item in result.stdout.split(b"\0") if item]


def main() -> int:
    findings: list[str] = []
    files = source_files()
    for path in files:
        try:
            if path.stat().st_size > MAX_FILE_BYTES:
                continue
            content = path.read_bytes()
        except OSError:
            continue
        if b"\0" in content:
            continue
        for label, pattern in PATTERNS.items():
            if pattern.search(content):
                findings.append(f"{path.relative_to(ROOT)}: possible {label}")
    if findings:
        print("Secret scan failed:")
        for finding in findings:
            print(f"- {finding}")
        return 1
    print(f"Secret scan passed ({len(files)} source files checked).")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
