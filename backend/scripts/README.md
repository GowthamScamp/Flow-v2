# backend/scripts

| Script                       | What it does                                                              |
| ---------------------------- | ------------------------------------------------------------------------- |
| `check-secrets.py`           | Fails the gate when tracked source holds a credential-shaped string       |
| `record-adapter-fixtures.py` | Captures deterministic OpenRouter adapter fixtures from synthetic streams |
| `record-ollama-fixtures.py`  | Captures bounded live Ollama streams with public prompts                  |
| `vendor-tokenizer.py`        | Refreshes the reviewed o200k tokenizer asset; the app never downloads it  |
