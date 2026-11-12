# backend/app/tools

The tools the agent can call. Every tool implements one contract (`base.py`), and the registry
offers the current mode's tools to the model and dispatches each call by name, after validating
its arguments against the tool's schema.

| Path                              | What it holds                                                      |
| --------------------------------- | ------------------------------------------------------------------ |
| [`code/`](code/README.md)         | Coding tools: files, search, commands, git, the code graph         |
| [`research/`](research/README.md) | Research tools: search, fetching pages, notes                      |
| [`chat/`](chat/README.md)         | Chat's retrieval tools                                             |
| `base.py`                         | The tool contract                                                  |
| `registry.py`                     | Holds the mode's tools, advertises their schemas, dispatches calls |
| `validate.py`                     | A small JSON Schema validator for tool arguments                   |
| `plan.py`                         | The `plan` tool: the agent publishes its working checklist         |
| `background.py`                   | Commands that outlive their call, such as a dev server             |
| `output.py`                       | Bounded, redacted tool output                                      |
| `echo.py`                         | A trivial tool used to test the loop                               |
