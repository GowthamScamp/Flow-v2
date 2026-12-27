"""Authenticated, strictly validated REST API used by the desktop workbench."""

from __future__ import annotations

import asyncio
import base64
import binascii
import logging
import os
import re
import sqlite3
import subprocess
import threading
import time
import weakref
from collections import deque
from collections.abc import Coroutine
from datetime import UTC, datetime
from pathlib import Path, PurePosixPath
from typing import Any, Literal

import httpx
from fastapi import APIRouter, Depends, HTTPException, Query, Request
from fastapi import Path as ApiPath
from fastapi.responses import Response, StreamingResponse

from . import config as config_module
from .api.schemas import (
    ClientErrorReport,
    DocumentCreate,
    DocumentReindex,
    DocumentUrlCreate,
    FileWrite,
    OllamaPullRequest,
    ReportExport,
    SearchProfileTestResult,
    SessionCreate,
    SessionPatch,
    WorkspaceEntryCreate,
    WorkspaceEntryRename,
)
from .api_chat import attachment_service, deleted_payload
from .audit import get_audit_log, redact_sensitive
from .auth import auth_required, require_http_auth
from .custom_commands import discover_commands
from .diagnostics import export_diagnostics
from .file_security import remove_tree
from .llm.errors import ProviderError
from .llm.ollama_runtime import ModelRuntimeStatus, RuntimeLogTail
from .llm.registry import provider_catalog
from .logging_security import reported_failure
from .memory.db import ArtifactRow, SessionRow, SessionStore
from .memory.vector import build_vector_store, flush_vector_deletions
from .rag.ingest import IngestError
from .rag.service import LibraryService
from .reports import (
    CitedSource,
    listed_sources,
    markdown_to_html,
    render_bibtex,
    render_docx,
    render_pdf,
    render_ris,
)
from .run_registry import (
    active_session_run_id,
    begin_workspace_mutation,
    cancel_session_run,
    canonical_workspace_key,
    end_workspace_mutation,
    session_run_active,
)
from .sandbox.git_reading import IGNORE_SUBMODULE_CONTENT, reading_environment
from .sandbox.jail import JailError, resolve_in_jail
from .sandbox.process import scrubbed_environment
from .sandbox.select import workspace_sandbox
from .search.base import SearchError
from .search.select import build_profile_search_provider
from .services import (
    get_library_service,
    get_operation_manager,
    get_provider_runtime,
    get_settings_service,
)
from .session_binding import item_noun, session_snapshots
from .settings import (
    AppSettings,
    MemorySecretUpdate,
    PermissionSettings,
    ProviderProfileCreate,
    ProviderProfileUpdate,
    ProviderTestResult,
    SearchProfileCreate,
    SearchProfilePublic,
    SearchProfileUpdate,
    SecretStoreError,
    SettingsConflictError,
    SettingsNotFoundError,
    SettingsStoreError,
    SettingsValidationError,
    WorkspacePermissionSettings,
    WorkspaceProfileCreate,
    WorkspaceProfileUpdate,
    permission_preset,
)
from .settings.models import ModelCatalog
from .tools.code.diff import (
    WriteConflictError,
    atomic_delete_text,
    atomic_write_text,
    content_hash,
    read_snapshot,
)
from .tools.output import ToolOutputResponse, ToolOutputStore
from .tools.research.extract import UrlError
from .tools.research.fetch_page import (
    ResponseTooLarge,
    favicon_for,
    read_public_page,
)
from .transcript_wire import path_wire
from .usage import (
    PERIOD_SECONDS,
    ResearchRunUsage,
    ResearchUsage,
    UsagePeriod,
    UsageReport,
    UsageSummary,
    research_usage,
)

router = APIRouter(prefix="/api/v1", dependencies=[Depends(require_http_auth)])
_log = logging.getLogger(__name__)
_last_retention_maintenance: tuple[str, float] | None = None
#: The clean-up at work now, if any: one at a time, and stopped when Flow closes.
_maintenance: asyncio.Task[None] | None = None
_client_error_times: deque[float] = deque()


@router.post("/diagnostics/client-error")
async def report_client_error(
    report: ClientErrorReport, request: Request
) -> dict[str, bool]:
    now = time.monotonic()
    while _client_error_times and _client_error_times[0] < now - 60:
        _client_error_times.popleft()
    if len(_client_error_times) >= 30:
        return {"accepted": False}
    _client_error_times.append(now)
    logging.getLogger("flow.renderer").warning(
        "Renderer failure: kind=%s name=%s surface=%s request_id=%s",
        report.kind,
        report.name,
        report.surface,
        request.state.request_id,
    )
    return {"accepted": True}


@router.get(
    "/diagnostics/export",
    response_class=Response,
    responses={
        200: {
            "content": {
                "application/zip": {"schema": {"type": "string", "format": "binary"}}
            }
        }
    },
)
async def diagnostics_export() -> Response:
    content = await export_diagnostics(
        config_module.config.data_dir, get_settings_service(), _store()
    )
    return Response(
        content,
        media_type="application/zip",
        headers={"Content-Disposition": 'attachment; filename="flow-diagnostics.zip"'},
    )


_checkpoint_locks: weakref.WeakValueDictionary[str, asyncio.Lock] = (
    weakref.WeakValueDictionary()
)


def _store() -> SessionStore:
    return SessionStore(config_module.config.db_path)


async def _forget_files(store: SessionStore, removed: object) -> None:
    """Delete what was kept on disk for tasks just removed for good.

    Their rows go with the task, but the attached files and the full output of
    their tools stayed: only deleting an attachment or a project by hand ever
    swept the files, and the output waited for its own time limit.
    """

    if removed:
        with reported_failure(
            "removing attached files", expected=(OSError, sqlite3.Error)
        ):
            await attachment_service(store).purge_unreferenced()
        with reported_failure(
            "removing tool output", expected=(OSError, sqlite3.Error)
        ):
            outputs = ToolOutputStore(config_module.config.data_dir)
            await asyncio.to_thread(outputs.forget_runs, await store.run_ids())


async def _record_audit(
    event: str, session_id: str | None = None, **fields: Any
) -> None:
    try:
        enabled = await asyncio.to_thread(
            lambda: get_settings_service().get_settings().privacy.audit_enabled
        )
    except Exception:
        # Auditing fails safe: an unreadable setting records the event anyway.
        _log.warning(
            "Could not read the audit setting; recording %s", event, exc_info=True
        )
        enabled = True
    if enabled:
        await get_audit_log().record(event, session_id, **fields)


def _session_wire(row: SessionRow) -> dict[str, Any]:
    return {
        "id": row.id,
        "mode": row.mode,
        "title": row.title or "(untitled)",
        "created_at": row.created_at,
        "updated_at": row.updated_at,
        "message_count": row.message_count,
        "provider_profile_id": row.provider_profile_id,
        "provider": row.provider_snapshot,
        "workspace_profile_id": row.workspace_profile_id,
        "workspace": row.workspace_snapshot,
        "permission": row.permission_snapshot,
        "context_summary": row.context_summary,
        "requires_rebind": row.requires_rebind,
        "pinned": row.pinned_at is not None,
        "project_id": row.project_id,
        "settings": row.settings,
    }


def _http_error(exc: Exception) -> HTTPException:
    if isinstance(exc, SettingsNotFoundError):
        return HTTPException(
            status_code=404, detail={"code": "not_found", "message": str(exc)}
        )
    if isinstance(exc, SettingsConflictError):
        return HTTPException(
            status_code=409, detail={"code": "conflict", "message": str(exc)}
        )
    if isinstance(exc, (SettingsValidationError, ValueError)):
        return HTTPException(
            status_code=422,
            detail={"code": "validation_error", "message": str(exc)},
        )
    if isinstance(exc, ProviderError):
        return HTTPException(
            status_code=502,
            detail={
                "code": getattr(exc, "code", "provider_error"),
                "message": str(exc)[:2_000],
            },
        )
    if isinstance(exc, SearchError):
        return HTTPException(
            status_code=502,
            detail={"code": "search_provider_error", "message": str(exc)[:2_000]},
        )
    if isinstance(exc, (SecretStoreError, SettingsStoreError)):
        return HTTPException(
            status_code=500,
            detail={
                "code": "settings_storage_error",
                "message": "Settings storage failed.",
            },
        )
    return HTTPException(
        status_code=500,
        detail={"code": "internal_error", "message": "Unexpected internal error."},
    )


async def _forget_vectors(store: SessionStore, session_id: str | None = None) -> int:
    """Remove the memories of deleted tasks; how many tasks are still to do."""

    while True:
        cleanup = await flush_vector_deletions(store, limit=100)
        if cleanup["error"]:
            await get_audit_log().record(
                "vector_cleanup_degraded",
                session_id,
                pending=cleanup["pending"],
                error=cleanup["error"],
            )
        if cleanup["error"] or not cleanup["pending"] or not cleanup["completed"]:
            return int(cleanup["pending"])


def _cleaning_up() -> bool:
    return _maintenance is not None and not _maintenance.done()


def _clean_up(work: Coroutine[Any, Any, None]) -> None:
    """Do this beside the answer, or leave it to the next time while one is going."""

    global _maintenance
    if not _cleaning_up():
        _maintenance = asyncio.create_task(work, name="flow-clean-up")
    else:
        work.close()


async def _forget_purged_vectors(store: SessionStore) -> None:
    """The memories of tasks whose undo window has passed. They used to wait for a
    later launch; the answer to the delete does not wait for them."""

    with reported_failure("removing memories of deleted tasks"):
        settings = await asyncio.to_thread(get_settings_service().get_settings)
        if settings.memory.enabled:
            await _forget_vectors(store)


async def _retention_maintenance(
    store: SessionStore, settings: AppSettings, key: str
) -> None:
    """What the user's limits remove, once the window has its first answer.

    Deleting the rest of a long history and writing out a month of audit log take
    longer than the window waits for that answer. Each part is tried whatever
    became of the one before it.
    """

    global _last_retention_maintenance
    now = time.time()
    privacy = settings.privacy
    with reported_failure("history retention", expected=(sqlite3.Error,)):
        cutoff = now - privacy.history_retention_days * 86_400
        while True:
            if not await store.prune_older_than(cutoff):
                break
    # Whether or not something went just now: Flow may have closed, the last time,
    # between deleting tasks and deleting their files.
    await _forget_files(store, True)
    with reported_failure("trimming finished runs", expected=(sqlite3.Error,)):
        await store.prune_run_events()
    if settings.memory.enabled:
        with reported_failure("memory retention", expected=(OSError, sqlite3.Error)):
            await _forget_vectors(store)
    with reported_failure("audit retention", expected=(OSError, UnicodeError)):
        await get_audit_log().prune_older_than(
            now - privacy.audit_retention_days * 86_400
        )
    with reported_failure("tool output retention", expected=(OSError, UnicodeError)):
        await asyncio.to_thread(
            ToolOutputStore(config_module.config.data_dir).prune,
            now - privacy.tool_output_retention_days * 86_400,
        )
    # Mark success only after maintenance completes. Keying by the data directory
    # prevents one embedded/test instance from throttling a different database, and
    # monotonic time is immune to wall-clock jumps.
    _last_retention_maintenance = (key, time.monotonic())


