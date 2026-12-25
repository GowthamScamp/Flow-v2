"""The local model is started, loaded once, kept, and unloaded (ADR-036)."""

from __future__ import annotations

import asyncio
import sys

import pytest

from app.llm.errors import ProviderConnectionError
from app.llm.factory import build_provider_client, client_options, keep_alive_for
from app.llm.ollama_runtime import LocalOptions, OllamaRuntime, local_options
from app.settings import AppSettings, ProviderProfile
from tests.ollama_fakes import FakeOllama

PROFILE = ProviderProfile(
    id="local",
    name="Ollama",
    kind="ollama",
    base_url="http://127.0.0.1:11434",
    model="m",
    context_window=262_144,
)
OPTIONS = LocalOptions(num_ctx=32_768, keep_alive=-1, start_server=False)


def _runtime(tmp_path, fake: FakeOllama, *, locate=lambda: None) -> OllamaRuntime:
    return OllamaRuntime(tmp_path, http=fake.client(), locate=locate)


# -- one set of options for every caller ---------------------------------------


def test_every_caller_sends_the_same_context_and_keep_alive():
    settings = AppSettings()
    options = local_options(PROFILE, settings)

    # The conversation budget, not the model's 262k maximum.
    assert options.num_ctx == settings.agent.context_window == 32_768
    assert options.keep_alive == -1
    assert client_options(settings, PROFILE) == {
        "context_limit": 32_768,
        "keep_alive": -1,
        "think_by_default": False,
    }


def _cloud(**update: object) -> ProviderProfile:
    return PROFILE.model_copy(update=update)


@pytest.mark.parametrize(
    ("general", "local", "window", "expected"),
    [
        # Raised for a cloud model's sake, the one limit made a 2B model on this
        # computer reserve 6.4 GB (2026-12-25).
        (123_333, 32_768, 262_144, 32_768),
        (123_333, 65_536, 262_144, 65_536),
        # The lowest wins, whichever it is.
        (16_384, 32_768, 262_144, 16_384),
        (123_333, 32_768, 8_192, 8_192),
    ],
)
def test_a_model_on_this_computer_has_a_limit_of_its_own(
    general, local, window, expected
):
    settings = AppSettings()
    settings.agent.context_window = general
    settings.local_models.context_window = local
    profile = PROFILE.model_copy(update={"context_window": window})

    # The preload and every request agree, or Ollama loads the model again.
    assert local_options(profile, settings).num_ctx == expected
    client = build_provider_client(profile, **client_options(settings, profile))
    assert client._context_window == expected


@pytest.mark.parametrize(
    "profile",
    [
        _cloud(model="glm-5:cloud"),
        _cloud(model="gpt-oss:120b-cloud"),
        ProviderProfile(
            id="cloud",
            name="OpenRouter",
            kind="openrouter",
            model="anthropic/claude",
            context_window=262_144,
        ),
    ],
)
def test_a_cloud_model_keeps_the_general_limit(profile):
    settings = AppSettings()
    settings.agent.context_window = 123_333

    assert client_options(settings, profile)["context_limit"] == 123_333


def test_settings_saved_before_the_limit_existed_get_the_default():
    saved = AppSettings().model_dump(mode="json")
    del saved["local_models"]["context_window"]

    assert AppSettings.model_validate(saved).local_models.context_window == 32_768


@pytest.mark.parametrize(
    ("choice", "keep_alive"),
    [("until_close", -1), ("until_unloaded", -1), ("30m", "30m"), ("5m", "5m")],
)
def test_keep_loaded_choices_map_to_ollama_keep_alive(choice, keep_alive):
    settings = AppSettings()
    settings.local_models.keep_loaded = choice

    assert keep_alive_for(settings) == keep_alive


@pytest.mark.asyncio
async def test_a_conversation_request_carries_the_shared_options():
    fake = FakeOllama()
    async with fake.client() as http:
        client = build_provider_client(
            PROFILE, http_client=http, **client_options(AppSettings(), PROFILE)
        )
        async for _ in client.stream(_request()):
            pass

    [body] = fake.bodies("/api/chat")
    assert body["options"]["num_ctx"] == 32_768
    assert body["keep_alive"] == -1


