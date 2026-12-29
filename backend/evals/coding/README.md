# backend/evals/coding

The coding agent's evaluation: small repositories, each with a task, judged by hidden tests the
agent never sees. It runs on a real local model through Flow's own Ollama runtime on port 11436,
with a temporary data folder, and never on an Ollama already running on 11434.

| Path         | What it is                                                                                    |
| ------------ | --------------------------------------------------------------------------------------------- |
| `run.py`     | Runs the tasks and records every run to a JSONL file                                          |
| `report.py`  | Turns a results file into the tables a report needs                                           |
| `metrics.py` | Turns runs into the metrics: success, false finishes, steps, tokens, safety                   |
| `tasks.py`   | Loads a task, lays it out in a workspace, and judges the result                               |
| `tasks/`     | One folder per task: `task.toml`, the starting `repo/`, the `hidden/` tests and a `solution/` |

```powershell
cd backend
.venv/Scripts/python.exe -m evals.coding.run --out results.jsonl --configs harness --repeats 2
.venv/Scripts/python.exe -m evals.coding.report results.jsonl
```

`--tasks name,name` picks tasks; `--configs` compares harness settings. `harness` is what ships
and `bare` has every safeguard off. Each other configuration changes one switch from `harness`
(`SINGLE_SWITCHES` in `run.py`): `no-verify`, `with-map`, `no-revisits`, `single-edit`,
`no-repeat-guard`, `no-recovery`, `no-edit-matching`, `no-stuck` and `no-compaction`.
`backend/tests/test_coding_evals.py` checks that every task can be solved and that each
configuration changes one switch. Do not add files to `tasks/`: the agent reads what is there.

[Up: backend/evals](../README.md) · [Evaluation reports](../../../docs/evals/README.md)
