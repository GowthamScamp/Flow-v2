"""Refresh the reviewed o200k asset; runtime token counting never downloads."""

from __future__ import annotations

import hashlib
import urllib.request
from pathlib import Path

ENCODING_URL = (
    "https://openaipublic.blob.core.windows.net/encodings/o200k_base.tiktoken"
)
ENCODING_SHA256 = "446a9538cb6c348e3516120d7c08b09f57c36495e2acfffe59a5bf8b0cfb1a2d"
LICENSE_URL = "https://raw.githubusercontent.com/openai/tiktoken/0.14.0/LICENSE"


def download(url: str, limit: int) -> bytes:
    with urllib.request.urlopen(url, timeout=30) as response:
        payload = response.read(limit + 1)
    if len(payload) > limit:
        raise ValueError("asset exceeded the reviewed size bound")
    return payload


def main() -> None:
    destination = Path(__file__).resolve().parents[1] / "app/assets/tokenizer"
    encoding = download(ENCODING_URL, 4 * 1024 * 1024)
    if hashlib.sha256(encoding).hexdigest() != ENCODING_SHA256:
        raise ValueError("tokenizer checksum mismatch; no files written")
    license_text = download(LICENSE_URL, 16 * 1024)
    destination.mkdir(parents=True, exist_ok=True)
    (destination / "o200k_base.tiktoken").write_bytes(encoding)
    (destination / "LICENSE.tiktoken").write_bytes(license_text)
    print(f"Vendored {len(encoding)} bytes; SHA-256 {ENCODING_SHA256}")


if __name__ == "__main__":
    main()
