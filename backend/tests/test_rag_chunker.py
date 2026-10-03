"""Chunking decides what retrieval can find.

A chunk that splits a sentence in half retrieves badly; one that spans three
unrelated sections retrieves the wrong thing confidently. These pin the
boundaries the splitter is supposed to prefer.
"""

from __future__ import annotations

from app.rag.chunker import chunk_text


def test_short_text_is_one_chunk():
    assert chunk_text("A single short note.") == ["A single short note."]


def test_empty_input_produces_nothing():
    assert chunk_text("") == []
    assert chunk_text("   \n\n  ") == []


def test_long_text_is_split():
    text = "word " * 4_000
    chunks = chunk_text(text, size=500, overlap=50)

    assert len(chunks) > 1
    assert all(len(chunk) <= 500 for chunk in chunks)


def test_chunks_overlap_so_a_fact_on_a_boundary_is_not_lost():
    # Without overlap, a sentence spanning a split is in neither chunk as a
    # whole, and the question it answers retrieves nothing.
    text = "\n\n".join(
        f"Paragraph {index} with some filler text." for index in range(40)
    )
    chunks = chunk_text(text, size=300, overlap=80)

    assert len(chunks) > 1
    joined = "".join(chunks)
    assert len(joined) > len(text.strip())


def test_a_split_prefers_a_paragraph_boundary():
    first = "A" * 200
    second = "B" * 200
    chunks = chunk_text(f"{first}\n\n{second}", size=260, overlap=0)

    # The break lands between the paragraphs rather than mid-run.
    assert chunks[0].strip() == first


def test_a_split_prefers_a_heading_over_a_blank_line():
    body = "text " * 40
    document = f"# First\n\n{body}\n\n## Second\n\n{body}"
    chunks = chunk_text(document, size=280, overlap=0)

    assert len(chunks) > 1
    # A heading starts a chunk rather than being stranded at the end of one.
    assert any(chunk.lstrip().startswith("## Second") for chunk in chunks)


def test_a_split_falls_back_to_a_sentence_end():
    document = " ".join(f"Sentence number {index}." for index in range(60))
    chunks = chunk_text(document, size=200, overlap=0)

    assert len(chunks) > 1
    assert chunks[0].rstrip().endswith(".")


def test_text_with_no_boundary_at_all_is_still_split():
    # A minified file or a base64 blob has no paragraph, heading or sentence.
    # Refusing to split would hand the embedder a single enormous chunk.
    chunks = chunk_text("x" * 5_000, size=500, overlap=0)

    assert len(chunks) == 10
    assert all(len(chunk) == 500 for chunk in chunks)


def test_overlap_cannot_stall_the_splitter():
    # An overlap at or above the chunk size would make each step advance zero
    # characters and loop forever.
    chunks = chunk_text("y" * 3_000, size=200, overlap=500)

    assert 0 < len(chunks) < 100


def test_chunks_are_stripped_and_never_empty():
    chunks = chunk_text("first\n\n\n\n\n\nsecond", size=20, overlap=0)

    assert all(chunk == chunk.strip() for chunk in chunks)
    assert all(chunk for chunk in chunks)
