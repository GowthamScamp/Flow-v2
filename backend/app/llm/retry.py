"""Shared pre-output retries with bounded jitter, server hints and cancellation."""

from __future__ import annotations

import asyncio
import math
import random
from collections.abc import AsyncGenerator, Callable, Mapping
from dataclasses import dataclass
from datetime import UTC, datetime
from email.utils import parsedate_to_datetime

import httpx

from ..agent.events import ChatMessage
from ..audit import redact_sensitive
from ..logging_security import reported_failure
from .base import CompletionResult, StreamDone, StreamEvent, StreamRetry
from .errors import ProviderError, ProviderErrorKind

RETRY_STATUSES = frozenset({408, 425, 429, 500, 502, 503, 504, 529})
_TRANSIENT_LABELS = frozenset(
    {
        "rate_limit_exceeded",
        "rate_limited",
        "provider_overloaded",
        "overloaded",
        "provider_unavailable",
        "server",
        "server_error",
        "timeout",
        "temporarily_unavailable",
        "unmapped",
    }
)


def retryable_response(status: int | None, *labels: str | None) -> bool:
    # A known permanent HTTP response wins over misleading upstream metadata.
    if status is not None:
        return status in RETRY_STATUSES
    return any(label and label.lower().strip() in _TRANSIENT_LABELS for label in labels)


def failure_kind(status: int | None, *labels: str | None) -> ProviderErrorKind:
    normalized = {label.strip().lower() for label in labels if label}
    if (
        normalized
        & {"context_length_exceeded", "context_length", "context_window_exceeded"}
        or status == 413
    ):
        return "context_length"
    if status in {401, 403} or normalized & {"authentication", "invalid_api_key"}:
        return "auth"
    if status == 429 or normalized & {"rate_limit_exceeded", "rate_limited"}:
        return "rate_limited"
    if status in {408, 504} or "timeout" in normalized:
        return "timeout"
    if status in {425, 503, 529} or normalized & {"provider_overloaded", "overloaded"}:
        return "overloaded"
    if status is not None and 400 <= status < 500:
        return "invalid_request"
    return "server"


def retry_after_seconds(
    headers: Mapping[str, str], *, now: datetime | None = None
) -> float | None:
    """Honor seconds/HTTP dates and millisecond hints; bound every result to 60s."""
    normalized = {key.lower(): value for key, value in headers.items()}
    delays: list[float] = []
    for name, divisor in (("retry-after", 1.0), ("retry-after-ms", 1000.0)):
        raw = normalized.get(name, "").strip()
        if not raw:
            continue
        try:
            delay = float(raw) / divisor
        except ValueError:
            if name != "retry-after":
                continue
            try:
                date = parsedate_to_datetime(raw)
            except (TypeError, ValueError, OverflowError):
                continue
            if date.tzinfo is None:
                date = date.replace(tzinfo=UTC)
            delay = (date - (now or datetime.now(UTC))).total_seconds()
        if math.isfinite(delay):
            delays.append(min(60.0, max(0.0, delay)))
    return max(delays) if delays else None


@dataclass(frozen=True)
class RetryPolicy:
    max_retries: int = 1
    base_backoff: float = 0.5
    cap: float = 30.0

    def __post_init__(self) -> None:
        if not 0 <= self.max_retries <= 10:
            raise ValueError("Provider retry count must be between 0 and 10")
        if not math.isfinite(self.base_backoff) or self.base_backoff < 0:
            raise ValueError("Provider retry backoff must be finite and nonnegative")
        if not math.isfinite(self.cap) or not 0 <= self.cap <= 30:
            raise ValueError("Provider retry cap must be between 0 and 30 seconds")

    def delay(self, attempt: int, error: Exception) -> float:
        ceiling = min(self.cap, self.base_backoff * 2 ** min(max(0, attempt - 1), 10))
        jitter = random.uniform(0.0, ceiling)
        server_delay = error.retry_after if isinstance(error, ProviderError) else None
        return max(jitter, server_delay or 0.0)


def _retryable(error: Exception) -> bool:
    if isinstance(error, ProviderError):
        return error.retryable and error.kind not in {
            "auth",
            "invalid_request",
            "context_length",
            "cancelled",
        }
    return isinstance(
        error,
        (
            TimeoutError,
            httpx.TimeoutException,
            httpx.NetworkError,
            httpx.RemoteProtocolError,
        ),
    )


async def stream_with_retry(
    operation: Callable[[], AsyncGenerator[StreamEvent, None]],
    *,
    policy: RetryPolicy,
    format_error: Callable[[Exception], str],
) -> AsyncGenerator[StreamEvent, None]:
    """Never retry visible text/thinking or a completed tool round.

    Cancellation is a BaseException and propagates through HTTP close and sleep.
    Close a failed attempt before yielding its retry or starting the backoff.
    """
    attempt = 0
    while True:
        output_started = False
        try:
            stream = operation()
            try:
                async for event in stream:
                    if event.type in {"text_delta", "reasoning_delta"} and event.delta:
                        output_started = True
                    yield event
                    if event.type == "done":
                        return
            finally:
                with reported_failure("Close provider stream"):
                    await stream.aclose()
            return
        except Exception as error:
            message = str(redact_sensitive(format_error(error), limit=2_000))
            if (
                not output_started
                and attempt < policy.max_retries
                and _retryable(error)
            ):
                attempt += 1
                delay = policy.delay(attempt, error)
                yield StreamRetry(attempt, policy.max_retries, delay, message)
                await asyncio.sleep(delay)
                continue
            code = getattr(error, "code", None)
            yield StreamDone(
                CompletionResult(
                    message=ChatMessage(role="assistant"),
                    stop_reason="error",
                    error=message,
                    error_code=code
                    if isinstance(code, str)
                    else "provider_connection_error",
                    error_kind=error.kind
                    if isinstance(error, ProviderError)
                    else "timeout"
                    if isinstance(error, httpx.TimeoutException)
                    else "network"
                    if isinstance(
                        error, (httpx.NetworkError, httpx.RemoteProtocolError)
                    )
                    else "server",
                )
            )
            return
