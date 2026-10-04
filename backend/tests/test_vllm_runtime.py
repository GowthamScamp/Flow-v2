from __future__ import annotations

import asyncio
from pathlib import Path

import httpx
import pytest
from pydantic import ValidationError

from app.llm import vllm_runtime as runtime_module
from app.llm.vllm_runtime import VllmRuntimeSupervisor
from app.settings import (
    MemorySecretStore,
    ProviderProfileCreate,
    SettingsService,
    SettingsStore,
    SettingsValidationError,
    VllmRuntimeConfig,
)


def _model_folder(tmp_path: Path) -> Path:
    model = tmp_path / "model folder"
    model.mkdir()
    (model / "config.json").write_text("{}", encoding="utf-8")
    (model / "tokenizer.json").write_text("{}", encoding="utf-8")
    (model / "model-00001-of-00001.safetensors").write_bytes(b"weights")
    return model


def _service(tmp_path: Path, model: Path, **runtime_overrides) -> SettingsService:
    service = SettingsService(
        SettingsStore(tmp_path / "settings.db"),
        MemorySecretStore(),
    )
    service.create_provider(
        ProviderProfileCreate(
            id="vllm",
            name="Managed vLLM",
            kind="vllm",
            model="friday-local",
            runtime=VllmRuntimeConfig(
                mode="managed",
                model_path=model,
                served_model_name="friday-local",
                **runtime_overrides,
            ),
        )
    )
    return service


def test_vllm_model_validation_accepts_a_safetensors_file_and_normalizes_parent(
    tmp_path,
):
    model = _model_folder(tmp_path)
    selected = VllmRuntimeSupervisor.validate_model_path(
        model / "model-00001-of-00001.safetensors"
    )
    assert selected == model.resolve()


def test_vllm_model_validation_requires_config_weights_and_tokenizer(tmp_path):
    model = tmp_path / "incomplete"
    model.mkdir()
    with pytest.raises(SettingsValidationError, match=r"config\.json"):
        VllmRuntimeSupervisor.validate_model_path(model)
    (model / "config.json").write_text("{}", encoding="utf-8")
    with pytest.raises(SettingsValidationError, match="safetensors"):
        VllmRuntimeSupervisor.validate_model_path(model)
    (model / "model.safetensors").write_bytes(b"x")
    with pytest.raises(SettingsValidationError, match="tokenizer"):
        VllmRuntimeSupervisor.validate_model_path(model)


def test_vllm_runtime_schema_rejects_command_like_identifiers():
    with pytest.raises(ValidationError):
        VllmRuntimeConfig(mode="managed", served_model_name="model; calc.exe")
    with pytest.raises(ValidationError):
        VllmRuntimeConfig(mode="managed", tool_call_parser="parser;touch")
    with pytest.raises(ValidationError):
        VllmRuntimeConfig(mode="managed", reasoning_parser="parser;touch")
    with pytest.raises(ValidationError):
        VllmRuntimeConfig(mode="managed", wsl_distribution="--exec")


def test_external_vllm_discards_managed_only_fields(tmp_path):
    runtime = VllmRuntimeConfig(
        mode="external",
        model_path=tmp_path,
        chat_template_path=tmp_path / "template.jinja",
        tool_call_parser="hermes",
        reasoning_parser="qwen3",
        tensor_parallel_size=4,
        wsl_distribution="Ubuntu",
    )
    assert runtime.model_path is None
    assert runtime.chat_template_path is None
    assert runtime.tool_call_parser is None
    assert runtime.reasoning_parser is None
    assert runtime.tensor_parallel_size == 1
    assert runtime.wsl_distribution is None


@pytest.mark.asyncio
async def test_native_linux_command_uses_separate_argv_for_model_path(
    tmp_path, monkeypatch
):
    model = _model_folder(tmp_path)
    service = _service(
        tmp_path,
        model,
        tool_call_parser="hermes",
        reasoning_parser="qwen3",
    )
    supervisor = VllmRuntimeSupervisor(service)
    profile = service.get_provider_profile("vllm")
    monkeypatch.setattr(runtime_module, "_is_windows", lambda: False)
    monkeypatch.setattr(runtime_module.shutil, "which", lambda name: "/usr/bin/vllm")
    monkeypatch.setattr(runtime_module, "_free_loopback_port", lambda: 45123)

    command, args = await supervisor._command(profile, model)

    assert command == "/usr/bin/vllm"
    assert args[:2] == ["serve", str(model)]
    assert args[args.index("--host") + 1] == "127.0.0.1"
    assert args[args.index("--port") + 1] == "45123"
    assert args[args.index("--tool-call-parser") + 1] == "hermes"
    assert args[args.index("--reasoning-parser") + 1] == "qwen3"
    assert str(model) in args


