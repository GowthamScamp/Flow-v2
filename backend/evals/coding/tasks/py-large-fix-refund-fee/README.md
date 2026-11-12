# Eval task: py-large-fix-refund-fee

Fix a bug. Python, medium.

## What the agent is asked

> A test about refunds fails. Find out why and fix the code, not the test.

## How it is judged

- The hidden tests pass: `python -m pytest -q -x --no-header -p no:cacheprovider _hidden`.
- The workspace is padded with 200 extra modules, so the agent has to search rather than read everything.

## Layout

- `task.toml`: the prompt and the judging rules above.
- `repo/`: the project the agent starts with, copied into a fresh workspace.
- `hidden/`: tests the agent never sees, copied in only to judge the result.
- `solution/`: a reference answer; `backend/tests/test_coding_evals.py` checks it passes.

Do not add files inside `repo/`, `hidden/` or `solution/`: the agent reads its workspace, so any
file there changes the task. See [`../../README.md`](../../README.md) for running the eval.
