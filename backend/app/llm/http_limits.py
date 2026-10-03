"""Streaming response limits for model-provider HTTP adapters.

Provider endpoints are configuration-controlled but their responses are still
untrusted. These helpers enforce limits while bytes arrive, before joining or
decoding a body, and split streaming protocols without allowing a newline-free
frame to grow without bound.

Adapters must send ``Accept-Encoding: identity`` (see :data:`IDENTITY_ENCODING`).
``aiter_bytes`` yields *decoded* data, so HTTPX runs the gzip/br/zstd decoder
over a whole transport chunk before this module ever sees a byte. A small
compressed chunk can expand to gigabytes inside that decoder, which no
accounting here could bound. Refusing content-codings removes the amplification
entirely; the cumulative checks below then remain accurate and act as defence in
depth.
"""

from __future__ import annotations

from collections.abc import AsyncIterator
from typing import Any

from .http_utils import ProviderProtocolError

_READ_CHUNK_BYTES = 64 * 1024

#: Header pair that disables transparent decompression on a provider request.
IDENTITY_ENCODING = {"Accept-Encoding": "identity"}


def _declared_length(response: Any) -> int | None:
    """Return ``Content-Length`` only when it describes the bytes we will read.

    With a content-coding applied the header measures the *compressed* body,
    which cannot be compared against a decoded-byte budget. Adapters ask for
    ``identity``; if a provider ignores that, fall back to counting instead of
    trusting a length that means something else.
    """

    encoding = (response.headers.get("content-encoding") or "").strip().lower()
    if encoding and encoding != "identity":
        return None
    declared = response.headers.get("content-length")
    if not declared:
        return None
    try:
        return int(declared)
    except ValueError:
        return None


async def read_bounded_body(
    response: Any,
    *,
    max_bytes: int,
    too_large_message: str,
) -> bytes:
    """Read at most ``max_bytes`` of decoded response data from the socket."""

    limit = max(1, int(max_bytes))
    declared = _declared_length(response)
    if declared is not None and declared > limit:
        raise ProviderProtocolError(too_large_message)

    chunks: list[bytes] = []
    size = 0
    # Asking HTTPX for bounded decoded chunks prevents one large transport chunk
    # from being retained by this layer before the cumulative check runs.
    chunk_size = min(_READ_CHUNK_BYTES, limit + 1)
    async for chunk in response.aiter_bytes(chunk_size=chunk_size):
        size += len(chunk)
        if size > limit:
            raise ProviderProtocolError(too_large_message)
        chunks.append(chunk)
    return b"".join(chunks)


async def iter_bounded_utf8_lines(
    response: Any,
    *,
    max_line_bytes: int,
    line_too_large_message: str,
    invalid_utf8_message: str,
    max_total_bytes: int | None = None,
    total_too_large_message: str | None = None,
) -> AsyncIterator[str]:
    """Yield universal-newline UTF-8 lines with pre-allocation bounds.

    ``httpx.Response.aiter_lines`` checks can run only after HTTPX has assembled
    a complete line. Parsing bounded byte chunks here ensures an attacker cannot
    force an arbitrarily large unterminated SSE or NDJSON frame into memory.
    """

    line_limit = max(1, int(max_line_bytes))
    total_limit = int(max_total_bytes) if max_total_bytes is not None else None
    chunk_size = min(_READ_CHUNK_BYTES, line_limit + 1)
    line = bytearray()
    total = 0
    skip_leading_lf = False

    def append(part: bytes) -> None:
        if len(line) + len(part) > line_limit:
            raise ProviderProtocolError(line_too_large_message)
        line.extend(part)

    def decode() -> str:
        try:
            return bytes(line).decode("utf-8")
        except UnicodeDecodeError as exc:
            raise ProviderProtocolError(invalid_utf8_message) from exc

    # Do not pass a fixed ``chunk_size`` to ``aiter_bytes`` here. HTTPX's byte
    # chunker waits until that many decoded bytes have accumulated, which turns
    # a stream of tiny token events into one delayed 64 KB delivery. Reading raw
    # transport chunks is safe because provider requests explicitly require
    # identity encoding; a server that ignores that header is rejected as
    # invalid UTF-8 instead of being expanded by a content decoder.
    async def transport_chunks() -> AsyncIterator[bytes]:
        # Mock/in-memory responses may already be materialized by HTTPX before
        # the adapter enters the stream context. Real network responses are not.
        if getattr(response, "is_stream_consumed", False):
            content = getattr(response, "content", b"")
            if content:
                yield bytes(content)
            return
        async for raw_chunk in response.aiter_raw():
            yield raw_chunk

    async for transport_chunk in transport_chunks():
        # A custom transport can still hand us one unusually large allocation.
        # Slice it for line processing and accounting without delaying normal
        # network-sized chunks.
        for offset in range(0, len(transport_chunk), chunk_size):
            chunk = transport_chunk[offset : offset + chunk_size]
            total += len(chunk)
            if total_limit is not None and total > total_limit:
                raise ProviderProtocolError(
                    total_too_large_message
                    or "provider stream exceeded its cumulative limit"
                )

            start = 0
            if skip_leading_lf:
                if chunk.startswith(b"\n"):
                    start = 1
                skip_leading_lf = False

            while start < len(chunk):
                cr = chunk.find(b"\r", start)
                lf = chunk.find(b"\n", start)
                separators = [position for position in (cr, lf) if position >= 0]
                if not separators:
                    append(chunk[start:])
                    break

                end = min(separators)
                append(chunk[start:end])
                value = decode()
                line.clear()
                separator = chunk[end]
                start = end + 1
                if separator == 13:  # CR, optionally followed by LF.
                    if start < len(chunk) and chunk[start] == 10:
                        start += 1
                    elif start == len(chunk):
                        skip_leading_lf = True
                yield value

    if line:
        yield decode()


__all__ = ["IDENTITY_ENCODING", "iter_bounded_utf8_lines", "read_bounded_body"]
