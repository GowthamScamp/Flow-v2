# backend/app/tools

The tools the agent can call. Every tool implements one contract (`base.py`), and the registry
offers the current mode's tools to the model and dispatches each call by name, after validating
its arguments against the tool's schema.

| Path                              | What it holds                                                         |
| --------------------------------- | --------------------------------------------------------------------- |
| [`code/`](code/README.md)         | Coding tools: files, search, commands, git, the code graph            |
| [`research/`](research/README.md) | Research tools: search, fetching pages, notes                         |
| [`chat/`](chat/README.md)         | Work's retrieval tools (the folder keeps its 2.x name)                |
| [`office/`](office/README.md)     | Work's Office tools: Word, Excel, PowerPoint and PDF                  |
| [`browser/`](browser/README.md)   | Work's tools for Flow's own browser                                   |
| [`computer/`](computer/README.md) | Work's computer-use tools                                             |
| `apps.py`                         | `find_tools` and `use_tool`: Work's way to connected apps (MCP)       |
| `skills.py`                       | `use_skill` and `read_skill_file`: a skill's instructions, on request |
| `base.py`                         | The tool contract                                                     |
| `registry.py`                     | Holds the mode's tools, advertises their schemas, dispatches calls    |
| `validate.py`                     | A small JSON Schema validator for tool arguments                      |
| `plan.py`                         | The `plan` tool: the agent publishes its working checklist            |
| `background.py`                   | Commands that outlive their call, such as a dev server                |
| `output.py`                       | Bounded, redacted tool output                                         |
| `echo.py`                         | A trivial tool used to test the loop                                  |

## Tests

From the repository root:

```powershell
backend/.venv/Scripts/python.exe -m pytest -q backend/tests/test_tools.py backend/tests/test_argument_schemas.py
```

More tests: `test_tool_permissions.py` in `backend/tests/`.

[Up: backend/app](../README.md)
