"""Timezone-aware timestamps shared by persisted models."""

from datetime import UTC, datetime


def utc_now() -> datetime:
    return datetime.now(UTC)
