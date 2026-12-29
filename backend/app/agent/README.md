# backend/app/agent

The conversation's agent, which Work and Code both run. `loop.py` keeps a conversation's history,
tools, context and accounting, and runs each turn on the harness core
([`../harness/`](../harness/README.md)); the profiles in [`profiles/`](profiles/README.md) give
each mode its prompt and tools, and `factory.py` builds a loop from them. `coding_run.py` adds the
project's own checks after a coding turn. How the coding agent behaves is described in
[docs/CODING_AGENT.md](../../../docs/CODING_AGENT.md).

| Module          | What it does                                                                    |
| --------------- | ------------------------------------------------------------------------------- |
| `loop.py`       | `AgentLoop`: a conversation's history and accounting, each turn run on the core |
| `factory.py`    | Builds a ready-to-run loop for a mode                                           |
| `coding_run.py` | One coding turn as it really runs: the model's work, then the project's checks  |
| `verify.py`     | Runs a project's own checks after the agent edits it                            |
| `events.py`     | The loop's vocabulary: chat messages and agent events                           |
| `serialize.py`  | The wire contract between the loop and any frontend                             |
| `content.py`    | Typed model inputs                                                              |
| `context.py`    | Deterministic context compaction that keeps tool rounds whole                   |
| `budget.py`     | Ceilings on tool rounds and tokens per task                                     |
| `tokens.py`     | Token counting with an offline, checksum-verified tokenizer                     |
| `plan.py`       | The agent's working plan, shown to the user as a live checklist                 |
| `stuck.py`      | Notices a run going round in circles                                            |
| `cancel.py`     | Cooperative cancellation: the backend half of Stop                              |
| `flags.py`      | Which of the harness's safeguards are on                                        |

## Tests

From the repository root:

```powershell
backend/.venv/Scripts/python.exe -m pytest -q backend/tests/test_loop.py backend/tests/test_coding_run.py
```

More tests: `test_context_compaction.py`, `test_stuck_detection.py`, `test_verification_scope.py` in `backend/tests/`.

[Up: backend/app](../README.md) · [The coding agent](../../../docs/CODING_AGENT.md)
