"""What every connector shares: its errors, its arguments, and short plain text.

A connector's failures are ``ConnectorError``s whose text is what the model and
the user read: it says what happened and what to do, and never holds a token or
a message's text.
"""

from __future__ import annotations

import re
from collections.abc import Iterable, Mapping, Sequence
from datetime import UTC, datetime, timedelta, tzinfo
from email.utils import getaddresses
from typing import Any
from urllib.parse import quote

#: The zone times are shown in: None is the computer's own. Tests set UTC.
LOCAL_TIMEZONE: tzinfo | None = None

#: A list a tool returns is cut to about this many characters.
LIST_CHARS = 8_000
#: A message body a tool returns is cut to this many characters.
BODY_CHARS = 12_000

_SPACES = re.compile(r"\s+")
_FRACTION = re.compile(r"(\.\d{6})\d+")
_BAD_ID = re.compile(r"[\s\x00-\x1f\x7f/\\?#%]")


class ConnectorError(Exception):
    """A failure the model and the user can act on; its text says how."""


class NeedsSetup(ConnectorError):
    """Flow has no app id for this provider yet."""


class NotSignedIn(ConnectorError):
    """No sign-in is kept, or the kept one no longer works."""


class SignInFailed(ConnectorError):
    """Signing in did not finish: refused, closed, or timed out."""

    def __init__(self, message: str, *, status: int | None = None) -> None:
        super().__init__(message)
        self.status = status


class ApiError(ConnectorError):
    """The service refused, failed, throttled, or could not be reached.

    ``status`` is the HTTP status the service answered, when it answered.
    """

    def __init__(self, message: str, *, status: int | None = None) -> None:
        super().__init__(message)
        self.status = status


class BadArguments(ConnectorError):
    """A tool's arguments are missing or of the wrong kind."""


# ---- arguments ----------------------------------------------------------------


def text_arg(
    args: Mapping[str, Any],
    name: str,
    *,
    required: bool = True,
    max_chars: int = 2_000,
    strip: bool = True,
) -> str:
    """A text argument, checked. An absent optional one is ""."""

    value = args.get(name)
    if isinstance(value, int | float) and not isinstance(value, bool):
        value = str(value)
    if value is None or (isinstance(value, str) and not value.strip()):
        if required:
            raise BadArguments(f"{name} is required.")
        return ""
    if not isinstance(value, str):
        raise BadArguments(f"{name} must be text.")
    if strip:
        value = value.strip()
    if len(value) > max_chars:
        raise BadArguments(f"{name} is longer than {max_chars:,} characters.")
    return value


def int_arg(
    args: Mapping[str, Any], name: str, *, default: int, low: int, high: int
) -> int:
    """A whole-number argument, kept between ``low`` and ``high``."""

    value = args.get(name)
    if value is None or value == "":
        return default
    if isinstance(value, bool):
        raise BadArguments(f"{name} must be a number.")
    if isinstance(value, str):
        try:
            value = int(value.strip())
        except ValueError:
            raise BadArguments(f"{name} must be a number.") from None
    if isinstance(value, float) and value.is_integer():
        value = int(value)
    if not isinstance(value, int):
        raise BadArguments(f"{name} must be a whole number.")
    return max(low, min(high, value))


def id_arg(args: Mapping[str, Any], name: str = "id") -> str:
    """An item's id as a service gave it: one token, no path characters."""

    value = text_arg(args, name, max_chars=1_024)
    if _BAD_ID.search(value) or not value.strip("."):
        raise BadArguments(f"{name} is not an id this connector gave.")
    return value


def path_part(value: str) -> str:
    """An id made safe to put in a URL's path."""

    return quote(value, safe=":@=+")


def addresses_arg(args: Mapping[str, Any], name: str = "to") -> list[str]:
    """Mail addresses, from "a@x.com, Ana <ana@y.com>" or a list of them."""

    raw = args.get(name)
    if isinstance(raw, list) and all(isinstance(item, str) for item in raw):
        raw = ", ".join(raw)
    text = text_arg({name: raw}, name, max_chars=4_000)
    found = [address.strip() for _, address in getaddresses([text.replace(";", ",")])]
    found = [address for address in found if address]
    if not found:
        raise BadArguments(f"{name} needs at least one mail address.")
    if len(found) > 25:
        raise BadArguments(f"{name} has more than 25 addresses.")
    for address in found:
        local, at, domain = address.rpartition("@")
        if not at or not local or "." not in domain or _SPACES.search(address):
            raise BadArguments(f"{address[:80]} is not a mail address.")
    return found


# ---- text ---------------------------------------------------------------------


def clip(text: str, limit: int) -> str:
    """``text`` cut to ``limit`` characters, marked when it was cut."""

    if len(text) <= limit:
        return text
    return text[: max(0, limit - 1)].rstrip() + "…"


