"""Bounded JSON diagnostics with task-local correlation and credential redaction."""

from __future__ import annotations

import asyncio
import contextvars
import json
import logging
import re
import sys
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from datetime import UTC, datetime
from logging.handlers import RotatingFileHandler
from pathlib import Path

from .audit import redact_sensitive
from .file_security import ensure_private_directory, ensure_private_file
from .logging_security import RedactingFilter

_context: contextvars.ContextVar[dict[str, str | None] | None] = contextvars.ContextVar(
    "diagnostic_context", default=None
)
_record_fields = frozenset(logging.makeLogRecord({}).__dict__)

#: Libraries that log the full address of every request they make: a search holds
#: the user's own words, a remote server's address may hold a key. Only their
#: warnings are kept, whatever the level.
REQUEST_LOGGERS = ("httpx", "httpcore")
#: What follows the path in one of uvicorn's own lines (``GET /api/v1/sessions?q=…``).
#: The window searches Flow this way, so it holds what the user typed.
_ADDRESS_QUERY = re.compile(r"\?[^\s\"\\]*")


def without_queries(line: str) -> str:
    """A line of uvicorn's without what was asked for, only where."""

    return _ADDRESS_QUERY.sub("", line)


@contextmanager
def log_context(**fields: str | None) -> Iterator[None]:
    token = _context.set({**(_context.get() or {}), **fields})
    try:
        yield
    finally:
        _context.reset(token)


class JsonFormatter(logging.Formatter):
    def format(self, record: logging.LogRecord) -> str:
        RedactingFilter().filter(record)
        message = record.getMessage()
        if str(record.name).startswith("uvicorn"):
            message = without_queries(message)
        payload: dict[str, object] = {
            "timestamp": datetime.fromtimestamp(record.created, UTC).isoformat(),
            "level": record.levelname,
            "logger": record.name,
            "message": message,
            **(_context.get() or {}),
        }
        extra = {
            key: value
            for key, value in record.__dict__.items()
            if key not in _record_fields and key not in {"message", "asctime"}
        }
        for name in ("request_id", "run_id", "session_id"):
            if name in extra:
                payload[name] = extra.pop(name)
        if extra:
            payload["fields"] = extra
        if record.exc_text:
            payload["traceback"] = record.exc_text
        if record.stack_info:
            payload["stack"] = record.stack_info
        # Extras are attached after LogRecord creation, so redact at serialization
        # as well. Unsupported objects expose only their type, never their repr.
        return json.dumps(
            redact_sensitive(payload, limit=65_536),
            ensure_ascii=False,
            default=lambda value: type(value).__name__,
        )


class PrivateRotatingFileHandler(RotatingFileHandler):
    def emit(self, record: logging.LogRecord) -> None:
        super().emit(record)
        ensure_private_file(self.baseFilename)


def create_file_handler(
    data_dir: Path, *, max_bytes: int = 10 * 1024 * 1024, backups: int = 5
) -> RotatingFileHandler:
    directory = ensure_private_directory(data_dir / "logs")
    handler = PrivateRotatingFileHandler(
        directory / "backend.log",
        maxBytes=max_bytes,
        backupCount=backups,
        encoding="utf-8",
        delay=True,
    )
    handler.setFormatter(JsonFormatter())
    return handler


def configure_logging(data_dir: Path, level: str) -> Callable[[], None]:
    root = logging.getLogger()
    previous_level = root.level
    file_handler = create_file_handler(data_dir)
    console_handler = logging.StreamHandler(sys.stderr)
    console_handler.setFormatter(JsonFormatter())
    handlers = (file_handler, console_handler)
    root.setLevel(level.upper())
    for handler in handlers:
        root.addHandler(handler)
    routed = []
    for name in ("uvicorn", "uvicorn.error", "uvicorn.access"):
        logger = logging.getLogger(name)
        routed.append((logger, logger.handlers[:], logger.propagate, logger.level))
        logger.handlers = []
        logger.propagate = True
        logger.setLevel(level.upper())
    quieted = []
    for name in REQUEST_LOGGERS:
        logger = logging.getLogger(name)
        quieted.append((logger, logger.level))
        logger.setLevel(logging.WARNING)

    def close() -> None:
        for handler in handlers:
            root.removeHandler(handler)
            handler.close()
        root.setLevel(previous_level)
        for logger, previous_handlers, propagate, previous_logger_level in routed:
            logger.handlers = previous_handlers
            logger.propagate = propagate
            logger.setLevel(previous_logger_level)
        for logger, previous_logger_level in quieted:
            logger.setLevel(previous_logger_level)

    return close


def install_loop_exception_handler(
    loop: asyncio.AbstractEventLoop,
) -> Callable[[], None]:
    previous = loop.get_exception_handler()

    def handler(
        active_loop: asyncio.AbstractEventLoop, context: dict[str, object]
    ) -> None:
        exception = context.get("exception")
        message = str(context.get("message", ""))
        if (
            isinstance(exception, ConnectionResetError)
            and getattr(exception, "winerror", None) == 10054
            and message.startswith("Exception in callback ")
            and "_ProactorBasePipeTransport._call_connection_lost" in message
        ):
            logging.getLogger("flow.transport").debug("Client disconnected (10054)")
            return
        if previous is not None:
            previous(active_loop, context)
        else:
            active_loop.default_exception_handler(context)

    loop.set_exception_handler(handler)
    return lambda: loop.set_exception_handler(previous)
