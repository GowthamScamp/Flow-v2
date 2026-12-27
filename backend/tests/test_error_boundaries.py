"""Consistent, actionable and secret-safe failures at the public boundary."""

from __future__ import annotations

import ast
import asyncio
import subprocess
import sys
from pathlib import Path

import pytest
from starlette.testclient import TestClient

from app import api_v1
from app.main import app


def test_unexpected_rest_failure_is_structured_and_has_security_headers(monkeypatch):
    def fail():
        raise RuntimeError("private internal detail")

    monkeypatch.setattr(api_v1, "get_settings_service", fail)
    with TestClient(app, raise_server_exceptions=False) as client:
        response = client.get("/api/v1/bootstrap")
    assert response.status_code == 500
    body = response.json()
    assert body["code"] == "internal_error"
    assert body["message"] and body["hint"]
    assert "private internal detail" not in response.text
    assert body["request_id"] == response.headers["X-Request-ID"]
    assert response.headers["X-Content-Type-Options"] == "nosniff"
    assert "frame-ancestors 'none'" in response.headers["Content-Security-Policy"]


@pytest.mark.parametrize("path", ["/health", "/api/v1/does-not-exist", "/"])
def test_every_response_has_security_and_request_headers(path):
    with TestClient(app) as client:
        response = client.get(path)
    assert response.headers["X-Frame-Options"] == "DENY"
    assert response.headers["Referrer-Policy"] == "no-referrer"
    assert len(response.headers["X-Request-ID"]) == 32
    assert "object-src 'none'" in response.headers["Content-Security-Policy"]


def test_the_page_may_show_pictures_it_fetched_itself(tmp_path):
    # An attachment is fetched with the token and shown from memory (B-319).
    from app.main import _build_spa_csp

    page = tmp_path / "index.html"
    page.write_text("<!doctype html><script>1</script>", encoding="utf-8")
    rules = dict(
        part.strip().split(" ", 1) for part in _build_spa_csp(page).split(";") if part
    )
    assert rules["img-src"].split() == ["'self'", "data:", "blob:"]
    # Nothing else may come from there: a script above all.
    assert [name for name, value in rules.items() if "blob:" in value] == ["img-src"]


def test_the_page_keeps_its_file_types_whatever_windows_says():
    # Another program had called `.js` plain text in the registry: the browser
    # refused the page's scripts, and the window stayed empty (B-320).
    script = """
import mimetypes
real = mimetypes.MimeTypes.read_windows_registry
def read(self, strict=True):
    for suffix in (".js", ".css", ".svg"):
        self.add_type("text/plain", suffix, strict)
mimetypes.MimeTypes.read_windows_registry = read
mimetypes.init()
mimetypes.add_type("text/plain", ".js")
assert mimetypes.guess_type("a.js")[0] == "text/plain"
import app.main
print(*(mimetypes.guess_type("a" + x)[0] for x in (".js", ".css", ".svg")))
"""
    done = subprocess.run(
        [sys.executable, "-c", script],
        capture_output=True,
        text=True,
        cwd=Path(__file__).parents[1],
        check=False,
    )
    assert done.returncode == 0, done.stderr
    assert done.stdout.split() == ["text/javascript", "text/css", "image/svg+xml"]


def test_error_code_registry_is_in_the_generated_contract():
    from app.errors import ERROR_DEFINITIONS, ErrorCode

    assert set(ERROR_DEFINITIONS) == set(ErrorCode)
    schema = app.openapi()["components"]["schemas"]["ErrorCode"]
    assert set(schema["enum"]) == {code.value for code in ErrorCode}
    assert "provider_rate_limited" in schema["enum"]
    assert all(item.message and item.hint for item in ERROR_DEFINITIONS.values())


