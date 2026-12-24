"""Starting, stopping and being reached: the parts a user only sees fail."""

from __future__ import annotations

import asyncio
import logging
import re
import socket
import subprocess
import sys
from pathlib import Path

import pytest
from starlette.testclient import TestClient

from app import main as main_module
from app import server
from app.audit import AuditLog

BACKEND = Path(__file__).resolve().parents[1]


# -- the port ------------------------------------------------------------------------


@pytest.mark.skipif(sys.platform != "win32", reason="Windows' SO_REUSEADDR shares")
def test_no_other_program_can_share_the_port():
    ours = server._bind_loopback_listener("127.0.0.1", 0)
    port = ours.getsockname()[1]
    try:
        with socket.socket() as other:
            other.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
            with pytest.raises(OSError):
                other.bind(("127.0.0.1", port))
    finally:
        ours.close()


_KILLED_SERVER = """
import sys, time
sys.path.insert(0, sys.argv[1])
from app import server
listener = server._bind_loopback_listener("127.0.0.1", 0)
print(listener.getsockname()[1], flush=True)
connection, _ = listener.accept()
connection.recv(1)
print("connected", flush=True)
time.sleep(60)
"""


def test_the_same_port_is_free_again_after_a_crash():
    process = subprocess.Popen(
        [sys.executable, "-c", _KILLED_SERVER, str(BACKEND)],
        stdout=subprocess.PIPE,
        text=True,
    )
    try:
        assert process.stdout is not None
        port = int(process.stdout.readline())
        # The window is still connected when the server dies.
        with socket.create_connection(("127.0.0.1", port)) as window:
            window.send(b"x")
            process.stdout.readline()
            process.kill()
            process.wait()
            server._bind_loopback_listener("127.0.0.1", port).close()
    finally:
        process.kill()
        process.communicate()


def test_a_port_in_use_is_reported_after_a_short_wait(monkeypatch):
    monkeypatch.setattr(server, "_REBIND_SECONDS", 0.1)
    ours = server._bind_loopback_listener("127.0.0.1", 0)
    try:
        with pytest.raises(OSError):
            server._bind_loopback_listener("127.0.0.1", ours.getsockname()[1])
    finally:
        ours.close()


@pytest.mark.parametrize(("started", "code"), [(True, 0), (False, 3)])
def test_a_failed_start_is_not_reported_as_a_clean_stop(
    monkeypatch, capsys, started, code
):
    import uvicorn

    class Server:
        def __init__(self, _config: object) -> None:
            self.started = False

        def run(self, sockets: list[socket.socket]) -> None:
            assert sockets
            self.started = started

    monkeypatch.setattr(uvicorn, "Server", Server)

    assert server.main(["--port", "0"]) == code
    assert "FLOW_READY" in capsys.readouterr().out


# -- shutting down -------------------------------------------------------------------


@pytest.mark.asyncio
async def test_one_failure_while_stopping_does_not_leave_the_rest_running(
    monkeypatch, caplog
):
    stopped: list[str] = []

    async def broken_preload() -> None:
        raise RuntimeError("preload failed")

    async def broken_runs() -> None:
        stopped.append("runs")
        raise OSError("disk full")

    def step(name: str):
        async def stop() -> None:
            stopped.append(name)

        return stop

    monkeypatch.setattr(main_module, "shutdown_session_runs", broken_runs)
    monkeypatch.setattr(main_module, "_stop_connected_apps", step("apps"))
    monkeypatch.setattr(main_module, "shutdown_services", step("services"))
    monkeypatch.setattr(main_module, "shutdown_codegraph", step("graph"))
    preload = asyncio.create_task(broken_preload())
    await asyncio.sleep(0)

    with caplog.at_level(logging.WARNING):
        await main_module._shut_down(preload)

    assert stopped == ["runs", "apps", "services", "graph"]
    assert "stopping running tasks" in caplog.text


# -- the page after an update ---------------------------------------------------------


