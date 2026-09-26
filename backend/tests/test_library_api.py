"""REST contracts for the chat document library."""

from __future__ import annotations

import base64

import pytest
from fastapi.testclient import TestClient

from app.services import reset_services

_TOKEN = "test-local-auth-token"


@pytest.fixture
def api_client(tmp_path, monkeypatch):
    import app.config as config_module
    from app.main import app

    monkeypatch.setenv("DATA_DIR", str(tmp_path / "data"))
    monkeypatch.setenv("OPEN_FRIDAY_AUTH_TOKEN", _TOKEN)
    monkeypatch.setattr(config_module, "config", config_module.load_config())
    reset_services()
    with TestClient(app) as client:
        yield client
    reset_services()


def _headers() -> dict[str, str]:
    return {"Authorization": f"Bearer {_TOKEN}"}


@pytest.fixture
def enabled(api_client, monkeypatch):
    """Semantic memory on, with an in-process vector store."""

    from app.memory.vector import Recollection

    class _Vectors:
        name = "fake"

        def __init__(self) -> None:
            self.stored: list[tuple[str, dict]] = []

        async def remember(self, text, metadata):
            self.stored.append((text, metadata))

        async def recall(self, query, limit=3, *, session_id=None, source_type=None):
            return [
                Recollection(text=text, metadata=metadata, distance=0.1)
                for text, metadata in self.stored
                if query.lower() in text.lower()
            ][:limit]

        async def delete_session(self, session_id):
            return None

        async def forget_document(self, document_id):
            self.stored = [
                item for item in self.stored if item[1].get("document_id") != document_id
            ]

        async def health(self):
            return {"enabled": True, "adapter": "fake", "healthy": True}

    vectors = _Vectors()
    monkeypatch.setattr("app.memory.vector.build_vector_store", lambda **kw: vectors)
    monkeypatch.setattr("app.services.build_vector_store", lambda **kw: vectors, raising=False)
    return vectors


def _upload(client, name="notes.md", body=b"Wombats are nocturnal marsupials."):
    return client.post(
        "/api/v1/documents",
        headers=_headers(),
        json={"filename": name, "content_base64": base64.b64encode(body).decode("ascii")},
    )


def test_a_document_is_uploaded_indexed_and_listed(api_client, enabled):
    created = _upload(api_client)
    assert created.status_code == 201, created.text
    body = created.json()
    assert body["title"] == "notes.md"
    assert body["status"] == "ready"
    assert body["chunk_count"] >= 1

    listed = api_client.get("/api/v1/documents", headers=_headers()).json()
    assert [item["id"] for item in listed["documents"]] == [body["id"]]


def test_an_unreadable_file_is_refused_with_a_reason(api_client, enabled):
    response = _upload(api_client, name="logo.png", body=b"\x89PNG\r\n\x1a\n" + bytes(range(256)) * 8)

    assert response.status_code == 422
    assert "does not look like text" in response.json()["detail"]["message"]


def test_an_empty_file_is_refused(api_client, enabled):
    response = _upload(api_client, body=b"   \n  ")

    assert response.status_code == 422


def test_chunks_can_be_inspected(api_client, enabled):
    document = _upload(api_client).json()

    chunks = api_client.get(
        f"/api/v1/documents/{document['id']}/chunks", headers=_headers()
    ).json()

    assert len(chunks["chunks"]) == document["chunk_count"]
    assert "Wombats" in chunks["chunks"][0]["text"]


def test_a_document_can_be_deleted(api_client, enabled):
    document = _upload(api_client).json()

    assert api_client.delete(
        f"/api/v1/documents/{document['id']}", headers=_headers()
    ).status_code == 204

    listed = api_client.get("/api/v1/documents", headers=_headers()).json()
    assert listed["documents"] == []


def test_deleting_an_unknown_document_is_a_404(api_client, enabled):
    response = api_client.delete("/api/v1/documents/nope", headers=_headers())

    assert response.status_code == 404


def test_chunks_of_an_unknown_document_are_a_404(api_client, enabled):
    response = api_client.get("/api/v1/documents/nope/chunks", headers=_headers())

    assert response.status_code == 404


