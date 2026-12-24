"""Split a document into overlapping chunks a retriever can work with.

Chunking is the decision that determines what retrieval can find. Two failures
matter and pull in opposite directions:

* A chunk that ends mid-sentence answers nothing well — the fact is split
  across two embeddings, and neither is close to the question.
* A chunk that spans several unrelated sections retrieves confidently and
  wrongly, because its embedding is an average of things that have nothing to
  do with each other.

So the splitter aims for a target size and then *backs up* to the nearest real
boundary: a heading first, then a paragraph break, then a sentence end. Only
when a window contains none of those — a minified bundle, a base64 blob — does
it cut at the raw character limit, because handing the embedder one enormous
chunk is worse than an ugly split.

Character counts, not tokens. A tokenizer would be more accurate and would mean
loading the model here purely to measure; for English prose the ratio is stable
enough that the target size can simply be set conservatively.
"""

from __future__ import annotations

import re

DEFAULT_CHUNK_SIZE = 1_200
DEFAULT_OVERLAP = 150

#: Boundaries in the order we would rather split on.
_HEADING = re.compile(r"\n(?=#{1,6}\s)")
_PARAGRAPH = re.compile(r"\n\s*\n")
#: English full stops before a space, and the full stops of Chinese, Japanese
#: and the Indian scripts.
_SENTENCE = re.compile(r"(?<=[.!?\u0964])\s|(?<=[\u3002\uff01\uff1f])")

#: Never back up past this fraction of the window, or a boundary near the start
#: produces a sliver of a chunk and the real content is pushed into the next one.
_MIN_FILL = 0.5


def _last_boundary(window: str, pattern: re.Pattern[str]) -> int | None:
    """The end offset of the last match in ``window``, if it is far enough in."""

    best: int | None = None
    for match in pattern.finditer(window):
        if match.end() >= len(window) * _MIN_FILL:
            best = match.end()
    return best


def chunk_text(
    text: str,
    *,
    size: int = DEFAULT_CHUNK_SIZE,
    overlap: int = DEFAULT_OVERLAP,
) -> list[str]:
    """Split ``text`` into chunks of at most ``size`` characters."""

    cleaned = text.strip()
    if not cleaned:
        return []
    size = max(1, int(size))
    # Overlap is capped at half the window, not at `size - 1`. Stopping the
    # infinite loop is not enough: an overlap of 199 in a 200-character window
    # advances one character per step, so a 3,000-character document becomes
    # ~2,800 near-identical chunks — every one of them embedded and stored.
    # Half the window guarantees each step advances at least size/2.
    overlap = max(0, min(int(overlap), size // 2))
    if len(cleaned) <= size:
        return [cleaned]

    chunks: list[str] = []
    start = 0
    while start < len(cleaned):
        window = cleaned[start : start + size]
        if start + size >= len(cleaned):
            end = len(cleaned)
        else:
            cut = (
                _last_boundary(window, _HEADING)
                or _last_boundary(window, _PARAGRAPH)
                or _last_boundary(window, _SENTENCE)
                or len(window)
            )
            end = start + cut
        chunk = cleaned[start:end].strip()
        if chunk:
            chunks.append(chunk)
        if end >= len(cleaned):
            break
        # Step forward by at least one character even in the pathological case
        # where the boundary landed exactly at the overlap distance.
        start = max(end - overlap, start + 1)
    return chunks


__all__ = ["DEFAULT_CHUNK_SIZE", "DEFAULT_OVERLAP", "chunk_text"]
