# backend/app/assets/tokenizer

| File                  | What it is                                                                     |
| --------------------- | ------------------------------------------------------------------------------ |
| `o200k_base.tiktoken` | The o200k tokenizer, kept here so that counting tokens never needs the network |
| `LICENSE.tiktoken`    | Its MIT license                                                                |

`backend/app/agent/tokens.py` checks the file's SHA-256 before it uses it, and the frozen backend's
`--self-check` loads it too. Refresh it only with `backend/scripts/vendor-tokenizer.py`, which checks the
checksum before it writes anything.

## Tests

From the repository root:

```powershell
backend/.venv/Scripts/python.exe -m pytest backend/tests/test_selfcheck.py -q
```

[Up: backend/app/assets](../README.md)
