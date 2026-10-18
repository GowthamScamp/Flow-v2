"""Authenticated v1 REST security and export contracts."""

from __future__ import annotations

import asyncio
import json

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.audit import AuditLog, get_audit_log, reset_audit_log
from app.http_security import RequestBodyLimitMiddleware
from app.memory.db import SessionStore
from app.run_registry import canonical_workspace_key
from app.services import reset_services
from app.tools.code.diff import WriteConflictError, content_hash

_TOKEN = "test-local-auth-token"


@pytest.fixture
def api_client(tmp_path, monkeypatch):
    import app.config as config_module
    from app.main import app

    monkeypatch.setenv("DATA_DIR", str(tmp_path / "data"))
    monkeypatch.setenv("FLOW_AUTH_TOKEN", _TOKEN)
    monkeypatch.setattr(config_module, "config", config_module.load_config())
    reset_services()
    reset_audit_log()
    with TestClient(app) as client:
        yield client, config_module.config
    reset_audit_log()
    reset_services()


def _headers(token: str = _TOKEN) -> dict[str, str]:
    return {"Authorization": f"Bearer {token}"}


def _register_workspace(client: TestClient, path, workspace_id: str = "project"):
    response = client.post(
        "/api/v1/workspaces",
        headers=_headers(),
        json={"id": workspace_id, "name": f"Project {workspace_id}", "path": str(path)},
    )
    assert response.status_code == 201, response.text
    return response.json()


def test_v1_requires_launch_token_and_returns_stable_auth_error(api_client):
    client, _ = api_client
    missing = client.get("/api/v1/bootstrap")
    wrong = client.get("/api/v1/bootstrap", headers=_headers("wrong"))
    valid = client.get("/api/v1/bootstrap", headers=_headers())

    assert missing.status_code == wrong.status_code == 401
    assert missing.json()["detail"]["code"] == "authentication_required"
    assert missing.headers["www-authenticate"] == "Bearer"
    assert valid.status_code == 200
    assert valid.json()["api_version"] == "v1"


@pytest.mark.usefixtures("scripted_headless")
def test_v2_websocket_uses_subprotocol_auth_and_v2_envelope(api_client):
    client, _ = api_client
    created = client.post(
        "/api/v1/sessions",
        headers=_headers(),
        json={"mode": "skeleton", "title": "Protocol v2"},
    )
    assert created.status_code == 201

    with client.websocket_connect(
        f"/api/v2/ws?session_id={created.json()['id']}",
        headers={"origin": "http://127.0.0.1"},
        subprotocols=["flow.v2", f"flow.auth.{_TOKEN}"],
    ) as ws:
        ready = ws.receive_json()
        assert ws.accepted_subprotocol == "flow.v2"
        assert ready["version"] == "2.0"
        assert ready["type"] == "ready"
        assert ready["session_id"] == created.json()["id"]


def test_unauthenticated_validation_never_echoes_secret(api_client):
    client, _ = api_client
    response = client.post(
        "/api/v1/providers",
        json={
            "name": "Unsafe",
            "kind": "openai_compatible",
            "base_url": "not-a-url",
            "api_key": "must-never-be-echoed",
            "unexpected": "also-invalid",
        },
    )
    assert response.status_code == 401
    assert "must-never-be-echoed" not in response.text


def test_body_limit_rejects_chunked_body_before_side_effect():
    small = FastAPI()
    small.add_middleware(RequestBodyLimitMiddleware, max_bytes=16)
    calls = []

    @small.post("/mutate")
    async def mutate():
        calls.append(True)
        return {"ok": True}

    def chunks():
        yield b"a" * 10
        yield b"b" * 10

    with TestClient(small) as client:
        response = client.post("/mutate", content=chunks())
    assert response.status_code == 413
    assert response.json()["detail"]["code"] == "request_too_large"
    assert calls == []


