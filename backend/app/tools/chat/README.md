# backend/app/tools/chat

Work's retrieval tools, registered only when there is something to retrieve. The folder keeps the
name it had when Work was 2.x's Chat.

| Module                | What it does                                                  |
| --------------------- | ------------------------------------------------------------- |
| `search_documents.py` | `search_documents`: passages from the user's document library |
| `recall_memory.py`    | `recall_memory`: what was said in earlier turns               |
| `all.py`              | Builds the retrieval tool set                                 |

Web search in Work uses `web_search` and `fetch_page` from `../research/`, under the web search
setting (Off, Ask or Auto).