# -- status -------------------------------------------------------------------


@pytest.mark.asyncio
async def test_status_says_why_nothing_answers(tmp_path):
    fake = FakeOllama(running=False)

    missing = await _runtime(tmp_path, fake).status(PROFILE)
    installed = await _runtime(tmp_path, fake, locate=lambda: "ollama").status(PROFILE)

    assert missing.state == "offline"
    assert "Install it from ollama.com" in (missing.message or "")
    assert installed.state == "offline"
    assert "Flow starts it" in (installed.message or "")


@pytest.mark.asyncio
async def test_status_reports_a_loaded_model_and_its_memory(tmp_path):
    fake = FakeOllama()
    runtime = _runtime(tmp_path, fake)
    assert (await runtime.status(PROFILE)).state == "unloaded"

    await runtime.ensure_loaded(PROFILE, OPTIONS, reason="user")
    status = await runtime.status(PROFILE)

    assert status.state == "ready"
    assert status.context_length == 32_768
    assert status.size_bytes == 2_000
    assert status.vram_bytes == 0


@pytest.mark.asyncio
async def test_an_openrouter_profile_is_always_ready(tmp_path):
    cloud = ProviderProfile(
        name="OpenRouter", kind="openrouter", model="openrouter/free"
    )

    status = await _runtime(tmp_path, FakeOllama()).status(cloud)

    assert status.state == "ready"
    assert status.kind.value == "openrouter"


# -- loading ------------------------------------------------------------------


@pytest.mark.asyncio
async def test_concurrent_requests_share_one_load(tmp_path):
    fake = FakeOllama()
    runtime = _runtime(tmp_path, fake)

    await asyncio.gather(
        runtime.ensure_loaded(PROFILE, OPTIONS, reason="startup"),
        runtime.ensure_loaded(PROFILE, OPTIONS, reason="turn"),
        runtime.ensure_loaded(PROFILE, OPTIONS, reason="prepare"),
    )

    loads = fake.bodies("/api/generate")
    assert len(loads) == 1
    # The load evaluates one token, so the GPU's one-time setup is paid here
    # rather than by the user's first message.
    assert loads[0] == {
        "model": "m",
        "keep_alive": -1,
        "prompt": ".",
        "options": {"num_ctx": 32_768, "num_predict": 1},
        "stream": False,
    }


@pytest.mark.asyncio
async def test_a_loaded_model_is_not_loaded_again_unless_its_context_differs(
    tmp_path,
):
    fake = FakeOllama()
    fake.loaded["m"] = 32_768
    runtime = _runtime(tmp_path, fake)

    await runtime.ensure_loaded(PROFILE, OPTIONS, reason="turn")
    assert fake.bodies("/api/generate") == []

    fake.loaded["m"] = 262_144
    await runtime.ensure_loaded(PROFILE, OPTIONS, reason="turn")
    assert len(fake.bodies("/api/generate")) == 1


@pytest.mark.asyncio
async def test_loading_reports_each_step(tmp_path):
    seen: list[tuple[str, str]] = []

    async def record(state, message):
        seen.append((state, message))

    await _runtime(tmp_path, FakeOllama()).ensure_loaded(
        PROFILE, OPTIONS, reason="turn", on_status=record
    )

    assert seen == [("loading", "Loading m into memory…"), ("ready", "m is ready.")]


@pytest.mark.asyncio
async def test_a_missing_model_and_a_failed_load_say_why(tmp_path):
    fake = FakeOllama(models=())
    with pytest.raises(ProviderConnectionError) as missing:
        await _runtime(tmp_path, fake).ensure_loaded(PROFILE, OPTIONS, reason="user")
    assert missing.value.code == "model_missing"

    fake = FakeOllama()
    fake.load_status = 500
    fake.load_error = "model requires more system memory (6 GiB) than is available"
    with pytest.raises(ProviderConnectionError) as failed:
        await _runtime(tmp_path, fake).ensure_loaded(PROFILE, OPTIONS, reason="user")
    assert failed.value.code == "model_out_of_memory"
    assert "more system memory" in str(failed.value)


