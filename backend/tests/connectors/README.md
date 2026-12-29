# backend/tests/connectors

Tests of the built-in Outlook and Teams connectors
([`../../app/connectors/`](../../app/connectors/README.md)) and their sign-in. `fakes.py` holds a
secret keeper, a recording HTTP service and a signed-in connector; nothing reaches the network.

```powershell
backend/.venv/Scripts/python.exe -m pytest backend/tests/connectors -q
```

[Up: backend/tests](../README.md)
