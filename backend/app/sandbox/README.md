# backend/app/sandbox

Where the agent's commands run, and what keeps it inside its folder. File tools resolve every
path through `jail.py`; commands run as a local subprocess, or in Docker when Docker is running.
Local commands run with the user's own rights; only Docker isolates them. See
[docs/CODING_AGENT.md](../../../docs/CODING_AGENT.md) for what is and is not enforced.

| Module              | What it does                                                                    |
| ------------------- | ------------------------------------------------------------------------------- |
| `jail.py`           | Resolves a path against the workspace root and refuses anything that escapes it |
| `protected.py`      | Paths in a workspace the agent may not write, or must ask about first           |
| `git_reading.py`    | Reads a repository without running the programs its own settings name           |
| `base.py`           | The sandbox interface                                                           |
| `select.py`         | Docker when the daemon is reachable, else the local runner                      |
| `local_sandbox.py`  | The local subprocess runner                                                     |
| `docker_sandbox.py` | Short-lived Docker containers with network and resource isolation               |
| `process.py`        | Subprocess hardening shared by both runners                                     |
| `job.py`            | Windows Job Objects: a command and all it started or starts, ended together     |
| `pty_process.py`    | Commands on a real pseudo-terminal: ConPTY on Windows, `pty` elsewhere          |
| `shell.py`          | Which shell the agent's commands run in on this machine                         |

## Tests

From the repository root:

```powershell
backend/.venv/Scripts/python.exe -m pytest -q backend/tests/test_jail_and_policy.py backend/tests/test_protected_paths.py
```

More tests: `test_exec_tools.py`, `test_command_job.py` in `backend/tests/`.

[Up: backend/app](../README.md) · [What stops a command](../../../docs/CODING_AGENT.md#what-stops-a-command)