# -- unloading ------------------------------------------------------------------


@pytest.mark.asyncio
async def test_unload_is_remembered_until_a_message_or_load(tmp_path):
    fake = FakeOllama()
    runtime = _runtime(tmp_path, fake)
    await runtime.ensure_loaded(PROFILE, OPTIONS, reason="startup")

    status = await runtime.unload(PROFILE)

    assert status.state == "unloaded"
    assert status.unloaded_by_user is True
    assert fake.bodies("/api/generate")[-1] == {
        "model": "m",
        "keep_alive": 0,
        "stream": False,
    }
    # Neither a restart's preload nor opening a conversation brings it back...
    assert await runtime.ensure_loaded(PROFILE, OPTIONS, reason="startup") is False
    assert await runtime.ensure_loaded(PROFILE, OPTIONS, reason="prepare") is False
    assert "m" not in fake.loaded
    # ...but a message does.
    assert await runtime.ensure_loaded(PROFILE, OPTIONS, reason="turn") is True
    assert fake.loaded["m"] == 32_768
    assert (await runtime.status(PROFILE)).unloaded_by_user is False


@pytest.mark.asyncio
async def test_exit_unloads_what_flow_kept_only_when_asked(tmp_path):
    fake = FakeOllama()
    runtime = _runtime(tmp_path, fake)
    await runtime.ensure_loaded(PROFILE, OPTIONS, reason="turn")

    await runtime.shutdown(unload=True)

    assert "m" not in fake.loaded

    fake = FakeOllama()
    kept = _runtime(tmp_path, fake)
    await kept.ensure_loaded(PROFILE, OPTIONS, reason="turn")
    await kept.shutdown(unload=False)
    assert fake.loaded == {"m": 32_768}


@pytest.mark.asyncio
async def test_a_model_kept_for_minutes_is_not_unloaded_at_exit(tmp_path):
    fake = FakeOllama()
    runtime = _runtime(tmp_path, fake)
    minutes = LocalOptions(num_ctx=32_768, keep_alive="30m", start_server=False)
    await runtime.ensure_loaded(PROFILE, minutes, reason="turn")

    await runtime.shutdown(unload=True)

    assert fake.loaded == {"m": 32_768}


# -- starting the server --------------------------------------------------------


@pytest.mark.asyncio
async def test_nothing_is_started_when_starting_is_off(tmp_path):
    fake = FakeOllama(running=False)
    with pytest.raises(ProviderConnectionError) as refused:
        await _runtime(tmp_path, fake, locate=lambda: sys.executable).ensure_server(
            PROFILE, start=False
        )
    assert refused.value.code == "ollama_unavailable"


@pytest.mark.asyncio
async def test_a_missing_install_is_reported_not_retried(tmp_path):
    fake = FakeOllama(running=False)
    with pytest.raises(ProviderConnectionError) as missing:
        await _runtime(tmp_path, fake).ensure_server(PROFILE, start=True)
    assert missing.value.code == "ollama_not_installed"


