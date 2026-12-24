"""Keep the local model ready: start Ollama, load the model, unload it (ADR-036).

On a CPU the slow part of local inference is not generating -- it is reading:
loading the weights from disk, then evaluating the prompt. This module owns
the first. It starts ``ollama serve`` when nothing answers at a loopback base
URL, loads the model before a turn needs it (one load at a time per model, so a
preload, a prepare and a prompt never load it twice), and reports each step so
the UI can say what the wait is for instead of showing a frozen conversation.

A model stays in memory for as long as the user's ``keep_loaded`` choice says;
"until Flow closes" is a ``keep_alive`` of -1 while Flow runs and an unload when
it exits. Unloading by hand is remembered, so nothing but a message or **Load**
brings the model back.
"""

from __future__ import annotations

import asyncio
import contextlib
import ipaddress
import logging
import os
import re
import shutil
import subprocess
import sys
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Any, Literal
from urllib.parse import urlsplit

import httpx
from pydantic import Field

from ..audit import redact_sensitive
from ..process_tree import end_with_flow, terminate_process_tree
from ..sandbox.process import scrubbed_environment
from ..settings.models import AppSettings, ProviderKind, ProviderProfile, StrictModel
from .errors import ProviderConnectionError
from .factory import keep_alive_for
from .ollama_client import ollama_error_code

_log = logging.getLogger(__name__)

RuntimeState = Literal["offline", "starting", "loading", "ready", "unloaded", "error"]
LoadReason = Literal["turn", "user", "startup", "prepare"]

#: How long `ollama serve` may take to answer once started.
SERVER_START_SECONDS = 30.0
#: Loading weights from a slow disk into a nearly full RAM can take minutes.
LOAD_TIMEOUT_SECONDS = 600.0
#: Exit is bounded: a slow unload must never hold the window open.
SHUTDOWN_SECONDS = 3.0
_PROBE_SECONDS = 2.0
_LOG_TAIL_BYTES = 64_000
#: Ollama's device discovery logs one line per GPU it will use, before it
#: answers its first request: `msg="inference compute" ... type=iGPU`.
_DEVICE_LINE = re.compile(r'msg="inference compute".*?\btype=(\w+)')


class ModelRuntimeStatus(StrictModel):
    """Where the selected model is: running, loading, in memory, or not."""

    provider_id: str
    kind: ProviderKind
    model: str
    state: RuntimeState
    #: Flow started this Ollama server and stops it when Flow exits.
    managed: bool = False
    message: str | None = Field(default=None, max_length=2_000)
    #: Bytes of memory the loaded model occupies, and how much of it is GPU.
    size_bytes: int | None = None
    vram_bytes: int | None = None
    context_length: int | None = None
    expires_at: datetime | None = None
    #: The user unloaded it; nothing but a message or Load brings it back.
    unloaded_by_user: bool = False


class RuntimeLogTail(StrictModel):
    provider_id: str
    lines: list[str]


StatusCallback = Callable[[RuntimeState, str], Awaitable[None]]


@dataclass(frozen=True, slots=True)
class LocalOptions:
    """The options every request to a local model shares.

    A request with a different ``num_ctx`` makes Ollama reload the model, and
    that reload -- a connection test sending the model's 262k maximum while chat
    sent 32k -- was a wait of its own before every first message.
    """

    num_ctx: int
    keep_alive: int | str
    start_server: bool
    #: Only for a server Flow starts: OLLAMA_IGPU_ENABLE=1.
    integrated_gpu: bool = False


def local_options(profile: ProviderProfile, settings: AppSettings) -> LocalOptions:
    return LocalOptions(
        num_ctx=min(profile.context_window, settings.agent.context_window),
        keep_alive=keep_alive_for(settings),
        start_server=settings.local_models.start_ollama,
        integrated_gpu=settings.local_models.use_integrated_gpu,
    )


def is_loopback(base_url: str) -> bool:
    host = (urlsplit(base_url).hostname or "").lower()
    if host == "localhost":
        return True
    try:
        return ipaddress.ip_address(host).is_loopback
    except ValueError:
        return False


