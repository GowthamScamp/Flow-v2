# backend/app/harness

The engine both modes run on (ADR-062): Flow's Python port of Pi's agent loop. A turn runs round
by round (call the model, run its tool calls, decide whether to go on), and Flow's safeguards
attach to the loop's hook points rather than living inside it.

| Module          | What it does                                                                                                                                    |
| --------------- | ----------------------------------------------------------------------------------------------------------------------------------------------- |
| `core.py`       | One user turn, round by round: steering, the follow-up queue, `terminate`, details                                                              |
| `extensions.py` | Flow's safeguards as extensions: turn limits, recovery, the repeat guard, stuck detection, the circuit breaker, plan events, the web time limit |
| `images.py`     | `ImageWindow`: only the newest screenshots go to the model                                                                                      |

[`../agent/profiles/`](../agent/profiles/README.md) builds a loop on this core for each mode.
`tests/test_loop_golden.py` keeps the loop's behaviour identical path by path against
[`../../tests/golden/loop/`](../../tests/golden/loop/).

## Tests

From the repository root:

```powershell
backend/.venv/Scripts/python.exe -m pytest -q backend/tests/test_harness_core.py backend/tests/test_harness_recovery.py
```

More tests: `test_loop_golden.py` in `backend/tests/`.

[Up: backend/app](../README.md) · [Architecture: one loop, two modes](../../../docs/ARCHITECTURE.md#flow-30-one-loop-two-modes)