@pytest.mark.skipif(
    not main_module.frontend_is_bundled(), reason="frontend is not built"
)
@pytest.mark.parametrize("path", ["/", "/work/new", "/index.html", "/favicon.svg"])
def test_the_page_is_checked_for_a_newer_version_every_time(path):
    response = TestClient(main_module.app).get(path)

    assert response.status_code == 200
    assert response.headers["cache-control"] == "no-cache"


# -- a wrong token ---------------------------------------------------------------------


@pytest.mark.asyncio
async def test_a_token_in_other_characters_is_refused_not_a_crash(monkeypatch):
    from fastapi import HTTPException

    from app.auth import require_http_auth

    monkeypatch.setenv("FLOW_AUTH_TOKEN", "launch-token")
    monkeypatch.delenv("FLOW_ALLOW_NO_AUTH", raising=False)

    with pytest.raises(HTTPException) as refused:
        await require_http_auth("Bearer töken")

    assert refused.value.status_code == 401
    await require_http_auth("Bearer launch-token")


# -- errors and logs -----------------------------------------------------------------


#: Named in a docstring that quotes what a provider sends; Flow never raises it.
_QUOTED = {"unsupported_value"}


def _raised_codes() -> set[str]:
    found: set[str] = set()
    for path in (BACKEND / "app").rglob("*.py"):
        source = path.read_text(encoding="utf-8")
        found.update(re.findall(r'(?:\bcode=|"code": )"([a-z][a-z0-9_]+)"', source))
    return found - _QUOTED


def test_every_error_the_app_raises_is_one_the_user_is_told_about():
    from app.errors import ErrorCode, resolve_error_code

    raised = _raised_codes()
    assert len(raised) > 40
    unknown = {
        code
        for code in raised
        if code != "internal_error"
        and resolve_error_code(code) is ErrorCode.INTERNAL_ERROR
    }

    assert not unknown


def test_error_text_uses_the_products_words():
    from app.errors import ERROR_DEFINITIONS

    wrong = {
        code.value
        for code, item in ERROR_DEFINITIONS.items()
        if "conversation" in f"{item.message} {item.hint}".lower()
    }

    assert not wrong


def test_a_malformed_log_call_never_breaks_what_was_logging():
    from app.logging_security import install_logging_redaction

    install_logging_redaction()

    record = logging.getLogRecordFactory()(
        "flow.test", logging.INFO, __file__, 1, "%d items", ("many",), None
    )

    assert "many" in record.getMessage()


@pytest.mark.asyncio
async def test_audit_retention_changes_nothing_while_a_file_cannot_be_read(
    tmp_path, monkeypatch
):
    log = AuditLog(tmp_path / "audit.log")
    await log.record("turn_start", "s1")
    old = tmp_path / "audit.log.1"
    old.write_text('{"ts": 9999999999, "event": "kept"}\n', encoding="utf-8")
    opened = Path.open

    def locked(self: Path, *args, **kwargs):
        if self == old:
            raise PermissionError("in use")
        return opened(self, *args, **kwargs)

    monkeypatch.setattr(Path, "open", locked)
    assert await log.prune_older_than(0) == {"kept": 0, "removed": 0}
    monkeypatch.undo()

    assert {entry["event"] for entry in log.tail(10)} == {"turn_start", "kept"}


@pytest.mark.asyncio
async def test_a_support_bundle_leaves_out_what_the_user_wrote(tmp_path):
    import io
    import zipfile

    from app.diagnostics import export_diagnostics
    from app.memory.db import SessionStore
    from app.settings import MemorySecretStore, SettingsService, SettingsStore
    from app.settings.models import ConversationPreset

    service = SettingsService(SettingsStore(tmp_path / "s.db"), MemorySecretStore())
    settings = service.get_settings()
    settings.chat.custom_instructions = "I am a nurse in Leeds."
    settings.chat.presets = [
        ConversationPreset(id="p", name="Work", system_prompt="About my clinic")
    ]
    service.save_settings(settings)

    bundle = await export_diagnostics(
        tmp_path, service, SessionStore(tmp_path / "code_chat.db")
    )

    with zipfile.ZipFile(io.BytesIO(bundle)) as archive:
        text = archive.read("settings.json").decode("utf-8")
    assert "nurse" not in text
    assert "clinic" not in text
    assert "[22 characters]" in text
