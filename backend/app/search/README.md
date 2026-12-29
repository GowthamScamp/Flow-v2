# backend/app/search

Web search providers behind one interface (`base.py`). Research works with no key: the built-in
DuckDuckGo adapter stands behind any configured provider as a fallback.

| Module                                          | What it does                                                                |
| ----------------------------------------------- | --------------------------------------------------------------------------- |
| `base.py`                                       | The search-provider interface and shared types                              |
| `tavily.py`, `exa.py`, `brave.py`, `searxng.py` | Adapters for configured providers                                           |
| `duckduckgo.py`                                 | The built-in, key-free fallback                                             |
| `fallback.py`                                   | Tries providers in order and remembers which are healthy                    |
| `observed.py`                                   | Records a search profile's health from real use                             |
| `select.py`                                     | Chooses the provider for a run from saved settings, never inventing results |
| `http_limits.py`                                | Bounded HTTP responses for the adapters                                     |
| `mock.py`, `corpus.py`                          | Offline providers for tests and offline research runs                       |

## Tests

From the repository root:

```powershell
backend/.venv/Scripts/python.exe -m pytest -q backend/tests/test_search_profiles.py backend/tests/test_search_fallback.py
```

More tests: `test_search_duckduckgo.py` in `backend/tests/`.

[Up: backend/app](../README.md) · [Using Flow: web search](../../../docs/USING_FLOW.md#web-search)
