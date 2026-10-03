"""Where the embedding model lives, and that it is loaded exactly once.

FastEmbed's default cache is ``tempfile.gettempdir()/fastembed_cache``. On
Windows that is ``%TEMP%``, which Storage Sense and Disk Cleanup purge; on
Linux it is ``/tmp``, cleared at boot. Either way the ~130 MB model silently
downloads again, and with no network the library and memory stop working. The
model belongs with the rest of the app's data.

``fastembed`` is replaced by a stub module, so nothing is imported or fetched.
"""

from __future__ import annotations

import sys
import threading
import time
import types
from typing import ClassVar

import pytest

from app.memory.vector import QdrantVectorStore


class _Recorder:
    created: ClassVar[list[str | None]] = []

    def __init__(
        self, model_name: str, cache_dir: str | None = None, **_kwargs
    ) -> None:
        # Widen the window in which two threads could both see "no model yet".
        time.sleep(0.2)
        type(self).created.append(cache_dir)

    def embed(self, texts):
        for _text in texts:
            yield [0.1, 0.2, 0.3]


@pytest.fixture
def stub_fastembed(monkeypatch):
    module = types.ModuleType("fastembed")
    _Recorder.created = []
    module.TextEmbedding = _Recorder
    monkeypatch.setitem(sys.modules, "fastembed", module)
    return _Recorder


@pytest.fixture
def data_dir(tmp_path, monkeypatch):
    import app.config as config_module

    monkeypatch.setenv("DATA_DIR", str(tmp_path / "data"))
    monkeypatch.delenv("FASTEMBED_CACHE_PATH", raising=False)
    monkeypatch.setattr(config_module, "config", config_module.load_config())
    return tmp_path / "data"


def _store(tmp_path) -> QdrantVectorStore:
    return QdrantVectorStore(
        url="",
        api_key=None,
        collection_prefix="open_friday_test",
        embedding_model="stub-model",
        timeout_seconds=1.0,
        local_path=tmp_path / "vectors",
    )


def test_the_model_is_cached_inside_the_app_data_directory(
    tmp_path, data_dir, stub_fastembed
):
    store = _store(tmp_path)
    try:
        store._embed("hello")
    finally:
        store.close()

    expected = data_dir / "models" / "fastembed"
    assert stub_fastembed.created == [str(expected)]

    from app.memory.vector import model_cache_dir

    assert model_cache_dir() == expected


def test_an_explicit_fastembed_cache_path_still_wins(
    tmp_path, data_dir, stub_fastembed, monkeypatch
):
    chosen = tmp_path / "shared-models"
    monkeypatch.setenv("FASTEMBED_CACHE_PATH", str(chosen))
    store = _store(tmp_path)
    try:
        store._embed("hello")
    finally:
        store.close()

    assert stub_fastembed.created == [str(chosen)]


def test_concurrent_first_use_loads_the_model_once(tmp_path, data_dir, stub_fastembed):
    # A chat turn's memory write and a document upload can both be the first
    # embedding call. Two constructions means two concurrent downloads of the
    # same files into the same cache directory.
    store = _store(tmp_path)
    try:
        threads = [
            threading.Thread(target=store._embed, args=(f"text {n}",)) for n in range(4)
        ]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join()
    finally:
        store.close()

    assert len(stub_fastembed.created) == 1