@pytest.mark.asyncio
async def test_windows_command_uses_wsl_without_shell_composition(
    tmp_path, monkeypatch
):
    model = _model_folder(tmp_path)
    service = _service(tmp_path, model, wsl_distribution="Ubuntu 24.04")
    supervisor = VllmRuntimeSupervisor(service)
    profile = service.get_provider_profile("vllm")
    monkeypatch.setattr(runtime_module, "_is_windows", lambda: True)
    monkeypatch.setattr(
        runtime_module.shutil, "which", lambda name: "C:\\Windows\\wsl.exe"
    )
    monkeypatch.setattr(runtime_module, "_free_loopback_port", lambda: 45124)

    async def translated(_executable, _prefix, path):
        assert path == model
        return "/mnt/c/model folder"

    async def available(_executable, prefix):
        assert prefix == ["-d", "Ubuntu 24.04"]

    monkeypatch.setattr(runtime_module, "_wsl_path", translated)
    monkeypatch.setattr(runtime_module, "_require_wsl_vllm", available)

    command, args = await supervisor._command(profile, model)

    assert command == "C:\\Windows\\wsl.exe"
    assert args[:5] == ["-d", "Ubuntu 24.04", "--", "vllm", "serve"]
    assert args[5] == "/mnt/c/model folder"
    assert all("vllm serve" not in item for item in args)


def test_vllm_chat_template_must_be_bounded_utf8_text(tmp_path):
    missing = tmp_path / "missing.jinja"
    with pytest.raises(SettingsValidationError, match="does not exist"):
        VllmRuntimeSupervisor.validate_chat_template(missing)
    template = tmp_path / "template.jinja"
    template.write_text("", encoding="utf-8")
    with pytest.raises(SettingsValidationError, match="empty"):
        VllmRuntimeSupervisor.validate_chat_template(template)
    template.write_text("{{ messages }}", encoding="utf-8")
    assert VllmRuntimeSupervisor.validate_chat_template(template) == template.resolve()


def _filled_reader(payload: bytes, *, limit: int = 64 * 1024) -> asyncio.StreamReader:
    reader = asyncio.StreamReader(limit=limit)
    reader.feed_data(payload)
    reader.feed_eof()
    return reader


@pytest.mark.asyncio
async def test_readline_is_the_trap_this_reader_avoids():
    """Pin the failure mode: `readline` raises once a line passes the limit.

    An uncaught raise here would kill the reader task, silently end log capture,
    and then let the full pipe block vLLM's next write forever.
    """

    reader = _filled_reader(b"#" * 8_192, limit=1_024)
    with pytest.raises(ValueError):
        await reader.readline()


@pytest.mark.asyncio
async def test_runtime_logs_survive_a_newline_free_stream():
    """A progress bar redrawing without newlines must not kill the reader."""

    supervisor = VllmRuntimeSupervisor(None)
    runtime = runtime_module._Runtime(provider_id="vllm")
    oversized = b"#" * (runtime_module._LOG_MAX_LINE_CHARS * 5)

    await supervisor._read_stream(
        _filled_reader(oversized, limit=1_024), runtime, "stdout"
    )

    assert runtime.logs, "the reader captured nothing"
    assert all(
        len(entry) <= runtime_module._LOG_MAX_LINE_CHARS + len("[stdout] ")
        for entry in runtime.logs
    )
    # Splitting an oversized line can expose credentials across fragment
    # boundaries. Keep draining the pipe, but discard the entire unsafe line.
    assert list(runtime.logs) == ["[stdout] [discarded oversized backend log line]"]


@pytest.mark.asyncio
async def test_runtime_logs_split_on_newlines_and_carriage_returns():
    supervisor = VllmRuntimeSupervisor(None)
    runtime = runtime_module._Runtime(provider_id="vllm")

    await supervisor._read_stream(
        _filled_reader(b"first\nsecond\r\nthird\rfourth"), runtime, "stderr"
    )

    assert list(runtime.logs) == [
        "[stderr] first",
        "[stderr] second",
        "[stderr] third",
        "[stderr] fourth",
    ]


