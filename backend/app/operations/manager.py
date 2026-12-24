"""Process-scoped coordinator for persisted, cancellable background work."""

from __future__ import annotations

import asyncio
import contextlib
import re
from typing import Any, cast

from ..llm.factory import build_provider_client
from ..llm.ollama_client import OllamaClient
from ..settings.models import ProviderKind, utc_now
from ..settings.service import SettingsService, SettingsValidationError
from .models import (
    TERMINAL_OPERATION_STATUSES,
    OperationKind,
    OperationRecord,
    OperationStatus,
)

_OLLAMA_MODEL = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._/+:-]{0,199}$")


class OperationManager:
    def __init__(self, settings: SettingsService) -> None:
        self.settings = settings
        self._tasks: dict[str, asyncio.Task[None]] = {}
        self._lock = asyncio.Lock()
        self.settings.store.interrupt_active_operations()

    async def start_ollama_pull(self, provider_id: str, model: str) -> OperationRecord:
        selected = model.strip()
        if (
            not _OLLAMA_MODEL.fullmatch(selected)
            or ".." in selected
            or "//" in selected
        ):
            raise SettingsValidationError(
                "model must be a valid Ollama name using "
                "letters, numbers, '.', '_', '/', '+', "
                "':' or '-'"
            )
        profile = self.settings.get_provider_profile(provider_id)
        if profile.kind is not ProviderKind.OLLAMA:
            raise SettingsValidationError(
                "model pulls are available only for Ollama profiles"
            )

        async with self._lock:
            active = self.settings.store.list_operations(
                provider_id=provider_id,
                active_only=True,
                limit=100,
            )
            duplicate = next((item for item in active if item.target == selected), None)
            if duplicate is not None:
                return duplicate
            operation = self.settings.store.save_operation(
                OperationRecord(
                    kind=OperationKind.OLLAMA_PULL,
                    provider_id=provider_id,
                    target=selected,
                    message=f"Waiting to pull {selected}",
                )
            )
            task = asyncio.create_task(
                self._run_ollama_pull(operation.id),
                name=f"flow-operation-{operation.id}",
            )
            self._tasks[operation.id] = task

            def remove_operation(_task: asyncio.Task[None]) -> None:
                self._tasks.pop(operation.id, None)

            task.add_done_callback(remove_operation)
            return operation

    async def cancel(self, operation_id: str) -> OperationRecord:
        operation = self.settings.store.get_operation(operation_id)
        if operation.status in TERMINAL_OPERATION_STATUSES:
            return operation
        task = self._tasks.get(operation_id)
        if task is None:
            operation.status = OperationStatus.INTERRUPTED
            operation.message = "Operation is no longer attached to this process."
            operation.error = "Restart the operation if it is still required."
            operation.finished_at = utc_now()
            return self.settings.store.save_operation(operation)
        task.cancel()
        with contextlib.suppress(asyncio.CancelledError):
            await task
        operation = self.settings.store.get_operation(operation_id)
        if operation.status not in TERMINAL_OPERATION_STATUSES:
            # Cancelled before it began, so it never ran to say so itself. Left
            # waiting, it would also stand in for every later pull of the model.
            operation.status = OperationStatus.CANCELLED
            operation.message = f"Cancelled pull for {operation.target}"
            operation.finished_at = utc_now()
            operation = self.settings.store.save_operation(operation)
        return operation

    def get(self, operation_id: str) -> OperationRecord:
        return self.settings.store.get_operation(operation_id)

    def list(
        self,
        *,
        provider_id: str | None = None,
        active_only: bool = False,
        limit: int = 100,
    ) -> list[OperationRecord]:
        return self.settings.store.list_operations(
            provider_id=provider_id,
            active_only=active_only,
            limit=limit,
        )

    async def aclose(self) -> None:
        """Cancel and reconcile every operation owned by this process."""

        tasks = [task for task in self._tasks.values() if not task.done()]
        for task in tasks:
            task.cancel()
        if tasks:
            await asyncio.gather(*tasks, return_exceptions=True)
        self._tasks.clear()

    async def _run_ollama_pull(self, operation_id: str) -> None:
        operation = self.settings.store.get_operation(operation_id)
        operation.status = OperationStatus.RUNNING
        operation.message = f"Pulling {operation.target}"
        operation.started_at = utc_now()
        self.settings.store.save_operation(operation)
        client: OllamaClient | None = None
        try:
            profile = self.settings.get_provider_profile(operation.provider_id)
            client = cast(
                OllamaClient,
                build_provider_client(
                    profile,
                    secrets=self.settings.secrets,
                    require_model=False,
                    max_retries=0,
                ),
            )

            async def progress(chunk: dict[str, Any]) -> None:
                current = self.settings.store.get_operation(operation_id)
                completed = _as_nonnegative_int(chunk.get("completed"))
                total = _as_nonnegative_int(chunk.get("total"))
                current.completed = completed
                current.total = total
                current.progress = (
                    min(1.0, completed / total)
                    if completed is not None and total not in {None, 0}
                    else current.progress
                )
                current.message = str(chunk.get("status") or "Pulling model")[:2_000]
                self.settings.store.save_operation(current)

            await client.pull_model(operation.target, progress)
            operation = self.settings.store.get_operation(operation_id)
            operation.status = OperationStatus.SUCCEEDED
            operation.progress = 1.0
            operation.message = f"Pulled {operation.target}"
            operation.error = None
            operation.finished_at = utc_now()
            self.settings.store.save_operation(operation)
        except asyncio.CancelledError:
            operation = self.settings.store.get_operation(operation_id)
            operation.status = OperationStatus.CANCELLED
            operation.message = f"Cancelled pull for {operation.target}"
            operation.error = None
            operation.finished_at = utc_now()
            self.settings.store.save_operation(operation)
            raise
        except Exception as exc:
            operation = self.settings.store.get_operation(operation_id)
            operation.status = OperationStatus.FAILED
            operation.message = f"Could not pull {operation.target}"
            operation.error = str(exc)[:2_000] or type(exc).__name__
            operation.finished_at = utc_now()
            self.settings.store.save_operation(operation)
        finally:
            if client is not None:
                await client.aclose()


def _as_nonnegative_int(value: Any) -> int | None:
    try:
        parsed = int(value)
    except (TypeError, ValueError):
        return None
    return parsed if parsed >= 0 else None


__all__ = ["OperationManager"]