def one_line(value: object, limit: int = 200) -> str:
    """A value as one short line of text."""

    if not isinstance(value, str):
        return ""
    return clip(_SPACES.sub(" ", value).strip(), limit)


def join_bounded(blocks: Sequence[str], limit: int = LIST_CHARS) -> str:
    """Blocks one after another, stopping before ``limit`` characters with a
    note of how many were left out."""

    kept: list[str] = []
    size = 0
    for index, block in enumerate(blocks):
        if kept and size + len(block) > limit:
            left = len(blocks) - index
            kept.append(f"… {left} more not shown.")
            break
        kept.append(clip(block, limit))
        size += len(block) + 1
    return "\n".join(kept)


def get(value: object, *path: str) -> Any:
    """``value[path[0]][path[1]]…``, or None where any step is missing."""

    for key in path:
        if not isinstance(value, dict):
            return None
        value = value.get(key)
    return value


def items(value: object, key: str = "value") -> list[dict[str, Any]]:
    """The objects in a reply's list, skipping anything that is not one."""

    found = get(value, key)
    return (
        [item for item in found if isinstance(item, dict)]
        if isinstance(found, list)
        else []
    )


# ---- times --------------------------------------------------------------------


def local_time(moment: datetime) -> datetime:
    """``moment`` in the user's zone; one without a zone is there already.

    By the clock of its own date, not today's: in December, a meeting in New
    York in July is four hours behind Greenwich, not five.
    """

    zone = LOCAL_TIMEZONE
    if zone is None:
        try:
            return moment.astimezone()
        except (OSError, OverflowError, ValueError):
            # Windows has no clock for a date before 1970 or after 3000.
            zone = datetime.now().astimezone().tzinfo
    if moment.tzinfo is None:
        return moment.replace(tzinfo=zone)
    return moment.astimezone(zone)


def parse_time(value: object, *, assume: tzinfo = UTC) -> datetime | None:
    """An ISO 8601 time from a service; one without a zone is in ``assume``."""

    if not isinstance(value, str) or not value.strip():
        return None
    try:
        moment = datetime.fromisoformat(_FRACTION.sub(r"\1", value.strip()))
    except ValueError:
        return None
    return moment if moment.tzinfo is not None else moment.replace(tzinfo=assume)


def when(value: datetime | None, *, with_time: bool = True) -> str:
    """A time as the user reads it, in their zone: "Sat 28 Nov 2026 14:03"."""

    if value is None:
        return "an unknown time"
    return local_time(value).strftime(
        "%a %d %b %Y %H:%M" if with_time else "%a %d %b %Y"
    )


def when_iso(value: object) -> str:
    return when(parse_time(value))


def when_epoch(seconds: object) -> str:
    try:
        moment = datetime.fromtimestamp(float(str(seconds)), UTC)
    except (TypeError, ValueError, OverflowError, OSError):
        return "an unknown time"
    return when(moment)


def moment_arg(args: Mapping[str, Any], name: str, *, end_of_day: bool) -> datetime:
    """A date or time the model gave, in the user's zone when it has none.

    A bare date is the start of that day, or for an end, the start of the next
    one, so "2026-11-30" to "2026-11-30" is the whole day.
    """

    text = text_arg(args, name, max_chars=64)
    try:
        moment = datetime.fromisoformat(_FRACTION.sub(r"\1", text))
    except ValueError:
        raise BadArguments(
            f"{name} must be an ISO 8601 date or time, like 2026-11-30 or "
            "2026-11-30T09:00."
        ) from None
    if end_of_day and len(text) <= 10:
        # Before its zone is known: a day the clocks change on is not 24 hours.
        moment += timedelta(days=1)
    return moment if moment.tzinfo is not None else local_time(moment)


def utc_text(moment: datetime) -> str:
    return moment.astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")


def names(values: Iterable[str], limit: int = 5) -> str:
    """ "Ana, Ben and 3 others"."""

    found = [value for value in values if value]
    if len(found) <= limit:
        return ", ".join(found)
    return f"{', '.join(found[:limit])} and {len(found) - limit} others"


__all__ = [
    "BODY_CHARS",
    "LIST_CHARS",
    "LOCAL_TIMEZONE",
    "ApiError",
    "BadArguments",
    "ConnectorError",
    "NeedsSetup",
    "NotSignedIn",
    "SignInFailed",
    "addresses_arg",
    "clip",
    "get",
    "id_arg",
    "int_arg",
    "items",
    "join_bounded",
    "local_time",
    "moment_arg",
    "names",
    "one_line",
    "parse_time",
    "path_part",
    "text_arg",
    "utc_text",
    "when",
    "when_epoch",
    "when_iso",
]
