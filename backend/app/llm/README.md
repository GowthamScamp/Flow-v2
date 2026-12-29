# backend/app/llm

How Flow talks to models. There are two providers (ADR-035): Ollama on this computer, and
OpenRouter with one API key. Everything above this package sees one provider-neutral interface
(`base.py`).

| Module                                      | What it does                                                                      |
| ------------------------------------------- | --------------------------------------------------------------------------------- |
| `base.py`                                   | The model-agnostic interface every adapter implements                             |
| `factory.py`                                | Builds a real adapter from a saved provider profile                               |
| `ollama_client.py`                          | The Ollama adapter: model discovery and streaming chat                            |
| `ollama_runtime.py`                         | Keeps the local model ready: starts Ollama, loads and unloads the model (ADR-036) |
| `openrouter_client.py`                      | The OpenRouter adapter                                                            |
| `openai_compatible_client.py`               | Chat Completions over the OpenAI wire protocol, which OpenRouter speaks           |
| `locality.py`                               | Whether a model runs on this device: the one answer for what may be sent to it    |
| `provider_service.py`                       | Model discovery and health checks for the settings API                            |
| `registry.py`                               | The adapter registry and the built-in profile presets                             |
| `model_controls.py`, `controls.py`          | Model defaults, limits and reasoning controls, applied before any request         |
| `model_metadata.py`                         | Reads a provider's model capability metadata conservatively                       |
| `reasoning.py`                              | Separates inline chain of thought from the visible answer                         |
| `retry.py`                                  | Bounded retries before any output, honouring server hints                         |
| `sse.py`, `http_utils.py`, `http_limits.py` | Streaming and HTTP helpers with size limits                                       |
| `errors.py`                                 | Stable provider error types                                                       |
| `select.py`                                 | Provider selection for headless development                                       |
| `mock_client.py`, `scenarios.py`            | A scripted model for tests and demos; no key needed                               |
| `recordings.py`                             | Redacted recordings of real streams, replayed offline in tests                    |

## Tests

From the repository root:

```powershell
backend/.venv/Scripts/python.exe -m pytest -q backend/tests/test_ollama_client.py backend/tests/test_ollama_runtime.py
```

More tests: `test_openrouter_client.py`, `test_openai_compatible_client.py` in `backend/tests/`.

[Up: backend/app](../README.md) · [Architecture: provider runtime](../../../docs/ARCHITECTURE.md#provider-runtime)
