# backend/app/tools/research

Tools for reading the web and the user's sources. The research engine calls them directly; Work
and Code get `web_search` and `fetch_page` under the web search setting.

| Module           | Tool or role                                                                   |
| ---------------- | ------------------------------------------------------------------------------ |
| `web_search.py`  | `web_search`: query the selected provider; results are leads, not evidence     |
| `fetch_page.py`  | `fetch_page`: SSRF-safe, streaming page fetch that registers the source        |
| `extract.py`     | URL safety and readable-text extraction from HTML                              |
| `read_source.py` | `read_source`: read further in a long source, or find the passage that answers |
| `save_note.py`   | `save_note`: a factual note grounded in a fetched source                       |
| `scholarly.py`   | `search_papers` and `search_wikipedia`: sources that need no key               |
| `notes.py`       | The run's notes and its registry of fetched sources                            |
| `synthesize.py`  | Provenance-checked synthesis scaffolding                                       |
| `web_time.py`    | The limit on time spent on the web in one reply                                |
| `all.py`         | Builds the research tool sets                                                  |

## Tests

From the repository root:

```powershell
backend/.venv/Scripts/python.exe -m pytest -q backend/tests/test_research_tools.py backend/tests/test_web_search_tool.py
```

[Up: backend/app/tools](../README.md) · [Architecture: research](../../../../docs/ARCHITECTURE.md#research)