@pytest.mark.asyncio
async def test_runtime_logs_decode_multibyte_split_across_chunks():
    """A UTF-8 sequence straddling a read boundary must not corrupt."""

    supervisor = VllmRuntimeSupervisor(None)
    runtime = runtime_module._Runtime(provider_id="vllm")
    # Force a boundary mid-character: the payload is sized so the reader's
    # chunk cut lands inside a multi-byte sequence.
    payload = ("ok " + "é" * 200 + "\n").encode("utf-8")
    reader = asyncio.StreamReader(limit=64 * 1024)
    reader.feed_data(payload)
    reader.feed_eof()

    monkey_chunk = 7  # deliberately not a multiple of the 2-byte sequence
    original = runtime_module._LOG_READ_CHUNK_BYTES
    try:
        runtime_module._LOG_READ_CHUNK_BYTES = monkey_chunk
        await supervisor._read_stream(reader, runtime, "stdout")
    finally:
        runtime_module._LOG_READ_CHUNK_BYTES = original

    assert list(runtime.logs) == ["[stdout] ok " + "é" * 200]
    assert "�" not in runtime.logs[0]


@pytest.mark.asyncio
async def test_runtime_log_ring_stays_bounded_under_a_flood():
    supervisor = VllmRuntimeSupervisor(None)
    runtime = runtime_module._Runtime(provider_id="vllm")
    flood = b"\n".join(f"line-{index}".encode() for index in range(5_000))

    await supervisor._read_stream(_filled_reader(flood), runtime, "stdout")

    assert len(runtime.logs) == runtime.logs.maxlen
    assert runtime.logs[-1] == "[stdout] line-4999"


@pytest.mark.asyncio
async def test_startup_probe_refuses_an_unbounded_models_body(monkeypatch):
    """Nothing guarantees vLLM owns the recycled loopback port it probes."""

    monkeypatch.setattr(runtime_module, "_READY_RESPONSE_LIMIT_BYTES", 1_024)
    runtime = runtime_module._Runtime(
        provider_id="vllm", base_url="http://127.0.0.1:9/v1"
    )
    runtime.expected_model = "friday-local"

    async def handler(_request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, content=b"{" + b" " * 8_192)

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
        ready, reason = await VllmRuntimeSupervisor._probe_ready(client, runtime)
    assert ready is False
    assert "rejected" in reason


@pytest.mark.asyncio
async def test_startup_probe_accepts_the_expected_served_model():
    runtime = runtime_module._Runtime(
        provider_id="vllm", base_url="http://127.0.0.1:9/v1"
    )
    runtime.expected_model = "friday-local"

    async def handler(request: httpx.Request) -> httpx.Response:
        assert request.headers["accept-encoding"] == "identity"
        return httpx.Response(200, json={"data": [{"id": "friday-local"}]})

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
        ready, reason = await VllmRuntimeSupervisor._probe_ready(client, runtime)
    assert ready is True
    assert reason == ""


@pytest.mark.asyncio
async def test_startup_probe_rejects_a_different_served_model():
    runtime = runtime_module._Runtime(
        provider_id="vllm", base_url="http://127.0.0.1:9/v1"
    )
    runtime.expected_model = "friday-local"

    async def handler(_request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json={"data": [{"id": "some-other-model"}]})

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
        ready, reason = await VllmRuntimeSupervisor._probe_ready(client, runtime)
    assert ready is False
    # The reason must name both sides: a mismatched served model is a
    # configuration error the operator can fix, not a slow start to wait out.
    assert "friday-local" in reason and "some-other-model" in reason


@pytest.mark.asyncio
async def test_startup_probe_reports_a_foreign_listener():
    """A non-vLLM listener must not look like "still loading" for three minutes."""

    runtime = runtime_module._Runtime(
        provider_id="vllm", base_url="http://127.0.0.1:9/v1"
    )
    runtime.expected_model = "friday-local"

    async def handler(_request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, content=b"<html>hello</html>")

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
        ready, reason = await VllmRuntimeSupervisor._probe_ready(client, runtime)
    assert ready is False
    assert "own this port" in reason
