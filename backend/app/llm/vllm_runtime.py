"""Managed vLLM process supervision for native Linux and Windows WSL.

The supervisor never builds a shell command. Every user-controlled value is a
single argv element, and managed servers bind only to an ephemeral loopback
port. vLLM itself remains an external prerequisite and is not bundled.
"""

from __future__ import annotations

import asyncio
import codecs
import contextlib
import json
import logging
import os
import shutil
import socket
import subprocess
import sys
from collections import deque
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Any

import httpx

from ..audit import redact_sensitive
from ..settings.models import ProviderKind, VllmMode, utc_now
from ..settings.service import SettingsService, SettingsValidationError
from .http_limits import IDENTITY_ENCODING, read_bounded_body
from .http_utils import ProviderProtocolError

_WSL_HELPER_TIMEOUT_SECONDS = 10.0
_WINDOWS_TERMINATION_TIMEOUT_SECONDS = 5.0
_HELPER_OUTPUT_LIMIT_BYTES = 64 * 1024
_HELPER_ERROR_DETAIL_LIMIT = 2_000
_READY_PROBE_TIMEOUT_SECONDS = 3.0
_READY_DEADLINE_SECONDS = 180.0
#: vLLM advertises one served model, so its `/models` document is small. The
#: ceiling only has to stop an unrelated service on a recycled loopback port
#: from streaming an unbounded body into the startup probe.
_READY_RESPONSE_LIMIT_BYTES = 1_000_000
_LOG_READ_CHUNK_BYTES = 16 * 1024
#: Progress bars and tracebacks from vLLM can run long before a newline
#: arrives. Segments past this are flushed as their own log entry rather than
#: buffered, so a newline-free stream cannot grow the reader's memory.
_LOG_MAX_LINE_CHARS = 4_000


@dataclass
class _BoundedCapture:
    limit: int
    data: bytearray = field(default_factory=bytearray)
    truncated: bool = False

    def append(self, chunk: bytes) -> None:
        remaining = max(0, self.limit - len(self.data))
        if remaining:
            self.data.extend(chunk[:remaining])
        if len(chunk) > remaining:
            self.truncated = True

    def text(self) -> str:
        value = bytes(self.data).decode("utf-8", errors="replace").strip()
        if self.truncated:
            suffix = f"[output truncated to {self.limit} bytes]"
            return f"{value}\n{suffix}" if value else suffix
        return value


@dataclass(frozen=True)
class _HelperResult:
    returncode: int
    stdout: str
    stderr: str
    stdout_truncated: bool
    stderr_truncated: bool


@dataclass
class _Runtime:
    provider_id: str
    state: str = "stopped"
    process: asyncio.subprocess.Process | None = None
    base_url: str | None = None
    pid: int | None = None
    started_at: datetime | None = None
    last_error: str | None = None
    expected_model: str | None = None
    logs: deque[str] = field(default_factory=lambda: deque(maxlen=1_000))
    readers: list[asyncio.Task[None]] = field(default_factory=list)
    monitor: asyncio.Task[None] | None = None

    def public(self, *, mode: str) -> dict[str, Any]:
        return {
            "provider_id": self.provider_id,
            "mode": mode,
            "state": self.state,
            "base_url": self.base_url,
            "pid": self.pid,
            "started_at": self.started_at,
            "last_error": redact_sensitive(self.last_error),
        }


