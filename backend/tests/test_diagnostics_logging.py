"""Rotation, correlation, privacy and narrowly scoped disconnect handling."""

from __future__ import annotations

import asyncio
import io
import json
import logging
import zipfile

import pytest
from starlette.testclient import TestClient

from app.main import app


def test_json_logs_rotate_and_redact_structured_fields(tmp_path):
    from app.logging_setup import JsonFormatter, create_file_handler, log_context

    handler = create_file_handler(tmp_path, max_bytes=512, backups=2)
    logger = logging.Logger("diagnostics-test", logging.INFO)
    logger.addHandler(handler)
    try:
        with log_context(
            request_id="request-1", run_id="run-1", session_id="session-1"
        ):
            for index in range(12):
                logger.warning(
                    "diagnostic %s", index, extra={"api_key": "planted-credential"}
                )
        assert isinstance(handler.formatter, JsonFormatter)
        handler.flush()
        files = sorted((tmp_path / "logs").glob("backend.log*"))
        assert len(files) == 3
        for path in files:
            for line in path.read_text(encoding="utf-8").splitlines():
                record = json.loads(line)
                assert record["request_id"] == "request-1"
                assert record["run_id"] == "run-1"
                assert record["session_id"] == "session-1"
                assert "planted-credential" not in line
    finally:
        handler.close()


def test_loop_handler_only_filters_the_known_proactor_disconnect():
    from app.logging_setup import install_loop_exception_handler

    loop = asyncio.new_event_loop()
    forwarded = []
    loop.set_exception_handler(lambda _loop, context: forwarded.append(context))
    dispose = install_loop_exception_handler(loop)
    try:
        failure = ConnectionResetError("remote closed")
        failure.winerror = 10054
        loop.call_exception_handler(
            {
                "exception": failure,
                "message": (
                    "Exception in callback "
                    "_ProactorBasePipeTransport._call_connection_lost()"
                ),
            }
        )
        assert not forwarded
        unrelated = {
            "exception": failure,
            "message": "Exception in callback application_task()",
        }
        loop.call_exception_handler(unrelated)
        assert forwarded == [unrelated]
        unexpected = {
            "exception": RuntimeError("real failure"),
            "message": "real error",
        }
        loop.call_exception_handler(unexpected)
        assert forwarded[-1] == unexpected
    finally:
        dispose()
        loop.close()


def test_diagnostics_export_is_a_redacted_zip_without_transcripts(
    tmp_path, monkeypatch
):
    from app import config as config_module
    from app.audit import register_secret
    from app.services import reset_services

    secret = "opaque-diagnostics-credential"
    register_secret(secret)
    data_dir = tmp_path / "data"
    native_log = tmp_path / "desktop.log"
    monkeypatch.setattr(
        config_module,
        "config",
        config_module.config.model_copy(
            update={"data_dir": data_dir, "desktop_log_path": native_log}
        ),
    )
    (data_dir / "logs").mkdir(parents=True)
    (data_dir / "logs" / "backend.log").write_text(
        f"old failure {secret}\n", encoding="utf-8"
    )
    native_log.write_text(f"Authorization: Bearer {secret}\n", encoding="utf-8")
    reset_services()
    try:
        with TestClient(app) as client:
            response = client.get("/api/v1/diagnostics/export")
        assert response.status_code == 200
        assert response.headers["content-type"] == "application/zip"
        with zipfile.ZipFile(io.BytesIO(response.content)) as archive:
            assert {
                "versions.json",
                "settings.json",
                "health.json",
                "runs.json",
                "logs/desktop.log",
            } <= set(archive.namelist())
            for name in archive.namelist():
                assert name.endswith((".json", ".log"))
                assert secret.encode() not in archive.read(name)
            assert not any(
                ".db" in name or "transcript" in name for name in archive.namelist()
            )
    finally:
        reset_services()


@pytest.mark.asyncio
async def test_log_context_is_isolated_between_runs_and_reset_afterwards():
    from app.logging_setup import JsonFormatter, log_context

    formatter = JsonFormatter()

    async def render(run_id):
        with log_context(run_id=run_id):
            await asyncio.sleep(0)
            return json.loads(
                formatter.format(logging.makeLogRecord({"msg": "progress"}))
            )

    first, second = await asyncio.gather(render("run-a"), render("run-b"))
    assert first["run_id"] == "run-a"
    assert second["run_id"] == "run-b"
    outside = json.loads(formatter.format(logging.makeLogRecord({"msg": "idle"})))
    assert "run_id" not in outside


def test_diagnostic_log_tail_discards_a_clipped_secret_and_outside_paths(tmp_path):
    from app.diagnostics import MAX_LOG_FILE_BYTES, _log_text

    data_dir = tmp_path / "data"
    data_dir.mkdir()
    path = data_dir / "desktop.log"
    secret_suffix = "private-clipped-value"
    path.write_text(
        "Bearer " + "x" * MAX_LOG_FILE_BYTES + secret_suffix + "\nsafe line\n",
        encoding="utf-8",
    )
    content = _log_text(path, data_dir)
    assert content is not None and content.splitlines() == ["safe line"]
    outside = tmp_path / "outside.log"
    outside.write_text("private external data", encoding="utf-8")
    assert _log_text(outside, data_dir) is None


def test_invalid_log_level_is_rejected_without_exposing_input():
    from app.config import load_config

    with pytest.raises(ValueError) as failure:
        load_config({"LOG_LEVEL": "private-invalid-level"})
    assert "LOG_LEVEL" in str(failure.value)
    assert "private-invalid-level" not in str(failure.value)
    assert load_config({"LOG_LEVEL": "DEBUG"}).log_level == "debug"


def test_native_log_location_only_accepts_the_fixed_adjacent_log(tmp_path):
    from app.config import load_config

    environment = {
        "DATA_DIR": str(tmp_path / "data"),
        "OPEN_FRIDAY_DESKTOP_LOG_PATH": str(tmp_path / "desktop.log"),
    }
    assert load_config(environment).desktop_log_path == tmp_path / "desktop.log"
    for value in (tmp_path / "private.txt", tmp_path / "elsewhere" / "desktop.log"):
        with pytest.raises(ValueError):
            load_config({**environment, "OPEN_FRIDAY_DESKTOP_LOG_PATH": str(value)})


def test_export_redaction_preserves_structured_log_json(tmp_path):
    from app.diagnostics import _log_text

    path = tmp_path / "backend.log"
    path.write_text(
        '{"api_key": "private-value", "message": "support detail"}\n', encoding="utf-8"
    )
    content = _log_text(path, tmp_path)
    assert content is not None
    record = json.loads(content)
    assert record["api_key"] == "[REDACTED]"
    assert record["message"] == "support detail"
