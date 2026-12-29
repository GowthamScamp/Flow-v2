# backend/app/computer

Computer use (3.0, ADR-071): Work looks at and acts in the user's own apps through Cua Driver,
an MIT-licensed executable Flow bundles and speaks MCP to over stdio. Windows only, and off
until the user turns it on.

| Module       | What it does                                                                                 |
| ------------ | -------------------------------------------------------------------------------------------- |
| `desktop.py` | What the computer-use tools need from a desktop driver, and the one shared driver            |
| `driver.py`  | `CuaDesktop`: finds the bundled binary, starts it lazily in a Job Object, stops it when idle |

The driver's raw tools never reach the model: Work sees only the three tools in
[`../tools/computer/`](../tools/computer/), and every action passes
[`../access/`](../access/README.md) first. Tests, with a fake driver, are in
[`../../tests/computer/`](../../tests/computer/).

## Tests

From the repository root:

```powershell
backend/.venv/Scripts/python.exe -m pytest backend/tests/computer -q
```

[Up: backend/app](../README.md) · [Threat model](../../../docs/v3/THREAT_MODEL.md)