def test_workspace_file_writes_are_hash_checked_and_jailed(api_client, tmp_path):
    client, _ = api_client
    workspace = tmp_path / "project"
    workspace.mkdir()
    path = workspace / "file.txt"
    path.write_text("before\n", encoding="utf-8")
    _register_workspace(client, workspace)

    opened = client.get(
        "/api/v1/workspaces/project/file",
        headers=_headers(),
        params={"path": "file.txt"},
    )
    assert opened.status_code == 200
    assert opened.json()["sha256"] == content_hash("before\n")

    saved = client.put(
        "/api/v1/workspaces/project/file",
        headers=_headers(),
        json={
            "path": "file.txt",
            "content": "after\n",
            "expected_sha256": opened.json()["sha256"],
        },
    )
    assert saved.status_code == 200
    assert path.read_text(encoding="utf-8") == "after\n"

    stale = client.put(
        "/api/v1/workspaces/project/file",
        headers=_headers(),
        json={
            "path": "file.txt",
            "content": "overwrite\n",
            "expected_sha256": opened.json()["sha256"],
        },
    )
    assert stale.status_code == 409
    assert stale.json()["detail"]["code"] == "file_changed"
    assert path.read_text(encoding="utf-8") == "after\n"

    escaped = client.put(
        "/api/v1/workspaces/project/file",
        headers=_headers(),
        json={
            "path": "../outside.txt",
            "content": "no",
            "expected_sha256": content_hash(""),
        },
    )
    assert escaped.status_code == 400
    assert not (tmp_path / "outside.txt").exists()


def test_workspace_atomic_race_is_a_conflict_not_internal_error(
    api_client, tmp_path, monkeypatch
):
    import app.api_v1 as api_module

    client, _ = api_client
    workspace = tmp_path / "race-project"
    workspace.mkdir()
    path = workspace / "file.txt"
    path.write_text("before", encoding="utf-8")
    _register_workspace(client, workspace, "race")

    def conflict(*args, **kwargs):
        raise WriteConflictError("changed")

    monkeypatch.setattr(api_module, "atomic_write_text", conflict)
    response = client.put(
        "/api/v1/workspaces/race/file",
        headers=_headers(),
        json={
            "path": "file.txt",
            "content": "after",
            "expected_sha256": content_hash("before"),
        },
    )
    assert response.status_code == 409
    assert response.json()["detail"]["code"] == "file_changed"
    assert path.read_text(encoding="utf-8") == "before"


def test_workspace_instructions_do_not_follow_external_symlink(api_client, tmp_path):
    client, _ = api_client
    workspace = tmp_path / "instructions-project"
    workspace.mkdir()
    outside = tmp_path / "secret.txt"
    outside.write_text("outside-secret", encoding="utf-8")
    try:
        (workspace / "README.md").symlink_to(outside)
    except OSError:
        pytest.skip("symlink creation is unavailable on this Windows host")
    _register_workspace(client, workspace, "instructions")

    response = client.get(
        "/api/v1/workspaces/instructions/instructions", headers=_headers()
    )
    assert response.status_code == 200
    assert "outside-secret" not in response.text
    assert response.json()["instructions"] == []


def test_report_export_is_escaped_ascii_named_and_non_sniffable(api_client):
    client, cfg = api_client
    store = SessionStore(cfg.db_path)

    async def seed():
        session_id = await store.create_session("research", "Report")
        await store.upsert_artifact(
            "report-1",
            session_id,
            run_id=None,
            kind="report",
            title="Résumé / 你好",
            content="# Findings\n<script>alert(1)</script>\n[Source](https://example.com)",
            metadata={},
        )

    asyncio.run(seed())
    response = client.post(
        "/api/v1/reports/report-1/export",
        headers=_headers(),
        json={"format": "html"},
    )
    assert response.status_code == 200
    assert "<script>alert(1)</script>" not in response.text
    assert "&lt;script&gt;alert(1)&lt;/script&gt;" in response.text
    disposition = response.headers["content-disposition"]
    disposition.encode("ascii")
    assert "filename=" in disposition and disposition.endswith('.html"')
    assert response.headers["x-content-type-options"] == "nosniff"
    assert response.headers["cache-control"] == "no-store"


