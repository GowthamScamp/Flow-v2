# backend/tests/skills

Tests of skills ([`../../app/skills/`](../../app/skills/README.md)).

| File                  | What it tests                               |
| --------------------- | ------------------------------------------- |
| `test_frontmatter.py` | The reader of a `SKILL.md`'s front matter   |
| `test_library.py`     | Which skills a conversation can use         |
| `test_skill_tools.py` | The tools `use_skill` and `read_skill_file` |

```powershell
backend/.venv/Scripts/python.exe -m pytest backend/tests/skills -q
```

[Up: backend/tests](../README.md)
