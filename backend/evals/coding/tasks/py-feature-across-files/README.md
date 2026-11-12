# Eval task: py-feature-across-files

Add a feature. Python, medium.

## What the agent is asked

> Add a low stock report. Store.low_stock(threshold) in inventory/store.py returns
> the names of items with fewer than threshold in stock, sorted by name.
> low_stock_lines(store, threshold) in inventory/report.py returns one line per such
> item, as "name: count". Then add a "low" command to inventory/cli.py: main(["low",
> "5"]) prints those lines for a threshold of 5.

## How it is judged

- The hidden tests pass: `python -m pytest -q -x --no-header -p no:cacheprovider _hidden`.

## Layout

- `task.toml`: the prompt and the judging rules above.
- `repo/`: the project the agent starts with, copied into a fresh workspace.
- `hidden/`: tests the agent never sees, copied in only to judge the result.
- `solution/`: a reference answer; `backend/tests/test_coding_evals.py` checks it passes.

Do not add files inside `repo/`, `hidden/` or `solution/`: the agent reads its workspace, so any
file there changes the task. See [`../../README.md`](../../README.md) for running the eval.
