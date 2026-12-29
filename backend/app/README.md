# backend/app

The Flow backend package. `server.py` is what the desktop app launches; it serves `main.py`'s
FastAPI application, whose WebSocket bridge (`ws.py`) drives the agent loop for each
conversation.

## Packages

| Package                               | What it holds                                                                        |
| ------------------------------------- | ------------------------------------------------------------------------------------ |
| [`harness/`](harness/README.md)       | The engine both modes run on: Pi's loop, with Flow's safeguards as extensions        |
| [`agent/`](agent/README.md)           | The agent loop both modes share: messages, events, budgets, compaction, verification |
| [`access/`](access/README.md)         | The permission layer: folder and app grants, risk classes, the blocklist             |
| [`mcp/`](mcp/README.md)               | The MCP client: the connection layer for apps                                        |
| [`connectors/`](connectors/README.md) | Built-in connectors (Outlook, Teams) as in-process MCP servers                       |
| [`browser/`](browser/README.md)       | Flow's own browser: Edge with a Flow profile, over CDP                               |
| [`computer/`](computer/README.md)     | Computer use through Cua Driver                                                      |
| [`media/`](media/README.md)           | Screenshots made ready for a vision model                                            |
| [`skills/`](skills/README.md)         | Skills: folders of instructions Work can use                                         |
| [`api/`](api/README.md)               | REST request and response schemas                                                    |
| [`codegraph/`](codegraph/README.md)   | The code graph: a local, incremental index of a workspace                            |
| [`llm/`](llm/README.md)               | Model providers (Ollama, OpenRouter) and the local model runtime                     |
| [`memory/`](memory/README.md)         | Conversations in SQLite, and vector memory                                           |
| [`operations/`](operations/README.md) | Persisted, cancellable background work                                               |
| [`prompts/`](prompts/README.md)       | System prompts for each mode                                                         |
| [`rag/`](rag/README.md)               | The document library Work searches                                                   |
| [`realtime/`](realtime/README.md)     | WebSocket message schemas                                                            |
| [`research/`](research/README.md)     | The staged research engine                                                           |
| [`sandbox/`](sandbox/README.md)       | Where the agent's commands run, and the path jail                                    |
| [`search/`](search/README.md)         | Web search providers                                                                 |
| [`settings/`](settings/README.md)     | Settings, profiles and credential storage                                            |
| [`tools/`](tools/README.md)           | The tools the agent can call, per mode                                               |
| [`assets/`](assets/README.md)         | Data read at run time: the vendored o200k tokenizer                                  |

## Modules

| Module                                    | What it does                                                                  |
| ----------------------------------------- | ----------------------------------------------------------------------------- |
| `server.py`                               | Standalone server entry point: what the desktop app launches                  |
| `main.py`                                 | The FastAPI application                                                       |
| `ws.py`                                   | The WebSocket bridge that drives the agent loop from the workbench            |
| `protocol.py`                             | The versioned browser protocol for agent runs                                 |
| `api_v1.py`                               | The authenticated, strictly validated REST API                                |
| `api_chat.py`                             | Chat REST: search, undoable delete, projects, attachments, export and import  |
| `api_code.py`                             | Code REST: turn rollback and the turn list behind it                          |
| `api_graph.py`                            | Code graph REST: status, search, views, connections, path, impact, insights   |
| `api_apps.py`                             | Work's apps settings REST: kept grants, the blocklist, and MCP servers        |
| `auth.py`                                 | Local transport authentication and browser-origin checks                      |
| `services.py`                             | Process-wide services shared by REST and WebSocket                            |
| `session_binding.py`                      | What a conversation is bound to: provider, workspace and permissions          |
| `run_registry.py`                         | Coordinates runs and workspace changes within the process                     |
| `transcript_wire.py`                      | The one wire shape for a restored message                                     |
| `conversation_io.py`                      | Exporting and importing conversations                                         |
| `attachments.py`                          | Files attached to a prompt: images, PDFs, text and code                       |
| `checkpoints.py`                          | The workspace as it was before each agent turn                                |
| `rewind.py`                               | Going back to a prompt: its files, its messages, or both                      |
| `custom_commands.py`                      | A project's own slash commands, from Markdown files                           |
| `terminal.py`                             | The workbench terminal: the user's shell on a real PTY                        |
| `process_tree.py`                         | Stopping a process together with everything it started                        |
| `reports.py`                              | Report export (Markdown, HTML, PDF, DOCX) and citations (BibTeX, RIS)         |
| `usage.py`                                | Prices and a content-free ledger of model calls                               |
| `audit.py`                                | The append-only, secret-aware audit log                                       |
| `config.py`                               | Validated environment configuration                                           |
| `migrations.py`                           | SQLite upgrade helpers                                                        |
| `errors.py`                               | The public error-code catalogue                                               |
| `clock.py`                                | Timezone-aware timestamps                                                     |
| `diagnostics.py`                          | A bounded, redacted support bundle (never databases or transcripts)           |
| `desktop_control.py`                      | The control plane for the process that owns the local API                     |
| `stop_all.py`                             | Stops everything Flow is doing on the user's behalf, at once (the stop key)   |
| `text_safety.py`                          | Text that can always be stored and sent: broken character halves are replaced |
| `file_security.py`                        | Private permissions for local runtime state                                   |
| `http_security.py`                        | Request-size limits and secret-safe validation errors                         |
| `logging_security.py`, `logging_setup.py` | Redacted, bounded JSON logs                                                   |
| `stall_watchdog.py`                       | Records what froze the event loop, if it ever stalls                          |
| `selfcheck.py`                            | `flow-server --self-check`: proves the frozen backend can use what it ships   |

## Rules

- Everything that changes the user's computer passes the permission layer (`access/`) or the approval gate
  for commands and files (`tools/code/gate.py`).
- Secrets stay in the credential store. They never go into SQLite, a log, an API response or a subprocess.
- `server.py` must start without importing Work's apps, the browser or computer use; they load on first use
  (`tests/test_light_startup.py`).

Tests for everything here are in [`../tests/`](../tests/README.md).

[Up: backend](../README.md) · [Architecture: backend modules](../../docs/ARCHITECTURE.md#backend-modules)
