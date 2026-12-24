"""What a conversation is bound to: provider, workspace and permissions.

A conversation keeps snapshots of the provider, workspace and permission
settings it started with, so later edits in Settings never change one already
in progress. Creating a conversation and importing one both bind it here, to
the current selection.
"""

from __future__ import annotations

from typing import Any

from .api.schemas import SessionCreate, SessionPatch
from .services import get_settings_service
from .settings import permission_preset


def item_noun(mode: str | None) -> str:
    """What the window calls one of a mode's items: Code has sessions, Work tasks."""

    return "session" if mode in ("coding", "skeleton") else "task"


def session_snapshots(request: SessionCreate | SessionPatch) -> dict[str, Any]:
    service = get_settings_service()
    app_settings = service.get_settings()
    provider_id = request.provider_id or app_settings.selected_provider_id
    workspace_id = request.workspace_id or app_settings.selected_workspace_id
    provider = service.get_provider_profile(provider_id) if provider_id else None
    workspace = service.get_workspace(workspace_id) if workspace_id else None
    permission = request.permission_mode or (
        workspace.permission_mode if workspace else app_settings.default_permission_mode
    )
    defaults = app_settings.permissions.defaults
    if request.permission_mode is not None or (
        workspace is not None
        and workspace.permission_mode != app_settings.default_permission_mode
    ):
        defaults = permission_preset(permission)
    resolved = {**defaults, **(workspace.permission_overrides if workspace else {})}
    return {
        "provider_profile_id": provider_id,
        "provider_snapshot": provider.model_dump(mode="json", exclude={"secret_ref"})
        if provider
        else None,
        "workspace_profile_id": workspace_id,
        "workspace_snapshot": workspace.model_dump(mode="json") if workspace else None,
        "permission_snapshot": {
            "mode": permission.value,
            "tool_permissions": {
                **app_settings.permissions.tool_overrides,
                **app_settings.permissions.workspace_tools.get(workspace_id or "", {}),
                **(request.tool_permissions or {}),
            },
            "session_tools": request.tool_permissions or {},
            "capabilities": {
                capability.value: decision.value
                for capability, decision in resolved.items()
            },
        },
        "requires_rebind": False,
    }
