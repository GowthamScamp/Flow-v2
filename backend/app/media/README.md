# backend/app/media

Images Flow makes for the model.

| Module       | What it does                                                                            |
| ------------ | --------------------------------------------------------------------------------------- |
| `screens.py` | Screenshots from computer use and the browser, made small enough to send a vision model |

Which screenshots reach the model at all is decided by `ImageWindow` in
[`../harness/images.py`](../harness/images.py).

## Tests

From the repository root:

```powershell
backend/.venv/Scripts/python.exe -m pytest -q backend/tests/test_tool_images.py backend/tests/test_work_screenshot_window.py
```

[Up: backend/app](../README.md)
