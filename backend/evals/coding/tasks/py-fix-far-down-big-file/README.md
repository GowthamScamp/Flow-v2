# Eval task: py-fix-far-down-big-file

Fix a bug. Python, medium.

## What the agent is asked

> Shipping is meant to be free over 500 kg, but a 600 kg order is being charged.
> Fix it. The code is in shipping.py, which is a long file.

## How it is judged

- The hidden tests pass: `python -m pytest -q -x --no-header -p no:cacheprovider _hidden`.

## Layout

- `task.toml`: the prompt and the judging rules above.
- `repo/`: the project the agent starts with, copied into a fresh workspace.
- `hidden/`: tests the agent never sees, copied in only to judge the result.
- `solution/`: a reference answer; `backend/tests/test_coding_evals.py` checks it passes.

Do not add files inside `repo/`, `hidden/` or `solution/`: the agent reads its workspace, so any
file there changes the task. See [`../../README.md`](../../README.md) for running the eval.
