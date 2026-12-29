# backend/tests/computer

Tests of computer use ([`../../app/computer/`](../../app/computer/README.md)) and its tools. No
desktop is touched: `fake_cua.py` stands in for Cua Driver (an MCP server on stdio with its real
tool names), and `rig.py` is a `CuaDesktop` driving it, with a log of every call.

```powershell
backend/.venv/Scripts/python.exe -m pytest backend/tests/computer -q
```

[Up: backend/tests](../README.md)
