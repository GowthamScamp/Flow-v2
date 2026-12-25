"""Chat-mode REST: search, undoable delete, projects, attachments, export/import.

Mounted under the same ``/api/v1`` prefix and bearer-token dependency as the
rest of the API; split out only to keep ``api_v1.py`` navigable.
"""

from __future__ import annotations

import asyncio
import base64
import binascii
import re
import uuid
from collections.abc import Callable
from functools import partial
from typing import Any, Literal
from urllib.parse import quote

from fastapi import APIRouter, Depends, HTTPException, Query, Response
from pydantic import ValidationError

from . import config as config_module
from .api.schemas import (
    AttachmentCreate,
    CanvasCreate,
    CanvasUpdate,
    ProjectCreate,
    ProjectPatch,
    SessionCreate,
    SessionImport,
)
from .attachments import AttachmentError, AttachmentService, attachment_wire
from .auth import require_http_auth
from .conversation_io import (
    ConversationImportError,
    export_blocks,
    export_json,
    export_markdown,
    export_title,
    import_entries,
    parse_import,
)
from .memory.catalog import MARK_END, MARK_START, ProjectRow
from .memory.db import SOFT_DELETE_GRACE_SECONDS, ArtifactRow, SessionStore
from .reports import Block, markdown_to_html, render_docx, render_pdf
from .session_binding import item_noun, session_snapshots
from .settings.models import ConversationSettings

router = APIRouter(prefix="/api/v1", dependencies=[Depends(require_http_auth)])

#: Conversation JSON may carry long transcripts; attachments are 32 MB files.
IMPORT_BODY_LIMIT = 64 * 1024 * 1024
#: 2 MiB of canvas text; JSON escaping can roughly double it.
CANVAS_BODY_LIMIT = 5 * 1024 * 1024


def _store() -> SessionStore:
    return SessionStore(config_module.config.db_path)


def attachment_service(store: SessionStore | None = None) -> AttachmentService:
    return AttachmentService(
        store or _store(), config_module.config.data_dir / "attachments"
    )


def _not_found(code: str = "session_not_found") -> HTTPException:
    return HTTPException(status_code=404, detail={"code": code})


# -- search ------------------------------------------------------------------


def _segments(snippet: str) -> list[dict[str, Any]]:
    """Split a marked snippet into plain/highlighted runs for safe rendering."""

    segments: list[dict[str, Any]] = []
    # DOTALL: a phrase can match across a line break.
    for piece in re.split(f"({MARK_START}.*?{MARK_END})", snippet, flags=re.DOTALL):
        if not piece:
            continue
        if piece.startswith(MARK_START) and piece.endswith(MARK_END):
            segments.append({"text": piece[1:-1], "match": True})
        else:
            segments.append({"text": piece, "match": False})
    return segments


@router.get("/search")
async def search(
    q: str = Query(min_length=1, max_length=200),
    mode: Literal["chat", "coding", "research"] | None = None,
    limit: int = Query(default=30, ge=1, le=100),
) -> dict[str, Any]:
    hits = await _store().search(q, limit=limit, mode=mode)
    return {
        "results": [
            {
                "session_id": hit.session_id,
                "title": hit.title or "(untitled)",
                "mode": hit.mode,
                "updated_at": hit.updated_at,
                "pinned": hit.pinned,
                "message_seq": hit.message_seq,
                "project_id": hit.project_id,
                "snippet": _segments(hit.snippet),
            }
            for hit in hits
        ]
    }


# -- undoable delete ---------------------------------------------------------


@router.post("/sessions/{session_id}/restore")
async def restore_session(session_id: str) -> dict[str, str]:
    if not await _store().restore(session_id):
        raise _not_found()
    return {"status": "restored", "id": session_id}


def deleted_payload(session_id: str, deleted_at: float) -> dict[str, Any]:
    return {
        "status": "deleted",
        "id": session_id,
        "memory_cleanup": "pending",
        "restorable_until": deleted_at + SOFT_DELETE_GRACE_SECONDS,
    }


# -- export / import ---------------------------------------------------------


#: What each document format is made with, from the parts of the conversation.
_DOCUMENTS: dict[str, tuple[Callable[[str, list[Block]], bytes], str]] = {
    "docx": (
        render_docx,
        "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
    ),
    "pdf": (partial(render_pdf, footer="Exported from Flow"), "application/pdf"),
    "html": (
        lambda title, blocks: markdown_to_html(title, blocks).encode("utf-8"),
        "text/html; charset=utf-8",
    ),
}
#: As for a research report: past this, making the file takes minutes.
MAX_DOCUMENT_BYTES = 5 * 1024 * 1024


