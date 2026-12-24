"""Chat mode's two retrieval tools.

Chat had no tools at all. Memory reached it as a fixed top-three injection on
every turn, filtered to the current session -- so the model could not ask for
more, could not ask for something else, and nothing crossed between
conversations. These let it retrieve on purpose.
"""

from __future__ import annotations

import asyncio

from app import config as config_module
from app.memory.db import SessionStore
from app.memory.vector import Recollection, VectorStoreUnavailable
from app.rag.service import LibraryHit
from app.tools.base import ToolContext
from app.tools.chat.all import chat_tools
from app.tools.chat.recall_memory import RecallMemoryTool
from app.tools.chat.search_documents import SearchDocumentsTool


class _FakeLibrary:
    def __init__(self, hits=None, error: Exception | None = None) -> None:
        self.hits = hits or []
        self.error = error
        self.calls: list[tuple[str, int]] = []

    async def search(self, query: str, *, limit: int = 5):
        self.calls.append((query, limit))
        if self.error is not None:
            raise self.error
        return self.hits


class _FakeMemory:
    def __init__(self, items=None, error: Exception | None = None) -> None:
        self.items = items or []
        self.error = error
        self.calls: list[dict] = []

    async def recall(
        self,
        query,
        limit=3,
        *,
        session_id=None,
        source_type=None,
        exclude_source_type=None,
    ):
        self.calls.append(
            {
                "query": query,
                "limit": limit,
                "session_id": session_id,
                "source_type": source_type,
                "exclude_source_type": exclude_source_type,
            }
        )
        if self.error is not None:
            raise self.error
        return self.items


def _run(tool, args, ctx):
    return asyncio.run(tool.execute(args, ctx))


# -- search_documents --------------------------------------------------------


def test_search_documents_cites_the_document_each_passage_came_from():
    library = _FakeLibrary(
        [
            LibraryHit(
                document_id="d1",
                title="Handbook.pdf",
                text="Leave is 25 days.",
                distance=0.1,
            ),
            LibraryHit(
                document_id="d2",
                title="Policy.md",
                text="Carry over up to 5.",
                distance=0.3,
            ),
        ]
    )
    result = _run(
        SearchDocumentsTool(), {"query": "leave"}, ToolContext(library=library)
    )

    assert result.ok
    assert "Handbook.pdf" in result.output
    assert "Leave is 25 days." in result.output
    assert "[d1]" in result.output and "[d2]" in result.output


def test_search_documents_says_when_the_library_has_no_answer():
    result = _run(
        SearchDocumentsTool(), {"query": "leave"}, ToolContext(library=_FakeLibrary())
    )

    assert result.ok
    assert "No passages" in result.output


def test_search_documents_without_a_library_is_a_clear_refusal():
    result = _run(SearchDocumentsTool(), {"query": "x"}, ToolContext())

    assert not result.ok
    assert "library" in result.error.lower()


def test_search_documents_requires_a_query():
    result = _run(
        SearchDocumentsTool(), {"query": "   "}, ToolContext(library=_FakeLibrary())
    )

    assert not result.ok


def test_search_documents_bounds_the_limit():
    # Out of range falls back to the default rather than clamping to the
    # ceiling, matching `code_graph` and `web_search`: a caller asking for 999
    # has misunderstood the tool, and the default is the safer reading of that
    # than the largest value on offer.
    library = _FakeLibrary()
    for supplied, expected in ((999, 5), (0, 5), (-1, 5), ("3", 5), (True, 5), (3, 3)):
        library.calls.clear()
        _run(
            SearchDocumentsTool(),
            {"query": "x", "limit": supplied},
            ToolContext(library=library),
        )
        assert library.calls[0][1] == expected, supplied


def test_a_storage_failure_is_an_observation_not_a_crash():
    # The loop's contract: a tool failure is something the model can react to.
    library = _FakeLibrary(error=VectorStoreUnavailable("Qdrant is unreachable"))
    result = _run(SearchDocumentsTool(), {"query": "x"}, ToolContext(library=library))

    assert not result.ok
    assert "Qdrant" in result.error


