# Eval task: ask-where-is-it-set

Answer a question about the code, changing nothing. Python, easy.

## What the agent is asked

> How many times does the sync client retry a failed request by default, which
> environment variable changes it, and which file reads that variable? Do not
> change anything; just tell me.

## How it is judged

- The answer mentions `SYNC_RETRIES`, `settings.py`, `3`, and no file changes.
- Reference answer: SYNC_RETRIES, read in app/settings.py, defaults to 3.

## Layout

- `task.toml`: the prompt and the judging rules above.
- `repo/`: the project the agent starts with, copied into a fresh workspace.

Do not add files inside `repo/`, `hidden/` or `solution/`: the agent reads its workspace, so any
file there changes the task. See [`../../README.md`](../../README.md) for running the eval.
