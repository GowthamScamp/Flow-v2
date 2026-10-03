"""The document library: what chat mode retrieves from.

Attachments were pasted into the prompt and truncated at 12k characters, which
made a long document impossible to ask about and left nothing behind once the
turn ended. The library stores a document once, in chunks, so retrieval can pull
only the parts that answer the question -- and so it is still there tomorrow.
"""

from __future__ import annotations

import pytest

from app.memory.db import SessionStore


@pytest.fixture
def store(tmp_path):
    return SessionStore(tmp_path / "code_chat.db")


@pytest.mark.asyncio
async def test_a_document_round_trips(store):
    document = await store.add_document(
        title="Handbook.pdf",
        source="upload",
        media_type="application/pdf",
        byte_size=2048,
    )

    assert document.id
    assert document.title == "Handbook.pdf"
    assert document.status == "pending"
    assert document.chunk_count == 0
    assert (await store.document(document.id)).title == "Handbook.pdf"


@pytest.mark.asyncio
async def test_chunks_are_stored_in_order_and_counted(store):
    document = await store.add_document(title="Notes.md", source="upload")
    await store.replace_document_chunks(
        document.id, ["first part", "second part", "third part"]
    )

    chunks = await store.document_chunks(document.id)

    assert [chunk.text for chunk in chunks] == [
        "first part",
        "second part",
        "third part",
    ]
    assert [chunk.ordinal for chunk in chunks] == [0, 1, 2]
    assert (await store.document(document.id)).chunk_count == 3


@pytest.mark.asyncio
async def test_reindexing_replaces_chunks_rather_than_appending(store):
    # A re-index of an edited document must not leave the old text retrievable;
    # otherwise a question can be answered from a version that no longer exists.
    document = await store.add_document(title="Notes.md", source="upload")
    await store.replace_document_chunks(document.id, ["old one", "old two"])
    await store.replace_document_chunks(document.id, ["new only"])

    chunks = await store.document_chunks(document.id)

    assert [chunk.text for chunk in chunks] == ["new only"]
    assert (await store.document(document.id)).chunk_count == 1


@pytest.mark.asyncio
async def test_indexing_state_is_recorded_so_the_ui_can_show_it(store):
    document = await store.add_document(title="Big.pdf", source="upload")

    await store.set_document_status(document.id, "indexing")
    assert (await store.document(document.id)).status == "indexing"

    await store.set_document_status(
        document.id, "failed", error="the model download failed"
    )
    failed = await store.document(document.id)
    assert failed.status == "failed"
    assert "model download" in (failed.error or "")

    await store.set_document_status(document.id, "ready")
    ready = await store.document(document.id)
    assert ready.status == "ready"
    # Clearing the state must clear the reason with it, or a healthy document
    # keeps displaying a stale failure.
    assert ready.error is None


@pytest.mark.asyncio
async def test_deleting_a_document_takes_its_chunks_with_it(store):
    document = await store.add_document(title="Notes.md", source="upload")
    await store.replace_document_chunks(document.id, ["a", "b"])

    assert await store.delete_document(document.id) is True

    assert await store.document(document.id) is None
    assert await store.document_chunks(document.id) == []
    assert await store.delete_document(document.id) is False


@pytest.mark.asyncio
async def test_documents_are_listed_newest_first(store):
    first = await store.add_document(title="One", source="upload")
    second = await store.add_document(title="Two", source="upload")

    listed = await store.documents()

    assert [item.id for item in listed] == [second.id, first.id]


@pytest.mark.asyncio
async def test_a_chunk_knows_which_document_it_came_from(store):
    # Retrieval returns chunks; a citation needs the document they belong to.
    document = await store.add_document(title="Handbook.pdf", source="upload")
    await store.replace_document_chunks(document.id, ["the answer is 42"])

    (chunk,) = await store.document_chunks(document.id)

    assert chunk.document_id == document.id
    assert chunk.id


@pytest.mark.asyncio
async def test_a_document_interrupted_mid_index_is_marked_failed_on_restart(store):
    # The backend owns indexing in-process. If it exits part-way -- the app is
    # closed, or it crashes -- nothing is left to finish the job, and a row that
    # still says "indexing" shows a spinner forever.
    indexing = await store.add_document(title="Long.pdf", source="upload")
    await store.set_document_status(indexing.id, "indexing")
    pending = await store.add_document(title="Queued.md", source="upload")
    ready = await store.add_document(title="Done.md", source="upload")
    await store.set_document_status(ready.id, "ready")
    failed = await store.add_document(title="Broken.md", source="upload")
    await store.set_document_status(failed.id, "failed", error="original reason")

    assert await store.interrupt_incomplete_documents() == 2

    after = {item.id: item for item in await store.documents()}
    for stalled in (indexing, pending):
        assert after[stalled.id].status == "failed"
        assert "Reindex" in (after[stalled.id].error or "")
    assert after[ready.id].status == "ready"
    assert after[failed.id].error == "original reason"


@pytest.mark.asyncio
async def test_document_statuses_are_looked_up_in_one_call(store):
    ready = await store.add_document(title="A", source="upload")
    await store.set_document_status(ready.id, "ready")
    failed = await store.add_document(title="B", source="upload")
    await store.set_document_status(failed.id, "failed", error="x")

    statuses = await store.document_statuses([ready.id, failed.id, "missing"])

    assert statuses == {ready.id: "ready", failed.id: "failed"}
    assert await store.document_statuses([]) == {}


def test_startup_reconciles_documents_left_indexing(tmp_path, monkeypatch):
    import asyncio

    from fastapi.testclient import TestClient

    import app.config as config_module
    from app.services import reset_services

    monkeypatch.setenv("DATA_DIR", str(tmp_path / "data"))
    monkeypatch.setenv("OPEN_FRIDAY_AUTH_TOKEN", "test-local-auth-token")
    monkeypatch.setattr(config_module, "config", config_module.load_config())
    seeded = SessionStore(config_module.config.db_path)

    async def seed():
        document = await seeded.add_document(title="Long.pdf", source="upload")
        await seeded.set_document_status(document.id, "indexing")
        return document.id

    document_id = asyncio.run(seed())

    from app.main import app

    reset_services()
    with TestClient(app):
        pass
    reset_services()

    row = asyncio.run(seeded.document(document_id))
    assert row.status == "failed"
