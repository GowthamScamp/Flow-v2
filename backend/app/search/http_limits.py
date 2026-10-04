"""Bounded HTTP response helpers shared by real search providers.

Search endpoints are configuration-controlled network services, so their response
body is not trusted merely because a request succeeded.  Production HTTPX clients
take the streaming path below: content-length is checked before reading and the
decompressed byte count is enforced while data arrives.  The small non-streaming
fallback keeps injected test transports usable without weakening production.

Callers send ``Accept-Encoding: identity`` (:data:`IDENTITY_ENCODING`).
``aiter_bytes`` yields decoded data, so HTTPX would otherwise run the gzip/br
decoder across a full transport chunk before any accounting here could see it —
a small compressed chunk can expand to gigabytes inside that decoder. Declining
content-codings removes the amplification; the running total stays as defence in
depth for a server that ignores the request header.
"""

from __future__ import annotations

import json
import logging
from dataclasses import dataclass
from typing import Any

_READ_CHUNK_BYTES = 64 * 1024

#: Header pair that disables transparent decompression on a search request.
IDENTITY_ENCODING = {"Accept-Encoding": "identity"}


class SearchResponseTooLarge(RuntimeError):
    """A search service exceeded the configured response-body ceiling."""


@dataclass(frozen=True)
class BoundedResponse:
    status_code: int
    body: bytes

    @property
    def text(self) -> str:
        return self.body.decode("utf-8", errors="replace")

    def json(self) -> Any:
        return json.loads(self.body)


async def request_bounded(
    client: Any,
    method: str,
    url: str,
    *,
    max_bytes: int,
    **kwargs: Any,
) -> BoundedResponse:
    """Perform one request and return no more than ``max_bytes`` of body data."""

    # Applied here rather than at each provider so a new search backend cannot
    # reintroduce decoder amplification by forgetting the header.
    kwargs["headers"] = {**IDENTITY_ENCODING, **(kwargs.get("headers") or {})}

    stream = getattr(client, "stream", None)
    if callable(stream):
        async with stream(method, url, **kwargs) as response:
            return BoundedResponse(
                status_code=int(response.status_code),
                body=await _read_stream(response, max_bytes=max_bytes),
            )

    # Tests and explicit adapters may inject a minimal get/post-only transport.
    # Real ``httpx.AsyncClient`` always uses the streaming branch above.
    request = getattr(client, method.lower())
    response = await request(url, **kwargs)
    content = getattr(response, "content", None)
    if content is None:
        try:
            content = json.dumps(response.json(), ensure_ascii=False).encode("utf-8")
        except Exception:
            content = str(getattr(response, "text", "")).encode("utf-8")
    body = bytes(content)
    if len(body) > max_bytes:
        raise SearchResponseTooLarge
    return BoundedResponse(status_code=int(response.status_code), body=body)


async def _read_stream(response: Any, *, max_bytes: int) -> bytes:
    # Only trust Content-Length when it describes the bytes about to be read.
    # Under a content-coding it measures the compressed body and cannot be
    # compared against a decoded budget, so the running total does the work.
    encoding = (response.headers.get("content-encoding") or "").strip().lower()
    declared = response.headers.get("content-length")
    if declared and (not encoding or encoding == "identity"):
        try:
            if int(declared) > max_bytes:
                raise SearchResponseTooLarge
        except ValueError:
            logging.getLogger(__name__).debug(
                "Handled failure in _read_stream", exc_info=True
            )

    chunks: list[bytes] = []
    size = 0
    # Bound each decoded chunk so a server that ignores `identity` cannot hand
    # back one expanded block larger than the ceiling before the total is checked.
    async for chunk in response.aiter_bytes(chunk_size=_READ_CHUNK_BYTES):
        size += len(chunk)
        if size > max_bytes:
            raise SearchResponseTooLarge
        chunks.append(chunk)
    return b"".join(chunks)


__all__ = [
    "IDENTITY_ENCODING",
    "BoundedResponse",
    "SearchResponseTooLarge",
    "request_bounded",
]
