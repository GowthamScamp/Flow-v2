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

    assert [chunk.text for chunk in chunks] == ["first part", "second part", "third part"]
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

    await store.set_document_status(document.id, "failed", error="the model download failed")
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
