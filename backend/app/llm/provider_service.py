"""High-level model discovery and health checks for provider settings APIs."""

from __future__ import annotations

import asyncio
import contextlib
import dataclasses
import logging
from pathlib import Path
from typing import Protocol, cast, runtime_checkable

from ..audit import redact_sensitive
from ..settings.models import (
    AppSettings,
    ModelInfo,
    ProviderKind,
    ProviderProfile,
    ProviderTestResult,
)
from ..settings.service import SettingsService
from ..settings.store import SettingsStoreError
from .base import LLMClient
from .errors import ProviderError
from .factory import build_provider_client, client_options
from .ollama_client import OllamaClient
from .ollama_runtime import (
    LoadReason,
    ModelRuntimeStatus,
    OllamaRuntime,
    StatusCallback,
    local_options,
    same_model_name,
)

_log = logging.getLogger(__name__)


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
        *,
        data_dir: Path | None = None,
        manage_local_models: bool = False,
    ) -> None:
        self.settings = settings
        #: Off in tests: never start, load or unload a real Ollama (ADR-036).
        self.manage_local_models = manage_local_models
        self.ollama = OllamaRuntime(data_dir or Path.cwd() / "data")

    def _app_settings(self) -> AppSettings | None:
        try:
            return self.settings.get_settings()
        except SettingsStoreError:
            _log.warning("Settings unavailable; using model defaults", exc_info=True)
            return None

    async def _ensure_ollama(self, profile: ProviderProfile) -> None:
        """Start Ollama for a test or a discovery, when the user allows it."""

        if profile.kind is not ProviderKind.OLLAMA or not self.manage_local_models:
            return
        settings = self._app_settings()
        start = settings is not None and settings.local_models.start_ollama
        await self.ollama.ensure_server(
            profile,
            start=start,
            integrated_gpu=(
                settings is not None and settings.local_models.use_integrated_gpu
            ),
        )

    async def runtime_status(self, provider_id: str) -> ModelRuntimeStatus:
        profile = self.settings.get_provider_profile(provider_id)
        settings = self._app_settings()
        start = bool(
            self.manage_local_models
            and (settings is None or settings.local_models.start_ollama)
        )
        return await self.ollama.status(profile, start_server=start)

    async def ensure_model(
        self,
        profile: ProviderProfile,
        *,
        reason: LoadReason,
        on_status: StatusCallback | None = None,
    ) -> bool:
        """Load ``profile``'s model with the options its requests will carry."""

        settings = self._app_settings()
        if settings is None or profile.kind is not ProviderKind.OLLAMA:
            return False
        options = local_options(profile, settings)
        if not self.manage_local_models:
            options = dataclasses.replace(options, start_server=False)
        return await self.ollama.ensure_loaded(
            profile, options, reason=reason, on_status=on_status
        )

    async def load_model(self, provider_id: str) -> ModelRuntimeStatus:
        """Load now, for the Load button; a failure is a status, not an error."""

        profile = self.settings.get_provider_profile(provider_id)
        try:
            await self.ensure_model(profile, reason="user")
        except ProviderError as exc:
            status = await self.ollama.status(profile)
            return status.model_copy(update={"state": "error", "message": str(exc)})
        return await self.ollama.status(profile)

    async def unload_model(self, provider_id: str) -> ModelRuntimeStatus:
        return await self.ollama.unload(self.settings.get_provider_profile(provider_id))

    def runtime_logs(self, provider_id: str, *, limit: int = 200) -> list[str]:
        profile = self.settings.get_provider_profile(provider_id)
        return self.ollama.log_tail(profile.base_url or "", limit=limit)

    async def preload_selected(self) -> None:
        """At startup: make the selected model's first message wait for less.

        A local model's weights are read from disk; for a cloud model, the table
        Flow counts its tokens with is built (0.45 s, in the first message).
        """

        settings = self._app_settings()
        if settings is None or settings.selected_provider_id is None:
            return
        try:
            profile = self.settings.get_provider_profile(settings.selected_provider_id)
            if profile.kind is ProviderKind.OPENROUTER:
                from ..agent.tokens import encoding

                await asyncio.to_thread(encoding)
            elif self.manage_local_models and settings.local_models.load_on_start:
                await self.ensure_model(profile, reason="startup")
        except (ProviderError, SettingsStoreError, ValueError, LookupError, OSError):
            _log.warning("Preparing the selected model failed", exc_info=True)

    def build_client(self, provider_id: str) -> LLMClient:
        profile = self.settings.get_provider_profile(provider_id)
        return build_provider_client(profile, secrets=self.settings.secrets)

    async def list_models(self, provider_id: str) -> list[ModelInfo]:
        profile = self.settings.get_provider_profile(provider_id)
        await self._ensure_ollama(profile)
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
                and any(_is_model(item, profile) for item in models)
                and isinstance(client, ModelInspectionClient)
            ):
                inspected = await client.show_model(profile.model)
                models = [
                    inspected if _is_model(item, profile) else item for item in models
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
            # Credentials first. OpenRouter serves /models unauthenticated, so
            # discovery succeeds with a garbage key -- and when no model was
            # selected the inference probe below was skipped entirely, so the
            # whole test reported "Connected successfully" for a key the service
            # would reject on the first real request.
            await self._verify_credentials(profile)

            models = await self.list_models(provider_id)
            settings = self._app_settings()
            inference_verified = False
            tools_verified = False
            if profile.model:
                selected = next(
                    (model for model in models if _is_model(model, profile)),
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
                # Discovery proves the daemon answers and /api/show proves the
                # model is installed, but neither loads weights or runs the
                # model, so an Ollama profile used to pass a test it had never
                # generated a single token for.
                if profile.kind in {ProviderKind.OLLAMA, ProviderKind.OPENROUTER}:
                    if profile.kind is ProviderKind.OLLAMA and self.manage_local_models:
                        # Loaded the way a conversation loads it, so the test
                        # reports a load failure as one and leaves it ready.
                        await self.ensure_model(profile, reason="user")
                    # The options a conversation sends: a test with any other
                    # num_ctx made Ollama load the model a second time.
                    client = build_provider_client(
                        profile,
                        secrets=self.settings.secrets,
                        max_retries=1,
                        **client_options(settings, profile),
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
                        # Only OpenRouter's probe carries a tool schema. Ollama
                        # rejects a tools array outright on text-only models, so
                        # probing with one there would fail a healthy profile --
                        # and claiming tool support was verified when it was not
                        # would be worse than saying nothing.
                        tools_verified = (
                            profile.kind is ProviderKind.OPENROUTER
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

    async def aclose(self) -> None:
        """At exit: unload what Flow kept loaded, if the user asked for that,
        and stop any Ollama server Flow started."""

        settings = self._app_settings() if self.manage_local_models else None
        unload = settings is not None and settings.local_models.keep_loaded == (
            "until_close"
        )
        await self.ollama.shutdown(unload=unload)


def _is_model(item: ModelInfo, profile: ProviderProfile) -> bool:
    """Whether a listed model is the profile's.

    Ollama lists `llama3.2:latest` for what is written, and runs, as `llama3.2`;
    compared as text, the test said an installed model was not installed.
    """

    if profile.model in {item.id, item.name}:
        return True
    return profile.kind is ProviderKind.OLLAMA and same_model_name(
        {item.id, item.name}, profile.model
    )


async def _close(client: LLMClient) -> None:
    closer = getattr(client, "aclose", None)
    if closer is not None:
        await closer()


__all__ = ["ProviderRuntimeService"]