def test_report_sources_export_as_bibtex_and_ris(api_client):
    client, cfg = api_client
    store = SessionStore(cfg.db_path)

    async def seed():
        session_id = await store.create_session("research", "Report")
        await store.upsert_research_source(
            "source-paper",
            session_id,
            run_id=None,
            url="https://arxiv.org/abs/1706.03762",
            title="Attention Is All You Need",
            status="fetched",
            metadata={"kind": "paper"},
            content_hash=None,
            retrieved_at=1_790_000_000.0,
            error=None,
            publisher="NeurIPS",
            author="Ashish Vaswani, Noam Shazeer",
            published_at="2017-06-12",
        )
        await store.upsert_artifact(
            "report-cite",
            session_id,
            run_id=None,
            kind="report",
            title="Attention",
            content=(
                "# Findings\n\nTransformers [1], per notes [2].\n\n## Sources\n\n"
                "[1] Attention Is All You Need — NeurIPS · academic. "
                "<https://arxiv.org/abs/1706.03762>\n\n[2] notes.txt — your file.\n"
            ),
            metadata={"citation_sources": [{"number": 1, "source_id": "source-paper"}]},
        )

    asyncio.run(seed())
    bib = client.post(
        "/api/v1/reports/report-cite/export",
        headers=_headers(),
        json={"format": "bibtex"},
    )
    assert bib.status_code == 200
    assert bib.headers["content-type"].startswith("application/x-bibtex")
    assert bib.headers["content-disposition"].endswith('attention.bib"')
    assert "@article{vaswani2017_1," in bib.text
    assert "author = {Ashish Vaswani and Noam Shazeer}" in bib.text
    assert "urldate = {2026-09-21}" in bib.text
    assert "@misc{notes_2," in bib.text and "Provided by the user" in bib.text

    ris = client.post(
        "/api/v1/reports/report-cite/export",
        headers=_headers(),
        json={"format": "ris"},
    )
    assert ris.status_code == 200
    assert ris.headers["content-type"].startswith("application/x-research-info")
    assert ris.text.startswith("TY  - JOUR\nTI  - Attention Is All You Need\n")
    assert "TY  - GEN\nTI  - notes.txt" in ris.text


def test_research_source_and_note_lists_are_session_scoped_and_authenticated(
    api_client,
):
    client, cfg = api_client
    store = SessionStore(cfg.db_path)

    async def seed():
        session_id = await store.create_session("research", "Sources")
        other_session_id = await store.create_session("research", "Other")
        source = await store.upsert_research_source(
            "source-api",
            session_id,
            run_id="run-api",
            url="https://example.com/source",
            title="Example source",
            status="fetched",
            metadata={"language": "en"},
            retrieved_at=100.0,
        )
        await store.upsert_research_note(
            "note-api",
            session_id,
            run_id="run-api",
            source_id=source.id,
            question="Question A",
            excerpt="verifiable excerpt",
            note="Supported finding",
        )
        report = await store.upsert_artifact(
            "report-citations-api",
            session_id,
            run_id="run-api",
            kind="report",
            title="Grounded report",
            content="Supported finding [1].",
        )
        await store.replace_citations(
            report.id,
            [
                {
                    "id": "citation-api",
                    "source_id": source.id,
                    "note_id": "note-api",
                    "citation_number": 1,
                    "locator": "[1]",
                    "claim_text": "Supported finding.",
                }
            ],
        )
        other_source = await store.upsert_research_source(
            "source-other",
            other_session_id,
            url="https://example.org/other",
            status="fetched",
        )
        await store.upsert_research_note(
            "note-other",
            other_session_id,
            source_id=other_source.id,
            excerpt="other excerpt",
            note="other finding",
        )
        return session_id

    session_id = asyncio.run(seed())
    assert client.get(f"/api/v1/sessions/{session_id}/sources").status_code == 401
    sources = client.get(f"/api/v1/sessions/{session_id}/sources", headers=_headers())
    notes = client.get(
        f"/api/v1/sessions/{session_id}/notes",
        headers=_headers(),
        params={"question": "Question A"},
    )

    assert sources.status_code == notes.status_code == 200
    assert [item["id"] for item in sources.json()["sources"]] == ["source-api"]
    assert sources.json()["sources"][0]["metadata"] == {"language": "en"}
    assert [item["id"] for item in notes.json()["notes"]] == ["note-api"]
    assert notes.json()["notes"][0]["source_id"] == "source-api"
    assert (
        client.get("/api/v1/reports/report-citations-api/citations").status_code == 401
    )
    citations = client.get(
        "/api/v1/reports/report-citations-api/citations", headers=_headers()
    )
    assert citations.status_code == 200
    assert citations.json()["citations"][0] == {
        "id": "citation-api",
        "artifact_id": "report-citations-api",
        "source_id": "source-api",
        "note_id": "note-api",
        "citation_number": 1,
        "locator": "[1]",
        "claim_text": "Supported finding.",
    }
    missing = client.get("/api/v1/sessions/missing/sources", headers=_headers())
    assert missing.status_code == 404
    assert missing.json()["detail"]["code"] == "session_not_found"