async def stop_maintenance() -> None:
    """End the clean-up when Flow closes: it goes on at the next launch, and must
    not hold up saving what is still running."""

    task = _maintenance
    if task is not None and not task.done():
        task.cancel()
        await asyncio.wait({task})


@router.get("/bootstrap")
async def bootstrap() -> dict[str, Any]:
    service = get_settings_service()
    settings = await asyncio.to_thread(service.get_settings)
    maintenance_key = str(config_module.config.data_dir.resolve())
    last_key, last_run = _last_retention_maintenance or ("", float("-inf"))
    # Maintenance is intentionally lazy and at most hourly: the desktop app has
    # no always-on scheduler, while bootstrap is guaranteed to run on launch.
    if (
        maintenance_key != last_key or time.monotonic() - last_run >= 3600
    ) and not _cleaning_up():
        maintenance_store = _store()
        # The first of them now, so the list below does not offer what is about to
        # go; usually that is all there is. A database that is busy this moment is no
        # reason to give the window no answer.
        with reported_failure("history retention", expected=(sqlite3.Error,)):
            await maintenance_store.prune_older_than(
                time.time() - settings.privacy.history_retention_days * 86_400
            )
        _clean_up(_retention_maintenance(maintenance_store, settings, maintenance_key))
    providers, search_profiles, workspaces, sessions = await asyncio.gather(
        asyncio.to_thread(service.list_providers),
        asyncio.to_thread(service.list_search_profiles),
        asyncio.to_thread(service.list_workspaces),
        _store().sessions(limit=50),
    )
    memory_store = await asyncio.to_thread(
        build_vector_store,
        enabled=settings.memory.enabled,
    )
    memory_health = await memory_store.health()
    return {
        "api_version": "v1",
        "auth_required": auth_required(),
        "onboarding_required": not settings.onboarding_completed,
        "settings": settings,
        "providers": providers,
        "search_profiles": search_profiles,
        "workspaces": workspaces,
        "sessions": [_session_wire(row) for row in sessions],
        "features": {
            "coding": True,
            "research": True,
            "ollama": True,
            "openrouter": True,
            "desktop": True,
            "demo": False,
        },
        "security": {
            "credential_store": service.secrets.backend_name,
            "credential_store_durable": service.secrets.durable,
            "authenticated_transport": auth_required(),
        },
        "memory": memory_health,
    }


@router.get("/settings")
async def get_settings() -> AppSettings:
    return await asyncio.to_thread(get_settings_service().get_settings)


@router.put("/settings")
async def put_settings(settings: AppSettings) -> AppSettings:
    try:
        return await asyncio.to_thread(get_settings_service().save_settings, settings)
    except Exception as exc:
        raise _http_error(exc) from exc


@router.get("/settings/permissions")
async def get_permission_settings() -> PermissionSettings:
    settings = await asyncio.to_thread(get_settings_service().get_settings)
    return settings.permissions


@router.put("/settings/permissions")
async def put_permission_settings(request: PermissionSettings) -> PermissionSettings:
    service = get_settings_service()
    try:
        settings = await asyncio.to_thread(service.get_settings)
        settings.permissions = request
        saved = await asyncio.to_thread(service.save_settings, settings)
        return saved.permissions
    except Exception as exc:
        raise _http_error(exc) from exc


@router.put("/settings/memory-secret")
async def put_memory_secret(request: MemorySecretUpdate) -> AppSettings:
    try:
        return await asyncio.to_thread(
            get_settings_service().update_memory_secret, request
        )
    except Exception as exc:
        raise _http_error(exc) from exc


@router.post("/memory/test")
async def test_memory() -> dict[str, Any]:
    settings = await asyncio.to_thread(get_settings_service().get_settings)
    store = await asyncio.to_thread(
        build_vector_store,
        enabled=settings.memory.enabled,
    )
    return await store.health()


@router.get("/providers")
async def providers() -> dict[str, Any]:
    return {"providers": await asyncio.to_thread(get_settings_service().list_providers)}


@router.get("/providers/catalog")
async def providers_catalog() -> dict[str, Any]:
    return {"presets": provider_catalog()}


@router.post("/providers", status_code=201)
async def create_provider(request: ProviderProfileCreate) -> Any:
    try:
        return await asyncio.to_thread(get_settings_service().create_provider, request)
    except Exception as exc:
        raise _http_error(exc) from exc


@router.get("/providers/{provider_id}")
async def get_provider(provider_id: str) -> Any:
    try:
        return await asyncio.to_thread(get_settings_service().get_provider, provider_id)
    except Exception as exc:
        raise _http_error(exc) from exc


@router.put("/providers/{provider_id}")
async def update_provider(provider_id: str, request: ProviderProfileUpdate) -> Any:
    try:
        return await asyncio.to_thread(
            get_settings_service().update_provider, provider_id, request
        )
    except Exception as exc:
        raise _http_error(exc) from exc


@router.delete("/providers/{provider_id}")
async def delete_provider(provider_id: str) -> Any:
    try:
        return await asyncio.to_thread(
            get_settings_service().delete_provider, provider_id
        )
    except Exception as exc:
        raise _http_error(exc) from exc


# response_model, so the OpenAPI contract describes this response instead of
# leaving it as an untyped object. The TypeScript type is generated from that
# contract, so an untyped route let the hand-written client type drift silently.
@router.post("/providers/{provider_id}/test", response_model=ProviderTestResult)
async def test_provider(provider_id: str) -> ProviderTestResult:
    try:
        return await get_provider_runtime().test_provider(provider_id)
    except Exception as exc:
        raise _http_error(exc) from exc


@router.get("/providers/{provider_id}/models", response_model=ModelCatalog)
async def provider_models(provider_id: str) -> ModelCatalog:
    try:
        return ModelCatalog(
            models=await get_provider_runtime().list_models(provider_id)
        )
    except Exception as exc:
        raise _http_error(exc) from exc


@router.post("/providers/{provider_id}/models/pull", status_code=202)
async def pull_provider_model(
    provider_id: str,
    request: OllamaPullRequest,
) -> Any:
    try:
        return await get_operation_manager().start_ollama_pull(
            provider_id, request.model
        )
    except Exception as exc:
        raise _http_error(exc) from exc


@router.get("/providers/{provider_id}/runtime", response_model=ModelRuntimeStatus)
async def provider_runtime_status(provider_id: str) -> ModelRuntimeStatus:
    """Whether the model is running, loading, in memory, or not (ADR-036)."""

    try:
        return await get_provider_runtime().runtime_status(provider_id)
    except Exception as exc:
        raise _http_error(exc) from exc


@router.post("/providers/{provider_id}/runtime/load", response_model=ModelRuntimeStatus)
async def load_provider_model(provider_id: str) -> ModelRuntimeStatus:
    try:
        return await get_provider_runtime().load_model(provider_id)
    except Exception as exc:
        raise _http_error(exc) from exc


@router.post(
    "/providers/{provider_id}/runtime/unload", response_model=ModelRuntimeStatus
)
async def unload_provider_model(provider_id: str) -> ModelRuntimeStatus:
    try:
        return await get_provider_runtime().unload_model(provider_id)
    except Exception as exc:
        raise _http_error(exc) from exc


@router.get("/providers/{provider_id}/runtime/logs", response_model=RuntimeLogTail)
async def provider_runtime_logs(
    provider_id: str, limit: int = Query(default=200, ge=1, le=2_000)
) -> RuntimeLogTail:
    """The end of the log of an Ollama server Flow started, redacted."""

    try:
        lines = await asyncio.to_thread(
            get_provider_runtime().runtime_logs, provider_id, limit=limit
        )
        return RuntimeLogTail(provider_id=provider_id, lines=lines)
    except Exception as exc:
        raise _http_error(exc) from exc


@router.get("/operations")
async def operations(
    provider_id: str | None = Query(default=None, max_length=64),
    active_only: bool = False,
    limit: int = Query(default=100, ge=1, le=1_000),
) -> dict[str, Any]:
    try:
        items = await asyncio.to_thread(
            get_operation_manager().list,
            provider_id=provider_id,
            active_only=active_only,
            limit=limit,
        )
        return {"operations": items}
    except Exception as exc:
        raise _http_error(exc) from exc


@router.get("/operations/{operation_id}")
async def operation(
    operation_id: str = ApiPath(
        min_length=1,
        max_length=64,
        pattern=r"^[A-Za-z0-9_.-]+$",
    ),
) -> Any:
    try:
        return await asyncio.to_thread(get_operation_manager().get, operation_id)
    except Exception as exc:
        raise _http_error(exc) from exc


@router.delete("/operations/{operation_id}")
async def cancel_operation(
    operation_id: str = ApiPath(
        min_length=1,
        max_length=64,
        pattern=r"^[A-Za-z0-9_.-]+$",
    ),
) -> Any:
    try:
        return await get_operation_manager().cancel(operation_id)
    except Exception as exc:
        raise _http_error(exc) from exc


@router.get("/search-profiles")
async def search_profiles() -> dict[str, Any]:
    return {
        "search_profiles": await asyncio.to_thread(
            get_settings_service().list_search_profiles
        )
    }


@router.post("/search-profiles", status_code=201)
async def create_search_profile(request: SearchProfileCreate) -> SearchProfilePublic:
    try:
        return await asyncio.to_thread(
            get_settings_service().create_search_profile, request
        )
    except Exception as exc:
        raise _http_error(exc) from exc


@router.get("/search-profiles/{profile_id}")
async def get_search_profile(profile_id: str) -> SearchProfilePublic:
    try:
        return await asyncio.to_thread(
            get_settings_service().get_search_profile, profile_id
        )
    except Exception as exc:
        raise _http_error(exc) from exc


@router.put("/search-profiles/{profile_id}")
async def update_search_profile(
    profile_id: str, request: SearchProfileUpdate
) -> SearchProfilePublic:
    try:
        return await asyncio.to_thread(
            get_settings_service().update_search_profile, profile_id, request
        )
    except Exception as exc:
        raise _http_error(exc) from exc