@pytest.mark.asyncio
async def test_a_server_that_exits_at_once_is_reported_with_its_log(tmp_path):
    # `python serve` exits at once: there is no script called "serve".
    fake = FakeOllama(running=False)
    runtime = _runtime(tmp_path, fake, locate=lambda: sys.executable)

    with pytest.raises(ProviderConnectionError) as failed:
        await runtime.ensure_server(PROFILE, start=True)

    assert failed.value.code == "ollama_start_failed"
    assert "serve" in str(failed.value)
    assert (tmp_path / "logs" / "ollama-serve.log").is_file()
    await runtime.shutdown(unload=False)


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("base_url", "host"),
    [
        ("http://127.0.0.1:11434", "127.0.0.1:11434"),
        # Without brackets Ollama cannot tell the address from the port (B-104).
        ("http://[::1]:11436", "[::1]:11436"),
    ],
)
async def test_a_server_flow_starts_gets_its_address_and_the_gpu(
    tmp_path, monkeypatch, base_url, host
):
    # `python serve` runs ./serve: a stand-in that prints what it was given.
    monkeypatch.chdir(tmp_path)
    (tmp_path / "serve").write_text(
        "import os\n"
        "print('HOST=' + os.environ.get('OLLAMA_HOST', ''))\n"
        "print('IGPU=' + os.environ.get('OLLAMA_IGPU_ENABLE', ''))\n",
        encoding="utf-8",
    )
    fake = FakeOllama(running=False)
    runtime = _runtime(tmp_path / "data", fake, locate=lambda: sys.executable)
    profile = PROFILE.model_copy(update={"base_url": base_url})

    with pytest.raises(ProviderConnectionError):
        await runtime.ensure_server(profile, start=True, integrated_gpu=True)

    log = (tmp_path / "data" / "logs" / "ollama-serve.log").read_text(encoding="utf-8")
    assert f"HOST={host}" in log
    assert "IGPU=1" in log


@pytest.mark.asyncio
async def test_a_server_flow_starts_gets_no_credentials(tmp_path, monkeypatch):
    """The launch token and provider keys stay in the backend (B-102)."""

    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("FLOW_AUTH_TOKEN", "launch-token-value")
    monkeypatch.setenv("OPENROUTER_API_KEY", "sk-or-key-value")
    monkeypatch.setenv("OLLAMA_MODELS", str(tmp_path / "models"))
    (tmp_path / "serve").write_text(
        "import os\n"
        "print('TOKEN=' + os.environ.get('FLOW_AUTH_TOKEN', ''))\n"
        "print('KEY=' + os.environ.get('OPENROUTER_API_KEY', ''))\n"
        "print('MODELS=' + os.environ.get('OLLAMA_MODELS', ''))\n",
        encoding="utf-8",
    )
    fake = FakeOllama(running=False)
    runtime = _runtime(tmp_path / "data", fake, locate=lambda: sys.executable)

    with pytest.raises(ProviderConnectionError):
        await runtime.ensure_server(PROFILE, start=True)

    log = (tmp_path / "data" / "logs" / "ollama-serve.log").read_text(encoding="utf-8")
    assert "launch-token-value" not in log
    assert "sk-or-key-value" not in log
    # Ollama's own settings still reach it.
    assert f"MODELS={tmp_path / 'models'}" in log


def _slow_server(tmp_path) -> None:
    """A stand-in `serve` that never answers and records each start."""

    (tmp_path / "serve").write_text(
        "import pathlib, time\n"
        "with pathlib.Path('starts.txt').open('a') as handle:\n"
        "    handle.write('start\\n')\n"
        "time.sleep(20)\n",
        encoding="utf-8",
    )


@pytest.mark.asyncio
async def test_a_slow_server_is_waited_for_not_started_twice(tmp_path, monkeypatch):
    """A second start used to orphan the first server, which outlived Flow (B-103)."""

    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr("app.llm.ollama_runtime.SERVER_START_SECONDS", 0.5)
    _slow_server(tmp_path)
    runtime = _runtime(
        tmp_path / "data", FakeOllama(running=False), locate=lambda: sys.executable
    )

    for _ in range(2):
        with pytest.raises(ProviderConnectionError):
            await runtime.ensure_server(PROFILE, start=True)
    server = runtime._servers[PROFILE.base_url or ""]
    await runtime.shutdown(unload=False)

    starts = (tmp_path / "starts.txt").read_text(encoding="utf-8").splitlines()
    assert starts == ["start"]
    assert server.process.returncode is not None


