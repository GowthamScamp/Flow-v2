# The coding agent

How Flow's coding agent works, for someone changing it. The reasons behind each choice are in
[DECISIONS.md](DECISIONS.md) (ADR-043 onward), and the measurements are in [evals/](evals/).

In 3.0 this is the **Code** mode (`agent/profiles/code.py`), one of two profiles on the same loop. Its
prompts, tools and recorded traces are unchanged by the move (ADR-063); the loop now runs on the Pi-style
core in `harness/` ([ARCHITECTURE.md](ARCHITECTURE.md#flow-30-one-loop-two-modes)).

## What it is built around

A local model is small and slow. Its mistakes are mostly about form (whitespace, a command for the wrong shell), and each
wasted step costs a whole context read on a CPU. So the harness absorbs what it can, and refuses what would be unsafe,
rather than trusting the model to be careful. It raises the floor, not the ceiling: a 2-billion-parameter model will still
fail hard tasks, and a harder task may need a larger model.

## One turn

`agent/coding_run.py` is one turn as it really runs, and the app and the evals both drive it, so what is measured is what
ships.

1. `AgentLoop.run_turn` calls the model, runs its tools, feeds the results back, and repeats until it answers or a budget
   ends the turn. What the user typed in the meantime joins at the next step.
2. Before the first change, a snapshot is taken in a shadow git repository (never the user's own), so the turn can be undone.
   A turn that only reads takes none.
3. Before the first change to a project, its checks run once where they may run unasked, to note what is already failing.
4. After a turn that changed files, the checks of each changed project run. New failures go back to the model, for up to
   `auto_verify_rounds` rounds. What was already failing is labelled and left alone.
5. The app reports what changed, counted from the snapshots, and offers Undo.

## Modes

| Label | Stored value | What it may do |
|---|---|---|
| Ask | `ask_only` | Read and search. The tools that change things are not offered. |
| Plan | `strict` | The same, then a card continues as Edit or Auto. |
| Edit (default) | `supervised` | Writes and commands ask. |
| Auto | `auto_edit` | Writes apply and safe commands run. Destructive commands, unknown commands and the network ask. |
| Full auto | `full` | A workspace option in Settings, with its own confirmation. |

The permission mode is fixed for a connection: changing it updates the session and reconnects.

## Tools

`tools/code/all.py` lists them. Every result is `ok`, or an error the model can act on.

- **`edit_file`** goes down a ladder when `old_string` is not exact (`tools/code/match.py`): trailing spaces, indentation,
  then closely similar text. Every step needs exactly one place. A miss returns the closest real text with line numbers,
  and a success returns the changed lines, so neither costs a step reading. Line endings and a byte order mark are kept.
- **`read_file`** returns 400 lines unless asked for more, and says how to go on. UTF-16 text is read as text.
- **`git`** commits only the files the call names, not what you had staged yourself.
- **A wrong path** costs no step if it can be told what was meant: `/workspace/x` is `x`, and a wrong folder for a file that
  exists exactly once finds it, saying which it used. Otherwise the error lists what is similar.
- **`run_command`** runs in Git Bash on Windows where there is one, because models write POSIX. `background=true` returns at
  once, and `command_status` reads or stops it. Three at most, and they stop with the conversation.
- **`run_tests`** finds the project's own test command when none is given, and runs Python's tests with the
  project's own environment (`.venv` or `venv`) when there is one, as the checks after an edit do.
- **`graph_query`** answers from the code map, which builds itself when a coding conversation opens and follows edits.
  `explain` gives a symbol's definition, signature, callers, callees, tests and reach in one call.
- **Steps:** each turn, and each verification round after it, gets the full step budget. A single budget shared across
  them was measured and cost a task (5 → 9 of 30 runs ending on the budget), so it was not kept
  ([docs/evals/2026-11-09-coding-check.md](evals/2026-11-09-coding-check.md)). `run_turn(max_turns=)` remains for a caller
  that wants a smaller cap.

The newest observation may take a quarter of the window, cut from the middle (`agent/context.py`).

## What stops a command

The line is read first as the shell will read it (`tools/code/shell_parse.py`, `tools/code/shell_reading.py`): the command
inside `bash -c`, `cmd /c`, `powershell -Command` and `eval`, or given to a shell by inline code (`os.system('…')`, `execSync('…')`, Perl's, PHP's and Ruby's backticks), the program behind `sudo`, `timeout` and `xargs`, a variable set
in the same line, and a word with its spare backslashes gone (`r\m` is `rm`). The text of a here-document is text,
except for a `$( )` that runs in it, and a script the same line starts. Then, in this order
(`tools/code/run_command.py`, `tools/code/policy.py`):

1. **Denied outright:** a catastrophic pattern, or a redirect out of the workspace or into version control's files.
2. **Asked in every mode, Full auto included.** Ask and Plan refuse commands altogether.
   - **Outside the workspace:** a path named in an argument, a `--flag=value` value or a redirect, with `cd` followed
     (`cd .. && type x` counts). `~`, and `$HOME`, `$USERPROFILE`, `%APPDATA%`, `$env:TEMP` and the like in any spelling, are
     outside; `dir /s` and other Windows slash switches are not paths. Code given in the line (`python -c`, `node -e`, a
     here-document) counts too: a string in it that is such a path, but not a page of a website (`/users/1`), or a look-up of the
     user's folder (`Path.home()`).
   - **Not said in the line:** what to go to, delete, move, copy, write or print, or which program to start, when a variable
     or another command decides it (`rm -rf "$OUT"`, `cat $(ls -A)`, `… | xargs rm`). In other arguments that is fine.
   - **Cannot be read:** a line with no end, or with more than 500 commands in it, PowerShell in code (`-EncodedCommand`),
     a shell fed by another command.
   - **Secrets:** a file that may hold them, by any spelling (`.en{v..v}`, `ENV~1`, `.env::$DATA`), named in inline code, or
     shown by git from its history (`git show`, `git log -p`). For the last, Flow asks git which files the command would show
     (`tools/code/git_history.py`); no answer within 2 seconds counts as a yes. The `git` tool asks the same way.
   - **Past the project** (`tools/code/system_changes.py`): scheduled tasks, services, the registry, Windows' protections,
     global Git and npm settings, saved sign-ins, `sudo` and `runas`, WSL, and programs that run scripts from anywhere.
     Closing programs by name as well (`taskkill /IM`, `pkill`), also when the name is looked up first (`kill $(pgrep x)`):
     yours may be among them. By number does not ask.
   - **Protected files:** writing one that asks first (`CLAUDE.md`, a lockfile), whether with a redirect, `cp`, `mv`, `sed -i`,
     `Set-Content` or inline code, and inline code that touches anything inside `.git`.
3. **Destructive:** asks, even if its prefix is listed.
4. **Listed:** every part of the command is on the workspace's list and stays inside it, so it runs unasked. Auto starts from
   `DEFAULT_SAFE_COMMANDS`, and "Always allow" adds to it. The server works the prefix out from the command.
5. **Otherwise:** what the mode says.

Options and spellings do not hide a command: `git -C x push`, `git.exe push` and `git reset -q --hard` are judged as `git push`
and `git reset --hard`.

A command asks about the network only if it may need it: package managers such as `npm ci`, `uv` and `poetry`, programs that
talk to other computers (`nc`, `rsync`, `gh`, `aws`), and any address that is not this computer's. On this computer that is a question about intent and not a limit,
which is why the top bar always says where commands run. Only Docker enforces it.

**What a command prints**, and what the checks after an edit print, is searched for the values in the project's own secret files before the model, the live view or the
stored output gets it, and each one becomes `[secret]` (`tools/code/masking.py`). Only values of eight characters or more
under a name such as `API_KEY` or `password` count, and under a name that may mean something else (`CACHE_KEY`) only
those that look like a secret. To see one, `read_file` asks the user.

Files are protected separately (`sandbox/protected.py`): `.git` and the app's data folder are refused, while `.env`, keys and
credentials (`.envrc`, `.pgpass` and `.kube` among them) ask before they are read, searched or written. `edit_file` never
quotes such a file's lines back, whether the edit was made or not.

### What is enforced, and what is not

Checked on real Windows paths (`test_workspace_safety_matrix.py`, `test_command_outside_paths.py`,
`test_code_tools_phase5.py`):

- **Enforced for the file tools** (`read_file`, `write_file`, `edit_file`, `list_dir`, `glob`, `grep`, `graph_query`):
  `..`, other drives, junctions and symlinks out, `\?\` and UNC paths, device names (`CON`, `NUL`), alternate data
  streams, trailing dots and spaces, 8.3 short names, letter case, and a link swapped in during an edit. An edit through a
  **hard link** replaces the name inside the workspace and never changes the file outside.
- **Enforced for commands:** a command that names an outside path asks first in every mode; the child environment carries
  no keys or tokens (`sandbox/process.py`).
- **Not enforced:** a program the agent runs has your own rights. A script or test can open any file you can, whatever its
  command line says, and the agent may have just written or changed that script. Auto runs your project's tests; Full auto
  runs any program in the project. Docker (Settings → Workspaces → execution profile) is the only isolated option.

## Getting unstuck

`agent/stuck.py` watches for the same failure three times, a repeated call, ten steps with nothing changed, and a check
failing the same way again after the files it ran on were changed and put back exactly as they were (ADR-061). It tells the
model once what it is doing, and stops the run the second time; the stop ends the turn, so the project's checks do not send
it straight back to work. A failing test is not a loop: that is the work going as it should (ADR-050).

The last of those needs to know what each file holds: `write_file` and `edit_file` report the hash of what they wrote, and a
check is `run_tests` or a plain test runner run through `run_command`. Any other command, `git`, and anything while a
background command runs may change files unseen, so after one nothing earlier is taken to match.

## Keeping local models fast

Ollama reuses what a request shares with the one before it, up to the first difference. So:

- Once sent, a message's context block never changes. The plan tool's reply carries the new plan.
- On a local model, older context is cut down by rule, because summarizing on the same model would replace the conversation
  in its one cache.
- The prompt and tool schemas have size limits, enforced by `tests/test_prompt_cache.py`.
- Instructions that vary by folder or change often stay out of the system prompt, and absolute paths never go in it.

## Going back

- **Undo** on a turn's report restores the snapshot from before that turn, with each file's own line endings, and names any
  file it had to leave.
- **Rewind** on a prompt restores its files, its messages, or both. Files go first, so if they cannot be restored, nothing moves.
  The messages stay as another version of the conversation.
- Nothing is lost by either: restoring takes a snapshot of what it replaces.

## Leaving and coming back

A run belongs to the backend, not to the window. Opening another task, or a second window on the same one, leaves it working:
what it did is replayed on return, an approval already answered is not asked again (`approval_resolved`), and Stop, steering
and queued messages reach the run they were meant for. "Allow for this session", "Always allow" and "Take over" are kept by the
tools that asked.

## Customizing

- **Rules:** `CODE_CHAT.md`, then `AGENTS.md` and `CLAUDE.md` at the root, and nested ones as the agent reaches their folders.
  `/init` writes `CODE_CHAT.md`.
- **Commands:** `.codechat/commands/*.md` and `.claude/commands/*.md` become slash commands. Front matter's `description:` shows in
  the menu, and `$ARGUMENTS` is where what you type goes. A built-in keeps its name.
- **Checks:** Settings > Permissions overrides the detected ones per workspace.

## Measuring a change

```powershell
cd backend
.venv\Scripts\python.exe -m evals.coding.run --out ..\qa-artifacts\evals\run.jsonl --configs harness,bare --repeats 3
.venv\Scripts\python.exe -m evals.coding.report ..\qa-artifacts\evals\run.jsonl
```

It starts its own Ollama on port 11436, so it never touches one running on 11434, and a stopped run resumes with the same
command. Keep the computer plugged in: the runner asks Windows not to sleep on idle, but an empty battery or a closed lid still
wins. A run the computer slept through is not recorded, so the same command does it again. Tasks are folders in `evals/coding/tasks/`, each with a repository, tests the agent never sees, and a solution that
proves it can be solved. The configurations are:

- `harness`: what the app ships.
- `bare`: the same model and tools with no safeguards, which is what every claim is measured against.
- One switch changed from what ships, to see what it earns or costs: `no-verify`, `with-map`, `no-revisits`, `single-edit`,
  `no-repeat-guard`, `no-recovery`, `no-edit-matching`, `no-stuck` and `no-compaction`.

Three tasks (`py-large-*`) grow to about 220 Python files, because a repository of a dozen files cannot show what knowing the
layout is worth. Compare setups run by run, on the same task and seed, and not only by their totals: the first totals here
suggested the repository map cost tokens, and one long run was the whole of it.

Keep a prompt or tool description change only if the evals hold. Every real failure should become a task.
