"""Bounded SSE data frames shared by HTTP streaming adapters."""

from __future__ import annotations

from collections.abc import AsyncIterator

import httpx

from .http_limits import iter_bounded_utf8_lines
from .http_utils import ProviderProtocolError


async def iter_stream_data(
    response: httpx.Response,
    *,
    max_line_bytes: int = 1_000_000,
    max_event_bytes: int = 2_000_000,
    max_total_bytes: int = 16_000_000,
    max_events: int = 100_000,
) -> AsyncIterator[str]:
    """Yield joined data lines; tolerate NDJSON from compatible endpoints."""
    data_lines: list[str] = []
    event_chars = 0
    event_count = 0

    def count_event() -> None:
        nonlocal event_count
        event_count += 1
        if event_count > max_events:
            raise ProviderProtocolError("provider stream exceeded the event limit")

    async for line in iter_bounded_utf8_lines(
        response,
        max_line_bytes=max_line_bytes,
        line_too_large_message="provider stream line exceeded the 1 MB limit",
        invalid_utf8_message="provider stream contained invalid UTF-8",
        max_total_bytes=max_total_bytes,
        total_too_large_message="provider stream exceeded the 16 MB limit",
    ):
        if not line:
            if data_lines:
                count_event()
                yield "\n".join(data_lines)
                data_lines = []
                event_chars = 0
            continue
        if line.startswith((":", "event:", "id:", "retry:")):
            continue
        if line.startswith("data:"):
            fragment = line[5:].lstrip()
            event_chars += len(fragment) + 1
            if event_chars > max_event_bytes:
                raise ProviderProtocolError(
                    "provider stream event exceeded the 2 MB limit"
                )
            data_lines.append(fragment)
        elif line.lstrip().startswith("{") or line.strip() == "[DONE]":
            if data_lines:
                count_event()
                yield "\n".join(data_lines)
                data_lines = []
                event_chars = 0
            count_event()
            yield line.strip()
    if data_lines:
        count_event()
        yield "\n".join(data_lines)
