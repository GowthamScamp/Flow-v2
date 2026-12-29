# backend/app/operations

Background work that survives a reload of the window and can be cancelled, such as pulling an Ollama model.

| Module       | What it does                                      |
| ------------ | ------------------------------------------------- |
| `manager.py` | Runs, stores and cancels the work of this process |
| `models.py`  | Its public models, which the REST API returns     |

## Tests

From the repository root:

```powershell
backend/.venv/Scripts/python.exe -m pytest backend/tests/test_operations.py -q
```

[Up: backend/app](../README.md)