@router.get("/sessions/{session_id}/export", response_model=None)
async def export_session(
    session_id: str, format: Literal["md", "json", "docx", "pdf", "html"] = "md"
) -> Response | dict[str, Any]:
    store = _store()
    session = await store.get_session(session_id)
    if session is None:
        raise _not_found()
    attachments = {
        row.id: row for row in await store.attachments(session_id=session_id)
    }
    if format == "json":
        entries, leaf = await store.export_tree(session_id)
        return export_json(session, entries, leaf, attachments)
    path = await store.path(session_id)
    if format == "md":
        markdown = export_markdown(session, path, attachments)
        return Response(content=markdown, media_type="text/markdown; charset=utf-8")
    blocks = export_blocks(path, attachments)
    if sum(len(block.words.encode("utf-8")) for block in blocks) > MAX_DOCUMENT_BYTES:
        raise HTTPException(
            status_code=413,
            detail={
                "code": "report_too_large",
                "message": f"This {item_noun(session.mode)} is too long for this kind "
                "of file. Export it as Markdown instead.",
            },
        )
    render, media_type = _DOCUMENTS[format]
    return Response(
        content=await asyncio.to_thread(render, export_title(session), blocks),
        media_type=media_type,
        # A file to keep, never a page shown under Flow's own address.
        headers={"Content-Disposition": "attachment"},
    )


def _imported_settings(saved: dict[str, Any] | None) -> dict[str, Any] | None:
    """What an exported task had set for itself and that still means something
    here. Its model does not: it names one of the provider it came from, and
    the task is bound to the provider selected now, which answered every
    message with "model not found"."""

    if not saved:
        return None
    try:
        settings = ConversationSettings.model_validate(saved)
    except ValidationError:
        return None
    return settings.model_dump(mode="json", exclude_none=True, exclude={"model"})


@router.post("/sessions/import", status_code=201)
async def import_session(request: SessionImport) -> dict[str, Any]:
    try:
        parsed = parse_import(request.document)
    except ConversationImportError as exc:
        raise HTTPException(
            status_code=422,
            detail={"code": "import_invalid", "message": str(exc)},
        ) from exc
    store = _store()
    title = parsed.session.title or (
        "Imported session" if parsed.session.mode == "coding" else "Imported task"
    )
    # Bound to the current selection like a new conversation. Unbound, it
    # could be listed and read but never reopened: the client only connects a
    # conversation whose provider it can resolve.
    snapshots = await asyncio.to_thread(
        session_snapshots, SessionCreate(mode=parsed.session.mode)
    )
    snapshots["requires_rebind"] = bool(
        parsed.session.mode in {"coding", "research"}
        and not snapshots["provider_profile_id"]
    )
    session_id = await store.create_session(parsed.session.mode, title, **snapshots)
    try:
        await store.import_tree(session_id, import_entries(parsed), parsed.active_leaf)
        overrides = _imported_settings(parsed.session.settings)
        if overrides:
            await store.update_session(session_id, settings_json=overrides)
    except Exception:
        # Never leave half a conversation behind.
        await store.delete(session_id)
        raise
    row = await store.get_session(session_id)
    assert row is not None
    return {"id": row.id, "mode": row.mode, "title": row.title}


# -- canvas ------------------------------------------------------------------

#: Earlier versions a canvas keeps, newest last.
MAX_CANVAS_VERSIONS = 30


def _canvas_wire(row: ArtifactRow) -> dict[str, Any]:
    return {
        "id": row.id,
        "session_id": row.session_id,
        "run_id": row.run_id,
        "kind": row.kind,
        "title": row.title,
        "content": row.content,
        "metadata": row.metadata,
        "created_at": row.created_at,
        "updated_at": row.updated_at,
    }


@router.post("/sessions/{session_id}/canvas", status_code=201)
async def create_canvas(session_id: str, request: CanvasCreate) -> dict[str, Any]:
    """Open a long answer or code block in its own editable, versioned panel."""

    store = _store()
    if await store.get_session(session_id) is None:
        raise _not_found()
    row = await store.upsert_artifact(
        uuid.uuid4().hex,
        session_id,
        run_id=None,
        kind="canvas",
        title=request.title or "Canvas",
        content=request.content,
        metadata={"language": request.language, "versions": []},
    )
    return _canvas_wire(row)


@router.put("/canvas/{artifact_id}")
async def update_canvas(artifact_id: str, request: CanvasUpdate) -> dict[str, Any]:
    """Save a new version; the one it replaces joins the version history."""

    store = _store()
    current = await store.artifact(artifact_id)
    if current is None or current.kind != "canvas":
        raise _not_found("canvas_not_found")
    if request.content == current.content and request.title in {None, current.title}:
        return _canvas_wire(current)
    raw_versions = current.metadata.get("versions")
    versions = list(raw_versions) if isinstance(raw_versions, list) else []
    if request.content != current.content:
        versions.append({"content": current.content, "saved_at": current.updated_at})
    row = await store.upsert_artifact(
        current.id,
        current.session_id,
        run_id=current.run_id,
        kind="canvas",
        title=request.title or current.title,
        content=request.content,
        metadata={**current.metadata, "versions": versions[-MAX_CANVAS_VERSIONS:]},
    )
    return _canvas_wire(row)


