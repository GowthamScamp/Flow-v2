# backend/app/tools/chat

Chat's retrieval tools, registered only when there is something to retrieve.

| Module                | What it does                                                  |
| --------------------- | ------------------------------------------------------------- |
| `search_documents.py` | `search_documents`: passages from the user's document library |
| `recall_memory.py`    | `recall_memory`: what was said in earlier turns               |
| `all.py`              | Builds the chat tool set                                      |

Web search in Chat uses `web_search` and `fetch_page` from `../research/`, under the web search
setting (Off, Ask or Auto).