class VllmRuntimeSupervisor:
    def __init__(self, settings: SettingsService) -> None:
        self.settings = settings
        self._runtimes: dict[str, _Runtime] = {}
        self._locks: dict[str, asyncio.Lock] = {}

    def _runtime(self, provider_id: str) -> _Runtime:
        return self._runtimes.setdefault(provider_id, _Runtime(provider_id))

    async def status(self, provider_id: str) -> dict[str, Any]:
        profile = self.settings.get_provider_profile(provider_id)
        self._require_vllm(profile.kind)
        runtime = self._runtime(provider_id)
        mode = (
            profile.runtime.mode.value if profile.runtime else VllmMode.EXTERNAL.value
        )
        if mode == VllmMode.EXTERNAL.value:
            runtime.base_url = profile.base_url
            runtime.expected_model = profile.model
            runtime.state = "external"
        elif runtime.process is not None and runtime.process.returncode is not None:
            runtime.state = "failed" if runtime.process.returncode else "stopped"
            runtime.pid = None
        return runtime.public(mode=mode)

    async def start(self, provider_id: str) -> dict[str, Any]:
        profile = self.settings.get_provider_profile(provider_id)
        self._require_vllm(profile.kind)
        if profile.runtime is None or profile.runtime.mode is VllmMode.EXTERNAL:
            return await self.status(provider_id)
        lock = self._locks.setdefault(provider_id, asyncio.Lock())
        async with lock:
            runtime = self._runtime(provider_id)
            if runtime.process is not None and runtime.process.returncode is None:
                return runtime.public(mode=VllmMode.MANAGED.value)
            model_dir = self.validate_model_path(profile.runtime.model_path)
            self.validate_chat_template(profile.runtime.chat_template_path)
            command, args = await self._command(profile, model_dir)
            runtime.state = "starting"
            runtime.last_error = None
            runtime.logs.clear()
            runtime.logs.append(f"Starting managed vLLM for {model_dir}")
            creationflags = 0
            start_new_session = not _is_windows()
            if _is_windows():
                creationflags = getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0)
            try:
                process = await asyncio.create_subprocess_exec(
                    command,
                    *args,
                    stdout=asyncio.subprocess.PIPE,
                    stderr=asyncio.subprocess.PIPE,
                    stdin=asyncio.subprocess.DEVNULL,
                    env=_runtime_environment(),
                    start_new_session=start_new_session,
                    creationflags=creationflags,
                )
            except (FileNotFoundError, OSError) as exc:
                runtime.state = "failed"
                runtime.last_error = _prerequisite_message(exc)
                raise SettingsValidationError(runtime.last_error) from exc
            runtime.process = process
            runtime.pid = process.pid
            runtime.started_at = utc_now()
            runtime.base_url = profile.base_url
            runtime.readers = [
                asyncio.create_task(
                    self._read_stream(process.stdout, runtime, "stdout")
                ),
                asyncio.create_task(
                    self._read_stream(process.stderr, runtime, "stderr")
                ),
            ]
            runtime.monitor = asyncio.create_task(self._monitor(runtime))
            try:
                await self._wait_ready(runtime)
            except Exception:
                await self._stop_locked(runtime)
                raise
            runtime.state = "running"
            self.settings.record_provider_health(provider_id, healthy=True)
            return runtime.public(mode=VllmMode.MANAGED.value)

    async def stop(self, provider_id: str) -> dict[str, Any]:
        profile = self.settings.get_provider_profile(provider_id)
        self._require_vllm(profile.kind)
        lock = self._locks.setdefault(provider_id, asyncio.Lock())
        async with lock:
            runtime = self._runtime(provider_id)
            await self._stop_locked(runtime)
            return runtime.public(
                mode=profile.runtime.mode.value
                if profile.runtime
                else VllmMode.EXTERNAL.value
            )

    async def restart(self, provider_id: str) -> dict[str, Any]:
        await self.stop(provider_id)
        return await self.start(provider_id)

    async def logs(self, provider_id: str, limit: int = 300) -> dict[str, Any]:
        await self.status(provider_id)
        lines = list(self._runtime(provider_id).logs)[-max(1, min(limit, 1_000)) :]
        return {
            "provider_id": provider_id,
            "lines": [
                redact_sensitive(line, limit=_LOG_MAX_LINE_CHARS) for line in lines
            ],
        }

    async def shutdown(self) -> None:
        """Stop every managed runtime owned by this supervisor."""

        for provider_id, runtime in list(self._runtimes.items()):
            lock = self._locks.setdefault(provider_id, asyncio.Lock())
            async with lock:
                await self._stop_locked(runtime)

    @staticmethod
    def validate_model_path(value: Path | None) -> Path:
        if value is None:
            raise SettingsValidationError(
                "Select a vLLM model folder containing safetensors."
            )
        path = value.expanduser().resolve(strict=False)
        if path.is_file() and path.suffix.lower() == ".safetensors":
            path = path.parent
        if not path.is_dir():
            raise SettingsValidationError(
                "The selected vLLM model folder does not exist."
            )
        if not (path / "config.json").is_file():
            raise SettingsValidationError(
                "The vLLM model folder is missing config.json."
            )
        weights = list(path.glob("*.safetensors")) + list(
            path.glob("*.safetensors.index.json")
        )
        if not weights:
            raise SettingsValidationError(
                "The vLLM model folder contains no safetensors weights."
            )
        tokenizer_files = (
            "tokenizer.json",
            "tokenizer.model",
            "tokenizer_config.json",
        )
        if not any((path / name).is_file() for name in tokenizer_files):
            raise SettingsValidationError(
                "The vLLM model folder is missing tokenizer artifacts."
            )
        return path

    @staticmethod
    def validate_chat_template(value: Path | None) -> Path | None:
        if value is None:
            return None
        path = value.expanduser().resolve(strict=False)
        if not path.is_file():
            raise SettingsValidationError(
                "The configured vLLM chat template does not exist."
            )
        try:
            size = path.stat().st_size
            if size <= 0:
                raise SettingsValidationError(
                    "The configured vLLM chat template is empty."
                )
            if size > 2 * 1024 * 1024:
                raise SettingsValidationError(
                    "The configured vLLM chat template exceeds the 2 MiB limit."
                )
            path.read_text(encoding="utf-8")
        except UnicodeError as exc:
            raise SettingsValidationError(
                "The configured vLLM chat template must be UTF-8 text."
            ) from exc
        except OSError as exc:
            raise SettingsValidationError(
                f"The configured vLLM chat template cannot be read: {exc}"
            ) from exc
        return path

    async def _command(self, profile: Any, model_dir: Path) -> tuple[str, list[str]]:
        assert profile.runtime is not None
        port = _free_loopback_port()
        profile.base_url = f"http://127.0.0.1:{port}/v1"
        served_name = (
            profile.runtime.served_model_name or profile.model or model_dir.name
        )
        profile.model = served_name
        self.settings.store.save_provider(profile)
        common = [
            "serve",
            str(model_dir),
            "--host",
            "127.0.0.1",
            "--port",
            str(port),
            "--load-format",
            "safetensors",
            "--served-model-name",
            served_name,
            "--tensor-parallel-size",
            str(profile.runtime.tensor_parallel_size),
            "--gpu-memory-utilization",
            str(profile.runtime.gpu_memory_utilization),
        ]
        if profile.runtime.chat_template_path:
            common.extend(["--chat-template", str(profile.runtime.chat_template_path)])
        if profile.runtime.tool_call_parser:
            common.extend(
                [
                    "--enable-auto-tool-choice",
                    "--tool-call-parser",
                    profile.runtime.tool_call_parser,
                ]
            )
        if profile.runtime.reasoning_parser:
            common.extend(["--reasoning-parser", profile.runtime.reasoning_parser])
        if not _is_windows():
            executable = shutil.which("vllm")
            if not executable:
                raise SettingsValidationError(
                    "vLLM is not installed or is not available on PATH."
                )
            return executable, common

        wsl = shutil.which("wsl.exe") or shutil.which("wsl")
        if not wsl:
            raise SettingsValidationError(
                "Managed vLLM on Windows requires WSL and a Linux vLLM installation."
            )
        prefix: list[str] = []
        if profile.runtime.wsl_distribution:
            prefix.extend(["-d", profile.runtime.wsl_distribution])
        await _require_wsl_vllm(wsl, prefix)
        translated_model = await _wsl_path(wsl, prefix, model_dir)
        common[1] = translated_model
        if profile.runtime.chat_template_path:
            index = common.index("--chat-template") + 1
            common[index] = await _wsl_path(
                wsl, prefix, profile.runtime.chat_template_path
            )
        return wsl, [*prefix, "--", "vllm", *common]

    async def _wait_ready(self, runtime: _Runtime) -> None:
        assert runtime.base_url
        deadline = asyncio.get_running_loop().time() + _READY_DEADLINE_SECONDS
        last_reason = ""
        async with httpx.AsyncClient(
            timeout=_READY_PROBE_TIMEOUT_SECONDS, follow_redirects=False
        ) as client:
            while asyncio.get_running_loop().time() < deadline:
                process = runtime.process
                if process is None or process.returncode is not None:
                    message = (
                        runtime.logs[-1]
                        if runtime.logs
                        else "vLLM exited during startup."
                    )
                    runtime.state = "failed"
                    runtime.last_error = message
                    raise SettingsValidationError(message)
                ready, reason = await self._probe_ready(client, runtime)
                if ready:
                    return
                last_reason = reason
                await asyncio.sleep(0.5)
        runtime.state = "failed"
        # Report why the probe kept failing. "Did not become ready" alone is the
        # same message whether vLLM is still loading weights, something else
        # owns the port, or the served model name does not match -- and only the
        # first is worth waiting three minutes for.
        detail = f" Last probe: {last_reason}." if last_reason else ""
        runtime.last_error = (
            f"vLLM did not become ready "
            f"within {_READY_DEADLINE_SECONDS:g} seconds.{detail}"
        )
        raise SettingsValidationError(runtime.last_error)

    @staticmethod
    async def _probe_ready(
        client: httpx.AsyncClient, runtime: _Runtime
    ) -> tuple[bool, str]:
        """Return readiness plus why it is not ready yet.

        The body is streamed under a ceiling because nothing guarantees the
        loopback port is answered by vLLM — a stale or unrelated listener could
        otherwise stream an unbounded response into a startup probe.

        The reason string is diagnostic only and is surfaced in the timeout
        message; it never carries response content, just the shape of the
        failure.
        """

        try:
            async with client.stream(
                "GET",
                f"{runtime.base_url}/models",
                headers=IDENTITY_ENCODING,
            ) as response:
                if response.status_code != 200:
                    return False, f"HTTP {response.status_code} from /models"
                body = await read_bounded_body(
                    response,
                    max_bytes=_READY_RESPONSE_LIMIT_BYTES,
                    too_large_message="vLLM /models response exceeded the 1 MB limit",
                )
        except httpx.TimeoutException:
            return False, "the readiness probe timed out"
        except httpx.TransportError as exc:
            return False, f"the port did not accept a connection ({type(exc).__name__})"
        except (ValueError, ProviderProtocolError) as exc:
            return False, f"the response was rejected ({exc})"
        try:
            payload = json.loads(body)
        except (json.JSONDecodeError, UnicodeDecodeError):
            return (
                False,
                "/models did not return JSON, so something else may own this port",
            )
        models = payload.get("data") if isinstance(payload, dict) else None
        if not isinstance(models, list):
            return False, "/models returned no model list"
        served = [
            item["id"]
            for item in models
            if isinstance(item, dict) and isinstance(item.get("id"), str)
        ]
        if runtime.expected_model is None:
            return bool(served), "" if served else "/models listed no models"
        if runtime.expected_model in served:
            return True, ""
        return False, (
            f"served model does not match: expected {runtime.expected_model!r}, "
            f"got {served or 'nothing'}"
        )

    async def _stop_locked(self, runtime: _Runtime) -> None:
        process = runtime.process
        runtime.state = "stopping"
        if process is not None and process.returncode is None:
            if _is_windows() and process.pid:
                warning = await _terminate_windows_process_tree(process)
                if warning:
                    runtime.logs.append(f"[supervisor] {warning}")
            else:
                warning = await _terminate_posix_process_group(process)
                if warning:
                    runtime.logs.append(f"[supervisor] {warning}")
        background = list(runtime.readers)
        for task in background:
            task.cancel()
        runtime.readers.clear()
        if runtime.monitor and runtime.monitor is not asyncio.current_task():
            runtime.monitor.cancel()
            background.append(runtime.monitor)
        if background:
            await asyncio.gather(*background, return_exceptions=True)
        runtime.monitor = None
        runtime.process = None
        runtime.pid = None
        runtime.state = "stopped"

    async def _read_stream(
        self,
        stream: asyncio.StreamReader | None,
        runtime: _Runtime,
        label: str,
    ) -> None:
        """Drain one child pipe into the bounded log ring.

        ``StreamReader.readline`` raises ``ValueError`` once a line passes the
        64 KiB pipe limit, which would kill this task, silently end log capture,
        and then let the full pipe block vLLM's next write forever. Reading
        fixed chunks and splitting here keeps a newline-free stream — a progress
        bar redrawing with carriage returns is the common case — bounded and
        draining.
        """

        if stream is None:
            return
        # An incremental decoder carries a partial multi-byte sequence across a
        # chunk boundary; decoding each chunk independently would corrupt any
        # non-ASCII character unlucky enough to straddle one.
        decoder = codecs.getincrementaldecoder("utf-8")("replace")
        pending = ""
        oversized = False
        while True:
            try:
                chunk = await stream.read(_LOG_READ_CHUNK_BYTES)
            except (ValueError, asyncio.LimitOverrunError):
                # Defensive: `read` does not impose the line limit, but a future
                # reader change must never leave the pipe unattended.
                continue
            if not chunk:
                break
            segments = decoder.decode(chunk).replace("\r", "\n").split("\n")
            for index, segment in enumerate(segments):
                if not oversized:
                    if len(pending) + len(segment) > _LOG_MAX_LINE_CHARS:
                        pending = ""
                        oversized = True
                    else:
                        pending += segment
                if index < len(segments) - 1:
                    self._append_log(
                        runtime,
                        label,
                        (
                            "[discarded oversized backend log line]"
                            if oversized
                            else pending
                        ),
                    )
                    pending = ""
                    oversized = False
        pending += decoder.decode(b"", final=True)
        if oversized:
            self._append_log(runtime, label, "[discarded oversized backend log line]")
        elif pending:
            self._append_log(runtime, label, pending)

    @staticmethod
    def _append_log(runtime: _Runtime, label: str, line: str) -> None:
        text = str(redact_sensitive(line.rstrip(), limit=_LOG_MAX_LINE_CHARS))[
            :_LOG_MAX_LINE_CHARS
        ]
        if text:
            runtime.logs.append(f"[{label}] {text}")

    async def _monitor(self, runtime: _Runtime) -> None:
        process = runtime.process
        if process is None:
            return
        code = await process.wait()
        if runtime.state not in {"stopping", "stopped"}:
            runtime.state = "failed" if code else "stopped"
            runtime.last_error = f"vLLM exited with code {code}."
        runtime.pid = None

    @staticmethod
    def _require_vllm(kind: ProviderKind) -> None:
        if kind is not ProviderKind.VLLM:
            raise SettingsValidationError(
                "runtime management is only available for vLLM"
            )


