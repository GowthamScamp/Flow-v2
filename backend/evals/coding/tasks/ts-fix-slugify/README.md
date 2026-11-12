# Eval task: ts-fix-slugify

Fix a bug. Typescript, easy.

## What the agent is asked

> slugify should turn runs of spaces and punctuation into a single hyphen, with no
> hyphen at either end. The tests in test/ fail. Fix src/slugify.ts. Run the tests
> with npm test.

## How it is judged

- The hidden tests pass: `node --test _hidden/*.test.ts`.

## Layout

- `task.toml`: the prompt and the judging rules above.
- `repo/`: the project the agent starts with, copied into a fresh workspace.
- `hidden/`: tests the agent never sees, copied in only to judge the result.
- `solution/`: a reference answer; `backend/tests/test_coding_evals.py` checks it passes.

Do not add files inside `repo/`, `hidden/` or `solution/`: the agent reads its workspace, so any
file there changes the task. See [`../../README.md`](../../README.md) for running the eval.