def test_audit_api_filters_and_export_remains_redacted(api_client):
    client, _ = api_client
    log = get_audit_log()

    async def seed():
        await log.record(
            "provider_error",
            "session-a",
            run_id="run-a",
            authorization="Bearer secret-token-value",
        )
        await log.record("other", "session-b", run_id="run-b")

    asyncio.run(seed())
    query = client.get(
        "/api/v1/audit",
        headers=_headers(),
        params={"session_id": "session-a"},
    )
    assert query.status_code == 200
    assert [entry["event"] for entry in query.json()["entries"]] == ["provider_error"]
    assert "secret-token-value" not in query.text

    exported = client.get(
        "/api/v1/audit/export",
        headers=_headers(),
        params={"session_id": "session-a"},
    )
    assert exported.status_code == 200
    records = [json.loads(line) for line in exported.text.splitlines()]
    assert records
    assert all(record.get("session_id") == "session-a" for record in records)
    assert "secret-token-value" not in exported.text
    assert exported.headers["cache-control"] == "no-store"


def test_audit_query_finds_sparse_old_match_and_export_reads_rotations(tmp_path):
    path = tmp_path / "audit.log"
    lines = [json.dumps({"event": "target", "session_id": "s"})]
    lines.extend(json.dumps({"event": "noise", "index": index}) for index in range(700))
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    log = AuditLog(path, max_bytes=1_024, backups=3)
    assert log.query(event="target", limit=1)[0]["event"] == "target"

    async def rotate():
        for index in range(30):
            await log.record("rotated", "s", index=index, payload="x" * 300)

    asyncio.run(rotate())
    log.close()
    assert path.with_name("audit.log.1").exists()
    exported = list(log.iter_jsonl(session_id="s"))
    active_count = len(path.read_text(encoding="utf-8").splitlines())
    assert len(exported) > active_count


