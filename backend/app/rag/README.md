# backend/app/rag

The document library: files the user adds, chunked and indexed so Work can cite them.

| Module       | What it does                                                      |
| ------------ | ----------------------------------------------------------------- |
| `ingest.py`  | Turns an uploaded file (text, PDF, DOCX and more) into text       |
| `chunker.py` | Splits text into overlapping chunks a retriever can work with     |
| `service.py` | The library: ingest a file, index it, retrieve from it, delete it |
| `limits.py`  | How large a document may be, in every unit a layer measures       |

Work reaches it through the `search_documents` tool in `../tools/chat/`.

## Tests

From the repository root:

```powershell
backend/.venv/Scripts/python.exe -m pytest -q backend/tests/test_rag_chunker.py backend/tests/test_rag_ingest.py
```

More tests: `test_rag_service.py` in `backend/tests/`.

[Up: backend/app](../README.md) · [Architecture: document library](../../../docs/ARCHITECTURE.md#document-library)