async def _wsl_path(executable: str, prefix: list[str], path: Path) -> str:
    result = await _run_bounded_helper(
        executable,
        [*prefix, "--", "wslpath", "-a", str(path)],
        operation="WSL path translation",
    )
    translated = result.stdout.strip()
    if result.returncode or not translated or result.stdout_truncated:
        detail = _helper_error_detail(result.stderr or result.stdout)
        suffix = f": {detail}" if detail else "."
        raise SettingsValidationError(f"WSL could not access the selected path{suffix}")
    return translated


async def _require_wsl_vllm(executable: str, prefix: list[str]) -> None:
    result = await _run_bounded_helper(
        executable,
        [*prefix, "--", "which", "vllm"],
        operation="WSL vLLM prerequisite check",
    )
    if result.returncode or not result.stdout.strip() or result.stdout_truncated:
        detail = _helper_error_detail(result.stderr or result.stdout)
        suffix = f": {detail}" if detail else ""
        raise SettingsValidationError(
            f"vLLM is not installed in the selected WSL distribution{suffix}"
        )


async def _run_bounded_helper(
    executable: str,
    args: list[str],
    *,
    operation: str,
    timeout_seconds: float = _WSL_HELPER_TIMEOUT_SECONDS,
    output_limit: int = _HELPER_OUTPUT_LIMIT_BYTES,
) -> _HelperResult:
    """Run a short-lived helper with one wall-clock deadline and bounded output."""

    timeout = max(0.001, float(timeout_seconds))
    limit = max(1, int(output_limit))
    options: dict[str, Any] = {
        "stdout": asyncio.subprocess.PIPE,
        "stderr": asyncio.subprocess.PIPE,
        "stdin": asyncio.subprocess.DEVNULL,
        "env": _runtime_environment(),
    }
    if _is_windows():
        options["creationflags"] = getattr(
            subprocess, "CREATE_NEW_PROCESS_GROUP", 0
        ) | getattr(subprocess, "CREATE_NO_WINDOW", 0)
    else:
        options["start_new_session"] = True

    deadline = asyncio.get_running_loop().time() + timeout
    try:
        process = await asyncio.wait_for(
            asyncio.create_subprocess_exec(executable, *args, **options),
            timeout=timeout,
        )
    except TimeoutError as exc:
        raise SettingsValidationError(
            f"{operation} could not start within {timeout:g} seconds. "
            "Check that WSL and the selected distribution are responsive."
        ) from exc
    except (FileNotFoundError, OSError) as exc:
        raise SettingsValidationError(
            f"Could not start {operation}: {str(exc)[:_HELPER_ERROR_DETAIL_LIMIT]}"
        ) from exc

    stdout_capture = _BoundedCapture(limit)
    stderr_capture = _BoundedCapture(limit)
    assert process.stdout is not None and process.stderr is not None
    tasks: list[asyncio.Task[Any]] = [
        asyncio.create_task(_drain_bounded(process.stdout, stdout_capture)),
        asyncio.create_task(_drain_bounded(process.stderr, stderr_capture)),
        asyncio.create_task(process.wait()),
    ]
    remaining = max(0.0, deadline - asyncio.get_running_loop().time())
    try:
        _done, pending = await asyncio.wait(tasks, timeout=remaining)
    except BaseException:
        await _terminate_helper_process(process)
        for task in tasks:
            task.cancel()
        await asyncio.gather(*tasks, return_exceptions=True)
        raise
    if pending:
        cleanup_warning = await _terminate_helper_process(process)
        for task in pending:
            task.cancel()
        await asyncio.gather(*tasks, return_exceptions=True)
        detail = _helper_error_detail(stderr_capture.text() or stdout_capture.text())
        suffix = f" Last output: {detail}" if detail else ""
        if cleanup_warning:
            suffix += f" Cleanup: {cleanup_warning}"
        raise SettingsValidationError(
            f"{operation} timed out after {timeout:g} seconds. "
            f"Check that WSL and the selected distribution are responsive.{suffix}"
        )

    results = await asyncio.gather(*tasks, return_exceptions=True)
    failures = [result for result in results if isinstance(result, BaseException)]
    if failures:
        await _terminate_helper_process(process)
        detail = str(failures[0])[:_HELPER_ERROR_DETAIL_LIMIT]
        raise SettingsValidationError(f"{operation} output could not be read: {detail}")
    returncode = process.returncode
    if returncode is None:
        wait_result = results[-1]
        returncode = int(wait_result) if isinstance(wait_result, int) else -1
    return _HelperResult(
        returncode=returncode,
        stdout=stdout_capture.text(),
        stderr=stderr_capture.text(),
        stdout_truncated=stdout_capture.truncated,
        stderr_truncated=stderr_capture.truncated,
    )


