"""High-level model discovery and health checks for provider settings APIs."""

from __future__ import annotations

import contextlib
import logging
from typing import Protocol, cast, runtime_checkable

from ..audit import redact_sensitive
from ..settings.models import (
    ModelInfo,
    ProviderKind,
    ProviderProfile,
    ProviderTestResult,
)
from ..settings.service import SettingsService
from .base import LLMClient
from .errors import ProviderError
from .factory import build_provider_client
from .ollama_client import OllamaClient
from .vllm_runtime import VllmRuntimeSupervisor


@runtime_checkable
class ModelDiscoveryClient(Protocol):
    async def list_models(self) -> list[ModelInfo]: ...


@runtime_checkable
class ModelInspectionClient(Protocol):
    async def show_model(self, model: str | None = None) -> ModelInfo: ...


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
            if not isinstance(client, ModelDiscoveryClient):
                return []
            models = await client.list_models()
            if (
                profile.kind is ProviderKind.OLLAMA
                and profile.model
                and any(profile.model in {item.id, item.name} for item in models)
                and isinstance(client, ModelInspectionClient)
            ):
                inspected = await client.show_model(profile.model)
                models = [
                    inspected if profile.model in {item.id, item.name} else item
                    for item in models
                ]
            self.settings.record_model_metadata(
                provider_id, profile.base_url or "", models
            )
            return models
        finally:
            await _close(client)

    async def inspect_model(self, provider_id: str, model: str) -> ModelInfo:
        profile = self.settings.get_provider_profile(provider_id)
        if profile.kind is not ProviderKind.OLLAMA:
            raise ProviderError(
                (
                    "detailed model inspection is currently "
                    "available for Ollama profiles only"
                ),
                code="model_inspection_unsupported",
            )
        client = cast(
            OllamaClient,
            build_provider_client(
                profile, secrets=self.settings.secrets, require_model=False
            ),
        )
        try:
            inspected = await client.show_model(model)
            self.settings.record_model_metadata(
                provider_id, profile.base_url or "", [inspected]
            )
            return inspected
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

            # Credentials first. OpenRouter serves /models unauthenticated, so
            # discovery succeeds with a garbage key -- and when no model was
            # selected the inference probe below was skipped entirely, so the
            # whole test reported "Connected successfully" for a key the service
            # would reject on the first real request.
            await self._verify_credentials(profile)

            models = await self.list_models(provider_id)
            inference_verified = False
            tools_verified = False
            if profile.model:
                selected = next(
                    (
                        model
                        for model in models
                        if profile.model in {model.id, model.name}
                    ),
                    None,
                )
                if profile.kind is ProviderKind.OLLAMA and selected is None:
                    raise ProviderError(
                        f"Ollama model '{profile.model}' is not installed. Pull it "
                        f"before running the agent.",
                        code="model_missing",
                    )
                if profile.kind is ProviderKind.OLLAMA and (
                    selected is None or selected.capabilities.pdf is None
                ):
                    selected = await self.inspect_model(provider_id, profile.model)
                if selected is not None:
                    self.settings.record_model_metadata(
                        provider_id, profile.base_url or "", [selected]
                    )
                    profile = self.settings.get_provider_profile(provider_id)
                # Ollama is in this set now. Discovery proves the daemon answers
                # and /api/show proves the model is installed, but neither loads
                # weights or runs the model, so an Ollama profile used to pass a
                # test it had never generated a single token for.
                if profile.kind in {
                    ProviderKind.OLLAMA,
                    ProviderKind.OPENROUTER,
                    ProviderKind.ANTHROPIC,
                    ProviderKind.OPENAI_COMPATIBLE,
                    ProviderKind.VLLM,
                }:
                    client = build_provider_client(
                        profile,
                        secrets=self.settings.secrets,
                        max_retries=1,
                    )
                    try:
                        probe = getattr(client, "probe_chat", None)
                        if probe is None:
                            raise ProviderError(
                                (
                                    "The provider adapter cannot verify "
                                    "streamed inference."
                                ),
                                code="provider_inference_probe_unsupported",
                            )
                        await probe()
                        inference_verified = True
                        # Only the OpenAI-compatible probe carries a tool schema.
                        # Ollama rejects a tools array outright on text-only
                        # models, so probing with one there would fail a healthy
                        # profile -- and claiming tool support was verified when
                        # it was not would be worse than saying nothing.
                        tools_verified = (
                            profile.kind is not ProviderKind.OLLAMA
                            and profile.capabilities.tool_calling is not False
                        )
                    finally:
                        await _close(client)
            self._record_health(provider_id, healthy=True)
            if inference_verified and tools_verified:
                verification = "; streamed inference and tool schemas verified"
            elif inference_verified:
                verification = "; streamed inference verified"
            else:
                verification = "; select a model to verify inference"
            return ProviderTestResult(
                ok=True,
                provider_id=provider_id,
                message=(
                    f"Connected successfully; "
                    f"discovered {len(models)} model(s){verification}."
                ),
                models=models,
                inference_verified=inference_verified,
            )
        except Exception as exc:
            logging.getLogger(__name__).exception("Provider connection test failed")
            message = str(redact_sensitive(str(exc))) or type(exc).__name__
            self._record_health(provider_id, healthy=False, error=message)
            return ProviderTestResult(
                ok=False,
                provider_id=provider_id,
                message=message,
                # Carried so the UI can distinguish "daemon down" from "model not
                # pulled" from "key rejected" without substring-matching prose.
                code=getattr(exc, "code", None),
            )

    async def _verify_credentials(self, profile: ProviderProfile) -> None:
        """Prove a configured API key is accepted, independently of any model."""

        if profile.kind is not ProviderKind.OPENROUTER or not profile.secret_ref:
            return
        client = build_provider_client(
            profile, secrets=self.settings.secrets, require_model=False, max_retries=1
        )
        try:
            verify = getattr(client, "verify_credentials", None)
            if verify is not None:
                await verify()
        finally:
            await _close(client)

    def _record_health(
        self, provider_id: str, *, healthy: bool, error: str | None = None
    ) -> None:
        """Persist health without letting a storage failure mask the real error.

        This is called from the failure path above, where an exception would
        replace the provider error the caller actually needs to see with an
        unrelated database error. Health is advisory; the test result is not.
        """

        with contextlib.suppress(Exception):
            self.settings.record_provider_health(
                provider_id, healthy=healthy, error=error
            )

    async def runtime_status(self, provider_id: str) -> dict[str, object]:
        return await self.vllm.status(provider_id)

    async def start_runtime(self, provider_id: str) -> dict[str, object]:
        return await self.vllm.start(provider_id)

    async def stop_runtime(self, provider_id: str) -> dict[str, object]:
        return await self.vllm.stop(provider_id)

    async def restart_runtime(self, provider_id: str) -> dict[str, object]:
        return await self.vllm.restart(provider_id)

    async def runtime_logs(
        self, provider_id: str, limit: int = 300
    ) -> dict[str, object]:
        return await self.vllm.logs(provider_id, limit)

    async def aclose(self) -> None:
        await self.vllm.shutdown()


async def _close(client: LLMClient) -> None:
    closer = getattr(client, "aclose", None)
    if closer is not None:
        await closer()


__all__ = ["ProviderRuntimeService"]
