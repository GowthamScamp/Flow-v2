# backend/tests/golden

Recorded behaviour that the tests compare with, byte for byte.

| Folder                            | What it holds                                       | Test                      |
| --------------------------------- | --------------------------------------------------- | ------------------------- |
| [`loop/`](loop/README.md)         | Traces of the agent loop, one per path              | `test_loop_golden.py`     |
| [`profiles/`](profiles/README.md) | The system prompt and tool schemas of Work and Code | `test_profiles_parity.py` |

When a test here fails, the change altered what the model sees or what the loop does. Record again only when
that was the intention: run the test with `FLOW_UPDATE_GOLDEN=1` and review the difference before you commit it.

[Up: backend/tests](../README.md)
