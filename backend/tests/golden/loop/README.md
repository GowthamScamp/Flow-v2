# backend/tests/golden/loop

Golden traces of the agent loop, one per path (approvals, steering, compaction, a stop mid-tool
and more): the events it yields, the history it keeps and every request it sends the model.
`../../test_loop_golden.py` replays each and requires it to be identical. A trace changes only by
a decision recorded in the plan, and is then rewritten on purpose:

```powershell
$env:FLOW_UPDATE_GOLDEN = "1"; backend/.venv/Scripts/python.exe -m pytest backend/tests/test_loop_golden.py
```

[Up: backend/tests/golden](../README.md)
