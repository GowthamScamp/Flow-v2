"""Secrets must stay out of logs and diagnostic/error surfaces."""

from __future__ import annotations

import io
import logging
from types import SimpleNamespace

import pytest
from fastapi import FastAPI, HTTPException
from starlette.testclient import TestClient

from app.audit import redact_sensitive
from app.main import app as production_app
from app.settings.secrets import MemorySecretStore

PLANTED_KEY = "sk-ant-" + "redaction-fixture-123456789"


@pytest.mark.parametrize(
    "message",
    [
        "Authorization: Basic dXNlcjpwbGFudGVk",
        '{"api_key": "unprefixed-private-value"}',
        "Cookie: session=private-cookie-value",
    ],
)
def test_header_and_json_string_credentials_are_redacted(message):
    output = redact_sensitive(message)
    assert "[REDACTED]" in output
    assert message.split(":", 1)[1].strip() not in output


def test_backend_log_arguments_and_tracebacks_are_redacted():
    output = io.StringIO()
    handler = logging.StreamHandler(output)
    logger = logging.getLogger("third_party.redaction_fixture")
    logger.addHandler(handler)
    try:
        logger.warning("provider refused %s", PLANTED_KEY)
        try:
            raise RuntimeError("Authorization: Bearer " + PLANTED_KEY)
        except RuntimeError:
            logger.exception("request failed")
        assert PLANTED_KEY not in output.getvalue()
        assert "RuntimeError" in output.getvalue()
        assert "request failed" in output.getvalue()
    finally:
        logger.removeHandler(handler)


def test_credentials_from_the_store_are_redacted_without_a_known_prefix():
    secret = "opaque-secret-fixture-928173645"
    store = MemorySecretStore()
    reference = store.put(secret)
    assert store.get(reference) == secret
    assert secret not in redact_sensitive(f"upstream rejected {secret}")


def test_http_error_details_and_headers_are_redacted():
    app = FastAPI(exception_handlers=production_app.exception_handlers)

    @app.get("/failure")
    async def failure():
        raise HTTPException(
            502,
            detail={"code": "provider_error", "message": PLANTED_KEY},
            headers={"X-Upstream-Error": PLANTED_KEY},
        )

    with TestClient(app) as client:
        response = client.get("/failure")
    assert response.status_code == 502
    assert PLANTED_KEY not in response.text
    assert PLANTED_KEY not in str(response.headers)


@pytest.mark.asyncio
async def test_unexpected_turn_failures_have_a_friendly_wire_message():
    from app.ws import _guarded_run

    failures = []

    async def run_prompt(_text):
        raise RuntimeError("internal provider detail " + PLANTED_KEY)

    async def fail_run(message):
        failures.append(message)

    conn = SimpleNamespace(run_prompt=run_prompt, fail_run=fail_run, detached=False)
    await _guarded_run(conn, "hello")
    assert len(failures) == 1
    assert PLANTED_KEY not in failures[0]
    assert "internal provider detail" not in failures[0]
    assert "try again" in failures[0].lower()


@pytest.mark.asyncio
async def test_persistence_failure_has_a_friendly_wire_message(monkeypatch):
    from app.ws import _Connection

    messages = []

    async def send(_conn, event_type, payload):
        messages.append((event_type, payload))

    monkeypatch.setattr(_Connection, "send", send)
    conn = object.__new__(_Connection)
    conn._retain_history = True
    conn._persisted = 0
    conn._session_id = "fixture"
    conn._loop = SimpleNamespace(history=["unsaved message"])

    async def append_many(_session_id, _messages):
        raise OSError("disk detail " + PLANTED_KEY)

    conn._store = SimpleNamespace(append_many=append_many)
    await conn._persist_tail()
    assert messages[0][1]["code"] == "persistence_error"
    assert PLANTED_KEY not in str(messages)
    assert "disk detail" not in str(messages)


