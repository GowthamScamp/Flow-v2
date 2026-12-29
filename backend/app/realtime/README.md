# backend/app/realtime

| Module       | What it does                                                                   |
| ------------ | ------------------------------------------------------------------------------ |
| `schemas.py` | Validates every message from the window strictly, before `../ws.py` acts on it |

The messages from the server to the window are in `../protocol.py`.

## Tests

From the repository root:

```powershell
backend/.venv/Scripts/python.exe -m pytest -q backend/tests/test_ws.py backend/tests/test_ws_schema_regressions.py
```

[Up: backend/app](../README.md) · [Architecture: API and protocol](../../../docs/ARCHITECTURE.md#api-and-protocol)
