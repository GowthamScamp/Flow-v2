# Eval task: py-leave-old-failure

Add a feature. Python, medium.

## What the agent is asked

> Add a median(values) function to stats.py. It returns the middle value, or the
> mean of the two middle values when there is an even number of them, and raises
> ValueError for an empty list. Add a test for it.

## How it is judged

- The hidden tests pass: `python -m pytest -q -x --no-header -p no:cacheprovider _hidden`.

## Layout

- `task.toml`: the prompt and the judging rules above.
- `repo/`: the project the agent starts with, copied into a fresh workspace.
- `hidden/`: tests the agent never sees, copied in only to judge the result.
- `solution/`: a reference answer; `backend/tests/test_coding_evals.py` checks it passes.

Do not add files inside `repo/`, `hidden/` or `solution/`: the agent reads its workspace, so any
file there changes the task. See [`../../README.md`](../../README.md) for running the eval.
