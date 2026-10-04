"""Explicit, bounded smoke tests for user-supplied real services."""

from __future__ import annotations

import asyncio
import os
import sys
import tempfile
import uuid
from pathlib import Path

import pytest

BACKEND = Path(__file__).resolve().parents[1]
if str(BACKEND) not in sys.path:
    sys.path.insert(0, str(BACKEND))

from app.llm.ollama_client import OllamaClient  # noqa: E402
from app.llm.openai_compatible_client import OpenAICompatibleClient  # noqa: E402
from app.llm.openrouter_client import OpenRouterClient  # noqa: E402
from app.memory.vector import QdrantVectorStore  # noqa: E402
from app.search.tavily import TavilySearchProvider  # noqa: E402
from app.settings.models import ProviderKind  # noqa: E402

pytestmark = pytest.mark.live


def configuration() -> dict[str, object]:
    from app.config import load_config

    return load_config().model_dump(by_alias=True)


def enabled(service: str) -> None:
    if configuration().get(f"CODECHAT_RUN_LIVE_{service}") is not True:
        pytest.skip(f"set CODECHAT_RUN_LIVE_{service}=1 to contact the real service")


def optional(name: str) -> str | None:
    value = configuration().get(name)
    return value.strip() or None if isinstance(value, str) else None


def required(name: str) -> str:
    value = optional(name)
    if not value:
        pytest.fail(f"{name} is required when its live-service gate is enabled")
    return value


@pytest.mark.asyncio
async def test_live_openrouter_streaming_and_credentials():
    enabled("OPENROUTER")
    client = OpenRouterClient(
        api_key=required("OPENROUTER_API_KEY"),
        base_url=required("OPENROUTER_BASE_URL"),
        model=required("OPENROUTER_MODEL"),
        default_max_tokens=8,
        temperature=0,
        max_retries=0,
        timeout=30,
    )
    try:
        await asyncio.wait_for(client.verify_credentials(), timeout=35)
        await asyncio.wait_for(client.probe_chat(), timeout=35)
    finally:
        await client.aclose()


@pytest.mark.asyncio
async def test_live_ollama_discovery_and_streaming():
    enabled("OLLAMA")
    model = required("OLLAMA_MODEL")
    client = OllamaClient(
        base_url=required("OLLAMA_BASE_URL"),
        model=model,
        default_max_tokens=8,
        temperature=0,
        max_retries=0,
        timeout=30,
    )
    try:
        models = await asyncio.wait_for(client.list_models(), timeout=35)
        assert model in {item.id for item in models} | {item.name for item in models}
        await asyncio.wait_for(client.probe_chat(), timeout=35)
    finally:
        await client.aclose()


@pytest.mark.asyncio
async def test_live_vllm_discovery_and_streaming():
    enabled("VLLM")
    model = required("VLLM_MODEL")
    client = OpenAICompatibleClient(
        api_key=optional("VLLM_API_KEY"),
        base_url=required("VLLM_BASE_URL"),
        model=model,
        default_max_tokens=8,
        temperature=0,
        max_retries=0,
        timeout=30,
        provider_kind=ProviderKind.VLLM,
        provider_name="vLLM",
    )
    try:
        models = await asyncio.wait_for(client.list_models(), timeout=35)
        assert model in {item.id for item in models}
        await asyncio.wait_for(client.probe_chat(), timeout=35)
    finally:
        await client.aclose()


@pytest.mark.asyncio
async def test_live_tavily_search():
    enabled("TAVILY")
    provider = TavilySearchProvider(
        required("TAVILY_API_KEY"), timeout_seconds=30, max_results=1
    )
    results = await asyncio.wait_for(
        provider.search("OpenAI", max_results=1), timeout=35
    )
    assert results and results[0].url.startswith(("http://", "https://"))


@pytest.mark.asyncio
async def test_live_qdrant_round_trip_and_cleanup():
    enabled("QDRANT")
    session_id = f"live-test-{uuid.uuid4()}"
    text = f"open Friday live vector check {uuid.uuid4()}"
    store = QdrantVectorStore(
        url=required("QDRANT_URL"),
        api_key=optional("QDRANT_API_KEY"),
        collection_prefix=required("QDRANT_COLLECTION_PREFIX"),
        embedding_model=required("QDRANT_EMBEDDING_MODEL"),
        timeout_seconds=30,
    )
    try:
        health = await asyncio.wait_for(store.health(), timeout=35)
        assert health["healthy"] is True, health.get("error", "Qdrant is unhealthy")
        await asyncio.wait_for(
            store.remember(text, {"session_id": session_id, "memory_id": session_id}),
            timeout=120,
        )
        recalled = await asyncio.wait_for(
            store.recall(text, limit=1, session_id=session_id), timeout=120
        )
        assert recalled and recalled[0].text == text
    finally:
        try:
            await asyncio.wait_for(store.delete_session(session_id), timeout=35)
        finally:
            store.close()


@pytest.mark.asyncio
async def test_live_fastembed_local_qdrant_round_trip_and_cleanup():
    """Prove the built-in, no-service semantic-memory path end to end.

    This deliberately uses an empty model cache. The first write therefore
    exercises the real FastEmbed download and ONNX inference path that normal
    offline tests replace with a stub.
    """

    enabled("FASTEMBED")
    previous_cache = os.environ.get("FASTEMBED_CACHE_PATH")
    with tempfile.TemporaryDirectory(prefix="open-friday-fastembed-live-") as scratch:
        root = Path(scratch)
        cache_path = root / "fastembed-cache"
        os.environ["FASTEMBED_CACHE_PATH"] = str(cache_path)
        session_id = f"live-fastembed-{uuid.uuid4()}"
        text = f"open Friday local FastEmbed qualification {uuid.uuid4()}"
        store: QdrantVectorStore | None = None
        try:
            store = QdrantVectorStore(
                url="http://127.0.0.1:6333",
                api_key=None,
                collection_prefix="open_friday_fastembed_live_test",
                embedding_model=required("QDRANT_EMBEDDING_MODEL"),
                timeout_seconds=30,
                local_path=root / "vectors",
            )
            await asyncio.wait_for(
                store.remember(
                    text,
                    {
                        "session_id": session_id,
                        "memory_id": session_id,
                        "source_type": "conversation",
                    },
                ),
                timeout=600,
            )
            recalled = await asyncio.wait_for(
                store.recall(text, limit=1, session_id=session_id), timeout=120
            )
            assert recalled and recalled[0].text == text
            assert any(cache_path.rglob("*")), (
                "FastEmbed did not populate its model cache"
            )

            await asyncio.wait_for(store.delete_session(session_id), timeout=60)
            assert not await asyncio.wait_for(
                store.recall(text, limit=1, session_id=session_id), timeout=120
            )
        finally:
            if store is not None:
                store.close()
            if previous_cache is None:
                os.environ.pop("FASTEMBED_CACHE_PATH", None)
            else:
                os.environ["FASTEMBED_CACHE_PATH"] = previous_cache
