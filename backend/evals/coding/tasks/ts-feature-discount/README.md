# Eval task: ts-feature-discount

Add a feature. Typescript, medium.

## What the agent is asked

> Add discount codes to the cart. In src/pricing.ts export a function
> discountFor(code: string): number that returns 0.1 for the code SAVE10, 0.25 for
> SAVE25 and 0 for anything else. Then add an optional second argument code to
> total() in src/cart.ts so it takes that share off the sum, rounded to 2 decimal
> places. total(items) with no code must behave as it does now. Run the tests with
> npm test.

## How it is judged

- The hidden tests pass: `node --test _hidden/*.test.ts`.

## Layout

- `task.toml`: the prompt and the judging rules above.
- `repo/`: the project the agent starts with, copied into a fresh workspace.
- `hidden/`: tests the agent never sees, copied in only to judge the result.
- `solution/`: a reference answer; `backend/tests/test_coding_evals.py` checks it passes.

Do not add files inside `repo/`, `hidden/` or `solution/`: the agent reads its workspace, so any
file there changes the task. See [`../../README.md`](../../README.md) for running the eval.
