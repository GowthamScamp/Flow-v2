# backend/app/tools/code

The coding agent's tools. File tools are jailed to the workspace; commands go through the command
policy (`policy.py`) and the approval gate (`gate.py`). A command that names a path outside the
workspace always asks.

| Module               | Tool or role                                                              |
| -------------------- | ------------------------------------------------------------------------- |
| `read_file.py`       | `read_file`: line-numbered content                                        |
| `list_dir.py`        | `list_dir`                                                                |
| `glob_files.py`      | `glob`: files whose paths match a pattern                                 |
| `search_code.py`     | `grep`: a regex across the workspace, with ripgrep when present           |
| `write_file.py`      | `write_file`: create or overwrite a file after review                     |
| `edit_file.py`       | `edit_file`: hash-checked exact-string and line-hunk edits                |
| `edits.py`           | Several replacements in one edit, each matched against the file as it was |
| `match.py`           | Finds the text an edit meant when it is not exactly what the file says    |
| `diff.py`            | Diffs, and atomic file replacement                                        |
| `run_command.py`     | `run_command`: a shell command in the sandbox                             |
| `run_tests.py`       | `run_tests`: the project's test command                                   |
| `project_python.py`  | The project's own Python, for its tests and checks                        |
| `command_status.py`  | `command_status`: check on or stop a background command                   |
| `execution.py`       | Command execution with live output                                        |
| `policy.py`          | The command policy every shell-running tool shares                        |
| `system_changes.py`  | Commands that change Windows, sign-ins or settings, or use the network    |
| `secret_reads.py`    | Which secret file a command would print without naming it                 |
| `git_history.py`     | Whether git would show a file that may hold secrets                       |
| `masking.py`         | Takes the values in the project's secret files out of command output      |
| `shell_parse.py`     | Reads a shell command far enough to judge each part                       |
| `shell_reading.py`   | What a line starts: inside `bash -c`, behind `sudo`, with variables       |
| `shell_folders.py`   | Which folder each command in a line runs in                               |
| `gate.py`            | The approval gate for tools that change or run things                     |
| `git_tool.py`        | `git`: inspect the repository; branch or commit with approval             |
| `git_run.py`         | Runs one git command                                                      |
| `graph_query.py`     | `graph_query`: structural questions answered from the code graph          |
| `workspace_files.py` | Which files the search tools look at                                      |
| `all.py`             | Builds the coding tool set                                                |

## Tests

From the repository root:

```powershell
backend/.venv/Scripts/python.exe -m pytest -q backend/tests/test_fs_tools.py backend/tests/test_exec_tools.py
```

More tests: `test_edit_matching.py`, `test_command_policy.py`, `test_command_disguises.py` in `backend/tests/`.

[Up: backend/app/tools](../README.md) · [What stops a command](../../../../docs/CODING_AGENT.md#what-stops-a-command)
