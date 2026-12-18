# Backend

The Python half of Flow: a FastAPI server that runs the agent loop for Work and Code (Research
runs inside Work),
keeps conversations in SQLite, and talks to the model (Ollama on this computer, or OpenRouter).
The desktop app starts it as a frozen binary, `flow-server.exe`, built with PyInstaller.

| Path                                  | What it is                                                                 |
| ------------------------------------- | -------------------------------------------------------------------------- |
| [`app/`](app/README.md)               | The application                                                            |
| [`tests/`](tests/README.md)           | The pytest suite                                                           |
| [`evals/`](evals/README.md)           | Coding, Work and research evaluations on real models                       |
| [`live_tests/`](live_tests/README.md) | Opt-in tests against real services                                         |
| [`scripts/`](scripts/README.md)       | Maintenance: the secret scan, fixture recording, the tokenizer             |
| `run_server.py`                       | The PyInstaller entry point                                                |
| `flow-server.spec`                    | The PyInstaller spec: hidden imports, data files, what stays out           |
| `pyproject.toml`                      | Package metadata and tool settings (pytest, strict mypy, Ruff)             |
| `requirements.lock`                   | Pinned runtime dependencies                                                |
| `requirements-dev.lock`               | Pinned dependencies for tests and the release build (includes PyInstaller) |
| `requirements-ubuntu.txt`             | The Linux lock                                                             |

## Working on it

Set up once with `scripts/setup.ps1` (Windows) or `scripts/setup.sh` (Linux) from the repository
root; they create `backend/.venv`. Then, from the repository root:

```powershell
backend/.venv/Scripts/python.exe -m pytest backend/tests -q            # tests
backend/.venv/Scripts/python.exe -m mypy --config-file backend/pyproject.toml backend/app
backend/.venv/Scripts/python.exe -m ruff check backend scripts
backend/.venv/Scripts/python.exe scripts/verify.py                      # the whole gate
npm --prefix desktop start                                             # run the app from source
npm --prefix desktop run build:backend                                 # freeze flow-server.exe
```

On Linux use `backend/.venv/bin/python`. The release build freezes from `backend/.release-venv`,
built from the locks by `npm --prefix desktop run prepare:backend`.
