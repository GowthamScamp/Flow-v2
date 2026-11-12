# Eval task: py-fix-awkward-whitespace

Fix a bug. Python, medium.

## What the agent is asked

> A SKU whose stock is exactly at the reorder level should count as needing a
> reorder, and it does not. The tests show it. Fix it in inventory.py.

## How it is judged

- The hidden tests pass: `python -m pytest -q -x --no-header -p no:cacheprovider _hidden`.
- `inventory.py` has CRLF line endings and trailing spaces, which an edit must cope with.

## Layout

- `task.toml`: the prompt and the judging rules above.
- `repo/`: the project the agent starts with, copied into a fresh workspace.
- `hidden/`: tests the agent never sees, copied in only to judge the result.
- `solution/`: a reference answer; `backend/tests/test_coding_evals.py` checks it passes.

Do not add files inside `repo/`, `hidden/` or `solution/`: the agent reads its workspace, so any
file there changes the task. See [`../../README.md`](../../README.md) for running the eval.