async def _drain_bounded(
    stream: asyncio.StreamReader,
    capture: _BoundedCapture,
) -> None:
    while True:
        chunk = await stream.read(8_192)
        if not chunk:
            return
        capture.append(chunk)


async def _terminate_helper_process(process: asyncio.subprocess.Process) -> str | None:
    if process.returncode is not None:
        return None
    if _is_windows():
        return await _terminate_windows_process_tree(process)
    return await _terminate_posix_process_group(
        process,
        graceful_timeout=0.0,
        kill_timeout=_WINDOWS_TERMINATION_TIMEOUT_SECONDS,
    )


async def _terminate_posix_process_group(
    process: asyncio.subprocess.Process,
    *,
    graceful_timeout: float = 10.0,
    kill_timeout: float = _WINDOWS_TERMINATION_TIMEOUT_SECONDS,
) -> str | None:
    """Signal the whole process group, then reap it.

    vLLM forks worker processes for tensor parallelism, so escalating with
    ``process.kill`` would signal only the group leader and orphan the workers
    holding the GPU. Both stages target the group; the direct handle is the
    fallback for when the child was never given its own session.
    """

    if process.returncode is not None:
        return None

    def signal_group(number: int) -> bool:
        if sys.platform == "win32":
            return False
        try:
            os.killpg(os.getpgid(process.pid), number)
            return True
        except (ProcessLookupError, PermissionError, OSError):
            return False

    if graceful_timeout > 0:
        if not signal_group(15):
            try:
                process.terminate()
            except (ProcessLookupError, OSError):
                return None
        try:
            await asyncio.wait_for(process.wait(), timeout=graceful_timeout)
            return None
        except TimeoutError:
            logging.getLogger(__name__).debug(
                "Handled failure in _terminate_posix_process_group", exc_info=True
            )

    if not signal_group(9):
        try:
            process.kill()
        except (ProcessLookupError, OSError):
            return None
    try:
        await asyncio.wait_for(process.wait(), timeout=max(0.001, kill_timeout))
    except TimeoutError:
        return "the process group did not exit after forced termination"
    return None