def find_ollama() -> str | None:
    """The `ollama` executable: PATH first, then where the installers put it."""

    found = shutil.which("ollama")
    if found:
        return found
    candidates: list[Path] = []
    if sys.platform == "win32":
        local = os.environ.get("LOCALAPPDATA")
        if local:
            candidates.append(Path(local) / "Programs" / "Ollama" / "ollama.exe")
        program_files = os.environ.get("PROGRAMFILES")
        if program_files:
            candidates.append(Path(program_files) / "Ollama" / "ollama.exe")
    elif sys.platform == "darwin":
        candidates += [
            Path("/Applications/Ollama.app/Contents/Resources/ollama"),
            Path("/usr/local/bin/ollama"),
            Path("/opt/homebrew/bin/ollama"),
        ]
    else:
        candidates += [Path("/usr/local/bin/ollama"), Path("/usr/bin/ollama")]
    for candidate in candidates:
        if candidate.is_file():
            return str(candidate)
    return None


def same_model_name(names: set[str], model: str) -> bool:
    """Whether Ollama's names for a model include ``model``.

    Ollama reports the full tag; a profile may name the default one bare.
    """

    return model in names or (":" not in model and f"{model}:latest" in names)


def _same_model(entry: dict[str, Any], model: str) -> bool:
    return same_model_name(
        {str(entry.get("name") or ""), str(entry.get("model") or "")}, model
    )


def _as_int(value: Any) -> int | None:
    return value if isinstance(value, int) and not isinstance(value, bool) else None


def _as_datetime(value: Any) -> datetime | None:
    if not isinstance(value, str) or not value:
        return None
    try:
        return datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        return None


def _gpu_types(log_path: Path) -> set[str]:
    """The kinds of GPU a starting Ollama found: "iGPU", "discrete"."""

    try:
        text = log_path.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return set()
    return {match.group(1) for match in _DEVICE_LINE.finditer(text)}


@dataclass(slots=True)
class _Server:
    process: asyncio.subprocess.Process
    log_path: Path
    integrated_gpu: bool = False
    #: What ends this server with Flow, held for as long as it may run.
    tie: object | None = None