@router.delete("/search-profiles/{profile_id}")
async def delete_search_profile(profile_id: str) -> SearchProfilePublic:
    try:
        return await asyncio.to_thread(
            get_settings_service().delete_search_profile, profile_id
        )
    except Exception as exc:
        raise _http_error(exc) from exc


@router.post(
    "/search-profiles/{profile_id}/test", response_model=SearchProfileTestResult
)
async def test_search_profile(profile_id: str) -> SearchProfileTestResult:
    service = get_settings_service()
    try:
        profile = await asyncio.to_thread(service.get_search_profile_record, profile_id)
    except Exception as exc:
        raise _http_error(exc) from exc

    try:
        api_key = await asyncio.to_thread(service.resolve_search_secret, profile)
        provider = build_profile_search_provider(
            profile,
            api_key=api_key,
            # A disabled profile may still be tested before it is enabled.
            require_enabled=False,
        )
        results = await asyncio.wait_for(
            provider.search("Flow connectivity test", max_results=1),
            timeout=min(profile.timeout_seconds + 1.0, 121.0),
        )
        public = await asyncio.to_thread(
            service.record_search_health, profile_id, healthy=True
        )
        return SearchProfileTestResult(
            ok=True,
            search_profile_id=profile_id,
            checked_at=public.last_checked_at or datetime.now().astimezone(),
            message="Search provider connected successfully.",
            result_count=len(results),
            profile=public,
        )
    except Exception as exc:
        failure: Exception = (
            SearchError("search provider test timed out")
            if isinstance(exc, TimeoutError)
            else exc
        )
        health_message = (
            str(failure)[:2_000]
            if isinstance(failure, SearchError)
            else "search provider test failed"
        )
        with reported_failure(
            "search health persistence",
            expected=(OSError, sqlite3.Error, SettingsStoreError),
        ):
            await asyncio.to_thread(
                service.record_search_health,
                profile_id,
                healthy=False,
                error=health_message,
            )
        raise _http_error(failure) from failure


@router.get("/workspaces")
async def workspaces() -> dict[str, Any]:
    return {
        "workspaces": await asyncio.to_thread(get_settings_service().list_workspaces)
    }


@router.post("/workspaces", status_code=201)
async def create_workspace(request: WorkspaceProfileCreate) -> Any:
    try:
        return await asyncio.to_thread(get_settings_service().create_workspace, request)
    except OSError as exc:
        raise _folder_unavailable() from exc
    except Exception as exc:
        raise _http_error(exc) from exc


@router.get("/workspaces/{workspace_id}")
async def get_workspace(workspace_id: str) -> Any:
    try:
        return await asyncio.to_thread(
            get_settings_service().get_workspace, workspace_id
        )
    except Exception as exc:
        raise _http_error(exc) from exc


@router.put("/workspaces/{workspace_id}")
async def update_workspace(workspace_id: str, request: WorkspaceProfileUpdate) -> Any:
    try:
        return await asyncio.to_thread(
            get_settings_service().update_workspace, workspace_id, request
        )
    except OSError as exc:
        raise _folder_unavailable() from exc
    except Exception as exc:
        raise _http_error(exc) from exc


@router.get("/workspaces/{workspace_id}/permissions")
async def workspace_permissions(workspace_id: str) -> dict[str, Any]:
    service = get_settings_service()
    try:
        settings, workspace = await asyncio.gather(
            asyncio.to_thread(service.get_settings),
            asyncio.to_thread(service.get_workspace, workspace_id),
        )
        resolved = dict(settings.permissions.defaults)
        if workspace.permission_mode != settings.default_permission_mode:
            resolved = permission_preset(workspace.permission_mode)
        resolved.update(workspace.permission_overrides)
        return {
            "workspace_id": workspace.id,
            "preset": workspace.permission_mode,
            "defaults": settings.permissions.defaults,
            "overrides": workspace.permission_overrides,
            "resolved": resolved,
        }
    except Exception as exc:
        raise _http_error(exc) from exc


@router.put("/workspaces/{workspace_id}/permissions")
async def put_workspace_permissions(
    workspace_id: str, request: WorkspacePermissionSettings
) -> dict[str, Any]:
    service = get_settings_service()
    try:
        await asyncio.to_thread(
            service.update_workspace,
            workspace_id,
            WorkspaceProfileUpdate(permission_overrides=request.overrides),
        )
        return await workspace_permissions(workspace_id)
    except Exception as exc:
        raise _http_error(exc) from exc


@router.delete("/workspaces/{workspace_id}")
async def delete_workspace(workspace_id: str) -> Any:
    try:
        return await asyncio.to_thread(
            get_settings_service().delete_workspace, workspace_id
        )
    except Exception as exc:
        raise _http_error(exc) from exc


def _folder_unavailable() -> HTTPException:
    """A drive that is locked, failing or gone: looking at the folder is an error."""

    return HTTPException(
        status_code=409,
        detail={
            "code": "workspace_unavailable",
            "message": "This folder cannot be opened right now. Check that its drive "
            "is connected and unlocked, then try again.",
        },
    )


def _workspace_root(workspace_id: str) -> Path:
    try:
        profile = get_settings_service().get_workspace(workspace_id)
    except Exception as exc:
        raise _http_error(exc) from exc
    try:
        root = profile.path.resolve(strict=True)
    except OSError as exc:
        raise _folder_unavailable() from exc
    if not root.is_dir():
        raise _folder_unavailable()
    return root


@router.get("/workspaces/{workspace_id}/commands")
async def workspace_commands(workspace_id: str) -> dict[str, list[dict[str, str]]]:
    """The slash commands this project declares for itself."""

    root = await asyncio.to_thread(_workspace_root, workspace_id)
    commands = await asyncio.to_thread(discover_commands, root)
    return {
        "commands": [
            {"name": item.name, "description": item.description, "body": item.body}
            for item in commands
        ]
    }


#: Entries one listing of a project's files holds.
_TREE_LIMIT = 2_000


@router.get("/workspaces/{workspace_id}/tree")
async def workspace_tree(
    workspace_id: str,
    path: str = Query(default="", max_length=2_000),
    depth: int = Query(default=3, ge=1, le=64),
) -> dict[str, Any]:
    """The project's files and folders, up to 2,000 of them, nearest first."""

    root = await asyncio.to_thread(_workspace_root, workspace_id)
    try:
        start = resolve_in_jail(root, path or ".")
    except JailError as exc:
        raise HTTPException(
            status_code=400, detail={"code": "path_outside_workspace"}
        ) from exc
    skip = {
        ".git",
        "node_modules",
        ".venv",
        "__pycache__",
        "dist",
        "build",
        "graphify-out",
    }

    def scan(directory: Path, room: int) -> list[tuple[dict[str, Any], Path]]:
        output: list[tuple[dict[str, Any], Path]] = []
        try:
            entries = sorted(
                os.scandir(directory),
                key=lambda item: (
                    not item.is_dir(follow_symlinks=False),
                    item.name.lower(),
                ),
            )
        except OSError:
            return output
        for entry in entries:
            # A Windows junction is not a symlink to Python, but it is a link:
            # listed, it would be shown under the path of what it points at.
            if (
                len(output) >= room
                or entry.name in skip
                or entry.is_symlink()
                or entry.is_junction()
            ):
                continue
            try:
                listed = Path(entry.path).relative_to(root).as_posix()
                candidate = resolve_in_jail(root, listed)
            except (JailError, ValueError, OSError):
                continue
            relative = candidate.relative_to(root).as_posix()
            if os.path.normcase(relative) != os.path.normcase(listed):
                continue
            node: dict[str, Any] = {
                "name": entry.name,
                "path": relative,
                "kind": "directory" if entry.is_dir(follow_symlinks=False) else "file",
            }
            output.append((node, candidate))
        return output

    def by_level() -> list[dict[str, Any]]:
        # A level at a time. Depth first, one large folder early in the alphabet
        # used up the whole allowance, and every folder after it, and the
        # project's own top-level files, were missing without a word.
        room = _TREE_LIMIT
        top: list[dict[str, Any]] = []
        waiting: deque[tuple[list[dict[str, Any]], Path, int]] = deque(
            [(top, start, depth)]
        )
        while waiting and room > 0:
            nodes, directory, remaining = waiting.popleft()
            for node, inside in scan(directory, room):
                room -= 1
                nodes.append(node)
                if node["kind"] == "directory" and remaining > 1:
                    children: list[dict[str, Any]] = []
                    node["children"] = children
                    waiting.append((children, inside, remaining - 1))
        return top

    return {"root": str(root), "entries": await asyncio.to_thread(by_level)}


@router.get("/workspaces/{workspace_id}/file")
async def workspace_file(
    workspace_id: str, path: str = Query(min_length=1, max_length=2_000)
) -> dict[str, Any]:
    root = await asyncio.to_thread(_workspace_root, workspace_id)
    try:
        target = resolve_in_jail(root, path)
    except JailError as exc:
        raise HTTPException(
            status_code=400, detail={"code": "path_outside_workspace"}
        ) from exc
    try:
        if not target.is_file():
            raise HTTPException(status_code=404, detail={"code": "file_not_found"})
        if target.stat().st_size > 2 * 1024 * 1024:
            raise HTTPException(status_code=413, detail={"code": "file_too_large"})
        snapshot = await asyncio.to_thread(read_snapshot, target)
    except HTTPException:
        raise
    except UnicodeError as exc:
        raise HTTPException(status_code=415, detail={"code": "file_not_utf8"}) from exc
    except OSError as exc:
        raise HTTPException(status_code=404, detail={"code": "file_not_found"}) from exc
    content = snapshot.content
    return {
        "path": target.relative_to(root).as_posix(),
        "content": content,
        "sha256": content_hash(content),
        "language": target.suffix.removeprefix(".").lower() or "text",
    }


