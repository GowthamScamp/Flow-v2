# backend/tests/access

Tests of the permission layer in [`../../app/access/`](../../app/access/README.md): which app owns
a window (`test_apps.py`, against a fake `WindowInfo`), the risk classes (`test_risk.py`), the
decision table of risk class, grant, taint and mode (`test_policy.py`), and the runaway limits
(`test_limits.py`).

```powershell
backend/.venv/Scripts/python.exe -m pytest backend/tests/access -q
```

[Up: backend/tests](../README.md)
