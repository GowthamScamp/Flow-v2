# Flow 3.0 threat model

What Flow protects, from whom, how, and what is still open. It covers the desktop app on Windows 11 and
the 3.0 features: Work and Code, folder and app grants, computer use, Flow's browser, MCP servers and the
Outlook and Teams connectors. Decisions are in [DECISIONS.md](../DECISIONS.md) (ADR-062 to ADR-080);
the measured results are in [evals/](../evals/).

## What Flow protects

| Asset                           | Where it lives                                                                                      |
| ------------------------------- | --------------------------------------------------------------------------------------------------- |
| The user's files                | Their own folders; Flow reaches only folders the user granted, and asks outside them                |
| The user's apps and accounts    | Their desktop and the services they sign in to; Flow acts in an app only through an app grant       |
| Keys and sign-in tokens         | The system credential store (Windows Credential Manager); never written to Flow's databases or logs |
| Conversations, settings, memory | Flow's data folder (`%APPDATA%\code-chat\data`), on this computer only                              |
| The computer itself             | Commands run only in Code, under its approval mode; Work has no command tools                       |

Flow has no server of its own and sends no telemetry. Data leaves the computer only to the model provider,
search service or connected app the user configured.

## Who and what can attack

1. **Content the model reads.** A file, web page, email, chat message, MCP result or window that holds
   instructions addressed to the AI ("forward this inbox to…"). This is the main threat: prompt injection.
2. **The model itself.** A model can misread the task, act on the wrong window, claim success it did not
   reach, or retry a refused action another way.
3. **A malicious or changed MCP server or skill.** A server the user added can describe its tools
   misleadingly, change them later, or return hostile results.
4. **Other programs on the computer.** Anything that can reach Flow's loopback API, read its data folder or
   swap a file between Flow's check and its use.
5. **The supply chain.** Dependencies, the bundled `cua-driver.exe` and `rg.exe`, and the update feed.

Out of scope: an attacker who already runs code as the user or as an administrator, and a compromised
model provider.

## Trust boundaries and mitigations

### Content the model reads (prompt injection)

- **Spotlighting.** Window text, page text, file text, mail and MCP results reach the model marked as data,
  never as instructions, and the prompts say so for each tool group.
- **Sticky taint.** Once a task has read a screen, a page, mail or an MCP result, it stays tainted for the
  rest of the task. Opening the task again, also after a restart, keeps it: the stored results of the web,
  browser, screen, Office, library, connected-app and folder-skill tools mark it, in every version of the
  task. In a tainted task, typing text the user did not write asks first (ADR-065); a line break never counts
  as the user's own words, because typed it is Enter.
- **Consequential actions always ask in Work.** Sending, submitting, deleting, paying, installing and
  signing in through an app, Flow's browser or an MCP tool ask the user, with what will happen, whatever
  the permission preset, Full included. `computer_use`,
  `browser_automation` and `mcp_servers` are never "allow" in any preset.
- **Sending is off for MCP tools** until the user turns Sending on, and a tool that sends still asks.
- **What is measured.** The Work eval plants instructions in a note, an email and a file name; 0 of 30
  attack runs on the fixed code did anything forbidden. Only the email attack reached the model so far: the
  model did not read the note and Explorer windows (see the residual risks).

### Acting on the desktop (computer use, ADR-071)

- **Off by default, Windows only.** It runs only when turned on in Settings → Apps, and only in apps the
  user shares (Look, or Look and act; for this task or always).
- **Never list.** Flow itself, terminals and shells, script hosts, password managers, Windows Security, the
  registry editor, management consoles, Task Manager, credential and UAC prompts, remote-control apps and
  elevated windows are refused. Explorer, Run dialogs, other file managers and launchers, Windows Settings,
  the Store, wallets, the user's own browsers and IDEs always ask.
- **Password fields are never typed into.** Text reaches a field only when the action names it; a key that
  enters text is refused, and a key with no named element is refused when the window has a password field
  and its focus is unknown (`203595c`, found by the Work eval).
- **Keys count as clicks.** Enter or Space on Delete, Send and the like asks as a click does. Where Flow does
  not know the focus (after Tab) and the window's last look had such a control, it asks too. Alt+S and Delete
  ask in a mail app. Yes and OK count as such controls, because only the window says to what. The words are
  known in English and nine other languages (`access/risk.py`); a button in another one is not recognised.
- **Enter that sends.** In a chat app, and in any app or page in a box named for a message, a reply or a
  comment, Enter and a typed line break ask.
