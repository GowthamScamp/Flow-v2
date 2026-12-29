# backend/app/tools/computer

Work's computer-use tools over Cua Driver ([`../../computer/`](../../computer/README.md)).

| Module     | What it does                                                                              |
| ---------- | ----------------------------------------------------------------------------------------- |
| `tools.py` | `computer_apps`, `computer_look` and `computer_act`, each checked by the permission layer |

`computer_look` returns a compact tree of a window's controls (and a screenshot for a vision
model); `computer_act` refuses a stale view of the window and returns a fresh one.

## Tests

From the repository root:

```powershell
backend/.venv/Scripts/python.exe -m pytest backend/tests/computer -q
```

[Up: backend/app/tools](../README.md)
