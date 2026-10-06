"""Phase 4 storage: branches, search, undoable delete, projects, export/import."""

from __future__ import annotations

import sqlite3
from contextlib import closing

import pytest

from app.agent.events import ChatMessage, ToolCall
from app.attachments import AttachmentError, sniff
from app.conversation_io import (
    ConversationImportError,
    export_json,
    export_markdown,
    import_entries,
    parse_import,
)
from app.memory.catalog import fts_query
from app.memory.db import SessionStore
from app.memory.tree import BranchError


def _turn(prompt: str, answer: str) -> list[ChatMessage]:
    return [
        ChatMessage(role="user", content=prompt),
        ChatMessage(role="assistant", content=answer),
    ]


async def _conversation(store: SessionStore) -> str:
    session_id = await store.create_session("chat", "Planets")
    await store.append_many(
        session_id, _turn("How big is Mars?", "About half of Earth.")
    )
    await store.append_many(session_id, _turn("And Venus?", "Almost Earth-sized."))
    return session_id


async def test_editing_a_prompt_branches_and_both_branches_survive(tmp_path) -> None:
    store = SessionStore(tmp_path / "code_chat.db")
    session_id = await _conversation(store)
    original = await store.path(session_id)
    second_prompt = original[2]
    assert second_prompt.message.content == "And Venus?"

    prefix = await store.begin_branch(session_id, second_prompt.seq)
    assert [entry.message.content for entry in prefix] == [
        "How big is Mars?",
        "About half of Earth.",
    ]
    await store.append_many(session_id, _turn("And Jupiter?", "Eleven Earths across."))

    path = await store.path(session_id)
    assert [entry.message.content for entry in path] == [
        "How big is Mars?",
        "About half of Earth.",
        "And Jupiter?",
        "Eleven Earths across.",
    ]
    edited = path[2]
    assert (edited.branch_index, edited.branch_count) == (1, 2)
    assert edited.sibling_seqs == (second_prompt.seq, edited.seq)

    # Selecting the first version restores its whole continuation.
    back = await store.select_branch(session_id, second_prompt.seq)
    assert [entry.message.content for entry in back][-1] == "Almost Earth-sized."
    assert [m.content for m in await store.messages(session_id)][-1] == (
        "Almost Earth-sized."
    )


async def test_only_prompts_can_start_a_branch(tmp_path) -> None:
    store = SessionStore(tmp_path / "code_chat.db")
    session_id = await _conversation(store)
    answer = (await store.path(session_id))[1]
    with pytest.raises(BranchError):
        await store.begin_branch(session_id, answer.seq)
    with pytest.raises(BranchError):
        await store.select_branch(session_id, 999)


async def test_kept_thinking_and_run_are_stored_with_the_answer(tmp_path) -> None:
    store = SessionStore(tmp_path / "code_chat.db")
    session_id = await store.create_session("chat", "")
    answer = ChatMessage(role="assistant", content="42", display_reasoning="Counting…")
    await store.append_many(
        session_id, [ChatMessage(role="user", content="Q"), answer], run_id="run-1"
    )
    path = await store.path(session_id)
    assert path[1].reasoning == "Counting…"
    assert path[0].run_id == "run-1"


async def test_search_finds_titles_and_message_text(tmp_path) -> None:
    store = SessionStore(tmp_path / "code_chat.db")
    session_id = await _conversation(store)
    other = await store.create_session("coding", "Refactor the parser")
    await store.append_many(other, _turn("Fix the tokenizer", "Done."))

    by_text = await store.search("jupi")
    assert by_text == []  # nothing mentions Jupiter yet
    venus = await store.search("venus")
    assert [hit.session_id for hit in venus] == [session_id]
    assert venus[0].message_seq is not None
    assert "" in venus[0].snippet
    title = await store.search("parser")
    assert [hit.session_id for hit in title] == [other]
    assert title[0].message_seq is None
    assert await store.search("venus", mode="coding") == []


def test_search_input_is_never_fts_syntax() -> None:
    assert fts_query('"NEAR(a b)" OR *') == '"NEAR" "a" "b" "OR"*'
    assert fts_query("   ") is None
    assert fts_query("café au lait") == '"café" "au" "lait"*'


async def test_undoable_delete_hides_then_restores_or_purges(tmp_path) -> None:
    store = SessionStore(tmp_path / "code_chat.db")
    session_id = await _conversation(store)

    assert await store.soft_delete(session_id)
    assert await store.get_session(session_id) is None
    assert [row.id for row in await store.sessions()] == []
    assert await store.search("venus") == []
    assert await store.restore(session_id)
    assert await store.get_session(session_id) is not None

    await store.soft_delete(session_id)
    assert await store.purge_deleted(grace_seconds=3600) == []
    assert await store.purge_deleted(grace_seconds=-1) == [session_id]
    assert await store.get_session(session_id, include_deleted=True) is None