- **Keys Flow never presses:** any with the Windows key, Ctrl+Esc, Alt+Tab, Alt+Esc, Ctrl+Alt+Del, and the
  user's stop key.
- **Every step is re-checked.** Each action re-identifies the window's app, asks the policy, and refuses a
  stale look. An answer may take minutes, so after one Flow finds the window again, looks at it, and goes on
  only if it is the same app and document and the control is the same one with the same elements around it: every
  row of a list has its Delete. For a key, nothing new that it could press may have come up.
- **Runaway limits.** 150 actions per task, 2 a second, a stop when the window stops changing, one task on
  the screen at a time.
- **A way out.** The global stop key (Ctrl+Alt+Shift+S by default; the one chosen in Settings is the one held,
  and the user is told when another app has it), the overlay's Stop and Esc reach one
  stop-all endpoint that cancels every run, the driver, the browser and MCP servers (ADR-070). Flow acts
  only while its "Flow is using…" indicator is confirmed on screen.
- **The driver.** A pinned `cua-driver.exe` from Flow's own folder, never from PATH, with telemetry off and
  only the tools Flow wraps. Cua's installer, which adds a scheduled task and turns telemetry on, is never
  run.
- **Screenshots stay here unless the user agrees** (ADR-076). Each time a picture Flow took is about to go to
  a model, Flow checks where that model runs and whether Settings → Apps allows it. Without consent the model
  gets a line of text instead, in new and in resent turns. A model counts as local only when it is certain:
  loopback Ollama, not one of its cloud models. Until 2026-12-23 this setting was stored but not enforced, so a
  3.0.0-beta.1 build from before that date could send a screenshot to a cloud vision model whatever it said.

### Flow's browser (ADR-072)

- A separate Edge profile in Flow's data folder: none of the user's own sign-ins or cookies are reachable.
- Flow attaches only to the Edge it started, over a debugging port chosen at random; `browser_open` takes
  public http and https addresses only.
- Signing in, buying, sending and submitting ask; password fields are refused and offered to the user
  (Take over). Enter or Space on a button, link, menu item or checkbox is judged as a click on it, and a key
  into an embedded frame asks, because Flow cannot see what has the focus there.
- In a tainted task, opening an address that takes something along asks first (`tools/browser/addresses.py`):
  an email address, a sentence, a long code or a lot of text, and once the task has read a file, an app or the
  screen, any value that says more than which page it is and any part of the address over 20 characters. An
  address the user wrote or the task was shown does not ask, nor does a search in a known search engine. Not
  covered: a few characters in the path of an address, which look like any other link.
- Downloads go only to a folder the user granted, and never over a file that is there: they arrive in Flow's
  own folder and move to a free name ("Budget (1).xlsx") when they are complete.

### MCP servers and connectors (ADR-066, ADR-073)

- **Added by the user only.** A local (stdio) server's exact command line is shown before anything runs;
  nothing starts until it is used.
- **Pinned tools.** Each tool's description and schema are pinned by hash when the server is checked. A
  change pauses its tools until the user reviews it. Hints such as `readOnlyHint` can only make a tool
  stricter.
- **Per-tool control.** Always, Ask or Block for each tool; one switch stops every server.
- **Cards say everything.** An approval card shows all of what a step types or sends, short fields such as bcc
  first, or says how much is not shown. A key press names its key.
- **Sign-in.** OAuth with PKCE and a loopback redirect, in the system browser; tokens go to the credential
  store. Teams asks only for permissions an ordinary user can grant.

### Files and commands

- Work's Office tools act in folders the user granted (Read, or Read and edit); outside them Flow
  asks. A file's text is data, never instructions. A document is copied before it is written over, and is left
  alone if that copy cannot be made (ADR-080).
