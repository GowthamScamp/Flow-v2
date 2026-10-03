"""The library's size limit is stated in three places; pin them together.

The renderer refuses a file before uploading it, the request schema bounds the
base64 field, and the HTTP middleware bounds the whole body. They drifted once:
the panel said 20 MB while the middleware refused anything past about 6 MB,
because the body limit was the app-wide 8 MiB and nobody had done the base64
arithmetic. Each side's own tests passed.

This reads the TypeScript file directly rather than trusting a comment.
"""

from __future__ import annotations

import math
import re
from pathlib import Path

from app.api.schemas import DocumentCreate, DocumentReindex
from app.http_security import MAX_MUTATION_BODY
from app.rag.ingest import MAX_DOCUMENT_BYTES
from app.rag.limits import LIBRARY_UPLOAD_BODY, MAX_DOCUMENT_BASE64_CHARS

_LIBRARY_PANEL = (
    Path(__file__).resolve().parents[2]
    / "frontend"
    / "src"
    / "components"
    / "LibraryPanel.tsx"
)


def _frontend_limit() -> int:
    source = _LIBRARY_PANEL.read_text(encoding="utf-8")
    match = re.search(r"const MAX_UPLOAD_BYTES = (\d+) \* (\d+) \* (\d+);", source)
    assert match, "MAX_UPLOAD_BYTES not found in LibraryPanel.tsx"
    return math.prod(int(part) for part in match.groups())


def test_the_panel_and_the_backend_agree_on_the_largest_document():
    assert _frontend_limit() == MAX_DOCUMENT_BYTES


def test_the_base64_field_admits_exactly_the_largest_document():
    assert MAX_DOCUMENT_BASE64_CHARS == 4 * math.ceil(MAX_DOCUMENT_BYTES / 3)
    for model in (DocumentCreate, DocumentReindex):
        field = model.model_fields["content_base64"]
        limits = [
            item.max_length for item in field.metadata if hasattr(item, "max_length")
        ]
        assert limits == [MAX_DOCUMENT_BASE64_CHARS], model.__name__


def test_the_body_limit_leaves_room_for_the_largest_document():
    # The JSON framing around the base64 payload is small but not zero.
    assert LIBRARY_UPLOAD_BODY > MAX_DOCUMENT_BASE64_CHARS
    assert LIBRARY_UPLOAD_BODY - MAX_DOCUMENT_BASE64_CHARS <= 64 * 1024
    assert LIBRARY_UPLOAD_BODY > MAX_MUTATION_BODY