async def _terminate_windows_process_tree(
    process: asyncio.subprocess.Process,
    *,
    timeout_seconds: float = _WINDOWS_TERMINATION_TIMEOUT_SECONDS,
) -> str | None:
    """Terminate a Windows process tree without allowing taskkill to hang shutdown."""

    if process.returncode is not None:
        return None
    timeout = max(0.001, float(timeout_seconds))
    deadline = asyncio.get_running_loop().time() + timeout
    taskkill_deadline = asyncio.get_running_loop().time() + max(0.001, timeout * 0.6)
    taskkill: asyncio.subprocess.Process | None = None
    warning: str | None = None
    try:
        taskkill = await asyncio.wait_for(
            asyncio.create_subprocess_exec(
                _taskkill_executable(),
                "/PID",
                str(process.pid),
                "/T",
                "/F",
                stdout=asyncio.subprocess.DEVNULL,
                stderr=asyncio.subprocess.DEVNULL,
                stdin=asyncio.subprocess.DEVNULL,
                env=_runtime_environment(),
                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
            ),
            timeout=max(0.001, taskkill_deadline - asyncio.get_running_loop().time()),
        )
        await asyncio.wait_for(
            taskkill.wait(),
            timeout=max(0.001, taskkill_deadline - asyncio.get_running_loop().time()),
        )
        if taskkill.returncode:
            warning = (
                f"taskkill exited with code {taskkill.returncode}; "
                "used direct kill fallback"
            )
    except TimeoutError:
        warning = "taskkill timed out; used direct kill fallback"
        if taskkill is not None and taskkill.returncode is None:
            taskkill.kill()
            remaining = deadline - asyncio.get_running_loop().time()
            if remaining > 0:
                with contextlib.suppress(TimeoutError):
                    await asyncio.wait_for(
                        taskkill.wait(), timeout=min(0.25, remaining)
                    )
    except (FileNotFoundError, OSError) as exc:
        warning = (
            f"taskkill could not start ({str(exc)[:500]}); used direct kill fallback"
        )

    remaining = deadline - asyncio.get_running_loop().time()
    if process.returncode is None and (warning or remaining <= 0):
        with contextlib.suppress(ProcessLookupError, OSError):
            process.kill()
    if process.returncode is None and remaining > 0:
        try:
            await asyncio.wait_for(process.wait(), timeout=max(0.001, remaining * 0.5))
        except TimeoutError:
            with contextlib.suppress(ProcessLookupError, OSError):
                process.kill()
            warning = (
                warning
                or "process did not exit after taskkill; used direct kill fallback"
            )
            remaining = deadline - asyncio.get_running_loop().time()
            if process.returncode is None and remaining > 0:
                try:
                    await asyncio.wait_for(process.wait(), timeout=remaining)
                except TimeoutError:
                    warning = (
                        f"{warning}; process handle did not "
                        f"report exit before cleanup "
                        f"deadline"
                    )
    return warning


