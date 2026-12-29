# backend/app/agent/profiles

The one agent loop's two modes, Work and Code (ADR-069). A profile names a mode's tool groups,
prompt sections, extensions and permission preset; `build_profile_loop` turns it into a loop for
one conversation, keeping the prompt sections in a stable order so the model's prompt cache holds.

| Module    | What it does                                                                                |
| --------- | ------------------------------------------------------------------------------------------- |
| `base.py` | `AgentProfile`, `ToolGroup` and `build_profile_loop`                                        |
| `work.py` | Work: the general agent (memory, Office, skills, web, apps over MCP, browser, computer use) |
| `code.py` | Code: the complete coding harness (files and commands, plan, web; checks after a turn)      |
| `web.py`  | The web group both modes share: read-only search and page reading                           |

`tests/test_profiles_parity.py` pins each profile's prompt and tool schemas byte for byte
against [`../../../tests/golden/profiles/`](../../../tests/golden/profiles/).

## Tests

From the repository root:

```powershell
backend/.venv/Scripts/python.exe -m pytest -q backend/tests/test_agent_profiles.py backend/tests/test_profiles_parity.py
```

[Up: backend/app/agent](../README.md) · [Architecture: one loop, two modes](../../../../docs/ARCHITECTURE.md#flow-30-one-loop-two-modes)
