"""Typed settings/profile operations shared by REST handlers and agent startup."""

from __future__ import annotations

import logging
import threading
from collections import OrderedDict
from datetime import datetime
from pathlib import Path
from typing import Any

from ..audit import redact_sensitive
from .models import (
    ACTIVE_PROVIDER_KINDS,
    KEYED_SEARCH_KINDS,
    AppSettings,
    MemorySecretUpdate,
    ModelInfo,
    ProviderHealth,
    ProviderKind,
    ProviderProfile,
    ProviderProfileCreate,
    ProviderProfilePublic,
    ProviderProfileUpdate,
    SearchProfile,
    SearchProfileCreate,
    SearchProfileHealth,
    SearchProfilePublic,
    SearchProfileUpdate,
    WorkspaceProfile,
    WorkspaceProfileCreate,
    WorkspaceProfileUpdate,
    normalize_provider_base_url,
    utc_now,
)
from .secrets import EnvironmentSecretStore, SecretStore, SecretStoreError
from .store import SettingsConflictError, SettingsNotFoundError, SettingsStore


class SettingsValidationError(ValueError):
    pass


_ABSENT: Any = object()


def _merge(base: Any, mine: Any, stored: Any) -> Any:
    """What two edits of one value come to: each side keeps what it changed.

    ``base`` is what both started from. Where both changed the same thing,
    ``mine``, the later write, stands.
    """

    if mine == base:
        return stored
    if isinstance(mine, dict) and isinstance(stored, dict):
        start = base if isinstance(base, dict) else {}
        merged = {
            key: _merge(
                start.get(key, _ABSENT),
                mine.get(key, _ABSENT),
                stored.get(key, _ABSENT),
            )
            for key in [*stored, *(key for key in mine if key not in stored)]
        }
        return {key: value for key, value in merged.items() if value is not _ABSENT}
    return mine


