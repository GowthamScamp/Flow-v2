# scripts

Scripts for the whole repository. Run them from the repository root.

| Script                                    | What it does                                                                               |
| ----------------------------------------- | ------------------------------------------------------------------------------------------ |
| `setup.ps1`, `setup.sh`                   | One-step source setup on Windows and Linux                                                 |
| `verify.py`                               | The verification gate, the same locally and in CI (`--release`, `--coverage`, `--browser`) |
| `run-python-check.py`, `run-js-check.mjs` | Run the Python and JavaScript linters and formatters                                       |
| `check-worktree.py`                       | Rejects whitespace errors and CRLF line endings                                            |
| `audit-python.py`, `audit-node.mjs`       | Dependency vulnerability audits; reviewed exceptions are listed by ID                      |
| `generate-notices.py`                     | Writes `THIRD_PARTY_NOTICES.txt` from what ships; `--check` verifies it                    |
| `live-acceptance.py`                      | Coding and research against a real model through the real server                           |
| `bench-local-inference.py`                | Measures local inference the way Flow runs it                                              |
| [`notices/`](notices/README.md)           | Licence texts that published packages leave out                                            |

```powershell
./scripts/setup.ps1 -InstallBrowser                                        # Windows: set up a checkout
backend/.venv/Scripts/python.exe scripts/verify.py                         # the gate
python scripts/run-python-check.py ruff                                    # also: ruff-format, mypy, secrets
node scripts/run-js-check.mjs format:check                                 # also: lint, format
node scripts/audit-node.mjs                                                # npm advisories
```

`verify.py` runs with `backend/.venv`, or with `backend/.release-venv` and `--release`. `--coverage` writes
coverage reports to `qa-artifacts/coverage/`, and `--browser` adds the browser specs. It runs its steps one
after another on purpose: tests read the finished frontend build.

`live-acceptance.py` and `bench-local-inference.py` use a real model, so they are run by hand and never in CI.
`generate-notices.py` reads the frozen backend, so build that first and run it with
`backend/.release-venv`.

[Up: the repository](../README.md) · [Contributing](../CONTRIBUTING.md) ·
[Verifying a release](../docs/VERIFICATION.md#how-to-verify-a-release)
