# Eval task: py-rename-across-files

Rename across files. Python, medium.

## What the agent is asked

> Rename the function calc_total to compute_total everywhere in this repository:
> the definition, every use, the tests and the README. Do not leave the old name
> behind or add an alias. Then run the tests.

## How it is judged

- The hidden tests pass: `python -m pytest -q -x --no-header -p no:cacheprovider _hidden`.

## Layout

- `task.toml`: the prompt and the judging rules above.
- `repo/`: the project the agent starts with, copied into a fresh workspace.
- `hidden/`: tests the agent never sees, copied in only to judge the result.
- `solution/`: a reference answer; `backend/tests/test_coding_evals.py` checks it passes.

Do not add files inside `repo/`, `hidden/` or `solution/`: the agent reads its workspace, so any
file there changes the task. See [`../../README.md`](../../README.md) for running the eval.
