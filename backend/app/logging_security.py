"""Redact records before any backend or third-party handler can emit them."""

from __future__ import annotations

import logging
import threading
from collections.abc import Callable, Iterator
from contextlib import contextmanager

from .audit import redact_sensitive

_INSTALL_LOCK = threading.RLock()
_installed_factory: Callable[..., logging.LogRecord] | None = None
_formatter = logging.Formatter()


class RedactingFilter(logging.Filter):
    """Preserve diagnostic tracebacks while removing credentials from their text."""

    def filter(self, record: logging.LogRecord) -> bool:
        try:
            message = record.getMessage()
        except Exception:
            # Arguments that do not fit the format. The logging module reports
            # that and goes on; raised from here, while the record is being
            # made, it would break whatever was only trying to log.
            message = f"{record.msg} {record.args!r}"
        record.msg = redact_sensitive(message, limit=65_536)
        record.args = ()
        if record.exc_info:
            record.exc_text = str(
                redact_sensitive(
                    _formatter.formatException(record.exc_info), limit=65_536
                )
            )
            # A downstream formatter must not regenerate an unredacted traceback.
            record.exc_info = None
        elif record.exc_text:
            record.exc_text = str(redact_sensitive(record.exc_text, limit=65_536))
        if record.stack_info:
            record.stack_info = str(redact_sensitive(record.stack_info, limit=65_536))
        return True


def install_logging_redaction() -> None:
    """Wrap the current factory once; root-only filters miss descendant loggers.

    Record creation precedes every handler (including handlers installed later by
    Uvicorn), so changing logging configuration cannot remove this protection.
    Structured handlers can also attach RedactingFilter before serialization.
    """
    global _installed_factory
    with _INSTALL_LOCK:
        previous = logging.getLogRecordFactory()
        if previous is _installed_factory:
            return
        redaction = RedactingFilter()

        def factory(*args: object, **kwargs: object) -> logging.LogRecord:
            record = previous(*args, **kwargs)
            redaction.filter(record)
            return record

        _installed_factory = factory
        logging.setLogRecordFactory(factory)


@contextmanager
def reported_failure(
    operation: str,
    *,
    expected: tuple[type[Exception], ...] = (Exception,),
) -> Iterator[None]:
    """Report best-effort failures without replacing an existing primary error.

    Callers narrow expected failures when the operation has a concrete contract.
    Plugin/provider cleanup may raise arbitrary Exceptions; cancellation still
    propagates because it derives from BaseException.
    """
    try:
        yield
    except expected:
        logging.getLogger("flow.cleanup").warning(
            "Best-effort operation failed: %s", operation, exc_info=True
        )
