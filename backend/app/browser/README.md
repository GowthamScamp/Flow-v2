# backend/app/browser

Flow's own browser (3.0, ADR-072): the user's Edge started with a profile of Flow's own, so it has
none of the user's sign-ins, and driven over the Chrome DevTools Protocol. Each task has a tab of
its own and reaches no other task's. Nothing here is imported until a browser tool is first used,
and the browser closes after it has been idle.

| Module         | What it does                                                                       |
| -------------- | ---------------------------------------------------------------------------------- |
| `launcher.py`  | Finds Edge and starts it with Flow's profile, attached only to the Edge it started |
| `cdp.py`       | A minimal DevTools Protocol client over one websocket                              |
| `edge.py`      | The browser Flow drives: open, look, act, downloads, sign-in take-over             |
| `downloads.py` | Where a download lands: never over a file that is there                            |
| `session.py`   | What the browser tools need from a browser, and this process's one browser         |
| `snapshot.py`  | A page's accessibility tree as the few elements a model can act on                 |
| `urls.py`      | Which addresses it may load: public http and https, nothing else                   |
| `errors.py`    | What can go wrong, as exceptions a caller can tell apart                           |

The tools the model calls are in [`../tools/browser/`](../tools/browser/); tests, with a fake
DevTools server, are in [`../../tests/browser/`](../../tests/browser/).

## Tests

From the repository root:

```powershell
backend/.venv/Scripts/python.exe -m pytest backend/tests/browser -q
```

[Up: backend/app](../README.md) · [Threat model](../../../docs/v3/THREAT_MODEL.md)