class SettingsService:
    _QDRANT_SECRET_NAME = "qdrant_api_key"
    #: How many past versions of the settings are remembered, to tell what a
    #: write based on one of them really changed.
    _VERSIONS = 64

    def __init__(self, store: SettingsStore, secrets: SecretStore) -> None:
        self.store = store
        self.secrets = secrets
        self._saving = threading.RLock()
        self._versions: OrderedDict[datetime, dict[str, Any]] = OrderedDict()

    # -- application settings ------------------------------------------

    def _remember(self, stored: AppSettings) -> None:
        with self._saving:
            if stored.updated_at not in self._versions:
                self._versions[stored.updated_at] = stored.model_dump(mode="json")
            self._versions.move_to_end(stored.updated_at)
            while len(self._versions) > self._VERSIONS:
                self._versions.popitem(last=False)

    def _over_newer(self, settings: AppSettings, stored: AppSettings) -> AppSettings:
        """What a write made from an older copy changed, over what is stored now.

        Settings are saved as one whole, and have several writers: the Settings
        window, "Always allow" in a review, a second window. Saved as it came,
        an older copy put everything else back: a tool just set to Deny was
        allowed again by the next change of theme, and an "Always allow" could
        undo the theme.
        """

        if settings.updated_at >= stored.updated_at:
            return settings
        base = self._versions.get(settings.updated_at)
        if base is None:
            # From before this process: nothing says what it meant to change.
            settings.permissions = stored.permissions
            return settings
        return AppSettings.model_validate(
            _merge(
                base, settings.model_dump(mode="json"), stored.model_dump(mode="json")
            )
        )

    def get_settings(self) -> AppSettings:
        settings = self.store.get_settings()
        self._remember(settings)
        ref = self.store.get_credential_ref(self._QDRANT_SECRET_NAME)
        try:
            configured = bool(ref and self.secrets.get(ref))
        except SecretStoreError:
            configured = False
        settings.memory.api_key_configured = configured
        return settings

    def save_settings(self, settings: AppSettings) -> AppSettings:
        # The configured flag is derived from the secret store and cannot be
        # forged by a REST client.
        settings.memory.api_key_configured = False
        with self._saving:
            settings = self._over_newer(settings, self.store.get_settings())
            self._check_selections(settings)
            # Keep the legacy privacy toggle synchronized for old sessions
            # during this release.
            settings.privacy.vector_memory_enabled = settings.memory.enabled
            self.store.save_settings(settings)
        return self.get_settings()

    def allow_workspace_command(self, workspace_id: str, prefix: str) -> bool:
        """Keep a command prefix "Always allow" was chosen for; False if it was kept.

        Read, changed and saved in one go: two answers given at the same moment
        each read the list without the other's, and one of them was lost.
        """

        with self._saving:
            settings = self.get_settings()
            kept = settings.permissions.workspace_commands.setdefault(workspace_id, [])
            if prefix in kept:
                return False
            kept.append(prefix)
            self.save_settings(settings)
        return True

    def _check_selections(self, settings: AppSettings) -> None:
        if settings.selected_provider_id is not None:
            profile = self.store.get_provider(settings.selected_provider_id)
            if profile.archived or profile.kind not in ACTIVE_PROVIDER_KINDS:
                raise SettingsValidationError(
                    "selected provider is archived or unsupported"
                )
        if settings.selected_workspace_id is not None:
            self.store.get_workspace(settings.selected_workspace_id)
        if settings.research.selected_search_profile_id is not None:
            self.store.get_search_profile(settings.research.selected_search_profile_id)

    def _deselect(self, section: str | None, field: str, profile_id: str) -> None:
        """Stop naming a profile that was deleted, or no later save is accepted."""

        with self._saving:
            settings = self.store.get_settings()
            holder = getattr(settings, section) if section else settings
            if getattr(holder, field) == profile_id:
                setattr(holder, field, None)
                self.store.save_settings(settings)

    def _forget_secret(self, reference: str | None) -> None:
        """Delete a credential nothing points to any more.

        The profile is already saved or gone, so a credential manager that
        refuses is logged, not raised: raised, a delete that had worked was
        shown as a failure and the rest of it was skipped.
        """

        if not reference:
            return
        try:
            self.secrets.delete(reference)
        except SecretStoreError:
            logging.getLogger(__name__).warning(
                "Could not delete a credential that is no longer used", exc_info=True
            )

    def update_memory_secret(self, request: MemorySecretUpdate) -> AppSettings:
        old_ref = self.store.get_credential_ref(self._QDRANT_SECRET_NAME)
        new_ref = old_ref
        if request.clear_api_key:
            new_ref = None
        elif request.api_key is not None:
            new_ref = self.secrets.put(request.api_key.get_secret_value())
        try:
            self.store.set_credential_ref(self._QDRANT_SECRET_NAME, new_ref)
        except Exception:
            if new_ref and new_ref != old_ref:
                self.secrets.delete(new_ref)
            raise
        if old_ref != new_ref:
            self._forget_secret(old_ref)
        return self.get_settings()

    def resolve_memory_secret(self) -> str | None:
        ref = self.store.get_credential_ref(self._QDRANT_SECRET_NAME)
        return self.secrets.get(ref) if ref else None

    # -- provider profiles ---------------------------------------------

    def list_providers(
        self, *, enabled_only: bool = False
    ) -> list[ProviderProfilePublic]:
        return [
            self._public(profile)
            for profile in self.store.list_providers(enabled_only=enabled_only)
        ]

    def get_provider(self, provider_id: str) -> ProviderProfilePublic:
        profile = self.store.get_provider(provider_id)
        if profile.archived:
            raise SettingsNotFoundError(
                f"provider profile '{provider_id}' was not found"
            )
        return self._public(profile)

    def forget_retired_credentials(self) -> int:
        """Delete the stored API keys of profiles of a retired kind.

        Settings migration v12 archived every profile that is not Ollama or
        OpenRouter. Their keys (Anthropic, OpenAI-compatible) would otherwise
        stay in the OS credential store with nothing left that can use them.
        Returns how many were removed; a key the store cannot delete is kept
        and logged, and the next start tries again.
        """

        removed = 0
        active = {kind.value for kind in ACTIVE_PROVIDER_KINDS}
        for provider_id, secret_ref in self.store.retired_provider_secrets(active):
            try:
                self.secrets.delete(secret_ref)
            except SecretStoreError:
                logging.getLogger(__name__).warning(
                    "Could not delete the key of retired provider %s", provider_id
                )
                continue
            self.store.clear_provider_secret(provider_id)
            removed += 1
        return removed

    def get_provider_profile(self, provider_id: str) -> ProviderProfile:
        """Internal model used by the provider factory; includes only secret_ref."""

        profile = self.store.get_provider(provider_id)
        if profile.archived or profile.kind not in ACTIVE_PROVIDER_KINDS:
            raise SettingsValidationError(
                "provider is archived; rebind the session to an active provider"
            )
        return profile

    def create_provider(self, request: ProviderProfileCreate) -> ProviderProfilePublic:
        request_data = request.model_dump(exclude={"id", "api_key"})
        profile = ProviderProfile(
            **request_data,
            **({"id": request.id} if request.id else {}),
        )
        if profile.kind not in ACTIVE_PROVIDER_KINDS:
            raise SettingsValidationError("choose a supported provider type")
        api_key = request.api_key.get_secret_value() if request.api_key else None
        if profile.kind is ProviderKind.OLLAMA and api_key:
            raise SettingsValidationError("local provider profiles do not use API keys")
        if api_key:
            profile.secret_ref = self.secrets.put(api_key)
        try:
            saved = self.store.save_provider(profile)
        except Exception:
            if profile.secret_ref:
                self.secrets.delete(profile.secret_ref)
            raise
        return self._public(saved)

    def update_provider(
        self, provider_id: str, request: ProviderProfileUpdate
    ) -> ProviderProfilePublic:
        current = self.store.get_provider(provider_id)
        update = request.model_dump(
            exclude={"api_key", "clear_api_key"}, exclude_none=True, exclude_unset=True
        )
        candidate_data = current.model_dump()
        candidate_data.update(update)
        candidate_data["updated_at"] = utc_now()
        # Validate non-secret changes before mutating the credential store.
        target_url = normalize_provider_base_url(
            current.kind, candidate_data["base_url"]
        )
        candidate_data["base_url"] = target_url
        if (target_url, candidate_data["model"]) != (current.base_url, current.model):
            cached = self.store.get_model(
                provider_id, target_url, candidate_data["model"]
            )
            candidate_data["capabilities"] = (
                (cached.capabilities.model_dump() if cached else {})
                if "capabilities" not in update
                else update["capabilities"]
            )
            if cached:
                candidate_data["capabilities"] = cached.capabilities.model_dump()
            if "reasoning" not in request.model_fields_set:
                candidate_data["reasoning"] = None
            if cached and cached.context_window and "context_window" not in update:
                candidate_data["context_window"] = cached.context_window
            if cached and cached.max_output_tokens:
                candidate_data["max_output_tokens"] = min(
                    candidate_data["max_output_tokens"], cached.max_output_tokens
                )
        if "reasoning" in request.model_fields_set:
            candidate_data["reasoning"] = request.reasoning
        ProviderProfile.model_validate(candidate_data)

        old_ref = current.secret_ref
        new_ref = old_ref
        api_key = request.api_key.get_secret_value() if request.api_key else None
        if api_key and current.kind is ProviderKind.OLLAMA:
            raise SettingsValidationError("local provider profiles do not use API keys")
        if request.clear_api_key:
            new_ref = None
        elif api_key:
            # Allocate a fresh reference. Updating an existing credential in
            # place could make the last committed SQLite profile resolve to a
            # new key when model validation or the database write later fails.
            new_ref = self.secrets.put(api_key)
        candidate_data["secret_ref"] = new_ref
        candidate = ProviderProfile.model_validate(candidate_data)
        try:
            saved = self.store.save_provider(candidate)
        except Exception:
            if new_ref and new_ref != old_ref:
                self.secrets.delete(new_ref)
            raise
        if old_ref != new_ref:
            self._forget_secret(old_ref)
        return self._public(saved)

    def record_model_metadata(
        self, provider_id: str, base_url: str, models: list[ModelInfo]
    ) -> None:
        self.store.save_models(provider_id, base_url, models)
        current = self.get_provider_profile(provider_id)
        if current.base_url != base_url:
            return
        selected = next((model for model in models if model.id == current.model), None)
        if selected is None:
            return
        next_caps = selected.capabilities.model_copy(deep=True)
        try:
            next_caps.validate_reasoning(current.reasoning)
        except ValueError:
            current.reasoning = None
        current.capabilities = next_caps
        if selected.context_window is not None:
            current.context_window = selected.context_window
            current.capabilities.context_window = selected.context_window
        if selected.max_output_tokens is not None:
            current.max_output_tokens = min(
                current.max_output_tokens, selected.max_output_tokens
            )
            current.capabilities.max_output_tokens = selected.max_output_tokens
        try:
            self.store.save_provider(current, expected_updated_at=current.updated_at)
        except SettingsConflictError:
            logging.getLogger(__name__).debug(
                "Discarded stale model discovery metadata"
            )

    def delete_provider(self, provider_id: str) -> ProviderProfilePublic:
        deleted = self.store.delete_provider(provider_id)
        self._deselect(None, "selected_provider_id", provider_id)
        self._deselect("agent", "compaction_provider_id", provider_id)
        self._deselect("research", "worker_provider_id", provider_id)
        self._forget_secret(deleted.secret_ref)
        return ProviderProfilePublic.from_profile(deleted, credential_available=False)

    def attach_environment_secret(
        self, provider_id: str, variable_name: str
    ) -> ProviderProfilePublic:
        profile = self.store.get_provider(provider_id)
        if profile.kind is ProviderKind.OLLAMA:
            raise SettingsValidationError("local provider profiles do not use API keys")
        old_ref = profile.secret_ref
        profile.secret_ref = EnvironmentSecretStore.reference(variable_name)
        saved = self.store.save_provider(profile)
        if old_ref != saved.secret_ref:
            self._forget_secret(old_ref)
        return self._public(saved)

    def resolve_provider_secret(
        self, profile_or_id: ProviderProfile | str
    ) -> str | None:
        profile = (
            profile_or_id
            if isinstance(profile_or_id, ProviderProfile)
            else self.store.get_provider(profile_or_id)
        )
        if profile.secret_ref is None:
            return None
        return self.secrets.get(profile.secret_ref)

    def record_provider_health(
        self,
        provider_id: str,
        *,
        healthy: bool,
        error: str | None = None,
    ) -> ProviderProfilePublic:
        profile = self.store.get_provider(provider_id)
        profile.last_health = (
            ProviderHealth.HEALTHY if healthy else ProviderHealth.UNHEALTHY
        )
        profile.last_error = (
            None
            if healthy
            else str(redact_sensitive(error or "provider health check failed"))[:2_000]
        )
        profile.last_checked_at = utc_now()
        return self._public(self.store.save_provider(profile))

    # -- search profiles ------------------------------------------------

    def list_search_profiles(
        self, *, enabled_only: bool = False
    ) -> list[SearchProfilePublic]:
        return [
            self._search_public(profile)
            for profile in self.store.list_search_profiles(enabled_only=enabled_only)
        ]

    def get_search_profile(self, profile_id: str) -> SearchProfilePublic:
        """Return the API-safe view of a persisted search profile."""

        return self._search_public(self.store.get_search_profile(profile_id))

    def get_search_profile_record(self, profile_id: str) -> SearchProfile:
        """Return the internal record, which may contain only an opaque secret_ref."""

        return self.store.get_search_profile(profile_id)

    def get_selected_search_profile(
        self, *, require_enabled: bool = True
    ) -> SearchProfile | None:
        """Resolve the selected internal profile for research runtime construction."""

        profile_id = self.get_settings().research.selected_search_profile_id
        if profile_id is None:
            return None
        profile = self.store.get_search_profile(profile_id)
        if require_enabled and not profile.enabled:
            raise SettingsValidationError(f"search profile '{profile_id}' is disabled")
        return profile

    def create_search_profile(
        self, request: SearchProfileCreate
    ) -> SearchProfilePublic:
        request_data = request.model_dump(exclude={"id", "api_key"})
        profile = SearchProfile(
            **request_data,
            **({"id": request.id} if request.id else {}),
        )
        api_key = request.api_key.get_secret_value() if request.api_key else None
        if profile.kind not in KEYED_SEARCH_KINDS and api_key:
            raise SettingsValidationError(
                f"{profile.kind.value} profiles do not use API keys"
            )
        if api_key:
            profile.secret_ref = self.secrets.put(api_key)
        try:
            saved = self.store.save_search_profile(profile)
        except Exception:
            if profile.secret_ref:
                self.secrets.delete(profile.secret_ref)
            raise
        return self._search_public(saved)

    def update_search_profile(
        self, profile_id: str, request: SearchProfileUpdate
    ) -> SearchProfilePublic:
        current = self.store.get_search_profile(profile_id)
        update = request.model_dump(
            exclude={"api_key", "clear_api_key"}, exclude_none=True, exclude_unset=True
        )
        candidate_data = current.model_dump()
        candidate_data.update(update)
        candidate_data["updated_at"] = utc_now()
        # Validate all non-secret changes before touching the credential store.
        SearchProfile.model_validate(candidate_data)

        api_key = request.api_key.get_secret_value() if request.api_key else None
        if api_key and current.kind not in KEYED_SEARCH_KINDS:
            raise SettingsValidationError(
                f"{current.kind.value} profiles do not use API keys"
            )
        old_ref = current.secret_ref
        new_ref = old_ref
        if request.clear_api_key:
            new_ref = None
        elif api_key:
            # Allocate a new reference so a failed SQLite update never mutates
            # the credential that the last committed profile still points to.
            new_ref = self.secrets.put(api_key)
        candidate_data["secret_ref"] = new_ref
        candidate = SearchProfile.model_validate(candidate_data)
        try:
            saved = self.store.save_search_profile(candidate)
        except Exception:
            if new_ref and new_ref != old_ref:
                self.secrets.delete(new_ref)
            raise
        if old_ref != new_ref:
            self._forget_secret(old_ref)
        return self._search_public(saved)

    def delete_search_profile(self, profile_id: str) -> SearchProfilePublic:
        deleted = self.store.delete_search_profile(profile_id)
        self._deselect("research", "selected_search_profile_id", profile_id)
        self._forget_secret(deleted.secret_ref)
        return SearchProfilePublic.from_profile(deleted, credential_available=False)

    def attach_search_environment_secret(
        self, profile_id: str, variable_name: str
    ) -> SearchProfilePublic:
        profile = self.store.get_search_profile(profile_id)
        # Only keyed kinds authenticate. The model validator would also reject
        # this on assignment, but as an unhandled ValidationError; refusing here
        # keeps the failure the same shape as the create/update paths.
        if profile.kind not in KEYED_SEARCH_KINDS:
            raise SettingsValidationError(
                f"{profile.kind.value} profiles do not use API keys"
            )
        old_ref = profile.secret_ref
        profile.secret_ref = EnvironmentSecretStore.reference(variable_name)
        saved = self.store.save_search_profile(profile)
        if old_ref != saved.secret_ref:
            self._forget_secret(old_ref)
        return self._search_public(saved)

    def resolve_search_secret(self, profile_or_id: SearchProfile | str) -> str | None:
        profile = (
            profile_or_id
            if isinstance(profile_or_id, SearchProfile)
            else self.store.get_search_profile(profile_or_id)
        )
        if profile.secret_ref is None:
            return None
        return self.secrets.get(profile.secret_ref)

    def record_search_health(
        self,
        profile_id: str,
        *,
        healthy: bool,
        error: str | None = None,
    ) -> SearchProfilePublic:
        profile = self.store.get_search_profile(profile_id)
        profile.last_health = (
            SearchProfileHealth.HEALTHY if healthy else SearchProfileHealth.UNHEALTHY
        )
        profile.last_error = (
            None
            if healthy
            else str(redact_sensitive(error or "search health check failed"))[:2_000]
        )
        profile.last_checked_at = utc_now()
        return self._search_public(self.store.save_search_profile(profile))

    # -- workspace profiles --------------------------------------------

    def list_workspaces(self) -> list[WorkspaceProfile]:
        return self.store.list_workspaces()

    def get_workspace(self, workspace_id: str) -> WorkspaceProfile:
        return self.store.get_workspace(workspace_id)

    def create_workspace(self, request: WorkspaceProfileCreate) -> WorkspaceProfile:
        path = request.path.expanduser().resolve(strict=False)
        self._validate_workspace_path(path)
        data = request.model_dump(exclude={"id"})
        data["path"] = path
        profile = WorkspaceProfile(**data, **({"id": request.id} if request.id else {}))
        return self.store.save_workspace(profile)

    def update_workspace(
        self, workspace_id: str, request: WorkspaceProfileUpdate
    ) -> WorkspaceProfile:
        current = self.store.get_workspace(workspace_id)
        update = request.model_dump(exclude_none=True, exclude_unset=True)
        candidate = WorkspaceProfile.model_validate({**current.model_dump(), **update})
        self._validate_workspace_path(candidate.path)
        return self.store.save_workspace(candidate)

    def delete_workspace(self, workspace_id: str) -> WorkspaceProfile:
        deleted = self.store.delete_workspace(workspace_id)
        self._deselect(None, "selected_workspace_id", workspace_id)
        return deleted

    def _public(self, profile: ProviderProfile) -> ProviderProfilePublic:
        available = False
        if profile.secret_ref:
            try:
                available = self.secrets.get(profile.secret_ref) is not None
            except SecretStoreError:
                available = False
        public = ProviderProfilePublic.from_profile(
            profile, credential_available=available
        )
        return public.model_copy(
            update={"last_error": redact_sensitive(public.last_error)}
        )

    def _search_public(self, profile: SearchProfile) -> SearchProfilePublic:
        available = False
        if profile.secret_ref:
            try:
                available = self.secrets.get(profile.secret_ref) is not None
            except SecretStoreError:
                available = False
        public = SearchProfilePublic.from_profile(
            profile, credential_available=available
        )
        return public.model_copy(
            update={"last_error": redact_sensitive(public.last_error)}
        )

    @staticmethod
    def _validate_workspace_path(path: Path) -> None:
        if not path.exists():
            raise SettingsValidationError("workspace path does not exist")
        if not path.is_dir():
            raise SettingsValidationError("workspace path is not a directory")
        if path == Path(path.anchor):
            raise SettingsValidationError(
                "a filesystem root cannot be registered as a workspace"
            )
        if str(path.anchor).startswith("\\\\"):
            raise SettingsValidationError(
                "network-share workspaces are disabled by default"
            )


__all__ = [
    "SettingsNotFoundError",
    "SettingsService",
    "SettingsValidationError",
]