def test_file_checkpoint_revert_is_bound_integrity_checked_and_idempotent(
    api_client, tmp_path
):
    client, cfg = api_client
    workspace_path = tmp_path / "checkpoint-project"
    workspace_path.mkdir()
    target = workspace_path / "file.txt"
    target.write_text("after\n", encoding="utf-8")
    workspace = _register_workspace(client, workspace_path, "checkpoint-project")
    store = SessionStore(cfg.db_path)

    async def seed():
        session_id = await store.create_session(
            "coding",
            "Checkpoint",
            workspace_profile_id=workspace["id"],
            workspace_snapshot=workspace,
        )
        await store.upsert_artifact(
            "checkpoint-existing",
            session_id,
            run_id="run-checkpoint",
            kind="file_checkpoint",
            title="Checkpoint · file.txt",
            content="before\n",
            metadata={
                "path": "file.txt",
                "workspace_profile_id": workspace["id"],
                "workspace_root": canonical_workspace_key(workspace_path),
                "before_exists": True,
                "before_sha256": content_hash("before\n"),
                "after_sha256": content_hash("after\n"),
                "diff": "",
                "reverted": False,
                "revert_state": "ready",
            },
        )
        return session_id

    session_id = asyncio.run(seed())
    listed = client.get(f"/api/v1/sessions/{session_id}/artifacts", headers=_headers())
    assert listed.status_code == 200
    assert listed.json()["artifacts"][0]["content"] == ""

    first = client.post(
        f"/api/v1/sessions/{session_id}/checkpoints/checkpoint-existing/revert",
        headers=_headers(),
    )
    second = client.post(
        f"/api/v1/sessions/{session_id}/checkpoints/checkpoint-existing/revert",
        headers=_headers(),
    )
    assert first.status_code == second.status_code == 200
    assert first.json()["metadata"]["revert_state"] == "reverted"
    assert second.json()["metadata"]["revert_state"] == "reverted"
    assert target.read_text(encoding="utf-8") == "before\n"


def test_saving_a_crlf_file_in_the_editor_keeps_its_line_endings(api_client, tmp_path):
    # B-069. The editor receives text with LF endings, and saving wrote them
    # back as LF: one changed line turned every line of the file into a diff.
    client, _ = api_client
    workspace = tmp_path / "crlf-project"
    workspace.mkdir()
    path = workspace / "win.txt"
    path.write_bytes(b"one\r\ntwo\r\n")
    _register_workspace(client, workspace, "crlf")

    opened = client.get(
        "/api/v1/workspaces/crlf/file", headers=_headers(), params={"path": "win.txt"}
    )
    assert opened.json()["content"] == "one\ntwo\n"
    saved = client.put(
        "/api/v1/workspaces/crlf/file",
        headers=_headers(),
        json={
            "path": "win.txt",
            "content": "one\nTWO\n",
            "expected_sha256": opened.json()["sha256"],
        },
    )

    assert saved.status_code == 200, saved.text
    assert path.read_bytes() == b"one\r\nTWO\r\n"
    reopened = client.get(
        "/api/v1/workspaces/crlf/file", headers=_headers(), params={"path": "win.txt"}
    )
    assert saved.json()["sha256"] == reopened.json()["sha256"]


def test_reverting_a_checkpoint_keeps_the_files_line_endings(api_client, tmp_path):
    client, cfg = api_client
    workspace_path = tmp_path / "crlf-checkpoint"
    workspace_path.mkdir()
    target = workspace_path / "win.txt"
    target.write_bytes(b"after\r\n")
    workspace = _register_workspace(client, workspace_path, "crlf-checkpoint")
    store = SessionStore(cfg.db_path)

    async def seed():
        session_id = await store.create_session(
            "coding",
            "Checkpoint",
            workspace_profile_id=workspace["id"],
            workspace_snapshot=workspace,
        )
        await store.upsert_artifact(
            "checkpoint-crlf",
            session_id,
            run_id="run-crlf",
            kind="file_checkpoint",
            title="Checkpoint · win.txt",
            content="before\n",
            metadata={
                "path": "win.txt",
                "workspace_profile_id": workspace["id"],
                "workspace_root": canonical_workspace_key(workspace_path),
                "before_exists": True,
                "before_sha256": content_hash("before\n"),
                "after_sha256": content_hash("after\n"),
                "diff": "",
                "reverted": False,
                "revert_state": "ready",
            },
        )
        return session_id

    session_id = asyncio.run(seed())
    reverted = client.post(
        f"/api/v1/sessions/{session_id}/checkpoints/checkpoint-crlf/revert",
        headers=_headers(),
    )

    assert reverted.status_code == 200, reverted.text
    assert target.read_bytes() == b"before\r\n"