def test_error_responses_read_the_same_on_every_python():
    """The descriptions are Flow's own, not ``http.HTTPStatus``'s, which Python
    3.13 renamed for 413 and 422: the generated client must not depend on which
    supported Python made it (B-221)."""

    from app.main import ERROR_DESCRIPTIONS

    paths = app.openapi()["paths"]
    seen = 0
    for methods in paths.values():
        for operation in methods.values():
            for status, response in operation.get("responses", {}).items():
                if int(status) in ERROR_DESCRIPTIONS:
                    assert response["description"] == ERROR_DESCRIPTIONS[int(status)]
                    seen += 1
    assert seen
    assert ERROR_DESCRIPTIONS[413] == "Content Too Large"
    assert ERROR_DESCRIPTIONS[422] == "Unprocessable Content"


def test_wire_errors_preserve_the_provider_failure_code():
    from app.agent.events import ErrorEvent
    from app.protocol import canonical_event_payloads

    events = canonical_event_payloads(
        ErrorEvent(message="Provider is busy", code="provider_rate_limited")
    )
    assert events[0][1]["code"] == "provider_rate_limited"
    assert events[0][1]["hint"]


@pytest.mark.parametrize(
    ("code", "advice"),
    [
        ("run_budget_reached", "Maximum agent turns"),
        ("run_tools_failed", "Permissions & sandbox"),
        ("empty_response", "Maximum output tokens"),
        ("model_out_of_memory", "choose a smaller model"),
        # Not the advice about paths and permissions that other workspace_ codes get.
        ("workspace_busy", "Wait for the work in this folder to finish"),
    ],
)
def test_the_runs_own_stops_keep_their_codes_on_the_wire(code, advice):
    """B-206: the step budget and the failing-tools breaker reached the app as
    run_error, shown as "The model provider returned an error", and an empty
    answer as internal_error, with a hint to collect diagnostics."""

    from app.agent.events import ErrorEvent
    from app.protocol import canonical_event_payloads

    payload = canonical_event_payloads(ErrorEvent(message="stopped", code=code))[0][1]
    assert payload["code"] == code
    assert advice in payload["hint"]


def test_no_backend_exception_is_silently_discarded():
    failures = []
    for path in (Path(__file__).parents[1] / "app").rglob("*.py"):
        tree = ast.parse(path.read_text(encoding="utf-8"))
        for node in ast.walk(tree):
            if isinstance(node, ast.ExceptHandler) and any(
                isinstance(statement, ast.Pass) for statement in node.body
            ):
                failures.append(f"{path.name}:{node.lineno}")
    assert not failures, failures


def test_startup_errors_have_recovery_hints_before_a_connection_exists():
    from app.protocol import RunIdentity

    frame = RunIdentity(session_id=None).envelope(
        "error", {"code": "session_required", "message": "Create a session."}
    )
    assert frame["payload"]["code"] == "session_required"
    assert frame["payload"]["hint"]
    assert frame["sequence"] == 1


def test_reported_cleanup_failure_logs_but_does_not_swallow_cancellation(caplog):
    from app.logging_security import reported_failure

    with reported_failure("test cleanup", expected=(OSError,)):
        raise OSError("cleanup unavailable")
    assert "test cleanup" in caplog.text
    with pytest.raises(asyncio.CancelledError), reported_failure("cancelled cleanup"):
        raise asyncio.CancelledError
    with (
        pytest.raises(ValueError),
        reported_failure("narrow cleanup", expected=(OSError,)),
    ):
        raise ValueError("unexpected contract failure")


def test_renderer_reports_reject_private_content_and_rate_limit(monkeypatch, caplog):
    monkeypatch.setattr(api_v1, "_client_error_times", api_v1.deque())
    payload = {"kind": "component", "name": "Error", "surface": "Artifacts"}
    with TestClient(app) as client:
        rejected = client.post(
            "/api/v1/diagnostics/client-error",
            json={**payload, "message": "private conversation"},
        )
        assert rejected.status_code == 422
        assert "private conversation" not in rejected.text
        for _ in range(30):
            assert client.post(
                "/api/v1/diagnostics/client-error", json=payload
            ).json() == {"accepted": True}
        assert client.post("/api/v1/diagnostics/client-error", json=payload).json() == {
            "accepted": False
        }
    assert "private conversation" not in caplog.text
    assert len(api_v1._client_error_times) == 30
