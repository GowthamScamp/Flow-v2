# e2e/fakes

Stand-in services the end-to-end tests start, so they run offline and the same every time.

| File             | What it fakes                          |
| ---------------- | -------------------------------------- |
| `fake_llm.py`    | An Ollama server with scripted replies |
| `fake_search.py` | A SearXNG endpoint with fixed results  |

[Up: e2e](../README.md)
