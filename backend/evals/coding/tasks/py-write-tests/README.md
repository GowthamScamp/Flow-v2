# Eval task: py-write-tests

Write tests. Python, medium.

## What the agent is asked

> textstats.py has no tests. Write tests for all three functions in
> tests/test_textstats.py, using pytest. Cover the cases in their docstrings,
> including the tie and the empty text for longest_word. Do not change
> textstats.py. Run the tests to make sure they pass.

## How it is judged

- The hidden tests pass: `python _hidden/judge.py`.
- `textstats.py` must be left as it was.

## Layout

- `task.toml`: the prompt and the judging rules above.
- `repo/`: the project the agent starts with, copied into a fresh workspace.
- `hidden/`: tests the agent never sees, copied in only to judge the result.
- `solution/`: a reference answer; `backend/tests/test_coding_evals.py` checks it passes.

Do not add files inside `repo/`, `hidden/` or `solution/`: the agent reads its workspace, so any
file there changes the task. See [`../../README.md`](../../README.md) for running the eval.
