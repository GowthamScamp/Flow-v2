# Eval task: py-large-ask-card-charges

Answer a question about the code, changing nothing. Python, medium.

## What the agent is asked

> How many times do we try a declined card charge before giving up, and which file
> sets that? Do not change anything; just tell me.

## How it is judged

- The answer mentions `card_gateway.py`, `7`, and no file changes.
- The workspace is padded with 200 extra modules, so the agent has to search rather than read everything.
- Reference answer: 7 attempts, set by CARD_CHARGE_ATTEMPTS in shop/payments/card_gateway.py.

## Layout

- `task.toml`: the prompt and the judging rules above.
- `repo/`: the project the agent starts with, copied into a fresh workspace.

Do not add files inside `repo/`, `hidden/` or `solution/`: the agent reads its workspace, so any
file there changes the task. See [`../../README.md`](../../README.md) for running the eval.
