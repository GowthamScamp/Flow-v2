"""Reusable FastAPI router for settings, providers, and workspaces.

Mount with ``app.include_router(create_settings_router(...), prefix="/api/v1")``.
Authentication remains an application-level concern so the same router works in
the authenticated desktop server and isolated unit tests.
"""

from __future__ import annotations

from fastapi import APIRouter, HTTPException, status
from pydantic import ValidationError

from ..llm.errors import ProviderError
from ..llm.provider_service import ProviderRuntimeService
from .models import (
    AppSettings,
    ModelInfo,
    ProviderProfileCreate,
    ProviderProfilePublic,
    ProviderProfileUpdate,
    ProviderTestResult,
    WorkspaceProfile,
    WorkspaceProfileCreate,
    WorkspaceProfileUpdate,
)
from .secrets import SecretStoreError
from .service import SettingsService, SettingsValidationError
from .store import SettingsConflictError, SettingsNotFoundError, SettingsStoreError


def create_settings_router(
    service: SettingsService, runtime: ProviderRuntimeService | None = None
) -> APIRouter:
    router = APIRouter(tags=["settings"])
    provider_runtime = runtime or ProviderRuntimeService(service)

    @router.get("/settings", response_model=AppSettings)
    def get_settings() -> AppSettings:
        return service.get_settings()

    @router.put("/settings", response_model=AppSettings)
    def put_settings(request: AppSettings) -> AppSettings:
        try:
            return service.save_settings(request)
        except Exception as exc:
            raise _http_error(exc) from exc

    @router.get("/providers", response_model=list[ProviderProfilePublic])
    def list_providers(enabled_only: bool = False) -> list[ProviderProfilePublic]:
        return service.list_providers(enabled_only=enabled_only)

    @router.post(
        "/providers", response_model=ProviderProfilePublic, status_code=status.HTTP_201_CREATED
    )
    def create_provider(request: ProviderProfileCreate) -> ProviderProfilePublic:
        try:
            return service.create_provider(request)
        except Exception as exc:
            raise _http_error(exc) from exc

    @router.get("/providers/{provider_id}", response_model=ProviderProfilePublic)
    def get_provider(provider_id: str) -> ProviderProfilePublic:
        try:
            return service.get_provider(provider_id)
        except Exception as exc:
            raise _http_error(exc) from exc

    @router.put("/providers/{provider_id}", response_model=ProviderProfilePublic)
    def update_provider(
        provider_id: str, request: ProviderProfileUpdate
    ) -> ProviderProfilePublic:
        try:
            return service.update_provider(provider_id, request)
        except Exception as exc:
            raise _http_error(exc) from exc

    @router.delete("/providers/{provider_id}", response_model=ProviderProfilePublic)
    def delete_provider(provider_id: str) -> ProviderProfilePublic:
        try:
            return service.delete_provider(provider_id)
        except Exception as exc:
            raise _http_error(exc) from exc

    @router.get("/providers/{provider_id}/models", response_model=list[ModelInfo])
    async def list_provider_models(provider_id: str) -> list[ModelInfo]:
        try:
            return await provider_runtime.list_models(provider_id)
        except Exception as exc:
            raise _http_error(exc, provider_operation=True) from exc

    @router.post("/providers/{provider_id}/test", response_model=ProviderTestResult)
    async def test_provider(provider_id: str) -> ProviderTestResult:
        try:
            # test_provider returns a typed negative result for network/model
            # failures, making onboarding errors actionable instead of generic 5xx.
            return await provider_runtime.test_provider(provider_id)
        except Exception as exc:
            raise _http_error(exc, provider_operation=True) from exc

    @router.get("/workspaces", response_model=list[WorkspaceProfile])
    def list_workspaces() -> list[WorkspaceProfile]:
        return service.list_workspaces()

    @router.post(
        "/workspaces", response_model=WorkspaceProfile, status_code=status.HTTP_201_CREATED
    )
    def create_workspace(request: WorkspaceProfileCreate) -> WorkspaceProfile:
        try:
            return service.create_workspace(request)
        except Exception as exc:
            raise _http_error(exc) from exc

    @router.get("/workspaces/{workspace_id}", response_model=WorkspaceProfile)
    def get_workspace(workspace_id: str) -> WorkspaceProfile:
        try:
            return service.get_workspace(workspace_id)
        except Exception as exc:
            raise _http_error(exc) from exc

    @router.put("/workspaces/{workspace_id}", response_model=WorkspaceProfile)
    def update_workspace(
        workspace_id: str, request: WorkspaceProfileUpdate
    ) -> WorkspaceProfile:
        try:
            return service.update_workspace(workspace_id, request)
        except Exception as exc:
            raise _http_error(exc) from exc

    @router.delete("/workspaces/{workspace_id}", response_model=WorkspaceProfile)
    def delete_workspace(workspace_id: str) -> WorkspaceProfile:
        try:
            return service.delete_workspace(workspace_id)
        except Exception as exc:
            raise _http_error(exc) from exc

    return router


def _http_error(exc: Exception, *, provider_operation: bool = False) -> HTTPException:
    if isinstance(exc, SettingsNotFoundError):
        return HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail={"code": "settings_not_found", "message": str(exc)},
        )
    if isinstance(exc, SettingsConflictError):
        return HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail={"code": "settings_conflict", "message": str(exc)},
        )
    if isinstance(exc, (SettingsValidationError, ValidationError, ValueError)):
        return HTTPException(
            status_code=422,
            detail={"code": "settings_invalid", "message": str(exc)[:2_000]},
        )
    if isinstance(exc, ProviderError) or provider_operation:
        return HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail={
                "code": getattr(exc, "code", "provider_error"),
                "message": str(exc)[:2_000],
            },
        )
    if isinstance(exc, (SecretStoreError, SettingsStoreError)):
        return HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail={"code": "settings_storage_error", "message": "settings storage failed"},
        )
    return HTTPException(
        status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
        detail={"code": "internal_error", "message": "unexpected settings operation failure"},
    )


__all__ = ["create_settings_router"]
