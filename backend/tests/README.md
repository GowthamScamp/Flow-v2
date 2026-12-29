# backend/tests

The backend's pytest suite, more than 5,000 tests. It runs offline: models are scripted
(`ollama_fakes.py`, `research_fakes.py`, recordings in `fixtures/llm/`) and search is mocked.
`conftest.py` points the data and workspace folders at a temporary folder, and
`test_data_isolation.py` makes sure no test can touch real user data. Build the frontend first: some tests
read `frontend/dist`.

```powershell
backend/.venv/Scripts/python.exe -m pytest backend/tests -q -W error
backend/.venv/Scripts/python.exe -m pytest backend/tests/test_research_engine.py -q   # one file
```

Tests marked `live` contact real services and only run when enabled; they live in
[`../live_tests/`](../live_tests/README.md). A few tests are Windows-only (Job Objects, ConPTY)
and skip elsewhere.

## Where to look

| Area                             | Files                                                                                                                                                                                                                                                                                                              |
| -------------------------------- | ------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------ |
| Agent loop and harness           | `test_loop.py`, `test_agent_loop_calls.py`, `test_coding_run.py`, `test_context_compaction.py`, `test_stuck_detection.py`, `test_steering*.py`, `test_harness_recovery.py`, `test_verification_scope.py`                                                                                                           |
| Loop and mode parity (3.0)       | `test_loop_golden.py` and `test_profiles_parity.py`, against the traces and fixtures in [`golden/`](golden/README.md)                                                                                                                                                                                              |
| Permission layer (3.0)           | [`access/`](access/README.md)                                                                                                                                                                                                                                                                                      |
| Work's apps (3.0)                | [`mcp/`](mcp/README.md), [`connectors/`](connectors/README.md), [`browser/`](browser/README.md), [`computer/`](computer/README.md)                                                                                                                                                                                 |
| Office and skills (3.0)          | [`office/`](office/README.md), [`skills/`](skills/README.md)                                                                                                                                                                                                                                                       |
| Coding tools and safety          | `test_fs_tools.py`, `test_exec_tools.py`, `test_edit_matching.py`, `test_jail_and_policy.py`, `test_command_*.py`, `test_workspace_safety_matrix.py`, `test_protected_paths.py`, `test_permission_modes.py`, `test_tool_permissions.py`, `test_background_commands.py`, `test_rewind.py`, `test_turn_snapshots.py` |
| Code graph                       | `test_codegraph*.py`, `test_code_graph_tool.py`, `test_repo_map.py`                                                                                                                                                                                                                                                |
| Research                         | `test_research_*.py`, `test_web_search_*.py`, `test_search_*.py`, `test_report_citations.py`                                                                                                                                                                                                                       |
| Work, library and memory         | `test_chat_*.py`, `test_library_*.py`, `test_rag_*.py`, `test_memory*.py`, `test_qdrant_vector.py`, `test_vector_local_backend.py`                                                                                                                                                                                 |
| Providers and models             | `test_ollama_*.py`, `test_openrouter_client.py`, `test_openai_compatible_client.py`, `test_provider_*.py`, `test_llm_*.py`, `test_reasoning_*.py`, `test_model_capabilities.py`, `test_local_inference.py`                                                                                                         |
| API and transport                | `test_api_v1.py`, `test_ws*.py`, `test_server.py`, `test_static_frontend.py`, `test_auth_fail_closed.py`                                                                                                                                                                                                           |
| Settings, storage and migrations | `test_settings_store.py`, `test_*migration*.py`, `test_typed_config.py`, `test_retention_regressions.py`                                                                                                                                                                                                           |
| Security, logging and errors     | `test_security_gate.py`, `test_logging_redaction.py`, `test_diagnostics_logging.py`, `test_error_boundaries.py`, `test_safety_hardening.py`                                                                                                                                                                        |
| Usage                            | `test_usage_ledger.py`, `test_usage_summary.py`                                                                                                                                                                                                                                                                    |
| Packaging and licences           | `test_selfcheck.py`, `test_third_party_notices.py`, `test_import_boundaries.py`, `test_light_startup.py`, `test_declared_dependencies.py`                                                                                                                                                                          |

Helpers: `conftest.py` (import path, temporary data, no network), `contract_run.py` (a scripted run through
the real socket, for `test_event_contract.py`), `links.py` (directory links without elevation),
`ollama_fakes.py` and `research_fakes.py` (scripted models), `sample_repo.py` (a small
repository with a known bug, for the coding end-to-end tests).

Recorded expectations (`golden/`, and `frontend/src/ws/contract.json`) are written again on purpose, with
`FLOW_UPDATE_GOLDEN=1`, and the difference reviewed.

[Up: backend](../README.md) · [Contributing](../../CONTRIBUTING.md)
