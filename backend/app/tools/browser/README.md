# backend/app/tools/browser

Work's three browser tools over Flow's own browser ([`../../browser/`](../../browser/README.md)).

| Module         | What it does                                                       |
| -------------- | ------------------------------------------------------------------ |
| `tools.py`     | `browser_open`, `browser_look` and `browser_act`                   |
| `safety.py`    | How risky one step is, and whether it runs, asks or is refused     |
| `addresses.py` | Whether an address takes along what the task has read               |
| `render.py`    | A page as the model reads it: spotlighted, so page text stays data |

Submitting, buying and signing in always ask, password fields are refused, and Take over lets the
user sign in themselves.