@router.put("/workspaces/{workspace_id}/file")
async def save_workspace_file(workspace_id: str, request: FileWrite) -> dict[str, Any]:
    root = await asyncio.to_thread(_workspace_root, workspace_id)
    try:
        target = resolve_in_jail(root, request.path)
    except JailError as exc:
        raise HTTPException(
            status_code=400, detail={"code": "path_outside_workspace"}
        ) from exc
    try:
        snapshot = await asyncio.to_thread(read_snapshot, target)
    except UnicodeError as exc:
        raise HTTPException(status_code=415, detail={"code": "file_not_utf8"}) from exc
    except OSError as exc:
        raise HTTPException(
            status_code=409,
            detail={"code": "file_unavailable", "message": "File cannot be edited."},
        ) from exc
    expected_current = snapshot.sha256 if snapshot.exists else content_hash("")
    if expected_current != request.expected_sha256:
        raise HTTPException(
            status_code=409,
            detail={
                "code": "file_changed",
                "message": "File changed since it was opened.",
            },
        )
    try:
        # Re-resolve after the potentially long client/editor interval and before
        # replacement so a swapped parent symlink cannot silently retarget a write.
        if resolve_in_jail(root, request.path) != target:
            raise WriteConflictError("workspace path changed")
        written_sha256 = await asyncio.to_thread(
            atomic_write_text,
            target,
            request.content,
            expected_exists=snapshot.exists,
            expected_sha256=snapshot.sha256,
        )
    except (WriteConflictError, JailError, UnicodeError) as exc:
        raise HTTPException(
            status_code=409,
            detail={
                "code": "file_changed",
                "message": "File changed since it was opened.",
            },
        ) from exc
    except OSError as exc:
        raise HTTPException(
            status_code=409,
            detail={"code": "file_unavailable", "message": "File cannot be edited."},
        ) from exc
    relative_path = target.relative_to(root).as_posix()
    await _record_audit(
        "user_file_write",
        None,
        workspace_id=workspace_id,
        path=relative_path,
        before_sha256=request.expected_sha256,
        after_sha256=written_sha256,
        actor="local_user",
    )
    return {
        "path": relative_path,
        "sha256": written_sha256,
        "saved": True,
    }


def _explorer_target(root: Path, requested: str) -> Path:
    """Resolve one explorer target, refusing everything the jail cannot vouch for.

    ``resolve_in_jail`` follows links, so a link inside the workspace pointing
    inside it resolves to its target — renaming or deleting through one would act
    on something other than the row the user clicked. The tree endpoint already
    hides links, so refusing any path that passes through one (a symlink, or a
    Windows junction, which Python does not count as a symlink) costs nothing
    and keeps the operation equal to what was displayed.
    """
    try:
        target = resolve_in_jail(root, requested)
    except JailError as exc:
        raise HTTPException(
            status_code=400, detail={"code": "path_outside_workspace"}
        ) from exc
    if target == Path(os.path.realpath(root)):
        raise HTTPException(
            status_code=400,
            detail={
                "code": "path_is_workspace_root",
                "message": "The workspace root itself cannot be modified.",
            },
        )
    current = Path(str(root))
    through_link = target.is_symlink()
    for part in PurePosixPath(str(requested).replace("\\", "/").lstrip("/")).parts:
        current = current / part
        if current.is_symlink() or current.is_junction():
            through_link = True
            break
    if through_link:
        raise HTTPException(
            status_code=400,
            detail={
                "code": "path_is_symlink",
                "message": (
                    "Links are not shown in the explorer and cannot be modified here."
                ),
            },
        )
    return target


def _workspace_relative(root: Path, target: Path) -> str:
    """``target`` as a POSIX path relative to the resolved workspace root."""

    return target.relative_to(Path(os.path.realpath(root))).as_posix()


@router.post("/workspaces/{workspace_id}/entry", status_code=201)
async def create_workspace_entry(
    workspace_id: str, request: WorkspaceEntryCreate
) -> dict[str, Any]:
    """Create an empty file or a directory. Never overwrites an existing entry."""
    root = await asyncio.to_thread(_workspace_root, workspace_id)
    # Resolution touches the disk (realpath, symlink checks), so it runs off
    # the event loop like the operation itself.
    target = await asyncio.to_thread(_explorer_target, root, request.path)

    def create() -> None:
        if target.exists():
            raise FileExistsError(target)
        target.parent.mkdir(parents=True, exist_ok=True)
        if request.kind == "directory":
            target.mkdir()
        else:
            # `x` fails rather than truncating if the path appeared in the
            # meantime, which `open(..., "w")` would not.
            with open(target, "x", encoding="utf-8"):
                pass

    try:
        await asyncio.to_thread(create)
    except FileExistsError as exc:
        raise HTTPException(
            status_code=409,
            detail={"code": "entry_exists", "message": "That path already exists."},
        ) from exc
    except OSError as exc:
        raise HTTPException(
            status_code=409,
            detail={
                "code": "entry_unavailable",
                "message": "The entry could not be created.",
            },
        ) from exc

    relative_path = await asyncio.to_thread(_workspace_relative, root, target)
    await _record_audit(
        "user_entry_create",
        None,
        workspace_id=workspace_id,
        path=relative_path,
        kind=request.kind,
        actor="local_user",
    )
    return {"path": relative_path, "kind": request.kind, "created": True}


@router.post("/workspaces/{workspace_id}/entry/rename")
async def rename_workspace_entry(
    workspace_id: str, request: WorkspaceEntryRename
) -> dict[str, Any]:
    """Move a file or directory within the workspace. Never overwrites."""
    root = await asyncio.to_thread(_workspace_root, workspace_id)
    source = await asyncio.to_thread(_explorer_target, root, request.path)
    destination = await asyncio.to_thread(_explorer_target, root, request.new_path)
    # Windows calls ``readme.md`` and ``README.md`` one file, and its paths come back
    # spelled as on the disk: what is new is the spelling that was asked for.
    asked = PurePosixPath(request.new_path.replace("\\", "/")).name
    respelled = source == destination and source.name != asked
    if respelled:
        destination = source.with_name(asked)
    elif source == destination:
        return {
            "path": await asyncio.to_thread(_workspace_relative, root, source),
            "renamed": False,
        }

    def move() -> None:
        if not source.exists():
            raise FileNotFoundError(source)
        # `os.rename` silently replaces an existing destination on POSIX, so the
        # no-clobber rule is enforced here rather than relying on the syscall.
        # The remaining window is one local user racing themselves.
        if destination.exists() and not respelled:
            raise FileExistsError(destination)
        destination.parent.mkdir(parents=True, exist_ok=True)
        os.rename(source, destination)

    try:
        await asyncio.to_thread(move)
    except FileNotFoundError as exc:
        raise HTTPException(
            status_code=404, detail={"code": "entry_not_found"}
        ) from exc
    except FileExistsError as exc:
        raise HTTPException(
            status_code=409,
            detail={"code": "entry_exists", "message": "That path already exists."},
        ) from exc
    except OSError as exc:
        raise HTTPException(
            status_code=409,
            detail={
                "code": "entry_unavailable",
                "message": "The entry could not be moved.",
            },
        ) from exc

    from_path = await asyncio.to_thread(_workspace_relative, root, source)
    to_path = await asyncio.to_thread(_workspace_relative, root, destination)
    await _record_audit(
        "user_entry_rename",
        None,
        workspace_id=workspace_id,
        path=from_path,
        new_path=to_path,
        actor="local_user",
    )
    return {"path": to_path, "previous_path": from_path, "renamed": True}


@router.delete("/workspaces/{workspace_id}/entry")
async def delete_workspace_entry(
    workspace_id: str, path: str = Query(min_length=1, max_length=2_000)
) -> dict[str, Any]:
    """Delete a file, or a directory and everything inside it.

    A directory delete is recursive because refusing it would leave a folder
    created here impossible to remove. The count of removed entries is audited
    and returned so the caller can report exactly what went.
    """
    root = await asyncio.to_thread(_workspace_root, workspace_id)
    target = await asyncio.to_thread(_explorer_target, root, path)

    def remove() -> tuple[str, int]:
        if not target.exists():
            raise FileNotFoundError(target)
        if target.is_dir():
            removed = sum(1 for _ in target.rglob("*")) + 1
            # Read-only entries too, as git's objects are (B-209).
            remove_tree(target)
            return "directory", removed
        target.unlink()
        return "file", 1

    try:
        kind, removed = await asyncio.to_thread(remove)
    except FileNotFoundError as exc:
        raise HTTPException(
            status_code=404, detail={"code": "entry_not_found"}
        ) from exc
    except OSError as exc:
        raise HTTPException(
            status_code=409,
            detail={
                "code": "entry_unavailable",
                "message": "The entry could not be deleted.",
            },
        ) from exc

    relative_path = await asyncio.to_thread(_workspace_relative, root, target)
    await _record_audit(
        "user_entry_delete",
        None,
        workspace_id=workspace_id,
        path=relative_path,
        kind=kind,
        removed=removed,
        actor="local_user",
    )
    return {"path": relative_path, "kind": kind, "removed": removed, "deleted": True}


@router.get("/workspaces/{workspace_id}/search")
async def search_workspace(
    workspace_id: str,
    q: str = Query(min_length=1, max_length=500),
    limit: int = Query(default=100, ge=1, le=500),
) -> dict[str, Any]:
    root = await asyncio.to_thread(_workspace_root, workspace_id)

    def search() -> list[dict[str, Any]]:
        matches: list[dict[str, Any]] = []
        needle = q.casefold()
        skip = {
            ".git",
            "node_modules",
            ".venv",
            "__pycache__",
            "dist",
            "build",
            "graphify-out",
        }
        for directory, dirs, files in os.walk(root):
            # os.walk walks into a Windows junction even without followlinks.
            dirs[:] = [
                name
                for name in dirs
                if name not in skip
                and not Path(directory, name).is_symlink()
                and not Path(directory, name).is_junction()
            ]
            for filename in files:
                raw_path = Path(directory, filename)
                if raw_path.is_symlink():
                    continue
                relative = Path(directory, filename).relative_to(root).as_posix()
                try:
                    path = resolve_in_jail(root, relative)
                    if path.stat().st_size > 2 * 1024 * 1024:
                        continue
                    for number, line in enumerate(
                        path.read_text(encoding="utf-8", errors="replace").splitlines(),
                        1,
                    ):
                        if needle in line.casefold():
                            matches.append(
                                {
                                    "path": path.relative_to(root).as_posix(),
                                    "line": number,
                                    "preview": line[:500],
                                }
                            )
                            if len(matches) >= limit:
                                return matches
                except (JailError, OSError):
                    continue
        return matches

    return {"query": q, "matches": await asyncio.to_thread(search)}


def _line_ending_option(root: Path) -> list[str]:
    """The user's ``core.autocrlf``, as an option for the status command.

    That runs without the user's own Git settings, since those can name programs
    to run. But Git for Windows turns this one on for everybody, and without it
    a file that was only checked out can be listed as changed.
    """

    try:
        found = subprocess.run(
            ["git", "-C", str(root), "config", "--get", "core.autocrlf"],
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=5,
            env={**scrubbed_environment(), "GIT_TERMINAL_PROMPT": "0"},
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
            check=False,
        )
    except (OSError, subprocess.SubprocessError):
        return []
    value = found.stdout.strip().lower()
    return ["-c", f"core.autocrlf={value}"] if value in {"true", "input"} else []