class OllamaRuntime:
    """Process-scoped: the servers Flow started and the models it keeps loaded."""

    def __init__(
        self,
        data_dir: Path,
        *,
        http: httpx.AsyncClient | None = None,
        locate: Callable[[], str | None] = find_ollama,
    ) -> None:
        self._data_dir = data_dir
        self._http = http
        self._owns_http = http is None
        self._locate = locate
        self._servers: dict[str, _Server] = {}
        self._starts: dict[str, asyncio.Task[None]] = {}
        self._loads: dict[tuple[str, str, int], asyncio.Task[None]] = {}
        #: (base URL, model) the user unloaded.
        self._unloaded: set[tuple[str, str]] = set()
        #: (base URL, model) Flow asked to keep loaded, to unload at exit.
        self._kept: set[tuple[str, str]] = set()
        self._closed = False

    # -- queries --------------------------------------------------------

    def _client(self) -> httpx.AsyncClient:
        if self._http is None:
            self._http = httpx.AsyncClient(
                timeout=httpx.Timeout(_PROBE_SECONDS),
                follow_redirects=False,
                trust_env=False,
            )
        return self._http

    async def _running(self, base_url: str) -> bool:
        try:
            response = await self._client().get(
                f"{base_url}/api/version", timeout=_PROBE_SECONDS
            )
        except httpx.HTTPError:
            return False
        return response.status_code == 200

    async def _loaded(self, base_url: str, model: str) -> dict[str, Any] | None:
        try:
            response = await self._client().get(
                f"{base_url}/api/ps", timeout=_PROBE_SECONDS
            )
            payload = response.json() if response.status_code == 200 else {}
        except (httpx.HTTPError, ValueError):
            return None
        models = payload.get("models") if isinstance(payload, dict) else None
        for entry in models if isinstance(models, list) else []:
            if isinstance(entry, dict) and _same_model(entry, model):
                return entry
        return None

    async def status(
        self, profile: ProviderProfile, *, start_server: bool = True
    ) -> ModelRuntimeStatus:
        base_url = profile.base_url or ""
        key = (base_url, profile.model)
        managed = base_url in self._servers
        common: dict[str, Any] = {
            "provider_id": profile.id,
            "kind": profile.kind,
            "model": profile.model,
            "managed": managed,
            "unloaded_by_user": key in self._unloaded,
        }
        if profile.kind is not ProviderKind.OLLAMA:
            return ModelRuntimeStatus(
                **common, state="ready", message="Runs in the cloud on OpenRouter."
            )
        start = self._starts.get(base_url)
        if start is not None and not start.done():
            return ModelRuntimeStatus(
                **common, state="starting", message="Starting Ollama…"
            )
        if not await self._running(base_url):
            if not is_loopback(base_url):
                message = f"Nothing answers at {base_url}."
            elif self._locate() is None:
                message = "Ollama isn't installed. Install it from ollama.com."
            elif start_server:
                message = (
                    "Ollama isn't running. Flow starts it when you load the model."
                )
            else:
                message = "Ollama isn't running. Start Ollama, then try again."
            return ModelRuntimeStatus(**common, state="offline", message=message)
        if any(
            task_key[:2] == key and not task.done()
            for task_key, task in self._loads.items()
        ):
            return ModelRuntimeStatus(
                **common,
                state="loading",
                message=f"Loading {profile.model} into memory…",
            )
        if not profile.model:
            return ModelRuntimeStatus(
                **common, state="unloaded", message="No model is selected."
            )
        entry = await self._loaded(base_url, profile.model)
        if entry is None:
            message = (
                "Unloaded. It loads again when you send a message."
                if key in self._unloaded
                else "Not in memory yet."
            )
            return ModelRuntimeStatus(**common, state="unloaded", message=message)
        return ModelRuntimeStatus(
            **common,
            state="ready",
            size_bytes=_as_int(entry.get("size")),
            vram_bytes=_as_int(entry.get("size_vram")),
            context_length=_as_int(entry.get("context_length")),
            expires_at=_as_datetime(entry.get("expires_at")),
        )

    # -- actions --------------------------------------------------------

    async def ensure_server(
        self,
        profile: ProviderProfile,
        *,
        start: bool,
        integrated_gpu: bool = False,
        on_status: StatusCallback | None = None,
    ) -> None:
        """Make sure an Ollama server answers at the profile's base URL."""

        base_url = profile.base_url or ""
        task = self._starts.get(base_url)
        if task is None or task.done():
            if await self._running(base_url):
                return
            if not start or not is_loopback(base_url):
                raise ProviderConnectionError(
                    f"Ollama isn't running at {base_url}. Start Ollama, then try "
                    "again.",
                    code="ollama_unavailable",
                )
            task = asyncio.create_task(
                self._start_server(base_url, integrated_gpu=integrated_gpu)
            )
            self._starts[base_url] = task
        # A start under way is waited for even once the server answers: it may
        # still start it again on the discrete GPU.
        if on_status is not None:
            await on_status("starting", "Starting Ollama…")
        await asyncio.shield(task)

    async def _start_server(self, base_url: str, *, integrated_gpu: bool) -> None:
        server = self._servers.get(base_url)
        if server is None or server.process.returncode is not None:
            server = await self._spawn_server(base_url, integrated_gpu=integrated_gpu)
            self._servers[base_url] = server
        await self._wait_until_answering(base_url, server)
        if server.integrated_gpu and {"iGPU", "discrete"} <= _gpu_types(
            server.log_path
        ):
            # Ollama gives a model to the GPU that reports the most free
            # memory, and an integrated GPU reports the system RAM it shares:
            # beside a discrete GPU it could take the model and run it several
            # times slower. Such a computer runs Ollama as it is by default.
            _log.info("Ollama found a discrete GPU; starting it on that one")
            await terminate_process_tree(
                server.process, graceful_timeout=SHUTDOWN_SECONDS
            )
            server = await self._spawn_server(base_url, integrated_gpu=False)
            self._servers[base_url] = server
            await self._wait_until_answering(base_url, server)

    async def _wait_until_answering(self, base_url: str, server: _Server) -> None:
        # A server Flow started that is still coming up is waited for again,
        # never started twice: a second one would replace this entry, and the
        # first would then outlive Flow (B-103).
        process = server.process
        loop = asyncio.get_running_loop()
        deadline = loop.time() + SERVER_START_SECONDS
        while loop.time() < deadline:
            if process.returncode is not None:
                await process.wait()
                self._servers.pop(base_url, None)
                tail = self.log_tail(base_url, limit=5) or ["(no output)"]
                raise ProviderConnectionError(
                    "Ollama could not start: " + " ".join(tail),
                    code="ollama_start_failed",
                )
            if await self._running(base_url):
                return
            await asyncio.sleep(0.25)
        raise ProviderConnectionError(
            f"Ollama did not answer within {SERVER_START_SECONDS:.0f} seconds of "
            "starting.",
            code="ollama_start_failed",
        )

    async def _spawn_server(self, base_url: str, *, integrated_gpu: bool) -> _Server:
        executable = self._locate()
        if executable is None:
            raise ProviderConnectionError(
                "Ollama isn't installed. Install it from ollama.com, then try again.",
                code="ollama_not_installed",
            )
        parts = urlsplit(base_url)
        host = parts.hostname or "127.0.0.1"
        port = parts.port or 11434
        # The same credential-free environment every other subprocess gets: the
        # backend's launch token and provider keys never reach Ollama (B-102).
        environment = scrubbed_environment()
        # An IPv6 host needs its brackets, or Ollama cannot split off the port.
        address = f"[{host}]" if ":" in host else host
        environment["OLLAMA_HOST"] = f"{address}:{port}"
        if integrated_gpu:
            environment["OLLAMA_IGPU_ENABLE"] = "1"
        logs = self._data_dir / "logs"
        logs.mkdir(parents=True, exist_ok=True)
        log_path = logs / "ollama-serve.log"
        # A file, never a pipe: a pipe nobody drains fills and blocks the
        # server, and one closed at exit kills it with a write error.
        with log_path.open("wb") as log:
            options: dict[str, Any] = {}
            if sys.platform == "win32":
                options["creationflags"] = getattr(subprocess, "CREATE_NO_WINDOW", 0)
            else:
                options["start_new_session"] = True
            try:
                process = await asyncio.create_subprocess_exec(
                    executable,
                    "serve",
                    stdin=asyncio.subprocess.DEVNULL,
                    stdout=log,
                    stderr=log,
                    env=environment,
                    **options,
                )
            except OSError as exc:
                raise ProviderConnectionError(
                    f"Ollama could not start: {exc}", code="ollama_start_failed"
                ) from exc
        # The shutdown below stops it; a crash, or Setup closing Flow, skips
        # that, and the next Flow would take it for the user's own Ollama and
        # leave the model in memory. Only ever this server, never theirs.
        return _Server(process, log_path, integrated_gpu, end_with_flow(process.pid))

    async def ensure_loaded(
        self,
        profile: ProviderProfile,
        options: LocalOptions,
        *,
        reason: LoadReason,
        on_status: StatusCallback | None = None,
    ) -> bool:
        """Load the model if it is not in memory; False when it was skipped.

        A startup preload and a conversation's preparation never undo the
        user's Unload; a message or Load does.
        """

        if profile.kind is not ProviderKind.OLLAMA or not profile.model:
            return False
        base_url = profile.base_url or ""
        key = (base_url, profile.model)
        if reason in {"startup", "prepare"} and key in self._unloaded:
            return False
        if reason in {"turn", "user"}:
            self._unloaded.discard(key)
        await self.ensure_server(
            profile,
            start=options.start_server,
            integrated_gpu=options.integrated_gpu,
            on_status=on_status,
        )
        entry = await self._loaded(base_url, profile.model)
        if entry is not None and _as_int(entry.get("context_length")) in {
            None,
            options.num_ctx,
        }:
            if options.keep_alive == -1:
                self._kept.add(key)
            return True
        task_key = (base_url, profile.model, options.num_ctx)
        task = self._loads.get(task_key)
        if task is None or task.done():
            task = asyncio.create_task(self._load(profile, options))
            self._loads[task_key] = task
        if on_status is not None:
            await on_status("loading", f"Loading {profile.model} into memory…")
        await asyncio.shield(task)
        if options.keep_alive == -1:
            self._kept.add(key)
        if on_status is not None:
            await on_status("ready", f"{profile.model} is ready.")
        return True

    async def _load(self, profile: ProviderProfile, options: LocalOptions) -> None:
        base_url = profile.base_url or ""
        try:
            response = await self._client().post(
                f"{base_url}/api/generate",
                json={
                    "model": profile.model,
                    "keep_alive": options.keep_alive,
                    # One token, evaluated now. A loaded model's first request
                    # also pays the GPU's one-time setup -- 7 s of an 8 s
                    # first reply on an Intel Arc, measured -- and without
                    # this that was the user's first message (ADR-036).
                    "prompt": ".",
                    "options": {"num_ctx": options.num_ctx, "num_predict": 1},
                    "stream": False,
                },
                timeout=httpx.Timeout(LOAD_TIMEOUT_SECONDS, connect=_PROBE_SECONDS),
            )
        except httpx.HTTPError as exc:
            raise ProviderConnectionError(
                f"Ollama stopped answering while loading {profile.model}.",
                code="ollama_unavailable",
            ) from exc
        if response.status_code == 404:
            raise ProviderConnectionError(
                f"Ollama model '{profile.model}' is not installed. Pull it first.",
                code="model_missing",
            )
        if response.status_code >= 400:
            try:
                detail = str(response.json().get("error") or "")
            except ValueError:
                detail = ""
            raise ProviderConnectionError(
                detail or f"Ollama could not load {profile.model}.",
                code=ollama_error_code(detail),
            )

    async def unload(self, profile: ProviderProfile) -> ModelRuntimeStatus:
        """Free the model's memory now, and keep it out until it is asked for."""

        base_url = profile.base_url or ""
        key = (base_url, profile.model)
        self._unloaded.add(key)
        self._kept.discard(key)
        if await self._running(base_url):
            with contextlib.suppress(httpx.HTTPError):
                await self._client().post(
                    f"{base_url}/api/generate",
                    json={"model": profile.model, "keep_alive": 0, "stream": False},
                    timeout=httpx.Timeout(30.0, connect=_PROBE_SECONDS),
                )
        return await self.status(profile)

    def log_tail(self, base_url: str, *, limit: int = 200) -> list[str]:
        """The end of the log of the server Flow started there, redacted."""

        server = self._servers.get(base_url)
        path = (
            server.log_path if server else self._data_dir / "logs" / "ollama-serve.log"
        )
        try:
            with path.open("rb") as handle:
                handle.seek(0, os.SEEK_END)
                size = handle.tell()
                handle.seek(max(0, size - _LOG_TAIL_BYTES))
                text = handle.read().decode("utf-8", errors="replace")
        except OSError:
            return []
        lines = [line for line in text.splitlines() if line.strip()]
        return [str(redact_sensitive(line, limit=2_000)) for line in lines[-limit:]]

    async def shutdown(self, *, unload: bool) -> None:
        """At exit: unload what Flow kept loaded, stop the servers it started."""

        if self._closed:
            return
        self._closed = True
        for task in [*self._starts.values(), *self._loads.values()]:
            task.cancel()
        try:
            async with asyncio.timeout(SHUTDOWN_SECONDS):
                if unload:
                    for base_url, model in sorted(self._kept):
                        with contextlib.suppress(httpx.HTTPError):
                            await self._client().post(
                                f"{base_url}/api/generate",
                                json={"model": model, "keep_alive": 0, "stream": False},
                                timeout=httpx.Timeout(
                                    SHUTDOWN_SECONDS, connect=_PROBE_SECONDS
                                ),
                            )
        except TimeoutError:
            _log.warning("Unloading the local model at exit timed out")
        for server in self._servers.values():
            # Bounded like the unload: with the POSIX default (a 10 s grace,
            # then a 5 s kill) exit outlasted the desktop's 15 s wait, and the
            # server, in its own session, was left running (B-105).
            warning = await terminate_process_tree(
                server.process, graceful_timeout=SHUTDOWN_SECONDS
            )
            if warning:
                _log.warning("Stopping Ollama: %s", warning)
        self._servers.clear()
        if self._owns_http and self._http is not None:
            await self._http.aclose()
            self._http = None


__all__ = [
    "LOAD_TIMEOUT_SECONDS",
    "LocalOptions",
    "ModelRuntimeStatus",
    "OllamaRuntime",
    "RuntimeLogTail",
    "RuntimeState",
    "find_ollama",
    "is_loopback",
    "local_options",
    "same_model_name",
]
