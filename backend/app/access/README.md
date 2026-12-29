# backend/app/access

Flow's permission layer (3.0, ADR-064 and ADR-065): what the agent may touch on the user's
computer, and when it must ask. Every computer-use and browser action goes through
`policy.decide` before it runs.

| Module         | What it does                                                                                           |
| -------------- | ------------------------------------------------------------------------------------------------------ |
| `policy.py`    | The one decision: allow, ask or deny, with the reason and the grants the approval card may offer       |
| `risk.py`      | Puts one action in one of five classes: look, act, type, consequential, never                          |
| `grants.py`    | Folder grants (read, edit, edit and run commands) and app grants (look, act), per task, chat or always |
| `apps.py`      | Which app owns a window: executable, AUMID, signer, process id, elevation                              |
| `blocklist.py` | Apps Flow never touches, and apps where it always asks first                                           |
| `taint.py`     | Whether a chat has read something it did not get from the user                                         |
| `limits.py`    | Runaway limits: 150 actions a task, 2 a second, a stop after 5 actions that change nothing             |

Tests are in [`../../tests/access/`](../../tests/access/). What a user sees of these rules is in
[docs/USE_FLOW_SAFELY.md](../../../docs/USE_FLOW_SAFELY.md).

## Tests

From the repository root:

```powershell
backend/.venv/Scripts/python.exe -m pytest backend/tests/access -q
```

[Up: backend/app](../README.md) · [Threat model](../../../docs/v3/THREAT_MODEL.md)