async def test_projects_group_conversations_and_survive_deletion(tmp_path) -> None:
    store = SessionStore(tmp_path / "code_chat.db")
    session_id = await _conversation(store)
    project = await store.create_project("Astronomy", "Answer in metric units.")
    await store.update_session(session_id, project_id=project.id)

    listed = await store.projects()
    assert [(row.name, row.session_count) for row in listed] == [("Astronomy", 1)]
    assert [row.id for row in await store.sessions(project_id=project.id)] == [
        session_id
    ]

    assert await store.delete_project(project.id)
    row = await store.get_session(session_id)
    assert row is not None and row.project_id is None


async def test_pinning_does_not_reorder_by_activity(tmp_path) -> None:
    store = SessionStore(tmp_path / "code_chat.db")
    session_id = await _conversation(store)
    before = await store.get_session(session_id)
    await store.update_session(session_id, pinned_at=123.0)
    after = await store.get_session(session_id)
    assert before is not None and after is not None
    assert after.pinned_at == 123.0
    assert after.updated_at == before.updated_at


async def test_export_and_import_keep_every_branch(tmp_path) -> None:
    store = SessionStore(tmp_path / "code_chat.db")
    session_id = await _conversation(store)
    path = await store.path(session_id)
    await store.begin_branch(session_id, path[2].seq)
    await store.append_many(
        session_id,
        [
            ChatMessage(role="user", content="List moons"),
            ChatMessage(
                role="assistant",
                content="",
                tool_calls=[ToolCall(id="c1", name="web_search", arguments="{}")],
            ),
            ChatMessage(
                role="tool", content="results", tool_call_id="c1", name="web_search"
            ),
            ChatMessage(role="assistant", content="Mars has two."),
        ],
    )
    session = await store.get_session(session_id)
    assert session is not None
    entries, leaf = await store.export_tree(session_id)
    document = export_json(session, entries, leaf, {})
    markdown = export_markdown(session, await store.path(session_id), {})
    assert "## You" in markdown and "Used tool `web_search`" in markdown

    parsed = parse_import(document)
    imported = await store.create_session("chat", "Copy")
    await store.import_tree(imported, import_entries(parsed), parsed.active_leaf)

    copy = await store.path(imported)
    assert [entry.message.content for entry in copy][-1] == "Mars has two."
    assert copy[2].branch_count == 2
    copy_entries, _ = await store.export_tree(imported)
    assert len(copy_entries) == len(entries)


def test_import_rejects_documents_out_of_order() -> None:
    with pytest.raises(ConversationImportError):
        parse_import({"format": "something-else"})
    with pytest.raises(ConversationImportError, match="before the message it answers"):
        parse_import(
            {
                "format": "open-friday/1",
                "exported_at": 0,
                "session": {"title": "x"},
                "messages": [{"seq": 1, "parent": 2, "role": "user", "content": "a"}],
            }
        )


async def test_existing_conversations_become_single_branch_trees(tmp_path) -> None:
    path = tmp_path / "code_chat.db"
    store = SessionStore(path)
    session_id = await _conversation(store)
    # Simulate a pre-12 database: no parent links, no leaf.
    with closing(sqlite3.connect(path)) as conn, conn:
        conn.execute("UPDATE messages SET parent_id = NULL")
        conn.execute("UPDATE sessions SET active_leaf_id = NULL")
        conn.execute("UPDATE schema_meta SET value='11' WHERE key='schema_version'")
        conn.execute("DELETE FROM session_migrations WHERE version = 12")
    reopened = SessionStore(path)
    assert [m.content for m in await reopened.messages(session_id)] == [
        "How big is Mars?",
        "About half of Earth.",
        "And Venus?",
        "Almost Earth-sized.",
    ]


@pytest.mark.parametrize(
    ("data", "kind", "media_type"),
    [
        (b"\x89PNG\r\n\x1a\n" + b"0" * 10, "image", "image/png"),
        (b"\xff\xd8\xff\xe0" + b"0" * 10, "image", "image/jpeg"),
        (b"RIFF\x00\x00\x00\x00WEBPVP8 ", "image", "image/webp"),
        (b"%PDF-1.7\n", "pdf", "application/pdf"),
        ("print('héllo')\n".encode(), "text", "text/plain"),
    ],
)
def test_files_are_classified_by_content(
    data: bytes, kind: str, media_type: str
) -> None:
    assert sniff(data) == (kind, media_type)


def test_binary_that_is_not_an_image_or_pdf_is_refused() -> None:
    with pytest.raises(AttachmentError) as refused:
        sniff(b"MZ\x90\x00\x03\x00\x00\x00")
    assert refused.value.code == "attachment_unsupported_type"