def _bounded_git_status(root: Path) -> dict[str, Any]:
    """Read a bounded Git status without buffering an entire large repository."""

    env = scrubbed_environment()
    env.update(
        {
            "GIT_CONFIG_NOSYSTEM": "1",
            "GIT_CONFIG_GLOBAL": "NUL" if os.name == "nt" else "/dev/null",
            "GIT_OPTIONAL_LOCKS": "0",
            "GIT_TERMINAL_PROMPT": "0",
        }
    )
    command = [
        "git",
        "-c",
        "core.fsmonitor=false",
        "-c",
        "core.untrackedCache=false",
        # Names as they are: quoted and escaped, one with an accent named no file.
        "-c",
        "core.quotePath=false",
        *_line_ending_option(root),
        "-C",
        str(root),
        "status",
        "--short",
        "--branch",
        IGNORE_SUBMODULE_CONTENT,
    ]
    process: subprocess.Popen[str] | None = None
    timed_out = threading.Event()
    truncated = False
    lines: list[str] = []
    try:
        env = reading_environment("git", root, env)
        process = subprocess.Popen(
            command,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
            encoding="utf-8",
            errors="replace",
            env=env,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )

        def stop_for_timeout() -> None:
            timed_out.set()
            if process is not None and process.poll() is None:
                process.kill()

        timer = threading.Timer(8.0, stop_for_timeout)
        timer.daemon = True
        timer.start()
        assert process.stdout is not None
        try:
            for line in process.stdout:
                lines.append(line.rstrip("\r\n")[:4_000])
                if len(lines) > 500:
                    truncated = True
                    process.kill()
                    break
            process.wait(timeout=3)
        finally:
            timer.cancel()
            process.stdout.close()
    except (OSError, subprocess.SubprocessError) as exc:
        if process is not None and process.poll() is None:
            process.kill()
        return {
            "available": False,
            "branch": None,
            "status": [],
            "error": str(redact_sensitive(str(exc), limit=500))[:500],
        }

    if timed_out.is_set():
        return {
            "available": False,
            "branch": None,
            "status": [],
            "error": "git status timed out",
        }
    if process.returncode != 0 and not truncated:
        return {
            "available": False,
            "branch": None,
            "status": [],
            "error": str(redact_sensitive("\n".join(lines), limit=500))[:500]
            or "git status failed",
        }
    branch = (
        lines[0].removeprefix("## ") if lines and lines[0].startswith("## ") else None
    )
    status_lines = lines[1:500]
    if truncated:
        status_lines.append("!! [status truncated at 500 lines]")
    return {"available": True, "branch": branch, "status": status_lines, "error": None}


@router.get("/workspaces/{workspace_id}/git")
async def workspace_git(workspace_id: str) -> dict[str, Any]:
    root = await asyncio.to_thread(_workspace_root, workspace_id)

    def inspect() -> dict[str, Any]:
        git_marker = root / ".git"
        try:
            if not git_marker.exists() or git_marker.is_symlink():
                return {
                    "available": False,
                    "branch": None,
                    "status": [],
                    "error": "not a workspace repository",
                }
            marker_resolved = git_marker.resolve()
            if marker_resolved != root and root not in marker_resolved.parents:
                return {
                    "available": False,
                    "branch": None,
                    "status": [],
                    "error": "external git metadata is blocked",
                }
            if git_marker.is_file():
                marker = git_marker.read_text(encoding="utf-8", errors="strict")[:4_096]
                prefix, _, location = marker.partition(":")
                if prefix.strip().lower() != "gitdir" or not location.strip():
                    return {
                        "available": False,
                        "branch": None,
                        "status": [],
                        "error": "invalid git metadata",
                    }
                metadata = (root / location.strip()).resolve()
                if metadata != root and root not in metadata.parents:
                    return {
                        "available": False,
                        "branch": None,
                        "status": [],
                        "error": "external git metadata is blocked",
                    }
        except (OSError, UnicodeError):
            return {
                "available": False,
                "branch": None,
                "status": [],
                "error": "git metadata is unavailable",
            }
        return _bounded_git_status(root)

    return await asyncio.to_thread(inspect)


@router.get("/workspaces/{workspace_id}/instructions")
async def workspace_instructions(workspace_id: str) -> dict[str, Any]:
    root = await asyncio.to_thread(_workspace_root, workspace_id)
    names = ("AGENTS.md", "CLAUDE.md", "README.md", "README")
    discovered: list[dict[str, Any]] = []
    for name in names:
        try:
            path = resolve_in_jail(root, name)
        except JailError:
            continue
        if (
            path.is_file()
            and not path.is_symlink()
            and path.stat().st_size <= 512 * 1024
        ):
            discovered.append(
                {
                    "path": name,
                    "content": await asyncio.to_thread(
                        path.read_text, encoding="utf-8", errors="replace"
                    ),
                }
            )
    return {"instructions": discovered}


def _document_payload(document: Any) -> dict[str, Any]:
    return {
        "id": document.id,
        "title": document.title,
        "source": document.source,
        "media_type": document.media_type,
        "byte_size": document.byte_size,
        "status": document.status,
        "error": redact_sensitive(document.error),
        "chunk_count": document.chunk_count,
        "created_at": document.created_at,
        "updated_at": document.updated_at,
    }


async def _require_library(store: SessionStore) -> LibraryService:
    # Opening the store reads embedded Qdrant's collection from disk; keep it
    # off the event loop, as every other vector-store construction already is.
    library = await asyncio.to_thread(get_library_service, store)
    if library is None:
        raise HTTPException(
            status_code=409,
            detail={
                "code": "library_unavailable",
                "message": (
                    "The document library needs Memory, which is off. Turn it on "
                    "in Settings > Memory."
                ),
            },
        )
    return library


@router.get("/documents")
async def list_documents() -> dict[str, Any]:
    """Every document in the library, newest first.

    Reading is allowed even with Memory off: the panel should render
    an empty library rather than an error the user cannot act on from there.
    """

    store = _store()
    return {"documents": [_document_payload(item) for item in await store.documents()]}


def _document_bytes(content_base64: str) -> bytes:
    try:
        return base64.b64decode(content_base64, validate=True)
    except (ValueError, binascii.Error) as exc:
        raise HTTPException(
            status_code=422,
            detail={
                "code": "document_unreadable",
                "message": "the file content was not valid base64.",
            },
        ) from exc


@router.post("/documents", status_code=201)
async def add_document(request: DocumentCreate) -> dict[str, Any]:
    """Read, chunk and index an uploaded file."""

    library = await _require_library(_store())
    data = _document_bytes(request.content_base64)
    filename = request.filename
    try:
        document = await library.add(
            data, filename=filename, media_type=request.media_type
        )
    except IngestError as exc:
        raise HTTPException(
            status_code=422,
            detail={"code": "document_unreadable", "message": str(exc)[:2_000]},
        ) from exc
    except Exception as exc:
        # Indexing failed after the document was accepted -- most often the
        # first-run embedding model download. The row records the reason; this
        # repeats it so the upload does not appear to have simply vanished.
        raise HTTPException(
            status_code=409,
            detail={"code": "document_index_failed", "message": str(exc)[:2_000]},
        ) from exc
    return _document_payload(document)


@router.post("/documents/url", status_code=201)
async def add_document_from_url(request: DocumentUrlCreate) -> dict[str, Any]:
    """Read a public page (SSRF-guarded, robots.txt honoured) into the library."""

    library = await _require_library(_store())
    try:
        page = await read_public_page(request.url)
    except (UrlError, httpx.HTTPError, ResponseTooLarge) as exc:
        # A time-out, among others, has no words of its own, and the window then
        # said that adding the page had failed and nothing more.
        message = str(exc) or (
            "the page did not answer in time. Try again later."
            if isinstance(exc, httpx.TimeoutException)
            else "the page could not be read."
        )
        raise HTTPException(
            status_code=422,
            detail={"code": "document_unreadable", "message": message[:2_000]},
        ) from exc
    try:
        document = await library.add_text(
            page.text,
            title=page.title or request.url,
            source=page.url,
            media_type=page.media_type,
        )
    except IngestError as exc:
        raise HTTPException(
            status_code=422,
            detail={"code": "document_unreadable", "message": str(exc)[:2_000]},
        ) from exc
    except Exception as exc:
        raise HTTPException(
            status_code=409,
            detail={"code": "document_index_failed", "message": str(exc)[:2_000]},
        ) from exc
    return _document_payload(document)


@router.get("/favicon", response_class=Response)
async def site_favicon(
    host: str = Query(min_length=3, max_length=253, pattern=r"^[A-Za-z0-9.-]+$"),
) -> Response:
    """A site's icon for the research trace, fetched and cached by the backend.

    The renderer's CSP serves images only from 'self', so remote favicons are
    proxied through here -- SSRF-guarded, size-bounded and cached.
    """

    icon = await favicon_for(host.lower())
    if icon is None:
        return Response(status_code=204, headers={"Cache-Control": "max-age=86400"})
    body, media_type = icon
    return Response(
        content=body,
        media_type=media_type,
        headers={
            "Cache-Control": "max-age=604800",
            "X-Content-Type-Options": "nosniff",
            "Content-Security-Policy": "default-src 'none'",
        },
    )


@router.post("/documents/{document_id}/reindex")
async def reindex_document(
    document_id: str, request: DocumentReindex
) -> dict[str, Any]:
    """Replace a document's text and vectors with a fresh read of the file.

    The recovery path for a document whose first index failed -- most often the
    embedding model download -- and the only way to correct one whose file has
    changed on disk without losing its place in the library.
    """

    library = await _require_library(_store())
    data = _document_bytes(request.content_base64)
    try:
        document = await library.reindex(document_id, data)
    except KeyError as exc:
        raise HTTPException(
            status_code=404, detail={"code": "document_not_found"}
        ) from exc
    except IngestError as exc:
        raise HTTPException(
            status_code=422,
            detail={"code": "document_unreadable", "message": str(exc)[:2_000]},
        ) from exc
    except Exception as exc:
        # The row already records the failure; repeating it here stops the
        # retry from looking like it simply did nothing.
        raise HTTPException(
            status_code=409,
            detail={"code": "document_index_failed", "message": str(exc)[:2_000]},
        ) from exc
    return _document_payload(document)


@router.get("/documents/{document_id}/chunks")
async def document_chunks(
    document_id: str,
) -> dict[str, Any]:
    store = _store()
    if await store.document(document_id) is None:
        raise HTTPException(status_code=404, detail={"code": "document_not_found"})
    chunks = await store.document_chunks(document_id)
    return {
        "chunks": [
            {"id": chunk.id, "ordinal": chunk.ordinal, "text": chunk.text}
            for chunk in chunks
        ]
    }


