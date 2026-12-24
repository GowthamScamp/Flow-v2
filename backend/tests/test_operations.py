from __future__ import annotations

import asyncio

import pytest

from app.operations.manager import OperationManager
from app.operations.models import OperationStatus
from app.settings import (
    MemorySecretStore,
    ProviderProfile,
    SettingsService,
    SettingsStore,
)


class _PullClient:
    async def pull_model(self, model, on_progress):
        await on_progress({"status": "downloading", "completed": 50, "total": 100})
        await on_progress({"status": "success", "completed": 100, "total": 100})

    async def aclose(self):
        return None


@pytest.mark.asyncio
async def test_ollama_pull_operation_persists_progress(tmp_path, monkeypatch):
    service = SettingsService(
        SettingsStore(tmp_path / "settings.db"), MemorySecretStore()
    )
    service.store.save_provider(
        ProviderProfile(id="local", name="Local Ollama", kind="ollama", model="")
    )
    monkeypatch.setattr(
        "app.operations.manager.build_provider_client",
        lambda *args, **kwargs: _PullClient(),
    )
    manager = OperationManager(service)

    created = await manager.start_ollama_pull("local", "qwen3-coder:latest")
    for _ in range(1_000):
        if manager.get(created.id).status is OperationStatus.SUCCEEDED:
            break
        await asyncio.sleep(0.01)

    saved = service.store.get_operation(created.id)
    assert saved.status is OperationStatus.SUCCEEDED
    assert saved.progress == 1.0
    assert saved.completed == 100
    assert saved.total == 100


@pytest.mark.asyncio
async def test_a_pull_cancelled_before_it_began_can_be_started_again(
    tmp_path, monkeypatch
):
    service = SettingsService(
        SettingsStore(tmp_path / "settings.db"), MemorySecretStore()
    )
    service.store.save_provider(
        ProviderProfile(id="local", name="Local Ollama", kind="ollama", model="")
    )
    monkeypatch.setattr(
        "app.operations.manager.build_provider_client",
        lambda *args, **kwargs: _PullClient(),
    )
    manager = OperationManager(service)

    first = await manager.start_ollama_pull("local", "qwen3:8b")
    cancelled = await manager.cancel(first.id)
    again = await manager.start_ollama_pull("local", "qwen3:8b")

    assert cancelled.status is OperationStatus.CANCELLED
    assert again.id != first.id
    await manager.aclose()
