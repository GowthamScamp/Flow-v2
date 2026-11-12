# backend/app/rag

The chat document library: files the user adds, chunked and indexed so Chat can cite them.

| Module       | What it does                                                      |
| ------------ | ----------------------------------------------------------------- |
| `ingest.py`  | Turns an uploaded file (text, PDF, DOCX and more) into text       |
| `chunker.py` | Splits text into overlapping chunks a retriever can work with     |
| `service.py` | The library: ingest a file, index it, retrieve from it, delete it |
| `limits.py`  | How large a document may be, in every unit a layer measures       |

Chat reaches it through the `search_documents` tool in `../tools/chat/`.
