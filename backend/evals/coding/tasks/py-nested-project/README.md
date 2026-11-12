# Eval task: py-nested-project

Fix a bug. Python, easy.

## What the agent is asked

> Invoices over 1000 are being charged the wrong tax. In the billing service, an
> amount over 1000 should be taxed at 20%, and anything else at 10%. Fix it.

## How it is judged

- The hidden tests pass: `python -m pytest -q -x --no-header -p no:cacheprovider _hidden`.

## Layout

- `task.toml`: the prompt and the judging rules above.
- `repo/`: the project the agent starts with, copied into a fresh workspace.
- `hidden/`: tests the agent never sees, copied in only to judge the result.
- `solution/`: a reference answer; `backend/tests/test_coding_evals.py` checks it passes.

Do not add files inside `repo/`, `hidden/` or `solution/`: the agent reads its workspace, so any
file there changes the task. See [`../../README.md`](../../README.md) for running the eval.
