"""REST contracts for the chat document library."""

from __future__ import annotations

import base64

import httpx
import pytest
from fastapi.testclient import TestClient

from app.services import reset_services
from app.tools.research.fetch_page import ResponseTooLarge

_TOKEN = "test-local-auth-token"


@pytest.fixture
def api_client(tmp_path, monkeypatch):
    import app.config as config_module
    from app.main import app

    monkeypatch.setenv("DATA_DIR", str(tmp_path / "data"))
    monkeypatch.setenv("FLOW_AUTH_TOKEN", _TOKEN)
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

        async def remember_many(self, items) -> None:
            for text, metadata in items:
                await self.remember(text, metadata)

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
                item
                for item in self.stored
                if item[1].get("document_id") != document_id
            ]

        async def health(self):
            return {"enabled": True, "adapter": "fake", "healthy": True}

    vectors = _Vectors()
    monkeypatch.setattr("app.memory.vector.build_vector_store", lambda **kw: vectors)
    monkeypatch.setattr(
        "app.services.build_vector_store", lambda **kw: vectors, raising=False
    )
    return vectors


def _upload(client, name="notes.md", body=b"Wombats are nocturnal marsupials."):
    return client.post(
        "/api/v1/documents",
        headers=_headers(),
        json={
            "filename": name,
            "content_base64": base64.b64encode(body).decode("ascii"),
        },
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
    response = _upload(
        api_client, name="logo.png", body=b"\x89PNG\r\n\x1a\n" + bytes(range(256)) * 8
    )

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

    assert (
        api_client.delete(
            f"/api/v1/documents/{document['id']}", headers=_headers()
        ).status_code
        == 204
    )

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

    reindexed = _reindex(
        api_client, document["id"], b"Badgers are nocturnal mustelids."
    ).json()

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


def _large_text(target_bytes: int) -> bytes:
    """Real, chunkable text of about ``target_bytes`` bytes.

    Japanese keeps the character count well under the library's text ceiling
    while the byte count -- what the HTTP limit measures -- goes past 8 MiB
    once base64 is applied. Paragraph breaks give the chunker real boundaries.
    """

    paragraph = "ウォンバットは夜行性の有袋類です。" + "\n\n"
    unit = paragraph.encode("utf-8")
    return unit * (target_bytes // len(unit) + 1)


def test_a_document_over_the_general_body_limit_can_still_be_added(api_client, enabled):
    # The library promises 20 MB. The server capped every mutation body at
    # 8 MiB, and base64 makes a file a third larger, so anything past about
    # 6 MB was refused with a 413 before the route ever saw it -- a 7 MB PDF
    # simply could not be added.
    from app.http_security import MAX_MUTATION_BODY

    body = _large_text(7 * 1024 * 1024)
    assert len(base64.b64encode(body)) > MAX_MUTATION_BODY

    response = _upload(api_client, body=body)

    assert response.status_code == 201, response.text[:500]
    assert response.json()["status"] == "ready"


def test_a_document_reindex_over_the_general_body_limit_is_accepted(
    api_client, enabled
):
    document = _upload(api_client).json()

    response = _reindex(api_client, document["id"], _large_text(7 * 1024 * 1024))

    assert response.status_code == 200, response.text[:500]


def test_other_routes_keep_the_general_body_limit(api_client):
    # Widening the library's limit must not widen anyone else's.
    from app.http_security import MAX_MUTATION_BODY

    response = api_client.post(
        "/api/v1/sessions",
        headers={**_headers(), "Content-Type": "application/json"},
        content=b'{"title": "' + b"x" * (MAX_MUTATION_BODY + 1024) + b'"}',
    )

    assert response.status_code == 413
    assert response.json()["detail"]["code"] == "request_too_large"


def test_a_document_past_the_library_limit_is_refused_before_it_is_read(
    api_client, enabled
):
    from app.rag.limits import LIBRARY_UPLOAD_BODY

    response = api_client.post(
        "/api/v1/documents",
        headers={
            **_headers(),
            "Content-Type": "application/json",
            "Content-Length": str(LIBRARY_UPLOAD_BODY + 1),
        },
        content=b"{}",
    )

    assert response.status_code == 413


def test_document_routes_open_the_library_off_the_event_loop(api_client, monkeypatch):
    # Building the library opens the vector store, and embedded Qdrant reads
    # its whole collection from disk when it opens. The first upload after a
    # launch did that on the event loop, stalling every live session with it.
    import asyncio

    import app.api_v1 as api_module

    on_loop: list[bool] = []

    def recording_library(store):
        try:
            asyncio.get_running_loop()
            on_loop.append(True)
        except RuntimeError:
            on_loop.append(False)
        return None

    monkeypatch.setattr(api_module, "get_library_service", recording_library)

    _upload(api_client)
    api_client.post(
        "/api/v1/documents/whatever/reindex",
        headers=_headers(),
        json={"content_base64": "aGk="},
    )
    api_client.delete("/api/v1/documents/whatever", headers=_headers())

    assert on_loop == [False, False, False]


@pytest.mark.parametrize(
    ("raised", "said"),
    [
        (httpx.ReadTimeout(""), "did not answer in time"),
        (httpx.RemoteProtocolError(""), "could not be read"),
        (httpx.ConnectError("no route"), "no route"),
        (ResponseTooLarge(2_000_000), "larger than 2 MB"),
    ],
)
def test_a_page_that_cannot_be_added_always_says_why(
    api_client, enabled, monkeypatch, raised, said
):
    async def refuse(_url):
        raise raised

    monkeypatch.setattr("app.api_v1.read_public_page", refuse)

    response = api_client.post(
        "/api/v1/documents/url",
        headers=_headers(),
        json={"url": "https://example.com/report.pdf"},
    )

    assert response.status_code == 422
    assert said in response.json()["detail"]["message"]