def test_file_checkpoint_rejects_rebind_and_tampered_preimage(api_client, tmp_path):
    client, cfg = api_client
    first_root = tmp_path / "first-project"
    second_root = tmp_path / "second-project"
    first_root.mkdir()
    second_root.mkdir()
    (second_root / "same.txt").write_text("after", encoding="utf-8")
    first = _register_workspace(client, first_root, "first-project")
    second = _register_workspace(client, second_root, "second-project")
    store = SessionStore(cfg.db_path)

    async def seed():
        session_id = await store.create_session(
            "coding",
            workspace_profile_id=first["id"],
            workspace_snapshot=first,
        )
        await store.upsert_artifact(
            "checkpoint-rebound",
            session_id,
            run_id=None,
            kind="file_checkpoint",
            title="Checkpoint",
            content="tampered",
            metadata={
                "path": "same.txt",
                "workspace_profile_id": first["id"],
                "workspace_root": canonical_workspace_key(first_root),
                "before_exists": True,
                "before_sha256": content_hash("before"),
                "after_sha256": content_hash("after"),
                "reverted": False,
                "revert_state": "ready",
            },
        )
        await store.update_session(
            session_id,
            workspace_profile_id=second["id"],
            workspace_snapshot=second,
        )
        return session_id

    session_id = asyncio.run(seed())
    response = client.post(
        f"/api/v1/sessions/{session_id}/checkpoints/checkpoint-rebound/revert",
        headers=_headers(),
    )
    assert response.status_code == 409
    assert response.json()["detail"]["code"] == "checkpoint_workspace_mismatch"
    assert (second_root / "same.txt").read_text(encoding="utf-8") == "after"


@pytest.mark.usefixtures("scripted_headless")
def test_websocket_file_checkpoint_artifacts_are_immutable(api_client):
    client, cfg = api_client
    store = SessionStore(cfg.db_path)

    async def seed():
        session_id = await store.create_session("skeleton", "Immutable artifact")
        await store.upsert_artifact(
            "checkpoint-read-only",
            session_id,
            run_id=None,
            kind="file_checkpoint",
            title="Checkpoint",
            content="trusted-preimage",
            metadata={},
        )
        return session_id

    session_id = asyncio.run(seed())
    with client.websocket_connect(
        f"/api/v2/ws?session_id={session_id}",
        headers={"origin": "http://127.0.0.1"},
        subprotocols=["flow.v2", f"flow.auth.{_TOKEN}"],
    ) as ws:
        assert ws.receive_json()["type"] == "ready"
        ws.send_json(
            {
                "type": "artifact_update",
                "artifact_id": "checkpoint-read-only",
                "content": "attacker-controlled",
            }
        )
        # `capabilities_updated` is pushed unprompted once the runtime settles,
        # so read past it rather than assuming the next frame is the answer.
        response = ws.receive_json()
        while response["type"] == "capabilities_updated":
            response = ws.receive_json()
        assert response["type"] == "error"
        assert response["payload"]["code"] == "artifact_read_only"

    artifact = asyncio.run(store.artifact("checkpoint-read-only"))
    assert artifact is not None
    assert artifact.content == "trusted-preimage"


def test_active_session_cannot_be_deleted(api_client, monkeypatch):
    import app.api_v1 as api_module

    client, _cfg = api_client
    created = client.post(
        "/api/v1/sessions",
        headers=_headers(),
        json={"mode": "skeleton", "title": "Busy"},
    )
    assert created.status_code == 201
    session_id = created.json()["id"]
    monkeypatch.setattr(
        api_module, "session_run_active", lambda value: value == session_id
    )

    response = client.delete(f"/api/v1/sessions/{session_id}", headers=_headers())

    assert response.status_code == 409
    assert response.json()["detail"]["code"] == "session_busy"