@pytest.mark.asyncio
async def test_stopping_the_server_is_bounded_like_the_unload(tmp_path, monkeypatch):
    """Exit must fit in the desktop's wait, on POSIX too (B-105)."""

    from app.llm import ollama_runtime
    from app.process_tree import terminate_process_tree

    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(ollama_runtime, "SERVER_START_SECONDS", 0.5)
    _slow_server(tmp_path)
    graces: list[float] = []

    async def stop(process, *, graceful_timeout=10.0):
        graces.append(graceful_timeout)
        return await terminate_process_tree(process, graceful_timeout=graceful_timeout)

    monkeypatch.setattr(ollama_runtime, "terminate_process_tree", stop)
    runtime = _runtime(
        tmp_path / "data", FakeOllama(running=False), locate=lambda: sys.executable
    )
    with pytest.raises(ProviderConnectionError):
        await runtime.ensure_server(PROFILE, start=True)

    await runtime.shutdown(unload=False)

    assert graces == [ollama_runtime.SHUTDOWN_SECONDS]


_INTEGRATED = (
    'level=INFO source=types.go:32 msg="inference compute" id=0 library=Vulkan '
    'name=Vulkan0 description="Intel(R) Arc(TM) Graphics" type=iGPU total="8.8 GiB"'
)
_DISCRETE = (
    'level=INFO source=types.go:32 msg="inference compute" id=GPU-1 library=CUDA '
    'name=CUDA0 description="NVIDIA GeForce RTX 4060 Laptop GPU" type=discrete '
    'total="8.0 GiB"'
)


def _discovering_server(tmp_path, *, discrete: bool) -> None:
    """A stand-in `serve` that lists its GPUs as Ollama does, then answers."""

    devices = [_DISCRETE] if discrete else []
    (tmp_path / "serve").write_text(
        "import os, pathlib, time\n"
        "igpu = os.environ.get('OLLAMA_IGPU_ENABLE', '')\n"
        "with pathlib.Path('starts.txt').open('a') as handle:\n"
        "    handle.write('IGPU=' + igpu + '\\n')\n"
        f"devices = {devices!r} + ([{_INTEGRATED!r}] if igpu else [])\n"
        "print('\\n'.join(devices), flush=True)\n"
        "pathlib.Path('answering.txt').write_text('yes')\n"
        "time.sleep(20)\n",
        encoding="utf-8",
    )


class _StartedOllama(FakeOllama):
    """Answers once the newest stand-in server has listed its devices."""

    def __init__(self, answering) -> None:
        super().__init__(running=False)
        self.answering = answering

    async def handle(self, request):
        self.running = self.answering.is_file()
        return await super().handle(request)


def _discovering_runtime(
    tmp_path, monkeypatch
) -> tuple[OllamaRuntime, list[asyncio.subprocess.Process]]:
    """A runtime whose fake answers only for the server it started last."""

    answering = tmp_path / "answering.txt"
    runtime = _runtime(
        tmp_path / "data", _StartedOllama(answering), locate=lambda: sys.executable
    )
    spawned: list[asyncio.subprocess.Process] = []
    spawn = runtime._spawn_server

    async def record(base_url, *, integrated_gpu):
        answering.unlink(missing_ok=True)
        server = await spawn(base_url, integrated_gpu=integrated_gpu)
        spawned.append(server.process)
        return server

    monkeypatch.setattr(runtime, "_spawn_server", record)
    return runtime, spawned


def _starts(tmp_path) -> list[str]:
    return (tmp_path / "starts.txt").read_text(encoding="utf-8").splitlines()


@pytest.mark.asyncio
async def test_a_discrete_gpu_keeps_the_model_off_the_integrated_one(
    tmp_path, monkeypatch
):
    """Ollama gives a model to the GPU reporting the most memory, and an
    integrated GPU reports the RAM it shares: beside a discrete GPU it could
    take the model and run it several times slower (B-112)."""

    monkeypatch.chdir(tmp_path)
    _discovering_server(tmp_path, discrete=True)
    runtime, spawned = _discovering_runtime(tmp_path, monkeypatch)

    await runtime.ensure_server(PROFILE, start=True, integrated_gpu=True)
    starts = _starts(tmp_path)
    server = runtime._servers[PROFILE.base_url or ""]
    await runtime.shutdown(unload=False)

    assert starts == ["IGPU=1", "IGPU="]
    assert server.process is spawned[1]
    assert all(process.returncode is not None for process in spawned)


