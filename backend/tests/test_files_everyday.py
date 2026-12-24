"""Files people really have: Windows text, saved pages, Word tables, and what
happens to an attachment while another one is removed."""

from __future__ import annotations

import asyncio
import io
import sqlite3
from pathlib import Path

import pytest
from docx import Document

from app.agent.content import TextPart
from app.agent.events import ChatMessage
from app.api_chat import _imported_settings, _segments
from app.attachments import AttachmentService, attachment_wire, sniff
from app.custom_commands import discover_commands
from app.memory.catalog import MARK_END, MARK_START
from app.memory.db import SessionStore
from app.rag.chunker import chunk_text
from app.rag.ingest import IngestError, docx_text, extract_text
from app.research.web import CachedPage, PageCache


async def _service(tmp_path: Path) -> tuple[AttachmentService, SessionStore, str]:
    store = SessionStore(tmp_path / "chat.db")
    session = await store.create_session("chat", "Files")
    return AttachmentService(store, tmp_path / "attachments"), store, session


async def _allowed() -> bool:
    return True


async def _as_sent(service: AttachmentService, reference: str) -> str:
    resolve = service.resolver(vision=True, pdf=None, may_send_screens=_allowed)
    [message] = await resolve(
        [ChatMessage(role="user", content=[TextPart(text=reference)])]
    )
    assert isinstance(message.content, list)
    return "".join(part.text for part in message.content if isinstance(part, TextPart))


@pytest.mark.parametrize("codec", ["utf-16", "utf-8-sig", "utf-8"])
async def test_text_windows_writes_can_be_attached_and_read(tmp_path: Path, codec: str):
    # `dir > list.txt` in Windows PowerShell writes UTF-16.
    service, _, session = await _service(tmp_path)
    data = "Größe, 数, plain".encode(codec)
    assert sniff(data) == ("text", "text/plain")

    row = await service.add(filename="list.txt", data=data, session_id=session)

    assert await service.text_of(row) == "Größe, 数, plain"
    assert attachment_wire(row)["preview"] == "Größe, 数, plain"
    assert "\ufeffGr" not in await _as_sent(service, f"attachment:{row.id}\nlist.txt")


async def test_removing_one_attachment_leaves_one_being_added(tmp_path: Path):
    service, store, session = await _service(tmp_path)
    write = service._write
    added = store.add_attachment

    async def purge_first(row):
        # Another chip's x is pressed: the bytes are stored, the row is not.
        await service.purge_unreferenced()
        await added(row)

    store.add_attachment = purge_first
    row = await service.add(filename="a.txt", data=b"kept text", session_id=session)
    assert await service.read(row) == b"kept text"

    # One nothing refers to still goes, at once.
    write(service._blob("ab" * 32), b"orphan")
    assert await service.purge_unreferenced() == 1
    assert await service.read(row) == b"kept text"


async def test_a_missing_file_is_said_not_raised(tmp_path: Path):
    service, _, session = await _service(tmp_path)
    row = await service.add(filename="a.txt", data=b"text", session_id=session)
    service._blob(row.sha256).unlink()

    said = await _as_sent(service, f"attachment:{row.id}\na.txt")

    assert said == "[Attached file: a.txt is no longer on this computer.]"
    assert await service.text_of(row) == ""


async def test_a_file_with_code_samples_stays_one_block(tmp_path: Path):
    service, _, session = await _service(tmp_path)
    data = b"````md\n```py\nx\n```\n````"
    row = await service.add(filename="a.md", data=data, session_id=session)
    said = await _as_sent(service, f"attachment:{row.id}\na.md")
    assert said.splitlines()[1] == "`````" == said.splitlines()[-1]


async def test_the_library_reads_windows_text_and_the_words_of_a_saved_page():
    text = await extract_text("Umsatz 2025: 5 €".encode("utf-16"), filename="a.csv")
    assert text == "Umsatz 2025: 5 €"

    page = (
        "<html><head><title>T</title><script>var secret=1</script></head><body>"
        "<article><h1>Bees</h1><p>" + "Bees dance to tell others where food is. " * 12
    ) + "</p></article></body></html>"
    text = await extract_text(page.encode(), filename="bees.htm")
    assert "Bees dance to tell" in text
    assert "<p>" not in text and "secret" not in text

    with pytest.raises(IngestError, match="does not look like text"):
        await extract_text(b"MZ\x90\x00\x03\x00" * 50, filename="a.txt")


def test_a_word_table_stays_where_the_document_puts_it():
    document = Document()
    document.add_heading("Prices", level=1)
    table = document.add_table(rows=2, cols=2)
    table.cell(0, 0).merge(table.cell(0, 1)).text = "Year 2026"
    table.cell(1, 0).text, table.cell(1, 1).text = "Bread", "3 €"
    document.add_heading("Staff", level=1)
    out = io.BytesIO()
    document.save(out)

    assert docx_text(out.getvalue()).split("\n\n") == [
        "# Prices",
        "Year 2026",
        "Bread | 3 €",
        "# Staff",
    ]


def test_chinese_text_is_cut_between_sentences():
    sentence = "这是一个用来测试分段的句子因为它有足够的长度。"
    chunks = chunk_text(sentence * 40, size=200, overlap=0)
    assert len(chunks) > 1 and all(chunk.endswith("。") for chunk in chunks)


def test_a_command_file_saved_by_notepad_keeps_its_description(tmp_path: Path):
    folder = tmp_path / ".codechat" / "commands"
    folder.mkdir(parents=True)
    (folder / "ship.md").write_text(
        "---\ndescription: Prepare a release\n---\nRelease it.", encoding="utf-8-sig"
    )
    [command] = discover_commands(tmp_path)
    assert (command.description, command.body) == ("Prepare a release", "Release it.")


def test_a_match_across_a_line_break_is_highlighted():
    marked = f"the {MARK_START}rotating\nblack hole{MARK_END} is"
    assert _segments(marked) == [
        {"text": "the ", "match": False},
        {"text": "rotating\nblack hole", "match": True},
        {"text": " is", "match": False},
    ]


def test_an_imported_task_does_not_ask_for_another_computers_model():
    kept = _imported_settings({"model": "qwen3.5:9b", "system_prompt": "Be brief."})
    assert kept == {"system_prompt": "Be brief."}
    assert _imported_settings({"model": 5, "nonsense": True}) is None
    assert _imported_settings(None) is None


def test_a_damaged_page_cache_starts_again(tmp_path: Path):
    # It opened at start-up, so a damaged file kept the app from starting.
    path = tmp_path / "research" / "page_cache.db"
    path.parent.mkdir()
    path.write_bytes(b"this is not a database" * 200)

    cache = PageCache(path)
    asyncio.run(cache.put(CachedPage("https://a.org/", "https://a.org/", "t", "body")))

    page = asyncio.run(cache.get("https://a.org/"))
    assert page is not None and page.body == "body"
    with sqlite3.connect(path) as conn:
        assert conn.execute("SELECT count(*) FROM pages").fetchone() == (1,)
    conn.close()
