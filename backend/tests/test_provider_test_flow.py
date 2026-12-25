"""What "Test connection" actually establishes, per provider kind.

Discovering a model list proves an endpoint answers. It does not prove the key
is accepted (OpenRouter serves /models unauthenticated) and it does not prove
the model can generate (neither /api/tags nor /api/show loads weights). These
tests pin the gap closed.
"""

from __future__ import annotations

import pytest

from app.llm.errors import ProviderConnectionError
from app.llm.provider_service import ProviderRuntimeService
from app.settings import (
    MemorySecretStore,
    ModelInfo,
    ProviderCapabilities,
    ProviderProfileCreate,
    SettingsService,
    SettingsStore,
)


def _service(tmp_path) -> SettingsService:
    return SettingsService(SettingsStore(tmp_path / "settings.db"), MemorySecretStore())


@pytest.mark.asyncio
async def test_ollama_test_now_runs_an_inference_probe(tmp_path, monkeypatch):
    service = _service(tmp_path)
    created = service.create_provider(
        ProviderProfileCreate(
            id="ollama", name="Ollama", kind="ollama", model="qwen3:8b"
        )
    )
    probes = 0

    class FakeOllamaClient:
        async def list_models(self):
            return [ModelInfo(id="qwen3:8b", name="qwen3:8b")]

        async def show_model(self, model=None):
            return ModelInfo(
                id="qwen3:8b",
                name="qwen3:8b",
                capabilities=ProviderCapabilities(tool_calling=True),
            )

        async def probe_chat(self):
            nonlocal probes
            probes += 1

        async def aclose(self):
            return None

    monkeypatch.setattr(
        "app.llm.provider_service.build_provider_client",
        lambda *args, **kwargs: FakeOllamaClient(),
    )

    result = await ProviderRuntimeService(service).test_provider(created.id)

    assert result.ok is True
    assert probes == 1
    assert result.inference_verified is True
    # Ollama is probed without a tools array, so the message must not claim
    # tool schemas were verified -- only that inference ran.
    assert "streamed inference verified" in result.message
    assert "tool schemas" not in result.message


@pytest.mark.asyncio
async def test_the_probe_loads_the_model_the_way_a_conversation_does(
    tmp_path, monkeypatch
):
    """A test sending the model's own maximum context made Ollama load it a
    second time, at 262k, before the first message (ADR-036)."""

    service = _service(tmp_path)
    created = service.create_provider(
        ProviderProfileCreate(
            id="ollama",
            name="Ollama",
            kind="ollama",
            model="qwen3:8b",
            context_window=262_144,
        )
    )
    built: list[dict[str, object]] = []

    class FakeOllamaClient:
        async def list_models(self):
            return [ModelInfo(id="qwen3:8b", name="qwen3:8b")]

        async def show_model(self, model=None):
            return ModelInfo(id="qwen3:8b", name="qwen3:8b")

        async def probe_chat(self):
            return None

        async def aclose(self):
            return None

    def build(*args, **kwargs):
        built.append(kwargs)
        return FakeOllamaClient()

    monkeypatch.setattr("app.llm.provider_service.build_provider_client", build)

    settings = service.get_settings()
    settings.agent.context_window = 123_333
    settings = service.save_settings(settings)

    result = await ProviderRuntimeService(service).test_provider(created.id)

    assert result.ok is True
    probe = built[-1]
    # A model on this computer keeps its own limit, below the general one.
    assert probe["context_limit"] == settings.local_models.context_window == 32_768
    assert probe["keep_alive"] == -1
    assert probe["think_by_default"] is False


