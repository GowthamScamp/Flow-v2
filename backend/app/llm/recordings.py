"""Bounded, redacted provider-neutral fixtures with deterministic offline replay.

Only request structure and stream events are recorded. Prompts, transport headers
and credential references are never copied from the adapter. Live callers supply
resolved secrets for exact-value redaction as an additional safeguard.
"""

from __future__ import annotations

import asyncio
import copy
import json
import logging
import os
import tempfile
from collections.abc import AsyncIterator, Sequence
from pathlib import Path
from typing import Annotated, Literal, cast

from pydantic import BaseModel, ConfigDict, Field, JsonValue, model_validator

from ..agent.events import Role
from ..audit import redact_sensitive
from ..file_security import ensure_private_directory, ensure_private_file
from .base import CompletionRequest, LLMClient, StreamEvent
from .errors import ProviderError, ProviderErrorKind

MAX_FIXTURE_BYTES = 8 * 1024 * 1024
MAX_EVENTS = 20_000
Event = Annotated[StreamEvent, Field(discriminator="type")]


class ReplayInterruptedError(RuntimeError):
    """A development fixture ended before the recorded call was consumed."""


class FixtureModel(BaseModel):
    model_config = ConfigDict(extra="forbid")


class RequestShape(FixtureModel):
    roles: list[Role] = Field(max_length=512)
    tools: list[str] = Field(max_length=128)

    @classmethod
    def from_request(cls, request: CompletionRequest) -> RequestShape:
        return cls(
            roles=[message.role for message in request.messages],
            tools=sorted(str(tool.get("name", "")) for tool in request.tools),
        )


class RecordedFailure(FixtureModel):
    message: str
    kind: ProviderErrorKind | None = None
    provider_message: str | None = None
    code: str = "recorded_stream_exception"
    retryable: bool = False
    retry_after_s: float | None = None


class RecordedCall(FixtureModel):
    request: RequestShape
    events: list[Event] = Field(default_factory=list, max_length=MAX_EVENTS)
    outcome: Literal["completed", "interrupted", "raised"] = "interrupted"
    failure: RecordedFailure | None = None

    @model_validator(mode="after")
    def validate_failure(self) -> RecordedCall:
        if (self.outcome == "raised") != (self.failure is not None):
            raise ValueError("raised recordings require failure details")
        return self


class StreamRecording(FixtureModel):
    version: Literal[1] = 1
    provider: str = Field(min_length=1, max_length=100)
    model: str = Field(default="", max_length=200)
    origin: Literal["live", "adapter_fixture", "scripted"]
    calls: list[RecordedCall] = Field(default_factory=list, max_length=64)


def _clean(value: JsonValue, secrets: Sequence[str]) -> JsonValue:
    if isinstance(value, str):
        for secret in secrets:
            if secret:
                value = value.replace(secret, "[REDACTED]")
        # Tool arguments can contain structured credentials inside a JSON string.
        if value.lstrip().startswith(("{", "[")):
            try:
                parsed = json.loads(value)
            except ValueError:
                logging.getLogger(__name__).debug(
                    "Handled failure in _clean", exc_info=True
                )
            else:
                cleaned_json = _clean(parsed, secrets)
                if cleaned_json != parsed:
                    return json.dumps(cleaned_json, ensure_ascii=False)
        return cast(JsonValue, redact_sensitive(value, limit=MAX_FIXTURE_BYTES))
    if isinstance(value, dict):
        cleaned: dict[str, JsonValue] = {}
        for key, item in value.items():
            normalized = key.lower().replace("_", "").replace("-", "")
            if (
                normalized in {"accountid", "organizationid", "userid"}
                or redact_sensitive("probe", key=key) == "[REDACTED]"
            ):
                cleaned[key] = "[REDACTED]"
            else:
                cleaned[key] = _clean(item, secrets)
        return cleaned
    if isinstance(value, list):
        return [_clean(item, secrets) for item in value]
    return value


def _redacted_call(call: RecordedCall, secrets: Sequence[str]) -> RecordedCall:
    data = cast(dict[str, JsonValue], call.model_dump(mode="json"))
    cleaned = _clean(data, secrets)
    result = RecordedCall.model_validate(cleaned)
    # Recognize credentials split across provider chunks, too. Collapse only a
    # channel whose combined text needed redaction; ordinary boundaries survive.
    for channel in ("text_delta", "reasoning_delta"):
        originals = [event for event in call.events if event.type == channel]
        combined = "".join(event.delta for event in originals)
        redacted = _clean(combined, secrets)
        if redacted != combined:
            first = True
            for event in result.events:
                if event.type == channel:
                    event.delta = str(redacted) if first else ""
                    first = False
    return result


