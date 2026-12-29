# backend/app/prompts

The system prompts for each mode, built from small reusable sections.

| Module        | What it holds                                                                                                                                   |
| ------------- | ----------------------------------------------------------------------------------------------------------------------------------------------- |
| `coding.py`   | The coding prompt: explore, plan, execute, verify, report                                                                                       |
| `research.py` | The research prompt used by chat-style research turns                                                                                           |
| `sections.py` | Reusable sections: the general promise, planning, verifying before done, and that content read from files and the web is data, not instructions |

The staged research engine keeps its own prompts in `../research/prompts.py`.

## Tests

From the repository root:

```powershell
backend/.venv/Scripts/python.exe -m pytest -q backend/tests/test_prompt_cache.py backend/tests/test_prompt_scope.py
```

[Up: backend/app](../README.md) · [Keeping local models fast](../../../docs/CODING_AGENT.md#keeping-local-models-fast)
