# Eval task: py-feature-csv-output

Add a feature. Python, medium.

## What the agent is asked

> Add CSV output to the report tool. report/cli.py should take a --format option
> that is either text (the default, as today) or csv. CSV output has a header line
> name,total and then one line per row. Put the CSV code in report/render.py as a
> function render_csv(rows), and add a test for it.

## How it is judged

- The hidden tests pass: `python -m pytest -q -x --no-header -p no:cacheprovider _hidden`.

## Layout

- `task.toml`: the prompt and the judging rules above.
- `repo/`: the project the agent starts with, copied into a fresh workspace.
- `hidden/`: tests the agent never sees, copied in only to judge the result.
- `solution/`: a reference answer; `backend/tests/test_coding_evals.py` checks it passes.

Do not add files inside `repo/`, `hidden/` or `solution/`: the agent reads its workspace, so any
file there changes the task. See [`../../README.md`](../../README.md) for running the eval.