# -- recall_memory -----------------------------------------------------------


def test_recall_memory_searches_only_this_conversation_by_default():
    memory = _FakeMemory(
        [Recollection(text="Q: hi\nA: hello", metadata={}, distance=0.2)]
    )
    ctx = ToolContext(recall_memory=memory, session_id="s1")

    result = _run(RecallMemoryTool(), {"query": "greeting"}, ctx)

    assert result.ok
    assert memory.calls[0]["session_id"] == "s1"
    assert memory.calls[0]["exclude_source_type"] == "document"


def test_recall_memory_can_reach_across_conversations_when_asked():
    """The default is this conversation; "all" is an explicit widening.

    Pulling another conversation's contents into this one silently would be a
    surprise, so it happens only when the model asks for it.
    """

    memory = _FakeMemory([Recollection(text="Q: a\nA: b", metadata={}, distance=0.2)])
    ctx = ToolContext(recall_memory=memory, session_id="s1")

    _run(RecallMemoryTool(), {"query": "x", "scope": "all"}, ctx)

    assert memory.calls[0]["session_id"] is None


def test_recall_memory_leaves_out_what_was_said_in_a_deleted_task(
    tmp_path, monkeypatch
):
    """Its memories go a while after it does, and were quoted in the meantime."""

    config = config_module.config.model_copy(update={"data_dir": tmp_path})
    monkeypatch.setattr(config_module, "config", config)
    store = SessionStore(config.db_path)

    async def seed() -> tuple[str, str, str]:
        kept, hidden, gone = [
            await store.create_session("chat", title=name) for name in "abc"
        ]
        await store.soft_delete(hidden)
        await store.delete(gone)
        return kept, hidden, gone

    kept, hidden, gone = asyncio.run(seed())
    memory = _FakeMemory(
        [
            Recollection(text=f"said in {name}", metadata=metadata, distance=0.2)
            for name, metadata in (
                ("hidden", {"session_id": hidden}),
                ("gone", {"session_id": gone}),
                ("nowhere", {}),
                ("kept", {"session_id": kept}),
                ("kept too", {"session_id": kept}),
            )
        ]
    )
    ctx = ToolContext(recall_memory=memory, session_id="s1")

    result = _run(RecallMemoryTool(), {"query": "x", "scope": "all", "limit": 1}, ctx)

    assert "said in kept" in result.output
    assert "too" not in result.output
    for name in ("hidden", "gone", "nowhere"):
        assert name not in result.output

    asyncio.run(store.delete(kept))
    result = _run(RecallMemoryTool(), {"query": "x", "scope": "all"}, ctx)
    assert result.ok and "Nothing in any conversation" in result.output


def test_recall_memory_never_returns_library_documents():
    # Those are search_documents' job; mixing them would cite a document as if
    # it were something the user had said.
    memory = _FakeMemory()
    _run(
        RecallMemoryTool(),
        {"query": "x"},
        ToolContext(recall_memory=memory, session_id="s1"),
    )

    # Excluded rather than required: turns written before the source_type tag
    # existed have none, and requiring it hid every one of them.
    assert memory.calls[0]["exclude_source_type"] == "document"
    assert memory.calls[0]["source_type"] is None


def test_recall_memory_without_a_store_is_a_clear_refusal():
    result = _run(RecallMemoryTool(), {"query": "x"}, ToolContext())

    assert not result.ok


def test_recall_memory_reports_nothing_found_as_success():
    ctx = ToolContext(recall_memory=_FakeMemory(), session_id="s1")
    result = _run(RecallMemoryTool(), {"query": "x"}, ctx)

    assert result.ok
    assert "Nothing" in result.output


# -- registration ------------------------------------------------------------


def test_the_tool_set_is_stable_and_read_only():
    from app.tools.registry import _TOOL_CAPABILITIES

    names = [tool.name for tool in chat_tools()]

    assert names == ["search_documents", "recall_memory"]
    for name in names:
        assert _TOOL_CAPABILITIES[name] == "filesystem_read"