@pytest.mark.asyncio
async def test_a_failing_ollama_probe_fails_the_test(tmp_path, monkeypatch):
    service = _service(tmp_path)
    created = service.create_provider(
        ProviderProfileCreate(
            id="ollama", name="Ollama", kind="ollama", model="qwen3:8b"
        )
    )

    class FakeOllamaClient:
        async def list_models(self):
            return [ModelInfo(id="qwen3:8b", name="qwen3:8b")]

        async def show_model(self, model=None):
            return ModelInfo(id="qwen3:8b", name="qwen3:8b")

        async def probe_chat(self):
            raise ProviderConnectionError(
                "Ollama inference health check failed.",
                code="provider_inference_probe_failed",
            )

        async def aclose(self):
            return None

    monkeypatch.setattr(
        "app.llm.provider_service.build_provider_client",
        lambda *args, **kwargs: FakeOllamaClient(),
    )

    result = await ProviderRuntimeService(service).test_provider(created.id)

    assert result.ok is False
    # The code is what lets the UI say something better than the raw prose.
    assert result.code == "provider_inference_probe_failed"


@pytest.mark.asyncio
async def test_openrouter_without_a_model_still_verifies_the_key(tmp_path, monkeypatch):
    """The regression this closes: a garbage key reported "Connected successfully".

    /models is unauthenticated and the inference probe only ran once a model had
    been chosen, so a brand-new profile -- the exact state a first-time user
    tests from -- validated any key at all.
    """

    service = _service(tmp_path)
    created = service.create_provider(
        ProviderProfileCreate(
            id="openrouter",
            name="OpenRouter",
            kind="openrouter",
            model="",
            api_key="sk-or-bogus",
        )
    )

    class FakeOpenRouterClient:
        async def list_models(self):
            return [ModelInfo(id="vendor/model", name="Model")]

        async def verify_credentials(self):
            # The code the adapters really attach to a 401/403 (`_status_code`).
            # This mock used to invent `provider_auth_failed`, which nothing
            # raises -- so it passed while the UI's hint for it was dead text.
            raise ProviderConnectionError(
                "OpenRouter rejected the API key.",
                code="provider_authentication_failed",
            )

        async def aclose(self):
            return None

    monkeypatch.setattr(
        "app.llm.provider_service.build_provider_client",
        lambda *args, **kwargs: FakeOpenRouterClient(),
    )

    result = await ProviderRuntimeService(service).test_provider(created.id)

    assert result.ok is False
    assert result.code == "provider_authentication_failed"
    assert "rejected the API key" in result.message


@pytest.mark.asyncio
async def test_a_good_key_with_no_model_says_inference_is_unverified(
    tmp_path, monkeypatch
):
    service = _service(tmp_path)
    created = service.create_provider(
        ProviderProfileCreate(
            id="openrouter",
            name="OpenRouter",
            kind="openrouter",
            model="",
            api_key="sk-or-real",
        )
    )

    class FakeOpenRouterClient:
        async def list_models(self):
            return [ModelInfo(id="vendor/model", name="Model")]

        async def verify_credentials(self):
            return None

        async def aclose(self):
            return None

    monkeypatch.setattr(
        "app.llm.provider_service.build_provider_client",
        lambda *args, **kwargs: FakeOpenRouterClient(),
    )

    result = await ProviderRuntimeService(service).test_provider(created.id)

    assert result.ok is True
    assert result.inference_verified is False
    assert "select a model to verify inference" in result.message


@pytest.mark.asyncio
async def test_health_write_failure_does_not_mask_the_provider_error(
    tmp_path, monkeypatch
):
    service = _service(tmp_path)
    created = service.create_provider(
        ProviderProfileCreate(
            id="ollama", name="Ollama", kind="ollama", model="qwen3:8b"
        )
    )

    class FakeOllamaClient:
        async def list_models(self):
            raise ProviderConnectionError(
                "Install Ollama and start its daemon.", code="ollama_unavailable"
            )

        async def aclose(self):
            return None

    monkeypatch.setattr(
        "app.llm.provider_service.build_provider_client",
        lambda *args, **kwargs: FakeOllamaClient(),
    )
    monkeypatch.setattr(
        service,
        "record_provider_health",
        lambda *args, **kwargs: (_ for _ in ()).throw(RuntimeError("disk full")),
    )

    result = await ProviderRuntimeService(service).test_provider(created.id)

    # The caller sees the provider problem, not the storage problem.
    assert result.ok is False
    assert result.code == "ollama_unavailable"
    assert "Install Ollama" in result.message
