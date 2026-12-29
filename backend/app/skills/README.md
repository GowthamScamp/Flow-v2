# backend/app/skills

Skills for Work: folders of instructions with a `SKILL.md`, in the `skills` folder of Flow's data
folder. Settings → Apps & connectors lists them, with the reason for each one that could not be read
(`GET /api/v1/apps/skills`). `library.py` can also read `.flow\skills` inside a folder, as that
folder's content rather than the user's instructions; Work does not ask it to yet.

| Module           | What it does                                                     |
| ---------------- | ---------------------------------------------------------------- |
| `library.py`     | The skills one Work conversation can use                         |
| `frontmatter.py` | A small, strict reader for the YAML front matter of a `SKILL.md` |
| `prompt.py`      | The system prompt's short section on skills                      |

Tests are in [`../../tests/skills/`](../../tests/skills/).

## Tests

From the repository root:

```powershell
backend/.venv/Scripts/python.exe -m pytest backend/tests/skills -q
```

[Up: backend/app](../README.md) · [Using Flow: Work](../../../docs/USING_FLOW.md#work)