@router.delete("/documents/{document_id}", status_code=204)
async def delete_document(
    document_id: str,
) -> Response:
    library = await _require_library(_store())
    if not await library.delete(document_id):
        raise HTTPException(status_code=404, detail={"code": "document_not_found"})
    return Response(status_code=204)


@router.get("/sessions")
async def sessions(
    limit: int = Query(default=50, ge=1, le=200),
    mode: Literal["coding", "research", "chat", "work", "skeleton"] | None = None,
    cursor: float | None = Query(default=None, gt=0),
    cursor_id: str | None = Query(default=None, max_length=64),
    status: Literal["active", "idle"] | None = None,
    project_id: str | None = Query(default=None, max_length=64),
    in_project: bool | None = None,
) -> dict[str, Any]:
    """Conversations, newest first. ``in_project=false`` leaves out those that
    belong to a project, which the sidebar lists under the project instead.

    ``next_cursor`` and ``next_cursor_id`` name the last row shown; passing them
    back as ``cursor`` and ``cursor_id`` continues from there, however long the
    history is."""

    # Work holds what was Chat and Research (3.0).
    modes = (
        None if mode is None else ("chat", "research") if mode == "work" else (mode,)
    )
    rows = await _store().sessions(
        # One more than asked for says whether another page follows. Whether a
        # run is active is known only in memory, so that filter looks further.
        limit + 1 if status is None else 1_000,
        project_id=project_id,
        in_project=in_project,
        modes=modes,
        before=None if cursor is None else (cursor, cursor_id),
    )
    if status is not None:
        active = status == "active"
        rows = [row for row in rows if session_run_active(row.id) == active]
    page = rows[:limit]
    last = page[-1] if len(rows) > limit else None
    return {
        "sessions": [_session_wire(row) for row in page],
        "next_cursor": last.updated_at if last else None,
        "next_cursor_id": last.id if last else None,
    }


@router.post("/sessions", status_code=201)
async def create_session(request: SessionCreate) -> dict[str, Any]:
    try:
        snapshots = await asyncio.to_thread(session_snapshots, request)
        # Chat included: the socket refuses every one of these modes without a
        # provider snapshot, so a providerless chat was created only to fail on
        # its first prompt and linger as an empty "(untitled)" conversation.
        if (
            request.mode in {"coding", "research", "chat"}
            and not snapshots["provider_profile_id"]
        ):
            raise SettingsValidationError(
                "Choose a model in Settings > Providers & models first."
            )
        if request.mode == "coding":
            # The same check the session socket makes, made before anything is
            # stored: a coding session that cannot start (Docker not running,
            # an untrusted workspace set to run on the host) used to be created
            # anyway and left behind empty.
            workspace = snapshots["workspace_snapshot"] or {}
            try:
                await asyncio.to_thread(
                    workspace_sandbox, workspace.get("path"), workspace
                )
            except OSError as exc:
                raise _folder_unavailable() from exc
            except ValueError as exc:
                raise SettingsValidationError(str(exc)) from exc
        store = _store()
        if (
            request.project_id is not None
            and await store.project(request.project_id) is None
        ):
            raise SettingsNotFoundError("project not found")
        session_id = await store.create_session(
            request.mode, request.title, **snapshots
        )
        extras: dict[str, object] = {}
        if request.project_id is not None:
            extras["project_id"] = request.project_id
        if request.settings is not None:
            extras["settings_json"] = request.settings.model_dump(
                mode="json", exclude_none=True
            )
        if extras:
            await store.update_session(session_id, **extras)
        row = await store.get_session(session_id)
        assert row is not None
        return _session_wire(row)
    except HTTPException:
        raise
    except Exception as exc:
        raise _http_error(exc) from exc


@router.get("/sessions/{session_id}")
async def get_session(
    session_id: str,
    history: bool = Query(
        default=True, description="Also send the messages of the shown branch."
    ),
) -> dict[str, Any]:
    store = _store()
    row = await store.get_session(session_id)
    if row is None:
        raise HTTPException(status_code=404, detail={"code": "session_not_found"})
    result = _session_wire(row)
    if not history:
        return result
    attachments = {
        item.id: item for item in await store.attachments(session_id=session_id)
    }
    result["history"] = path_wire(await store.path(session_id), attachments)
    return result


@router.patch("/sessions/{session_id}")
async def patch_session(session_id: str, request: SessionPatch) -> dict[str, Any]:
    store = _store()
    current = await store.get_session(session_id)
    if current is None:
        raise HTTPException(status_code=404, detail={"code": "session_not_found"})
    runtime_fields = {
        "provider_id",
        "workspace_id",
        "permission_mode",
        "tool_permissions",
    }
    if request.mode is not None and current.mode not in {"chat", "research"}:
        raise HTTPException(
            status_code=409,
            detail={
                "code": "mode_fixed",
                "message": "Only a task in Work can turn Research on or off. Start "
                "one there to research this.",
            },
        )
    mode = request.mode or current.mode
    changes = [
        *(
            ["change its model, folder or permissions"]
            if request.model_fields_set & runtime_fields
            else []
        ),
        *(
            [f"turn Research {'on' if mode == 'research' else 'off'}"]
            if mode != current.mode
            else []
        ),
    ]

    def refuse_during_a_run() -> None:
        if changes and session_run_active(session_id):
            raise HTTPException(
                status_code=409,
                detail={
                    "code": "session_busy",
                    "message": f"Stop this {item_noun(current.mode)} first, then "
                    f"{' and '.join(changes)}.",
                },
            )

    refuse_during_a_run()
    try:
        service = get_settings_service()
        updates: dict[str, Any] = {}
        provided = request.model_fields_set
        effective_workspace_id = (
            request.workspace_id
            if "workspace_id" in provided
            else current.workspace_profile_id
        )
        if mode != current.mode:
            updates["mode"] = mode
        if "title" in provided and request.title is not None:
            updates["title"] = request.title
        if "pinned" in provided and request.pinned is not None:
            updates["pinned_at"] = time.time() if request.pinned else None
        if "project_id" in provided:
            if (
                request.project_id is not None
                and await store.project(request.project_id) is None
            ):
                raise SettingsNotFoundError("project not found")
            updates["project_id"] = request.project_id
        if "settings" in provided:
            updates["settings_json"] = (
                request.settings.model_dump(mode="json", exclude_none=True)
                if request.settings is not None
                else None
            )
        if "provider_id" in provided:
            profile = (
                await asyncio.to_thread(
                    service.get_provider_profile, request.provider_id
                )
                if request.provider_id
                else None
            )
            updates["provider_profile_id"] = request.provider_id
            updates["provider_snapshot"] = (
                profile.model_dump(mode="json", exclude={"secret_ref"})
                if profile
                else None
            )
        if "workspace_id" in provided:
            workspace = (
                await asyncio.to_thread(service.get_workspace, request.workspace_id)
                if request.workspace_id
                else None
            )
            updates["workspace_profile_id"] = request.workspace_id
            updates["workspace_snapshot"] = (
                workspace.model_dump(mode="json") if workspace else None
            )
            app_settings = await asyncio.to_thread(service.get_settings)
            permission = request.permission_mode or (
                workspace.permission_mode
                if workspace
                else app_settings.default_permission_mode
            )
            defaults = app_settings.permissions.defaults
            if request.permission_mode is not None or (
                workspace is not None
                and workspace.permission_mode != app_settings.default_permission_mode
            ):
                defaults = permission_preset(permission)
            resolved = {
                **defaults,
                **(workspace.permission_overrides if workspace else {}),
            }
            updates["permission_snapshot"] = {
                "mode": permission.value,
                "capabilities": {
                    capability.value: decision.value
                    for capability, decision in resolved.items()
                },
            }
        if "permission_mode" in provided and request.permission_mode is not None:
            workspace = (
                await asyncio.to_thread(service.get_workspace, effective_workspace_id)
                if effective_workspace_id
                else None
            )
            resolved = {
                **permission_preset(request.permission_mode),
                **(workspace.permission_overrides if workspace else {}),
            }
            updates["permission_snapshot"] = {
                "mode": request.permission_mode.value,
                "capabilities": {
                    capability.value: decision.value
                    for capability, decision in resolved.items()
                },
            }
        if "permission_snapshot" in updates or "tool_permissions" in provided:
            snapshot = dict(
                updates.get("permission_snapshot", current.permission_snapshot) or {}
            )
            settings = await asyncio.to_thread(service.get_settings)
            session_tools = (
                request.tool_permissions
                if "tool_permissions" in provided
                else (current.permission_snapshot or {}).get("session_tools", {})
            )
            if not isinstance(session_tools, dict):
                session_tools = {}
            snapshot["tool_permissions"] = {
                **settings.permissions.tool_overrides,
                **settings.permissions.workspace_tools.get(
                    effective_workspace_id or "", {}
                ),
                **session_tools,
            }
            snapshot["session_tools"] = session_tools
            updates["permission_snapshot"] = snapshot
        provider_id = updates.get("provider_profile_id", current.provider_profile_id)
        updates["requires_rebind"] = bool(
            mode in {"coding", "research"} and not provider_id
        )
        # One may have started while the new rules were read.
        refuse_during_a_run()
        await store.update_session(session_id, **updates)
        row = await store.get_session(session_id)
        assert row is not None
        return _session_wire(row)
    except HTTPException:
        raise
    except Exception as exc:
        raise _http_error(exc) from exc


@router.delete("/sessions/{session_id}")
async def delete_session(
    session_id: str,
    undoable: bool = Query(
        default=False,
        description="Keep the conversation restorable for a short undo window.",
    ),
) -> dict[str, Any]:
    store = _store()
    current = await store.get_session(session_id)
    if current is None:
        raise HTTPException(status_code=404, detail={"code": "session_not_found"})
    # A background run owns both the durable event stream and any pending
    # approval for this session. Deleting those rows underneath it leaves the
    # worker alive but unable to persist its terminal state. Require an
    # explicit cancel (and completion) before destructive session cleanup.
    if session_run_active(session_id):
        raise HTTPException(
            status_code=409,
            detail={
                "code": "session_busy",
                "message": f"This {item_noun(current.mode)} is still working. Stop "
                "it first, then delete it.",
            },
        )
    if undoable:
        # Hidden now, purged once the undo window has passed (and at startup).
        await store.soft_delete(session_id)
        purged = await store.purge_deleted()
        await _forget_files(store, purged)
        if purged:
            _clean_up(_forget_purged_vectors(store))
        return deleted_payload(session_id, time.time())
    try:
        vector_memory_enabled = (
            await asyncio.to_thread(get_settings_service().get_settings)
        ).memory.enabled
    except Exception:
        _log.warning(
            "Could not read the memory setting while deleting a conversation",
            exc_info=True,
        )
        vector_memory_enabled = None
    await store.delete(session_id)
    await _forget_files(store, True)
    pending = 1
    if vector_memory_enabled:
        pending = await _forget_vectors(store, session_id)
    return {
        "status": "deleted",
        "id": session_id,
        "memory_cleanup": "pending" if pending else "completed",
    }