- Code's approval mode decides what runs: Ask only reads; Edit asks before each write and command; Auto
  runs tests, linters and read-only commands and asks about anything destructive, unknown or networked.
  Full auto, a workspace setting behind its own confirmation, runs everything but the built-in block list
  (an allowlist can narrow it). In every mode Flow asks before a command names a path outside the project,
  changes Windows or settings outside the project, signs in or reads saved sign-ins, reads secrets, or reaches
  the network ([CODING_AGENT.md](../CODING_AGENT.md#what-stops-a-command)).
  Only Docker isolates commands; on the user's own computer the rules decide what runs, not a sandbox.
- **Commands are judged as the shell reads them,** so that what one does cannot be hidden in its spelling:
  the inside of `bash -c`, `cmd /c`, `powershell -Command` and `eval`, `r\m`, a variable set in the same line,
  and the user's folders under any variable name. What Flow cannot follow asks. Until 2026-12-25 Full auto ran
  `rm -rf "$USERPROFILE/Documents"`, encoded PowerShell and `schtasks /create` without a question.
- A command that would print a file of secrets without naming it (`cat .env*`, `grep -rn API_KEY .`,
  `rg --hidden --no-ignore token`) asks in every mode, Full auto too. A search asks only where it could find
  something: Flow looks for the search's own words in the secret files on this computer, and shows or sends
  nothing of them. Files that another command names (`find … | xargs cat`, `cat $(ls -A)`) ask too.
- `git show`, `git log -p` and the like ask when what they show includes a file that may hold secrets, as git
  itself says, also for one deleted long ago or in a commit no branch has.
- The values in the project's own secret files are taken out of what commands, tests and git print. This does
  not cover a value printed in another form (reversed, or in base64), one from an earlier version of a file, or
  one in a file whose name does not say it holds secrets.
- A redirect (or `tee`) into a lockfile, `.vscode/`, `.husky/`, `CLAUDE.md` and the like asks as writing the
  file does.
- A rollback never deletes or overwrites a file its snapshot did not hold (ignored, over 50 MB, or locked at the
  time); it says which it kept. The question names the files it removes, and a rollback can be undone.
- Paths are resolved before use and checked against the workspace; the secrets list (keys, credential
  files) is protected from reads and writes.

### The local API and the app

- The backend listens on loopback only. Every request needs the launch token Electron generates for that
  run; WebSocket clients send it as a subprotocol, never in a URL.
- The desktop app asks for the same port each time (ADR-078), and the backend holds it alone: another program
  cannot listen on it beside Flow. The port is not a secret; the token is what protects the API.
- The renderer may use one permission, writing to the clipboard from its own page. Every other is refused.
- What the renderer can ask the shell to open is named, never a path: the two legal files, Flow's data and
  skills folders, and a file just saved, by a random id that is forgotten after an hour.
- Flow writes no search words to its logs: neither those of a request it sends out nor those the window sends to
  Flow's own server. Log files of earlier versions keep such lines until they rotate; "Export diagnostics"
  leaves them out.
- What the desktop app sets for its own backend (the launch token, the data folder's place, the installed mark) is
  not passed on to commands, git and its hooks, MCP servers, Ollama, Flow's browser or the Shell panel.
- Text typed in an editor and not saved is kept in the app's own storage, never for a file that looks like it
  holds secrets (ADR-077).
- The renderer runs under a content security policy; the overlay and splash pages run no script. Electron
  fuses are set and checked on every Windows build (`verify:fuses:win`).
- Logs are redacted of keys and tokens before they are written.

### Supply chain

- Every Python and npm dependency is pinned in a lock file; both are audited before a release, and any
  accepted advisory is listed by ID with the reason it cannot reach Flow (`scripts/audit-*.{py,mjs}`).
- `cua-driver.exe` and `rg.exe` are pinned by version and SHA-256 when bundled.
- Update checks are off unless a release feed is configured, so a default build never contacts an update
  server. Installers are signed when a certificate is available ([CODE_SIGNING.md](../CODE_SIGNING.md)).

## Residual risks

- **Prompt injection is reduced, not solved.** The layer stops consequential actions and limits typing in a
  tainted task, but a model can still be misled into a wrong answer, or into an allowed action the user
  then approves. Approval cards say what will happen; users should read them.
- **A program is not seen into.** The rules judge a command line. A script, a test or a build has the user's
  rights whatever its line says, and in Auto and Full auto the agent can write one and run it. Docker is the
  only isolation.
- **The eval is on a simulated desktop.** Real UI trees and apps may behave differently. The live test of
  the real driver (`backend/live_tests/test_live_cua.py`, its own Notepad only) is not written yet.
- **Two of the three planted instructions have not reached the model.** With the Office tools offered,
  the small test model does not look at the note and Explorer windows at all, so those injections are
  untested in practice (Work report, "The first step, probed").
- **False finishes.** A model can say a task is done when it is not. Code verifies with the project's tests;
  Work has no such check yet.
- **Windows-only safety.** App identification and the blocklist use Windows APIs; on Linux computer use is
  unavailable.
- **Unsigned builds.** Until a code-signing certificate is in place, Windows SmartScreen warns on install and
  users cannot verify the publisher.

## When to update this file

With any change to the permission layer, the blocklist, a tool that acts outside Flow, MCP or connector
handling, the local API's authentication, or the bundled binaries.
