"""Semantic memory must work with nothing else installed.

`qdrant-client` and FastEmbed are already hard dependencies and FastEmbed runs its
ONNX model locally, so the only thing standing between this app and working
semantic memory was that the store could *only* be built against a Qdrant
server URL. A local-first app cannot require a user to install and run a
database daemon before its chat can remember anything.

The local backend puts Qdrant's embedded storage under the app's own data
directory. No port, no daemon, no configuration.
"""

from __future__ import annotations

from typing import ClassVar

import pytest

from app.memory.vector import (
    DisabledVectorStore,
    QdrantVectorStore,
    build_vector_store,
    reset_vector_store_cache,
)
from app.settings.models import VectorMemorySettings


class _FakeRemoteClient:
    instances: ClassVar[list[_FakeRemoteClient]] = []

    def __init__(self, **kwargs):
        self.kwargs = kwargs
        self.close_calls = 0
        self.instances.append(self)

    def close(self):
        self.close_calls += 1


def _replace_remote_client(monkeypatch):
    import qdrant_client

    _FakeRemoteClient.instances.clear()
    monkeypatch.setattr(qdrant_client, "QdrantClient", _FakeRemoteClient)


@pytest.fixture(autouse=True)
def _isolated(tmp_path, monkeypatch):
    import app.config as config_module
    from app.services import reset_services

    monkeypatch.setenv("DATA_DIR", str(tmp_path / "data"))
    monkeypatch.setattr(config_module, "config", config_module.load_config())
    reset_services()
    reset_vector_store_cache()
    yield
    reset_services()
    reset_vector_store_cache()


def test_the_default_backend_needs_no_server():
    assert VectorMemorySettings().backend == "local"


def test_an_enabled_local_store_is_built_without_a_url(monkeypatch):
    from app.services import get_settings_service

    service = get_settings_service()
    settings = service.get_settings()
    settings.memory.enabled = True
    settings.memory.backend = "local"
    service.save_settings(settings)

    store = build_vector_store()

    assert isinstance(store, QdrantVectorStore)
    assert store.name == "qdrant-local"


def test_the_local_store_lives_under_the_app_data_directory(tmp_path):
    from app.memory.vector import local_vector_path

    path = local_vector_path()

    assert path.parent == (tmp_path / "data")
    # The storage anchor is the data directory itself; the vectors are a
    # subdirectory of it, never a sibling and never a renamed root.
    assert path.name == "vectors"


def test_disabled_still_means_disabled():
    from app.services import get_settings_service

    service = get_settings_service()
    settings = service.get_settings()
    settings.memory.enabled = False
    service.save_settings(settings)

    assert isinstance(build_vector_store(), DisabledVectorStore)


def test_a_server_backend_still_uses_the_configured_url(monkeypatch):
    from app.services import get_settings_service

    _replace_remote_client(monkeypatch)

    service = get_settings_service()
    settings = service.get_settings()
    settings.memory.enabled = True
    settings.memory.backend = "server"
    settings.memory.url = "http://127.0.0.1:6333"
    service.save_settings(settings)

    store = build_vector_store()

    assert isinstance(store, QdrantVectorStore)
    assert store.name == "qdrant"
    assert _FakeRemoteClient.instances[0].kwargs["url"] == "http://127.0.0.1:6333"


def test_remote_timeout_rounds_up_to_supported_whole_seconds(monkeypatch):
    _replace_remote_client(monkeypatch)
    store = QdrantVectorStore(
        url="http://127.0.0.1:6333",
        api_key=None,
        collection_prefix="test",
        embedding_model="test",
        timeout_seconds=1.25,
    )
    timeout = _FakeRemoteClient.instances[0].kwargs["timeout"]
    assert type(timeout) is int
    assert timeout == 2
    store.close()


def test_local_and_server_stores_are_not_confused_by_the_cache(monkeypatch):
    # The cache key did not include the backend, so switching from server to
    # local would have kept handing back the server store.
    from app.services import get_settings_service

    _replace_remote_client(monkeypatch)

    service = get_settings_service()
    settings = service.get_settings()
    settings.memory.enabled = True
    settings.memory.backend = "server"
    service.save_settings(settings)
    first = build_vector_store()

    settings = service.get_settings()
    settings.memory.backend = "local"
    service.save_settings(settings)
    second = build_vector_store()

    assert first is not second
    assert (first.name, second.name) == ("qdrant", "qdrant-local")
    assert _FakeRemoteClient.instances[0].close_calls == 1


def test_reset_closes_the_cached_vector_client_once(monkeypatch):
    from app.services import get_settings_service

    _replace_remote_client(monkeypatch)
    service = get_settings_service()
    settings = service.get_settings()
    settings.memory.enabled = True
    settings.memory.backend = "server"
    service.save_settings(settings)

    store = build_vector_store()
    client = _FakeRemoteClient.instances[0]
    reset_vector_store_cache()
    reset_vector_store_cache()

    assert isinstance(store, QdrantVectorStore)
    assert client.close_calls == 1
