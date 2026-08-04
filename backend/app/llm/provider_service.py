"""High-level model discovery and health checks for provider settings APIs."""

from __future__ import annotations

from typing import cast

from ..settings.models import ModelInfo, ProviderKind, ProviderTestResult
from ..settings.service import SettingsService
from .base import LLMClient
from .errors import ProviderError
from .factory import build_provider_client
from .ollama_client import OllamaClient
from .vllm_runtime import VllmRuntimeSupervisor


class ProviderRuntimeService:
    def __init__(
        self,
        settings: SettingsService,
        vllm: VllmRuntimeSupervisor | None = None,
    ) -> None:
        self.settings = settings
        self.vllm = vllm or VllmRuntimeSupervisor(settings)

    def build_client(self, provider_id: str) -> LLMClient:
        profile = self.settings.get_provider_profile(provider_id)
        return build_provider_client(profile, secrets=self.settings.secrets)

    async def list_models(self, provider_id: str) -> list[ModelInfo]:
        profile = self.settings.get_provider_profile(provider_id)
        if (
            profile.kind is ProviderKind.VLLM
            and profile.runtime is not None
            and profile.runtime.mode.value == "managed"
        ):
            await self.vllm.start(provider_id)
            profile = self.settings.get_provider_profile(provider_id)
        client = build_provider_client(
            profile, secrets=self.settings.secrets, require_model=False
        )
        try:
            discover = getattr(client, "list_models", None)
            if discover is None:
                return []
            return await discover()
        finally:
            await _close(client)

    async def inspect_model(self, provider_id: str, model: str) -> ModelInfo:
        profile = self.settings.get_provider_profile(provider_id)
        if profile.kind is not ProviderKind.OLLAMA:
            raise ProviderError(
                "detailed model inspection is currently available for Ollama profiles only",
                code="model_inspection_unsupported",
            )
        client = cast(
            OllamaClient,
            build_provider_client(
                profile, secrets=self.settings.secrets, require_model=False
            ),
        )
        try:
            return await client.show_model(model)
        finally:
            await _close(client)

    async def test_provider(self, provider_id: str) -> ProviderTestResult:
        profile = self.settings.get_provider_profile(provider_id)
        try:
            if (
                profile.kind is ProviderKind.VLLM
                and profile.runtime is not None
                and profile.runtime.mode.value == "managed"
            ):
                await self.vllm.start(provider_id)
                profile = self.settings.get_provider_profile(provider_id)
            models = await self.list_models(provider_id)
            inference_verified = False
            if profile.model:
                selected = next(
                    (model for model in models if profile.model in {model.id, model.name}),
                    None,
                )
                if profile.kind is ProviderKind.OLLAMA and selected is None:
                    raise ProviderError(
                        f"Ollama model '{profile.model}' is not installed. Pull it before running the agent.",
                        code="model_missing",
                    )
                if profile.kind is ProviderKind.OLLAMA:
                    selected = await self.inspect_model(provider_id, profile.model)
                if selected is not None:
                    profile.capabilities = selected.capabilities
                    self.settings.store.save_provider(profile)
                if profile.kind in {ProviderKind.OPENROUTER, ProviderKind.VLLM}:
                    client = build_provider_client(
                        profile,
                        secrets=self.settings.secrets,
                        max_retries=1,
                    )
                    try:
                        probe = getattr(client, "probe_chat", None)
                        if probe is None:
                            raise ProviderError(
                                "The provider adapter cannot verify streamed inference.",
                                code="provider_inference_probe_unsupported",
                            )
                        await probe()
                        inference_verified = True
                    finally:
                        await _close(client)
            self.settings.record_provider_health(provider_id, healthy=True)
            verification = "; streamed inference and tool schemas verified" if inference_verified else ""
            return ProviderTestResult(
                ok=True,
                provider_id=provider_id,
                message=(
                    f"Connected successfully; discovered {len(models)} model(s){verification}."
                ),
                models=models,
            )
        except Exception as exc:
            self.settings.record_provider_health(provider_id, healthy=False, error=str(exc))
            return ProviderTestResult(
                ok=False,
                provider_id=provider_id,
                message=str(exc)[:2_000] or type(exc).__name__,
            )

    async def runtime_status(self, provider_id: str) -> dict[str, object]:
        return await self.vllm.status(provider_id)

    async def start_runtime(self, provider_id: str) -> dict[str, object]:
        return await self.vllm.start(provider_id)

    async def stop_runtime(self, provider_id: str) -> dict[str, object]:
        return await self.vllm.stop(provider_id)

    async def restart_runtime(self, provider_id: str) -> dict[str, object]:
        return await self.vllm.restart(provider_id)

    async def runtime_logs(self, provider_id: str, limit: int = 300) -> dict[str, object]:
        return await self.vllm.logs(provider_id, limit)

    async def aclose(self) -> None:
        await self.vllm.shutdown()


async def _close(client: LLMClient) -> None:
    closer = getattr(client, "aclose", None)
    if closer is not None:
        await closer()


__all__ = ["ProviderRuntimeService"]
