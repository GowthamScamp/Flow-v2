"""Process-scoped services shared by REST and WebSocket entry points."""

from __future__ import annotations

from pathlib import Path
from typing import TYPE_CHECKING

from . import config as config_module
from .llm.provider_service import ProviderRuntimeService
from .logging_security import reported_failure
from .operations.manager import OperationManager
from .settings import SettingsService, SettingsStore, build_secret_store

if TYPE_CHECKING:
    from .memory.db import SessionStore
    from .rag.service import LibraryService

_settings_service: SettingsService | None = None
_settings_path: Path | None = None
_operation_manager: OperationManager | None = None
_operation_path: Path | None = None
_provider_runtime: ProviderRuntimeService | None = None
_provider_runtime_path: Path | None = None


def get_settings_service() -> SettingsService:
    global _settings_service, _settings_path
    path = Path(config_module.config.settings_db_path)
    if _settings_service is None or _settings_path != path:
        _settings_service = SettingsService(SettingsStore(path), build_secret_store())
        _settings_path = path
        # Keys of providers Flow no longer runs (ADR-035); once per process.
        _settings_service.forget_retired_credentials()
    return _settings_service


def get_provider_runtime() -> ProviderRuntimeService:
    global _provider_runtime, _provider_runtime_path
    path = Path(config_module.config.settings_db_path)
    if _provider_runtime is None or _provider_runtime_path != path:
        _provider_runtime = ProviderRuntimeService(
            get_settings_service(),
            data_dir=Path(config_module.config.data_dir),
            manage_local_models=config_module.config.manage_local_models,
        )
        _provider_runtime_path = path
    return _provider_runtime


def get_operation_manager() -> OperationManager:
    global _operation_manager, _operation_path
    path = Path(config_module.config.settings_db_path)
    if _operation_manager is None or _operation_path != path:
        _operation_manager = OperationManager(get_settings_service())
        _operation_path = path
    return _operation_manager


def get_library_service(store: SessionStore) -> LibraryService | None:
    """The document library, or None when semantic memory is switched off.

    Returning None rather than a disabled stub is what keeps the chat tools
    unregistered: the model never sees a `search_documents` that can only ever
    answer "nothing found" because the feature is off.
    """

    from .memory.vector import DisabledVectorStore, build_vector_store
    from .rag.service import LibraryService

    vectors = build_vector_store()
    if isinstance(vectors, DisabledVectorStore):
        return None
    return LibraryService(store, vectors)


async def shutdown_services() -> None:
    """Stop process-owned work before application shutdown.

    This is deliberately separate from ``reset_services``: tests often reset
    caches synchronously after their TestClient lifespan has already performed
    the asynchronous cleanup.
    """

    if _operation_manager is not None:
        # Reported, so a failure here never leaves Ollama running below.
        with reported_failure("stopping background operations"):
            await _operation_manager.aclose()
    if _provider_runtime is not None:
        with reported_failure("stopping the local model"):
            await _provider_runtime.aclose()
    from .memory.vector import reset_vector_store_cache

    reset_vector_store_cache()


def reset_services() -> None:
    """Discard cached services after a test or explicit data-directory change."""
    global \
        _operation_manager, \
        _operation_path, \
        _provider_runtime, \
        _provider_runtime_path
    global _settings_service, _settings_path
    _settings_service = None
    _settings_path = None
    _operation_manager = None
    _operation_path = None
    _provider_runtime = None
    _provider_runtime_path = None
    from .codegraph.runtime import reset_codegraph
    from .memory.vector import reset_vector_store_cache

    reset_codegraph()

    reset_vector_store_cache()


__all__ = [
    "get_operation_manager",
    "get_provider_runtime",
    "get_settings_service",
    "reset_services",
    "shutdown_services",
]
