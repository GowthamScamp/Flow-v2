# Backend

The Python half of Flow: a FastAPI server that runs the agent for Work and Code (research runs inside
Work), keeps conversations in SQLite, and talks to the model (Ollama on this computer, or OpenRouter). It
listens on this computer only, and also serves the built frontend. The installed app starts it as a frozen
program, `flow-server.exe`, made with PyInstaller.

| Path                                  | What it is                                                                       |
| ------------------------------------- | -------------------------------------------------------------------------------- |
| [`app/`](app/README.md)               | The application                                                                  |
| [`tests/`](tests/README.md)           | The pytest suite                                                                 |
| [`evals/`](evals/README.md)           | Coding, Work and research evaluations on real models                             |
| [`live_tests/`](live_tests/README.md) | Opt-in tests against real services                                               |
| [`scripts/`](scripts/README.md)       | Maintenance: the secret scan, fixture recording, the tokenizer                   |
| `run_server.py`                       | The PyInstaller entry point                                                      |
| `flow-server.spec`                    | The PyInstaller spec: hidden imports, data files, what stays out                 |
| `pyproject.toml`                      | Package metadata and tool settings (pytest, strict mypy, Ruff)                   |
| `requirements.lock`                   | Pinned runtime dependencies                                                      |
| `requirements-dev.lock`               | The above, and pinned packages for tests and the release build (PyInstaller too) |
| `requirements-ubuntu.txt`             | The above, and the keyring packages for Linux                                    |

## Working on it

Set up once with `scripts/setup.ps1` (Windows) or `scripts/setup.sh` (Linux) from the repository
root; they create `backend/.venv`. Then, from the repository root:

```powershell
npm --prefix desktop start                                              # run the app from source
backend/.venv/Scripts/python.exe -m pytest backend/tests -q             # tests
backend/.venv/Scripts/python.exe -m mypy --config-file backend/pyproject.toml backend/app
backend/.venv/Scripts/python.exe -m ruff check backend scripts
backend/.venv/Scripts/python.exe scripts/verify.py                      # the whole gate
npm --prefix desktop run build:backend                                  # freeze flow-server.exe
```

On Linux use `backend/.venv/bin/python`. Running the server without the window, and its environment
variables, are in [docs/DEVELOPMENT.md](../docs/DEVELOPMENT.md#run-the-backend-alone).

## Rules

- After a change to a request or response schema, run `npm --prefix frontend run generate:api` and commit
  what it writes. The gate fails if the generated types are out of date.
- Pin a dependency exactly in the lock, then rebuild the backend and the third-party notices
  ([how](../docs/DEVELOPMENT.md#packaging-signing-and-updates)). The release build freezes from
  `backend/.release-venv`, which `npm --prefix desktop run prepare:backend` makes from the locks.
- Slow disk or CPU work does not run on the event loop: one blocked call freezes every open task.

[Up: the repository](../README.md) · [Architecture](../docs/ARCHITECTURE.md)