def _taskkill_executable() -> str:
    system_root = os.environ.get("SYSTEMROOT") or os.environ.get("WINDIR")
    if system_root:
        candidate = Path(system_root) / "System32" / "taskkill.exe"
        if candidate.is_file():
            return str(candidate)
    return shutil.which("taskkill.exe") or "taskkill.exe"


def _helper_error_detail(value: str) -> str:
    normalized = " ".join(value.split())
    if len(normalized) <= _HELPER_ERROR_DETAIL_LIMIT:
        return normalized
    return f"{normalized[:_HELPER_ERROR_DETAIL_LIMIT]}…"


def _free_loopback_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.bind(("127.0.0.1", 0))
        return int(sock.getsockname()[1])


def _is_windows() -> bool:
    return os.name == "nt"


def _runtime_environment() -> dict[str, str]:
    allowed = {"PATH", "SYSTEMROOT", "WINDIR", "TEMP", "TMP", "CUDA_VISIBLE_DEVICES"}
    return {key: value for key, value in os.environ.items() if key.upper() in allowed}


def _prerequisite_message(exc: Exception) -> str:
    platform = "Windows WSL" if sys.platform == "win32" else "Linux"
    return f"Could not start vLLM on {platform}: {str(exc)[:1_000]}"


__all__ = ["VllmRuntimeSupervisor"]