@router.get("/sessions/{session_id}/runs")
async def session_runs(
    session_id: str, limit: int = Query(default=100, ge=1, le=500)
) -> dict[str, Any]:
    if await _store().get_session(session_id) is None:
        raise HTTPException(status_code=404, detail={"code": "session_not_found"})
    return {"runs": await _store().runs(session_id, limit)}


@router.get("/runs")
async def runs(
    status: str | None = Query(default=None, max_length=32),
    limit: int = Query(default=100, ge=1, le=500),
) -> dict[str, Any]:
    allowed = {
        None,
        "active",
        "planning",
        "executing",
        "awaiting_approval",
        "completed",
        "failed",
        "cancelled",
    }
    if status not in allowed:
        raise HTTPException(
            status_code=422,
            detail={"code": "invalid_run_status", "message": "Unknown run status."},
        )
    rows = await _store().list_runs(
        status=None if status == "active" else status, limit=limit
    )
    if status == "active":
        rows = [row for row in rows if row.completed_at is None]
    return {"runs": [row.__dict__ for row in rows]}


@router.get("/runs/{run_id}")
async def get_run(run_id: str) -> dict[str, Any]:
    row = await _store().get_run(run_id)
    if row is None:
        raise HTTPException(status_code=404, detail={"code": "run_not_found"})
    return row.__dict__


@router.get("/runs/{run_id}/tool-calls/{call_id}/output")
async def tool_call_output(run_id: str, call_id: str) -> ToolOutputResponse:
    run = await _store().get_run(run_id)
    if run is None:
        raise HTTPException(status_code=404, detail={"code": "run_not_found"})
    if not run.retain_history:
        raise HTTPException(status_code=404, detail={"code": "tool_output_not_found"})
    try:
        return await asyncio.to_thread(
            ToolOutputStore(config_module.config.data_dir).read, run_id, call_id
        )
    except (FileNotFoundError, ValueError) as exc:
        raise HTTPException(
            status_code=404, detail={"code": "tool_output_not_found"}
        ) from exc


@router.get("/usage/summary")
async def usage_summary(period: UsagePeriod = "30d") -> UsageSummary:
    """Settings → Usage: tokens by conversation mode, local and API apart."""

    window = PERIOD_SECONDS[period]
    since = None if window is None else time.time() - window
    profiles = await asyncio.to_thread(get_settings_service().store.list_providers)
    return await _store().usage_summary(
        period=period,
        since=since,
        kinds={profile.id: profile.kind.value for profile in profiles},
    )


@router.get("/usage/research-runs")
async def research_runs_usage(
    limit: int = Query(default=20, ge=1, le=100),
) -> ResearchUsage:
    """Settings → Usage: the latest research runs, their time against the
    mode's, the stages that ran out of time, and web-search credits."""

    runs: list[ResearchRunUsage] = []
    for row in await _store().delivered_research_runs(limit):
        record = row.state.get("record")
        if not isinstance(record, dict):
            continue  # delivered before runs kept a record
        try:
            runs.append(
                ResearchRunUsage(
                    run_id=row.run_id,
                    session_id=row.session_id,
                    finished_at=row.updated_at,
                    **record,
                )
            )
        except ValueError:  # pydantic.ValidationError
            _log.warning("Skipped a research run record that does not parse")
    return research_usage(runs)


@router.get("/runs/{run_id}/usage")
async def run_usage(
    run_id: str, limit: int = Query(default=500, ge=1, le=1000)
) -> UsageReport:
    if await _store().get_run(run_id) is None:
        raise HTTPException(status_code=404, detail={"code": "run_not_found"})
    return await _store().usage_report(run_id=run_id, limit=limit)


@router.get("/sessions/{session_id}/usage")
async def session_usage(
    session_id: str, limit: int = Query(default=500, ge=1, le=1000)
) -> UsageReport:
    if await _store().get_session(session_id) is None:
        raise HTTPException(status_code=404, detail={"code": "session_not_found"})
    return await _store().usage_report(session_id=session_id, limit=limit)


@router.get("/sessions/{session_id}/messages/{message_seq}/usage")
async def message_usage(
    session_id: str,
    message_seq: int = ApiPath(ge=0),
    limit: int = Query(default=500, ge=1, le=1000),
) -> UsageReport:
    if await _store().get_session(session_id) is None:
        raise HTTPException(status_code=404, detail={"code": "session_not_found"})
    return await _store().usage_report(
        session_id=session_id, message_seq=message_seq, limit=limit
    )


@router.get("/runs/{run_id}/events")
async def run_events(
    run_id: str,
    after_sequence: int = Query(default=-1, ge=-1),
    limit: int = Query(default=1_000, ge=1, le=5_000),
) -> dict[str, Any]:
    if await _store().get_run(run_id) is None:
        raise HTTPException(status_code=404, detail={"code": "run_not_found"})
    rows = await _store().run_events(run_id, after_sequence=after_sequence, limit=limit)
    return {
        "events": [
            {
                "run_id": row.run_id,
                "sequence": row.sequence,
                "type": row.event_type,
                "frame": row.payload,
                "timestamp": row.created_at,
            }
            for row in rows
        ]
    }


@router.post("/runs/{run_id}/cancel")
async def cancel_run(run_id: str) -> dict[str, Any]:
    store = _store()
    row = await store.get_run(run_id)
    if row is None:
        raise HTTPException(status_code=404, detail={"code": "run_not_found"})
    if row.completed_at is not None:
        return {"accepted": False, "status": row.status, "run_id": run_id}
    # Only this run: a row whose ending was never written must not take the
    # task's current run down with it.
    accepted = active_session_run_id(row.session_id) == run_id and cancel_session_run(
        row.session_id
    )
    return {
        "accepted": accepted,
        "status": "cancelling" if accepted else row.status,
        "run_id": run_id,
    }


@router.get("/sessions/{session_id}/artifacts")
async def session_artifacts(
    session_id: str, limit: int = Query(default=100, ge=1, le=500)
) -> dict[str, Any]:
    if await _store().get_session(session_id) is None:
        raise HTTPException(status_code=404, detail={"code": "session_not_found"})
    artifacts = await _store().artifacts(session_id, limit)
    return {
        "artifacts": [
            {
                **artifact.__dict__,
                # File preimages stay server-side; the UI needs only hashes and
                # the bounded diff to render and request a revert.
                "content": ""
                if artifact.kind == "file_checkpoint"
                else artifact.content,
            }
            for artifact in artifacts
        ]
    }


@router.post("/sessions/{session_id}/checkpoints/{artifact_id}/revert")
async def revert_file_checkpoint(
    session_id: str = ApiPath(min_length=1, max_length=64),
    artifact_id: str = ApiPath(
        min_length=1, max_length=128, pattern=r"^[A-Za-z0-9_.-]+$"
    ),
) -> dict[str, Any]:
    """Restore one immutable, workspace-bound file checkpoint safely."""

    lock = _checkpoint_locks.setdefault(artifact_id, asyncio.Lock())
    async with lock:
        store = _store()
        session = await store.get_session(session_id)
        if session is None:
            raise HTTPException(status_code=404, detail={"code": "session_not_found"})
        checkpoint = await store.artifact(artifact_id)
        if (
            checkpoint is None
            or checkpoint.session_id != session_id
            or checkpoint.kind != "file_checkpoint"
        ):
            raise HTTPException(
                status_code=404, detail={"code": "checkpoint_not_found"}
            )

        workspace = session.workspace_snapshot or {}
        root = workspace.get("path")
        relative_path = checkpoint.metadata.get("path")
        after_sha256 = checkpoint.metadata.get("after_sha256")
        before_sha256 = checkpoint.metadata.get("before_sha256")
        before_exists = checkpoint.metadata.get("before_exists")
        checkpoint_workspace_id = checkpoint.metadata.get("workspace_profile_id")
        checkpoint_workspace_root = checkpoint.metadata.get("workspace_root")
        revert_state = checkpoint.metadata.get("revert_state", "ready")
        metadata_valid = (
            isinstance(root, str)
            and bool(root)
            and isinstance(relative_path, str)
            and bool(relative_path)
            and isinstance(after_sha256, str)
            and re.fullmatch(r"[a-f0-9]{64}", after_sha256) is not None
            and isinstance(before_exists, bool)
            and isinstance(checkpoint_workspace_id, str)
            and bool(checkpoint_workspace_id)
            and isinstance(checkpoint_workspace_root, str)
            and bool(checkpoint_workspace_root)
            and revert_state in {"ready", "pending", "reverted"}
        )
        if not metadata_valid:
            raise HTTPException(
                status_code=409,
                detail={
                    "code": "checkpoint_invalid",
                    "message": "What was kept of this change is incomplete, so "
                    "nothing was restored.",
                },
            )
        assert isinstance(root, str)
        assert isinstance(relative_path, str)
        assert isinstance(after_sha256, str)
        assert isinstance(checkpoint_workspace_root, str)

        if (
            checkpoint_workspace_id != session.workspace_profile_id
            or canonical_workspace_key(root) != checkpoint_workspace_root
        ):
            raise HTTPException(
                status_code=409,
                detail={
                    "code": "checkpoint_workspace_mismatch",
                    "message": (
                        "This change was made in a different folder, so it cannot "
                        "be undone from here."
                    ),
                },
            )
        if before_exists:
            if (
                not isinstance(before_sha256, str)
                or re.fullmatch(r"[a-f0-9]{64}", before_sha256) is None
                or content_hash(checkpoint.content) != before_sha256
            ):
                raise HTTPException(
                    status_code=409,
                    detail={
                        "code": "checkpoint_invalid",
                        "message": "The kept copy of this file is damaged, so "
                        "nothing was restored.",
                    },
                )
        elif before_sha256 is not None or checkpoint.content:
            raise HTTPException(
                status_code=409,
                detail={
                    "code": "checkpoint_invalid",
                    "message": "What was kept of this change is damaged, so "
                    "nothing was restored.",
                },
            )

        if checkpoint.metadata.get("reverted") is True or revert_state == "reverted":
            return _checkpoint_revert_response(checkpoint, checkpoint.metadata)

        reservation = begin_workspace_mutation(root)
        if reservation is None:
            raise HTTPException(
                status_code=409,
                detail={
                    "code": "workspace_busy",
                    "message": "A session is working in this folder. Stop it, or "
                    "wait for it to finish, then undo the change.",
                },
            )
        try:
            path = resolve_in_jail(root, relative_path)
            current = await asyncio.to_thread(read_snapshot, path)
            already_applied = (
                before_exists and current.exists and current.sha256 == before_sha256
            ) or (not before_exists and not current.exists)
            if not already_applied:
                if not current.exists or current.sha256 != after_sha256:
                    raise WriteConflictError(
                        "This file has changed since, so it was left as it is."
                    )
                pending_metadata = {
                    **checkpoint.metadata,
                    "revert_state": "pending",
                    "revert_started_at": checkpoint.metadata.get("revert_started_at")
                    or time.time(),
                }
                checkpoint = await store.upsert_artifact(
                    checkpoint.id,
                    session_id,
                    run_id=checkpoint.run_id,
                    kind=checkpoint.kind,
                    title=checkpoint.title,
                    content=checkpoint.content,
                    metadata=pending_metadata,
                )
                if before_exists:
                    new_sha256 = await asyncio.to_thread(
                        atomic_write_text,
                        path,
                        checkpoint.content,
                        expected_exists=True,
                        expected_sha256=after_sha256,
                    )
                    deleted = False
                else:
                    await asyncio.to_thread(
                        atomic_delete_text,
                        path,
                        expected_sha256=after_sha256,
                    )
                    new_sha256 = None
                    deleted = True
            else:
                new_sha256 = before_sha256 if before_exists else None
                deleted = not before_exists

            metadata = {
                **checkpoint.metadata,
                "reverted": True,
                "revert_state": "reverted",
                "reverted_at": time.time(),
                "reverted_sha256": new_sha256,
                "deleted": deleted,
            }
            checkpoint = await store.upsert_artifact(
                checkpoint.id,
                session_id,
                run_id=checkpoint.run_id,
                kind=checkpoint.kind,
                title=checkpoint.title,
                content=checkpoint.content,
                metadata=metadata,
            )
        except (JailError, OSError, UnicodeError) as exc:
            raise HTTPException(
                status_code=400,
                detail={
                    "code": "checkpoint_revert_failed",
                    "message": str(exc)[:1_000],
                },
            ) from exc
        except WriteConflictError as exc:
            raise HTTPException(
                status_code=409,
                detail={"code": "checkpoint_conflict", "message": str(exc)},
            ) from exc
        finally:
            end_workspace_mutation(reservation)

        await _record_audit(
            "file_checkpoint_revert",
            session_id,
            run_id=checkpoint.run_id,
            artifact_id=checkpoint.id,
            path=relative_path,
            deleted=deleted,
            actor="local_user",
            outcome="success",
        )
        return _checkpoint_revert_response(checkpoint, checkpoint.metadata)