def test_the_library_says_plainly_when_memory_is_switched_off(api_client):
    # Semantic memory is off by default. Uploading must explain that rather
    # than failing with something the user cannot act on.
    response = _upload(api_client)

    assert response.status_code == 409
    detail = response.json()["detail"]
    assert detail["code"] == "library_unavailable"
    assert "Settings" in detail["message"]


def test_listing_is_empty_rather_than_failing_when_memory_is_off(api_client):
    # Reading the library is harmless with the feature off; the panel should
    # render an empty state, not an error.
    response = api_client.get("/api/v1/documents", headers=_headers())

    assert response.status_code == 200
    assert response.json()["documents"] == []


def test_the_library_requires_authentication(api_client):
    assert api_client.get("/api/v1/documents").status_code in (401, 403)


def test_a_filename_cannot_smuggle_a_path(api_client, enabled):
    # The title is displayed, never used as a path -- but a name carrying
    # separators would still misrepresent where the document came from.
    created = api_client.post(
        "/api/v1/documents",
        headers=_headers(),
        json={
            "filename": "../../etc/passwd",
            "content_base64": base64.b64encode(b"root:x:0:0").decode("ascii"),
        },
    )

    assert created.status_code == 201
    assert created.json()["title"] == "passwd"


def test_content_that_is_not_base64_is_refused(api_client, enabled):
    response = api_client.post(
        "/api/v1/documents",
        headers=_headers(),
        json={"filename": "notes.md", "content_base64": "not base64 at all!!"},
    )

    assert response.status_code == 422


def _reindex(client, document_id, body):
    return client.post(
        f"/api/v1/documents/{document_id}/reindex",
        headers=_headers(),
        json={"content_base64": base64.b64encode(body).decode("ascii")},
    )


def test_reindexing_replaces_what_the_document_says(api_client, enabled):
    # The failure this prevents: a document is corrected on disk, re-added, and
    # the old text keeps answering questions because its vectors were never
    # dropped. Retrieval must see the new text and only the new text.
    document = _upload(api_client).json()

    response = _reindex(api_client, document["id"], b"Badgers are nocturnal mustelids.")

    assert response.status_code == 200, response.text
    chunks = api_client.get(
        f"/api/v1/documents/{document['id']}/chunks", headers=_headers()
    ).json()["chunks"]
    text = " ".join(chunk["text"] for chunk in chunks)
    assert "Badgers" in text
    assert "Wombats" not in text


def test_reindexing_keeps_the_same_library_entry(api_client, enabled):
    document = _upload(api_client).json()

    reindexed = _reindex(api_client, document["id"], b"Badgers are nocturnal mustelids.").json()

    assert reindexed["id"] == document["id"]
    assert reindexed["title"] == document["title"]
    assert reindexed["status"] == "ready"
    listed = api_client.get("/api/v1/documents", headers=_headers()).json()
    assert len(listed["documents"]) == 1


def test_reindexing_drops_the_old_vectors(api_client, enabled):
    document = _upload(api_client).json()

    _reindex(api_client, document["id"], b"Badgers are nocturnal mustelids.")

    stored = [text for text, _ in enabled.stored]
    assert not any("Wombats" in text for text in stored)
    assert any("Badgers" in text for text in stored)


def test_reindexing_an_unknown_document_is_a_404(api_client, enabled):
    response = _reindex(api_client, "nope", b"text")

    assert response.status_code == 404


def test_reindexing_with_unreadable_content_is_refused(api_client, enabled):
    document = _upload(api_client).json()

    response = _reindex(
        api_client, document["id"], b"\x89PNG\r\n\x1a\n" + bytes(range(256)) * 8
    )

    assert response.status_code == 422
    assert "does not look like text" in response.json()["detail"]["message"]


def test_reindexing_requires_authentication(api_client, enabled):
    response = api_client.post(
        "/api/v1/documents/whatever/reindex", json={"content_base64": "aGk="}
    )

    assert response.status_code in {401, 403}