@pytest.mark.asyncio
async def test_an_integrated_gpu_alone_is_used_without_a_restart(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    _discovering_server(tmp_path, discrete=False)
    runtime, spawned = _discovering_runtime(tmp_path, monkeypatch)

    await runtime.ensure_server(PROFILE, start=True, integrated_gpu=True)
    starts = _starts(tmp_path)
    await runtime.shutdown(unload=False)

    assert starts == ["IGPU=1"]
    assert len(spawned) == 1


@pytest.mark.asyncio
async def test_a_caller_waits_for_a_start_under_way_even_once_it_answers(
    tmp_path, monkeypatch
):
    """A turn must not load the model on a server that is about to restart."""

    from app.llm import ollama_runtime

    monkeypatch.chdir(tmp_path)
    _discovering_server(tmp_path, discrete=True)
    runtime, _ = _discovering_runtime(tmp_path, monkeypatch)
    stopping = asyncio.Event()
    stop = ollama_runtime.terminate_process_tree

    async def slow_stop(process, *, graceful_timeout=10.0):
        stopping.set()
        await asyncio.sleep(0.3)
        return await stop(process, graceful_timeout=graceful_timeout)

    monkeypatch.setattr(ollama_runtime, "terminate_process_tree", slow_stop)
    starting = asyncio.create_task(
        runtime.ensure_server(PROFILE, start=True, integrated_gpu=True)
    )
    await asyncio.wait_for(stopping.wait(), timeout=10)
    # The first server still answers here, yet the start is not over.
    await runtime.ensure_server(PROFILE, start=True, integrated_gpu=True)
    starts = _starts(tmp_path)
    await starting
    await runtime.shutdown(unload=False)

    assert starts == ["IGPU=1", "IGPU="]


@pytest.mark.asyncio
async def test_an_executable_that_cannot_run_is_a_start_failure(tmp_path):
    fake = FakeOllama(running=False)
    missing = str(tmp_path / "no-such-ollama.exe")
    runtime = _runtime(tmp_path, fake, locate=lambda: missing)

    with pytest.raises(ProviderConnectionError) as failed:
        await runtime.ensure_server(PROFILE, start=True)

    assert failed.value.code == "ollama_start_failed"


@pytest.mark.asyncio
async def test_a_remote_address_is_never_started(tmp_path):
    fake = FakeOllama(running=False)
    remote = PROFILE.model_copy(update={"base_url": "http://192.0.2.10:11434"})
    with pytest.raises(ProviderConnectionError) as refused:
        await _runtime(tmp_path, fake, locate=lambda: sys.executable).ensure_server(
            remote, start=True
        )
    assert refused.value.code == "ollama_unavailable"


def _request():
    from app.agent.events import ChatMessage
    from app.llm.base import CompletionRequest

    return CompletionRequest(messages=[ChatMessage(role="user", content="hi")])


# -- a server Flow starts ends with Flow ------------------------------------------


@pytest.mark.skipif(sys.platform != "win32", reason="Job Objects")
async def test_a_server_flow_starts_is_tied_to_flow_without_a_memory_limit(
    tmp_path, monkeypatch
):
    import win32job

    monkeypatch.chdir(tmp_path)
    runtime, _ = _discovering_runtime(tmp_path, monkeypatch)
    _discovering_server(tmp_path, discrete=False)
    await runtime.ensure_server(PROFILE, start=True)

    [server] = runtime._servers.values()
    try:
        limits = win32job.QueryInformationJobObject(
            server.tie, win32job.JobObjectExtendedLimitInformation
        )["BasicLimitInformation"]["LimitFlags"]
        # A model may rightly take most of the memory: only the ending is tied.
        assert limits == win32job.JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE
    finally:
        await runtime.shutdown(unload=False)