# -- projects ----------------------------------------------------------------


def _project_wire(row: ProjectRow) -> dict[str, Any]:
    return {
        "id": row.id,
        "name": row.name,
        "instructions": row.instructions,
        "created_at": row.created_at,
        "updated_at": row.updated_at,
        "session_count": row.session_count,
        "origin_mode": row.origin_mode,
    }


@router.get("/projects")
async def projects(
    q: str | None = Query(default=None, max_length=200),
) -> dict[str, Any]:
    """Every project, shared by Chat, Research and Coding; with ``q``, those
    whose name or instructions contain it."""

    return {"projects": [_project_wire(row) for row in await _store().projects(q)]}


@router.post("/projects", status_code=201)
async def create_project(request: ProjectCreate) -> dict[str, Any]:
    return _project_wire(
        await _store().create_project(
            request.name, request.instructions, request.origin_mode
        )
    )


@router.patch("/projects/{project_id}")
async def patch_project(project_id: str, request: ProjectPatch) -> dict[str, Any]:
    row = await _store().update_project(
        project_id, name=request.name, instructions=request.instructions
    )
    if row is None:
        raise _not_found("project_not_found")
    return _project_wire(row)


@router.delete("/projects/{project_id}", status_code=204)
async def delete_project(project_id: str) -> Response:
    if not await _store().delete_project(project_id):
        raise _not_found("project_not_found")
    await attachment_service().purge_unreferenced()
    return Response(status_code=204)


@router.get("/projects/{project_id}/attachments")
async def project_attachments(project_id: str) -> dict[str, Any]:
    store = _store()
    if await store.project(project_id) is None:
        raise _not_found("project_not_found")
    rows = await store.attachments(project_id=project_id)
    return {"attachments": [attachment_wire(row) for row in rows]}


# -- attachments -------------------------------------------------------------


@router.post("/attachments", status_code=201)
async def create_attachment(request: AttachmentCreate) -> dict[str, Any]:
    store = _store()
    if (
        request.session_id is not None
        and await store.get_session(request.session_id) is None
    ):
        raise _not_found()
    if (
        request.project_id is not None
        and await store.project(request.project_id) is None
    ):
        raise _not_found("project_not_found")
    try:
        data = base64.b64decode(request.content_base64, validate=True)
    except (ValueError, binascii.Error) as exc:
        raise HTTPException(
            status_code=422,
            detail={
                "code": "attachment_invalid",
                "message": "The file data is corrupt.",
            },
        ) from exc
    try:
        row = await attachment_service(store).add(
            filename=request.filename,
            data=data,
            session_id=request.session_id,
            project_id=request.project_id,
        )
    except AttachmentError as exc:
        raise HTTPException(
            status_code=413 if exc.code == "attachment_too_large" else 422,
            detail={"code": exc.code, "message": str(exc)},
        ) from exc
    return attachment_wire(row)


@router.get("/attachments/{attachment_id}")
async def attachment(attachment_id: str) -> dict[str, Any]:
    row = await _store().attachment(attachment_id)
    if row is None:
        raise _not_found("attachment_not_found")
    return attachment_wire(row)


@router.get("/attachments/{attachment_id}/content")
async def attachment_content(attachment_id: str) -> Response:
    store = _store()
    row = await store.attachment(attachment_id)
    if row is None:
        raise _not_found("attachment_not_found")
    try:
        data = await attachment_service(store).read(row)
    except FileNotFoundError as exc:
        raise _not_found("attachment_not_found") from exc
    # Images render inline as thumbnails; everything else downloads. The type
    # is the sniffed one, never the browser's claim, and nosniff is global.
    disposition = "inline" if row.kind == "image" else "attachment"
    safe_name = re.sub(r"[^A-Za-z0-9._ -]", "_", row.filename)[:200]
    return Response(
        content=data,
        media_type=row.media_type,
        headers={
            # The plain name for old clients, then the real one in any script.
            "Content-Disposition": f'{disposition}; filename="{safe_name}"; '
            f"filename*=UTF-8''{quote(row.filename, safe='')}",
            "Cache-Control": "private, max-age=3600",
        },
    )


@router.delete("/attachments/{attachment_id}", status_code=204)
async def delete_attachment(attachment_id: str) -> Response:
    store = _store()
    if not await store.delete_attachment(attachment_id):
        raise _not_found("attachment_not_found")
    await attachment_service(store).purge_unreferenced()
    return Response(status_code=204)


__all__ = [
    "CANVAS_BODY_LIMIT",
    "IMPORT_BODY_LIMIT",
    "attachment_service",
    "deleted_payload",
    "router",
]
