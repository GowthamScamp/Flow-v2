"""Stable provider error types used by factories, services, and API handlers."""

from __future__ import annotations

import math
from typing import Literal

from ..audit import redact_sensitive

ProviderErrorKind = Literal[
    "rate_limited",
    "overloaded",
    "auth",
    "invalid_request",
    "context_length",
    "network",
    "timeout",
    "cancelled",
    "server",
]


class ProviderError(RuntimeError):
    code = "provider_error"
    default_kind: ProviderErrorKind = "server"

    def __init__(
        self,
        message: str,
        *,
        kind: ProviderErrorKind | None = None,
        code: str | None = None,
        retryable: bool = False,
        retry_after_s: float | None = None,
        retry_after: float | None = None,
        provider_message: str | None = None,
        status_code: int | None = None,
        error_type: str | None = None,
    ) -> None:
        if retry_after is not None and retry_after_s is not None:
            raise ValueError("Supply only one retry delay")
        delay = retry_after if retry_after is not None else retry_after_s
        if delay is not None and (not math.isfinite(delay) or delay < 0):
            raise ValueError("Retry delay must be finite and nonnegative")
        super().__init__(str(redact_sensitive(message, limit=2_000)))
        self.kind = kind or self.default_kind
        self.provider_message = (
            str(redact_sensitive(provider_message, limit=2_000))
            if provider_message is not None
            else None
        )
        #: The HTTP status and the typed cause the provider gave, if any.
        self.status_code = status_code
        self.error_type = error_type
        self.retryable = retryable
        self.retry_after = min(float(delay), 60.0) if delay is not None else None
        self.retry_after_s = self.retry_after
        if code is not None:
            self.code = code


class ProviderConfigurationError(ProviderError):
    code = "provider_configuration_error"
    default_kind: ProviderErrorKind = "invalid_request"


class ProviderConnectionError(ProviderError):
    code = "provider_connection_error"
    default_kind: ProviderErrorKind = "network"


__all__ = [
    "ProviderConfigurationError",
    "ProviderConnectionError",
    "ProviderError",
    "ProviderErrorKind",
]
