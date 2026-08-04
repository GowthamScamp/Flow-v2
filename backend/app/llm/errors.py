"""Stable provider error types used by factories, services, and API handlers."""

from __future__ import annotations


class ProviderError(RuntimeError):
    code = "provider_error"

    def __init__(
        self,
        message: str,
        *,
        code: str | None = None,
        retryable: bool = False,
        retry_after_s: float | None = None,
    ) -> None:
        super().__init__(message)
        self.retryable = retryable
        self.retry_after_s = (
            max(0.0, min(float(retry_after_s), 60.0))
            if retry_after_s is not None
            else None
        )
        if code is not None:
            self.code = code


class ProviderConfigurationError(ProviderError):
    code = "provider_configuration_error"


class ProviderConnectionError(ProviderError):
    code = "provider_connection_error"


__all__ = ["ProviderConfigurationError", "ProviderConnectionError", "ProviderError"]
