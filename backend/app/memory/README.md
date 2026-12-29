# backend/app/memory

What Flow remembers. Conversations, their branches and projects live in SQLite; long-term
semantic memory lives in Qdrant, embedded by default, with FastEmbed computing embeddings
locally.

| Module                | What it does                                                                  |
| --------------------- | ----------------------------------------------------------------------------- |
| `db.py`               | Sessions and their messages: the durable record of every conversation         |
| `tree.py`             | Conversation branches: every message has a parent, the session an active leaf |
| `catalog.py`          | Full-text search, projects and attachments                                    |
| `recovery.py`         | A run cut off by a crash, turned back into messages at the next start         |
| `vector.py`           | Semantic memory on Qdrant                                                     |
| `research_adapter.py` | Turns a research run's working notes into durable provenance records          |

## Tests

From the repository root:

```powershell
backend/.venv/Scripts/python.exe -m pytest -q backend/tests/test_memory.py backend/tests/test_chat_mode_store.py
```

More tests: `test_cut_off_runs.py`, `test_vector_local_backend.py` in `backend/tests/`.

[Up: backend/app](../README.md) · [Architecture: persistence](../../../docs/ARCHITECTURE.md#persistence) · [Memory and Qdrant](../../../docs/DEVELOPMENT.md#memory-and-qdrant)