def test_unexpected_socket_startup_details_are_hidden(tmp_path, monkeypatch):
    import app.config as config_module
    import app.ws as ws_module
    from app import services

    monkeypatch.setenv("DATA_DIR", str(tmp_path))
    monkeypatch.setattr(config_module, "config", config_module.load_config())

    def explode(*_args, **_kwargs):
        raise RuntimeError("internal startup detail " + PLANTED_KEY)

    monkeypatch.setattr(ws_module, "_build_for_mode", explode)
    services.reset_services()
    try:
        with TestClient(production_app) as client:
            created = client.post("/api/v1/sessions", json={"mode": "skeleton"})
            assert created.status_code == 201
            with client.websocket_connect(
                f"/api/v2/ws?session_id={created.json()['id']}"
            ) as socket:
                event = socket.receive_json()
        assert event["payload"]["code"] == "session_start_failed"
        assert "internal startup detail" not in str(event)
        assert PLANTED_KEY not in str(event)
        assert "Settings" in event["payload"]["message"]
    finally:
        services.reset_services()


def test_existing_diagnostic_audit_export_re_redacts_legacy_entries(tmp_path):
    import json

    from app.audit import AuditLog

    path = tmp_path / "audit.log"
    path.write_text(
        json.dumps({"event": "legacy_error", "message": PLANTED_KEY}) + "\n",
        encoding="utf-8",
    )
    log = AuditLog(path)
    exported = "".join(log.iter_jsonl())
    assert PLANTED_KEY not in exported
    assert "[REDACTED]" in exported


@pytest.mark.asyncio
async def test_provider_test_failure_and_persisted_health_are_redacted(
    tmp_path, monkeypatch
):
    from app.llm.errors import ProviderConnectionError
    from app.llm.provider_service import ProviderRuntimeService
    from app.settings import ProviderProfileCreate, SettingsService, SettingsStore

    service = SettingsService(
        SettingsStore(tmp_path / "settings.db"), MemorySecretStore()
    )
    profile = service.create_provider(
        ProviderProfileCreate(
            id="fixture", name="Ollama", kind="ollama", model="fixture"
        )
    )
    runtime = ProviderRuntimeService(service)

    async def fail(_provider_id):
        raise ProviderConnectionError("provider rejected " + PLANTED_KEY)

    monkeypatch.setattr(runtime, "list_models", fail)
    result = await runtime.test_provider(profile.id)
    assert result.ok is False
    assert PLANTED_KEY not in result.message
    assert PLANTED_KEY not in (service.store.get_provider(profile.id).last_error or "")


def test_legacy_provider_health_is_redacted_when_read(tmp_path):
    from app.settings import ProviderProfileCreate, SettingsService, SettingsStore

    service = SettingsService(
        SettingsStore(tmp_path / "settings.db"), MemorySecretStore()
    )
    public = service.create_provider(
        ProviderProfileCreate(
            id="fixture", name="Ollama", kind="ollama", model="fixture"
        )
    )
    stored = service.store.get_provider(public.id)
    stored.last_error = "legacy failure " + PLANTED_KEY
    service.store.save_provider(stored)
    assert PLANTED_KEY not in (service.get_provider(public.id).last_error or "")


@pytest.mark.asyncio
async def test_vector_health_errors_are_redacted():
    from app.memory.vector import UnavailableQdrantVectorStore

    store = UnavailableQdrantVectorStore("connection failed " + PLANTED_KEY)
    assert PLANTED_KEY not in str(await store.health())


@pytest.mark.asyncio
async def test_runtime_log_secrets_split_at_a_line_cap_are_never_retained(monkeypatch):
    import asyncio

    from app.llm import vllm_runtime

    monkeypatch.setattr(vllm_runtime, "_LOG_READ_CHUNK_BYTES", 7)

    stream = asyncio.StreamReader()
    stream.feed_data(
        (
            "x" * (vllm_runtime._LOG_MAX_LINE_CHARS - 5) + PLANTED_KEY + "\nsafe\n"
        ).encode()
    )
    stream.feed_eof()
    runtime = vllm_runtime._Runtime(provider_id="fixture")
    supervisor = vllm_runtime.VllmRuntimeSupervisor(None)
    await supervisor._read_stream(stream, runtime, "stderr")
    assert not any(
        "sk-ant" in line or "redaction-fixture" in line for line in runtime.logs
    )
    assert runtime.logs[-1] == "[stderr] safe"


def test_background_operation_errors_are_redacted_on_load_and_assignment():
    from app.operations.models import OperationRecord

    record = OperationRecord(
        kind="ollama_pull", provider_id="fixture", target="fixture", error=PLANTED_KEY
    )
    assert PLANTED_KEY not in (record.error or "")
    record.error = "new error " + PLANTED_KEY
    assert PLANTED_KEY not in record.model_dump_json()
