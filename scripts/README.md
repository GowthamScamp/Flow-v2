# scripts

Repository-wide scripts, run from the repository root.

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
