# backend/app/skills

Skills for Work: folders of instructions with a `SKILL.md`, in the `skills` folder of Flow's data
folder or in `.flow\skills` inside a folder the user works in. Skills that come with a folder are
read as its content, not as the user's instructions.

| Module           | What it does                                                     |
| ---------------- | ---------------------------------------------------------------- |
| `library.py`     | The skills one Work conversation can use                         |
| `frontmatter.py` | A small, strict reader for the YAML front matter of a `SKILL.md` |
| `prompt.py`      | The system prompt's short section on skills                      |

Tests are in [`../../tests/skills/`](../../tests/skills/).