def _checkpoint_revert_response(
    checkpoint: Any, metadata: dict[str, Any]
) -> dict[str, Any]:
    return {
        "status": "reverted",
        "artifact_id": checkpoint.id,
        "path": metadata.get("path"),
        "sha256": metadata.get("reverted_sha256"),
        "deleted": metadata.get("deleted", not metadata.get("before_exists", True)),
        "metadata": metadata,
    }


@router.get("/sessions/{session_id}/sources")
async def session_research_sources(
    session_id: str, limit: int = Query(default=100, ge=1, le=500)
) -> dict[str, Any]:
    store = _store()
    if await store.get_session(session_id) is None:
        raise HTTPException(status_code=404, detail={"code": "session_not_found"})
    return {"sources": await store.research_sources(session_id, limit)}


@router.get("/sessions/{session_id}/notes")
async def session_research_notes(
    session_id: str,
    limit: int = Query(default=100, ge=1, le=500),
    question: str | None = Query(default=None, max_length=500),
) -> dict[str, Any]:
    store = _store()
    if await store.get_session(session_id) is None:
        raise HTTPException(status_code=404, detail={"code": "session_not_found"})
    return {
        "notes": await store.research_notes(session_id, limit, question=question),
    }


@router.get("/sessions/{session_id}/sources/{source_id}/documents")
async def session_research_documents(
    session_id: str,
    source_id: str,
    limit: int = Query(default=5, ge=1, le=20),
) -> dict[str, Any]:
    store = _store()
    if await store.get_session(session_id) is None:
        raise HTTPException(status_code=404, detail={"code": "session_not_found"})
    source = await store.research_source(source_id)
    if source is None or source.session_id != session_id:
        raise HTTPException(status_code=404, detail={"code": "source_not_found"})
    return {"documents": await store.research_documents(source_id, limit)}


async def _report_sources(artifact: ArtifactRow) -> list[CitedSource]:
    """A report's sources, with what its run recorded about each (authors,
    publisher, dates); the report's own list where nothing was kept."""

    listed = {source.number: source for source in listed_sources(artifact.content)}
    sources = dict(listed)
    kept = artifact.metadata.get("citation_sources")
    store = _store()
    for item in kept if isinstance(kept, list) else []:
        if not isinstance(item, dict):
            continue
        number, source_id = item.get("number"), item.get("source_id")
        if not isinstance(number, int) or not isinstance(source_id, str):
            continue
        row = await store.research_source(source_id)
        if row is None:
            continue
        kind = row.metadata.get("kind")
        fallback = listed.get(number)
        sources[number] = CitedSource(
            number=number,
            title=row.title or (fallback.title if fallback else row.url),
            url=row.url
            if row.url.lower().startswith(("http://", "https://"))
            else None,
            kind=kind if isinstance(kind, str) else "web",
            authors=tuple(
                name.strip() for name in (row.author or "").split(",") if name.strip()
            ),
            publisher=row.publisher,
            published=row.published_at,
            accessed=(
                datetime.fromtimestamp(row.retrieved_at, UTC).date().isoformat()
                if row.retrieved_at
                else None
            ),
        )
    return [sources[number] for number in sorted(sources)]


@router.post("/reports/{artifact_id}/export", response_class=Response)
async def export_report(
    request: ReportExport,
    artifact_id: str = ApiPath(
        min_length=1, max_length=128, pattern=r"^[A-Za-z0-9_.-]+$"
    ),
) -> Response:
    artifact = await _store().artifact(artifact_id)
    if artifact is None or artifact.kind != "report":
        raise HTTPException(status_code=404, detail={"code": "report_not_found"})
    if len(artifact.content.encode("utf-8")) > 5 * 1024 * 1024:
        raise HTTPException(status_code=413, detail={"code": "report_too_large"})
    report_title = artifact.title[:500] or "Research report"
    safe_name = re.sub(r"[^a-z0-9_-]+", "-", report_title.lower()).strip("-")
    safe_name = safe_name[:100].rstrip("-") or "research-report"
    if request.format == "markdown":
        content = artifact.content.encode("utf-8")
        media_type, extension = "text/markdown; charset=utf-8", "md"
    elif request.format == "html":
        content = markdown_to_html(report_title, artifact.content).encode("utf-8")
        media_type, extension = "text/html; charset=utf-8", "html"
    elif request.format == "bibtex":
        content = render_bibtex(await _report_sources(artifact)).encode("utf-8")
        media_type, extension = "application/x-bibtex; charset=utf-8", "bib"
    elif request.format == "ris":
        content = render_ris(await _report_sources(artifact)).encode("utf-8")
        media_type, extension = "application/x-research-info-systems", "ris"
    elif request.format == "docx":
        content = await asyncio.to_thread(render_docx, report_title, artifact.content)
        media_type = (
            "application/vnd.openxmlformats-officedocument.wordprocessingml.document"
        )
        extension = "docx"
    else:
        content = await asyncio.to_thread(render_pdf, report_title, artifact.content)
        media_type, extension = "application/pdf", "pdf"
    await _record_audit(
        "report_export",
        artifact.session_id,
        artifact_id=artifact.id,
        run_id=artifact.run_id,
        format=request.format,
        actor="local_user",
        outcome="success",
    )
    return Response(
        content=content,
        media_type=media_type,
        headers={
            "Content-Disposition": f'attachment; filename="{safe_name}.{extension}"',
            "Cache-Control": "no-store",
            "X-Content-Type-Options": "nosniff",
            "Content-Security-Policy": (
                "default-src 'none'; style-src 'unsafe-inline'; base-uri 'none'; "
                "form-action 'none'; frame-ancestors 'none'"
            ),
        },
    )


@router.get("/reports/{artifact_id}/citations")
async def report_citations(
    artifact_id: str = ApiPath(
        min_length=1, max_length=128, pattern=r"^[A-Za-z0-9_.-]+$"
    ),
) -> dict[str, Any]:
    store = _store()
    artifact = await store.artifact(artifact_id)
    if artifact is None or artifact.kind != "report":
        raise HTTPException(status_code=404, detail={"code": "report_not_found"})
    return {"citations": await store.citations(artifact_id)}


@router.get("/audit")
async def audit(
    limit: int = Query(default=100, ge=1, le=1000),
    offset: int = Query(default=0, ge=0, le=100_000),
    event: str | None = Query(default=None, max_length=100),
    session_id: str | None = Query(default=None, max_length=64),
    run_id: str | None = Query(default=None, max_length=64),
    outcome: str | None = Query(default=None, max_length=100),
) -> dict[str, Any]:
    log = get_audit_log()
    entries = await asyncio.to_thread(
        log.query,
        limit=limit,
        offset=offset,
        event=event,
        session_id=session_id,
        run_id=run_id,
        outcome=outcome,
    )
    return {
        "entries": entries,
        "offset": offset,
        "limit": limit,
        "next_offset": offset + len(entries) if len(entries) == limit else None,
        "dropped": log.dropped,
    }


@router.get("/audit/export", response_class=StreamingResponse)
async def export_audit(
    session_id: str | None = Query(default=None, max_length=64),
    run_id: str | None = Query(default=None, max_length=64),
) -> StreamingResponse:
    log = get_audit_log()
    await _record_audit(
        "audit_export",
        session_id,
        run_id=run_id,
        actor="local_user",
        outcome="success",
    )
    return StreamingResponse(
        log.iter_jsonl(session_id=session_id, run_id=run_id),
        media_type="application/x-ndjson",
        headers={
            "Content-Disposition": 'attachment; filename="flow-audit.jsonl"',
            "Cache-Control": "no-store",
            "X-Content-Type-Options": "nosniff",
        },
    )


__all__ = ["router"]