class RecordingLLMClient:
    """Wrap an adapter, preserving its events and errors while saving fixtures.

    One recorder belongs to one sequential conversation. Concurrent calls are
    rejected rather than producing ambiguous playback order. An interrupted call
    is persisted and can never be replayed as a successful completion.
    """

    def __init__(
        self,
        client: LLMClient,
        path: str | Path,
        *,
        provider: str,
        origin: Literal["live", "adapter_fixture", "scripted"],
        model: str = "",
        secrets: Sequence[str] = (),
    ) -> None:
        self._client = client
        self._path = Path(path)
        self._secrets = tuple(secrets)
        self._recording = StreamRecording(provider=provider, model=model, origin=origin)
        self._active = False
        self._size = 0

    def _publish(self) -> None:
        safe = self._recording.model_copy(deep=True)
        safe.calls = [_redacted_call(call, self._secrets) for call in safe.calls]
        # Metadata receives the same redaction as events.
        payload = (
            json.dumps(
                _clean(cast(JsonValue, safe.model_dump(mode="json")), self._secrets),
                ensure_ascii=False,
                indent=2,
                allow_nan=False,
            ).encode("utf-8")
            + b"\n"
        )
        if len(payload) > MAX_FIXTURE_BYTES:
            raise ValueError("recording exceeds fixture size limit")
        ensure_private_directory(self._path.parent)
        with tempfile.NamedTemporaryFile(dir=self._path.parent, delete=False) as tmp:
            temporary = Path(tmp.name)
            try:
                tmp.write(payload)
                tmp.flush()
                os.fsync(tmp.fileno())
            except BaseException:
                tmp.close()
                temporary.unlink(missing_ok=True)
                raise
        try:
            ensure_private_file(temporary)
            os.replace(temporary, self._path)
        finally:
            temporary.unlink(missing_ok=True)

    async def stream(self, request: CompletionRequest) -> AsyncIterator[StreamEvent]:
        if self._active:
            raise ValueError("recording already has an active call")
        if len(self._recording.calls) >= 64:
            raise ValueError("recording exceeds call limit")
        self._active = True
        call = RecordedCall(request=RequestShape.from_request(request))
        stream = self._client.stream(request)
        try:
            async for event in stream:
                size = len(repr(event).encode("utf-8"))
                if (
                    len(call.events) >= MAX_EVENTS
                    or self._size + size > MAX_FIXTURE_BYTES
                ):
                    raise ValueError("recording exceeds event size limit")
                self._size += size
                call.events.append(copy.deepcopy(event))
                yield event
            call.outcome = "completed"
        except (asyncio.CancelledError, GeneratorExit):
            raise
        except Exception as exc:
            # Preserve the original failure for the caller; replay stores only
            # its neutral type/attributes and a redacted message.
            call.outcome = "raised"
            call.failure = RecordedFailure(
                message=str(exc),
                kind=exc.kind if isinstance(exc, ProviderError) else None,
                provider_message=exc.provider_message
                if isinstance(exc, ProviderError)
                else None,
                code=exc.code
                if isinstance(exc, ProviderError)
                else "recorded_stream_exception",
                retryable=exc.retryable if isinstance(exc, ProviderError) else False,
                retry_after_s=exc.retry_after_s
                if isinstance(exc, ProviderError)
                else None,
            )
            raise
        finally:
            self._active = False
            close = getattr(stream, "aclose", None)
            try:
                if close is not None:
                    await close()
            finally:
                self._recording.calls.append(call)
                self._publish()


class ReplayLLMClient:
    """Read a validated fixture once and replay each call exactly once, offline."""

    def __init__(self, path: str | Path) -> None:
        with Path(path).open("rb") as source:
            payload = source.read(MAX_FIXTURE_BYTES + 1)
        if len(payload) > MAX_FIXTURE_BYTES:
            raise ValueError("recording exceeds fixture size limit")
        self.recording = StreamRecording.model_validate_json(payload)
        if not self.recording.calls:
            raise ValueError("recording has no calls")
        self._index = 0

    async def stream(self, request: CompletionRequest) -> AsyncIterator[StreamEvent]:
        if self._index >= len(self.recording.calls):
            raise ValueError("recording exhausted")
        call = self.recording.calls[self._index]
        if call.request != RequestShape.from_request(request):
            raise ValueError("recording request shape does not match")
        self._index += 1
        for event in call.events:
            await asyncio.sleep(0)  # Cooperative Stop remains observable.
            yield copy.deepcopy(event)
        if call.outcome == "raised" and call.failure is not None:
            failure = call.failure
            raise ProviderError(
                failure.message,
                kind=failure.kind,
                provider_message=failure.provider_message,
                code=failure.code,
                retryable=failure.retryable,
                retry_after_s=failure.retry_after_s,
            )
        if call.outcome != "completed":
            raise ReplayInterruptedError("recorded stream interrupted")
