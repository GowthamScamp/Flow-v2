# backend/scripts

Maintenance scripts for the backend.

| Script                       | What it does                                                              |
| ---------------------------- | ------------------------------------------------------------------------- |
| `check-secrets.py`           | Fails the gate when tracked source holds a credential-shaped string       |
| `record-adapter-fixtures.py` | Captures deterministic OpenRouter adapter fixtures from synthetic streams |
| `record-ollama-fixtures.py`  | Captures bounded live Ollama streams with public prompts                  |
| `vendor-tokenizer.py`        | Refreshes the reviewed o200k tokenizer asset; the app never downloads it  |

Run them from the repository root, for example
`backend/.venv/Scripts/python.exe backend/scripts/check-secrets.py`. How to record fixtures is in
[`../tests/fixtures/llm/`](../tests/fixtures/llm/README.md).

[Up: backend](../README.md)
