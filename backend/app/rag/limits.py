"""How large a library document may be, in every unit a layer measures.

Kept free of imports so the request schema and the HTTP middleware can share
one number without pulling in the PDF extractor. Three layers bound an upload:
the renderer refuses the file, the schema bounds the base64 field, and the
middleware bounds the whole body. The last two are derived here from the first
so they cannot drift again -- they did once, and the app-wide 8 MiB body limit
silently refused every document past about 6 MB.
"""

from __future__ import annotations

import math

#: The largest file the library accepts. `LibraryPanel.tsx` states the same
#: number; `tests/test_library_limit_contract.py` holds them together.
MAX_DOCUMENT_BYTES = 20 * 1024 * 1024

#: Base64 writes every 3 bytes as 4 characters, padding the last group.
MAX_DOCUMENT_BASE64_CHARS = 4 * math.ceil(MAX_DOCUMENT_BYTES / 3)

#: The request body for an upload or reindex: the payload plus the JSON around
#: it (filename, media type, keys and quotes), which is far below 64 KiB.
LIBRARY_UPLOAD_BODY = MAX_DOCUMENT_BASE64_CHARS + 64 * 1024

__all__ = ["LIBRARY_UPLOAD_BODY", "MAX_DOCUMENT_BASE64_CHARS", "MAX_DOCUMENT_BYTES"]
