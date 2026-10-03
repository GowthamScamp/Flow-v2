"""Process-scoped services shared by REST and WebSocket entry points."""

from __future__ import annotations

from pathlib import Path

from typing import TYPE_CHECKING

from . import config as config_module
from .graph.runtime import GraphifyRuntime
from .llm.provider_service import ProviderRuntimeService
from .llm.vllm_runtime import VllmRuntimeSupervisor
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
_graphify_runtime: GraphifyRuntime | None = None
_graphify_path: Path | None = None


def get_settings_service() -> SettingsService:
    global _settings_service, _settings_path
    path = Path(config_module.config.settings_db_path)
    if _settings_service is None or _settings_path != path:
        _settings_service = SettingsService(SettingsStore(path), build_secret_store())
        _settings_path = path
    return _settings_service


def get_provider_runtime() -> ProviderRuntimeService:
    global _provider_runtime, _provider_runtime_path
    path = Path(config_module.config.settings_db_path)
    if _provider_runtime is None or _provider_runtime_path != path:
        settings = get_settings_service()
        _provider_runtime = ProviderRuntimeService(
            settings, VllmRuntimeSupervisor(settings)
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


def get_graphify_runtime() -> GraphifyRuntime:
    global _graphify_runtime, _graphify_path
    path = Path(config_module.config.settings_db_path)
    if _graphify_runtime is None or _graphify_path != path:
        _graphify_runtime = GraphifyRuntime(get_settings_service())
        _graphify_path = path
    return _graphify_runtime


def get_library_service(store: "SessionStore") -> "LibraryService | None":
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
        await _operation_manager.aclose()
    if _provider_runtime is not None:
        await _provider_runtime.aclose()
    if _graphify_runtime is not None:
        await _graphify_runtime.aclose()
    from .memory.vector import reset_vector_store_cache

    reset_vector_store_cache()


def reset_services() -> None:
    """Discard cached services after a test or explicit data-directory change."""
    global \
        _operation_manager, \
        _operation_path, \
        _provider_runtime, \
        _provider_runtime_path
    global _settings_service, _settings_path, _graphify_runtime, _graphify_path
    _settings_service = None
    _settings_path = None
    _operation_manager = None
    _operation_path = None
    _provider_runtime = None
    _provider_runtime_path = None
    _graphify_runtime = None
    _graphify_path = None
    from .memory.vector import reset_vector_store_cache

    reset_vector_store_cache()


__all__ = [
    "get_graphify_runtime",
    "get_operation_manager",
    "get_provider_runtime",
    "get_settings_service",
    "reset_services",
    "shutdown_services",
]
