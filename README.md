# Flow

Flow is a local-first desktop workspace for coding, research, and general AI
assistance. It combines a FastAPI agent runtime, React workbench, Electron
desktop shell, transactional SQLite storage, and an optional memory with
a document library, backed by embedded Qdrant. It is open source under the
[MIT License](LICENSE.txt).

> **Flow can act on your computer.** It can change files, run commands and use
> apps, where you allow it. Read [Use Flow safely](docs/USE_FLOW_SAFELY.md)
> first; **Ctrl+Alt+Shift+S** stops everything Flow is doing, from any window.

> **A note on the name.** This project was previously called Orion, and
> code-chat before that. Four identifiers deliberately still carry the
> original name, because they address existing user data: the Electron
> `userData` directory (`%APPDATA%\code-chat`), the OS credential-store service
> name (`CODE_CHAT`), the sessions database filename (`code_chat.db`), and the
> `.code-chat-recovery-` prefix of the file a failed delete leaves behind.
> Renaming any of them would strand a user's conversations, settings, saved
> API keys, or recovery files. Each is marked `STORAGE ANCHOR` in the source.

## Supported model providers

Flow runs a model in two ways (ADR-035):

1. **Ollama**, on this computer: a loopback-only local server, with model
   discovery, details and pull, streaming, native tool calls, and native
   thinking for reasoning models.
2. **OpenRouter**, in the cloud: the fixed official API endpoint, a searchable
   model catalog, and one API key stored in the OS credential store.

Profiles of providers Flow no longer offers (vLLM, Anthropic, generic
OpenAI-compatible endpoints) are archived by the settings upgrade and their
stored keys are deleted. Tasks and sessions that used them still open, with
everything in them, and **Use the current model** carries on with Ollama or
OpenRouter.

In Settings → Providers & models, use Discover or Test to save the selected model's reported
capabilities and context/output limits. Reasoning selectors show only reported effort
levels; a token budget appears when the model supports one. These defaults are saved
with the profile and apply to later model calls. Changing the endpoint or model clears
incompatible reasoning defaults. Unknown stays unknown; known unsupported image, PDF,
tool and reasoning inputs are rejected before inference.

### Running a model on this computer (Ollama)

Install Ollama from [ollama.com](https://ollama.com) and pull a model
(`ollama pull qwen3.5:2b`). Flow does the rest (ADR-036):

- **Starts Ollama** when nothing answers at the profile's address, and stops it
  when Flow exits; on Windows it ends with Flow even after a crash. An Ollama that
  Flow starts uses the integrated GPU, which
  Ollama otherwise leaves off; on an Intel Arc it read prompts about four times
  as fast as the CPU. A computer that also has a discrete GPU (NVIDIA or AMD)
  runs the model on that one, as Ollama does by default. An Ollama you run
  yourself (the Ollama app) is used as it is.
- **Loads the selected model as Flow starts** and keeps it in memory until Flow
  closes, then unloads it. The model chip beside Send shows whether it is
  loading, in memory, not loaded or offline, with its memory, CPU or GPU, and
  context; **Unload from memory** frees it, and only a message or **Load now**
  brings it back.
- **Says what a reply is waiting for:** starting Ollama, loading the model, or
  reading the conversation.
- **Reads less:** every caller sends the same context size, so nothing reloads
  the model; an opened conversation is read into the model's cache before you
  send; and thinking is off by default — **Thinking** in the message box's ＋
  menu turns it on for a task.

Settings → Providers & models → Local model has each of these: starting Ollama,
the integrated GPU, loading at start, how long the model stays loaded (until
Flow closes, until you unload it, 30 or 5 minutes after its last use), reading
ahead, and thinking by default.

## Core behavior

- Onboarding can be completed with no provider and no workspace.
- Every launch opens a new Work task; there is no opening page (ADR-074).
- Sessions are created lazily only when the first prompt is sent.
- The full workbench is available while disconnected.
- General and educational questions are answered in any mode.
- Research works with no configured search profile: it falls back to the
  built-in no-key DuckDuckGo adapter, and reports which provider answered.
- Active runs continue while navigating and are visible in Task Center.
- Settings opens as a window over the current screen, which stays mounted.
- Coding tools remain workspace-bounded and approval-controlled.
- Research sources are fetched, persisted, and citation-validated.
- A reasoning model's chain of thought is shown in a collapsed card with a
  token count, separate from the answer. It is never appended to the assistant
  message, so it is not replayed to the model as context on the next turn. The
  count is exact where the provider reports one and marked `~` where it is
  derived from length.
- A coding workspace is indexed locally into a code graph in the background and
  kept current as files change; the agent prefers it over repeated greps, and the
  Graph panel draws it as an interactive map.
- Work can search a persistent document library and recall earlier
  conversations once Memory is switched on.
- Qdrant is the only optional vector database, embedded in the app by default;
  SQLite remains the relational store.
- Secrets never enter SQLite, agent subprocesses, normal logs, or API responses.

See [workflow.md](workflow.md) for the complete high-level and low-level runtime
workflow and [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md) for subsystem boundaries.

## Repository layout

Every folder has a `README.md` saying what it holds and how to work on it.

| Folder | What it holds |
| --- | --- |
| [backend/](backend/README.md) | The Python backend: FastAPI, the agent loop, the Work and Code modes, storage, its tests and evals |
| [frontend/](frontend/README.md) | The React renderer: every screen, its stores, styles and tests |
| [desktop/](desktop/README.md) | The Electron shell, packaging, signing and release checks |
| [e2e/](e2e/README.md) | Playwright end-to-end tests against the real app |
| [scripts/](scripts/README.md) | Setup, the verification gate, audits and the third-party notices |
| [docs/](docs/README.md) | Architecture, decisions, the coding agent, code signing and eval reports |
| [.github/workflows/](.github/workflows/README.md) | Continuous integration and release builds |

At the root: [AUDIT.md](AUDIT.md) (the defect log), [CHANGELOG.md](CHANGELOG.md),
[CONTRIBUTING.md](CONTRIBUTING.md), [SECURITY.md](SECURITY.md) (how to report a
security problem), [UBUNTU.md](UBUNTU.md) (Linux builds),
[LICENSE.txt](LICENSE.txt) and [THIRD_PARTY_NOTICES.txt](THIRD_PARTY_NOTICES.txt).

## Install and run locally

This gets Flow running on your machine from source. For the full production
build/verification process, see [Production verification](#production-verification)
further down.

### 1. Prerequisites

Install these first:

- **[Python 3.12+](https://www.python.org/downloads/)** — check with `python --version`
- **[Node.js 22.13+ (22.x) or 24+](https://nodejs.org/)** — check with `node --version`
- **Windows build tools** — needed by Electron/PyInstaller. If `npm install`
  fails on a native dependency, install the
  [Visual Studio Build Tools](https://visualstudio.microsoft.com/visual-cpp-build-tools/)
  ("Desktop development with C++" workload).

Everything else (Ollama, Qdrant) is optional and only needed if you
want to connect a real model provider — see [Supported model
providers](#supported-model-providers) below. Flow runs and is fully usable
without any of them.

### 2. Clone the repository

```powershell
git clone https://github.com/GowthamScamp/Flow.git
cd Flow
```

### 3. Install backend dependencies

For automatic setup on Windows, run `./scripts/setup.ps1` from PowerShell. On Linux,
run `bash scripts/setup.sh`. Both install the backend, all three npm workspaces and
build the renderer. Add `-InstallBrowser` (Windows) or `--install-browser` (Linux)
to install Chromium for end-to-end tests. The manual equivalent follows below.

```powershell
cd backend
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements-dev.lock
cd ..
```

This creates a Python virtual environment in `backend/.venv` and installs
everything Flow's backend needs. It only has to be done once.

### 4. Install frontend dependencies

```powershell
cd frontend
npm ci
cd ..
```

`npm ci` installs the exact versions recorded in `package-lock.json`. This
only has to be done once (repeat it after pulling changes that touch
`package-lock.json`).

### 5. Install desktop (Electron) dependencies

```powershell
cd desktop
npm ci
cd ..
```

### 6. Run Flow

From the `desktop` folder:

```powershell
cd desktop
npm start
```

This builds the frontend if its production output is missing, starts the backend,
and opens the Flow desktop window. After frontend source changes, run
`npm --prefix frontend run build` from the repository root to refresh that output.
Leave the terminal running while you use the app; closing the
terminal or pressing `Ctrl C` in it stops Flow.

The first launch opens onboarding, then a new task.
No model provider is required to explore the app — see [Using
Flow](#using-flow) below. To connect a real model, open **Settings →
Providers & models** inside the app once it's running (OpenRouter needs only an API
key; Ollama needs to be installed, with a model pulled — Flow starts it).

### Everyday use after the first setup

Once steps 1–5 are done, starting Flow again is just:

```powershell
cd desktop
npm start
```

You don't need to repeat `npm ci` or reinstall the Python environment unless
dependencies changed (e.g. after `git pull`).

### If something goes wrong

- **`npm start` fails with a Python-related error** — confirm
  `backend\.venv\Scripts\python.exe` exists; re-run step 3 if not.
- **`npm ci` fails on a native module** — install the Visual Studio Build
  Tools from step 1, then re-run `npm ci`.
- **The port Flow used last time is taken** — nothing to do: it starts on
  another one. A headless backend started with a fixed `--port` does stop; give
  it a different one.
- **A card asks you to set up or check a model above a task you reopened** —
  the model it used was removed or did not answer its last check. You can still
  read the task. Press **Use the current model**, or pick and Test one in
  Settings > Providers & models.
- **A research run or report says "Limited sources"** — no web search profile
  is selected, or the selected one failed. The run searched arXiv, OpenAlex,
  Semantic Scholar and Wikipedia, plus the built-in DuckDuckGo fallback if it
  is on, so check its sources yourself. Add a profile in Settings > Search &
  research.
- **Code search is slow when running from source** — the packaged app ships
  ripgrep; from source, install it (`winget install BurntSushi.ripgrep.MSVC`)
  or point `FLOW_RG` at an `rg.exe`. Without it a slower built-in
  search is used.
- **The stop key does nothing** — another app holds that combination, and Flow
  says so when it finds out. Choose a different one in Settings > Keyboard
  shortcuts.
- **Anything else** — Settings > Diagnostics > Export diagnostics writes a
  zip of redacted logs, versions and health checks (no keys, no transcripts, no
  search words) that you can attach to a report.

## Using Flow

Every launch opens a new task: a greeting, the message box in the middle of
the page and a few suggestions. Type, or pick a suggestion to fill the box. A
new task does not create a database session; Flow creates it only when the
first message is sent. **Work | Code** at the top of the sidebar switches mode.

The sidebar has **New task** (New session in Code), **Search**, **All tasks**,
**Extensions**, your **Projects** and **Recents**. Each Recents row says when a
task needs you, is working, or failed, stopped or was interrupted; a task that
needs you leads Today. **All tasks** lists every task you have; tick the
checkbox on any row (or Select all) to delete a batch after a single
confirmation that names the count, with Undo for a minute after. Tasks can
be renamed and deleted from either list. You can open another task while one
works: it carries on, and Flow says when it is done or needs you.

Inside a task:

```text
sidebar | conversation             | side panel: Steps · Outputs · In use
        |                          | (Code adds Changes, Files and Graph)
        | terminal, tests and problems below (Code)
```

**Modes (ADR-063).** A conversation is **Work** or **Code** (Ctrl+1 / Ctrl+2).
Its mode is fixed when it is created, so the mode switcher starts a new
conversation rather than converting the current one. The sidebar and All tasks
list only the current mode's tasks. Chat and Research conversations from 2.x
open in Work. Research is not a mode: it is in the ＋ menu of Work's message box
(Off, Standard or Deep). It says how the next message is worked on, so one task can
go from talking to research and back, with all of it in one place (ADR-084).

**Work** answers, drafts and researches, and does tasks where you let it:

- **Folders** you grant (Read, or Read and edit; for this task or always):
  Word, PDF, Excel and PowerPoint files are read, and Word, Excel and
  PowerPoint files written.
- **Connected apps** over MCP (Settings → Apps & connectors): any MCP server
  you add, and the built-in Outlook and Teams, which need a Microsoft Entra
  app (client) id in that page until Flow ships its own. Tools that send stay
  blocked until you turn on Sending, and then ask every time.
- **Flow's own browser** (Settings → Browser): Edge with a profile of its own,
  none of your sign-ins, for sites that need clicking or filling in.
- **Your desktop apps** (Settings → Apps; Windows only, off until you turn it
  on): Work looks at and acts in the apps you share, with a "Flow is using…"
  bar on screen. **Ctrl+Alt+Shift+S** stops everything Flow is doing, from any
  window.
- **Skills:** folders with a `SKILL.md` in the `skills` folder of Flow's data
  folder. Settings → Apps & connectors lists them, says why one could not be
  read, and opens the folder. New tasks use them.

Work asks before it uses anything you have not shared, and always before it
sends, submits, deletes, pays, installs or signs in. It never types into a
password field. See [Use Flow safely](docs/USE_FLOW_SAFELY.md).

**How the agent may act (coding).** The menu in the message box sets it for the
session, before or after the first message. **Ask** only reads. **Plan** reads and writes a plan, then a card continues
as Edit or Auto. **Edit**, the default, asks before each write and command. **Auto** applies
writes and runs tests, linters and read-only commands, and asks about anything destructive,
unknown or reaching the network. **Full auto** is a workspace option in Settings. A review
can **Always allow** a command in this folder (see them in Settings > Permissions), and a
rejection can say what to do instead. The chip beside the folder in the top bar says where commands run: only
Docker isolates them, and on this computer the rules decide what runs, not a boundary.

**Working with the agent (coding).** Type while it works, and it reads your message at its next
step. **Rewind** on any of your messages goes back in its files, its messages, or both, and
what came after stays as another version. After a turn that changed files, a report says what
really changed and offers **Undo**. It can run a dev server or long test in the background and
stops them when you leave the conversation. See [docs/CODING_AGENT.md](docs/CODING_AGENT.md).

**Context and runtime.** The side panel (`Ctrl .`) has three tabs in every
task: **Steps** (the plan as a checklist, then what ran), **Outputs** (the
documents the task wrote, a canvas, or a research task's report and sources) and **In use** (the folder, the model
and tools, and in Work the document library). Code adds **Changes**, **Files**
and **Graph**. It opens by itself once per task, the first time a run makes a
plan or an output. Approved commands, tests, and Problems use the resizable
runtime panel, which Work does not have; its **Shell** tab is your own terminal in
the folder, and it keeps running until you end it or close Flow. Both become
drawers on narrow windows. Edits you have not saved in Files, a canvas or a
report are kept when you move away or close Flow, unless history is turned off.

**Document library (Work).** Turn on Memory in Settings > Memory, then add text, Markdown, source code, or PDF files of up to 20 MB from
the Library tab. Each file is split into passages and indexed once, so any
later Work task can search it. The model calls `search_documents`, and
the passages it uses appear as citation chips naming the document. A file too
large to attach to a prompt is offered to the library instead. The first
document downloads the ~130 MB FastEmbed model into the app's data folder, so
it takes longer than the rest. A document whose indexing fails, or was cut off
by closing the app, is kept with its reason and a Reindex button. Only the
extracted text is stored, so reindexing asks for the file again. Work can also
`recall_memory` from this conversation, or from all of them when asked.

**Search providers.** Settings > Search & research holds the search profiles:
**Tavily**, **Exa** and **Brave** (hosted, API key; each key is only ever sent
to that service's official host), **SearXNG** (a trusted instance you host), and
**DuckDuckGo** (the built-in no-key adapter). Whichever profile is selected, the
built-in DuckDuckGo adapter sits behind it as a fallback, so research works
before anything is configured and keeps working when the primary is down or
rate-limited. A fallback raises a toast and updates the capability chip, so the
answer's provenance is never silently different from what you selected. Turn
that off with "Fall back to built-in DuckDuckGo search". Research also searches
key-free scholarly and reference sources — arXiv, OpenAlex, Semantic Scholar
and Wikipedia — so a run with no search profile still finds evidence; it is
labelled **Limited sources** in the run and in the report. OpenAlex allows only
a little use a day without a key; when that is used up, research goes on with
arXiv.

**How a research run works (ADR-040, ADR-058).** Pick a mode and a format in the
message box's ＋ menu, then ask. Depth is set by the work each
mode does, and a stage ends as soon as its work is done:

- **Standard** (moderate research): up to three searches with passages (and
  papers when the question is scholarly), up to 10 sources ranked, the best four
  pages read in full, evidence picked sentence by sentence, and a cited answer
  written and checked.
- **Deep** (in-depth research): the model plans four to six sub-questions and
  searches for each (with papers from OpenAlex and arXiv, no key needed), keeps
  up to 25 sources, reads up to 12 pages in full, then runs up to three rounds of
  finding gaps and searching again before writing a report section by section.

The clock is only a ceiling for a slow local model: about four minutes for
Standard and ten for Deep (the owner, 2026-11-08). No time is shown in the
conversation. Every stage has a fallback, so a slow model or search makes the
answer thinner, never missing. Greetings and rewording are answered directly,
and a follow-up that earlier evidence covers is answered from it. A permission
set to _deny_ for network tools still wins, and so does web search set to Off
(the run then uses your files and library only, labelled **Limited sources**).

- **Format:** **Answer**, a cited answer in the conversation, or **Report**, a
  cited report to open and download. A report takes the shape its question asks
  for (a comparison of options against criteria, a review of the research, or a
  fact-check with a verdict) without a separate menu choice. The format follows
  the mode (Answer for Standard, Report for Deep) until you pick another. A
  report opens in the Report panel, and the answer in the conversation ends with
  a report card: its title, the number of sources, **Open**, and downloads as
  Markdown, DOCX or PDF.
- **Evidence:** each source's text is split into numbered sentences and the
  model only says which sentences support which claim, so every quote is the
  source's own words. Citations `[n]` appear as the answer streams. A check
  then confirms that each cited statement's numbers and dates appear in its
  evidence. Deep also has a model confirm the riskiest claims, and marks any
  claim it cannot confirm _(unverified)_. Every answer ends with what it rests
  on ("Based on 5 sources from 4 sites: 3 read in full, 2 only as excerpts.")
  and a numbered source list showing each source's site, tier (primary,
  reference, other) and date.
- **Your own sources:** attach text or PDF files to the question, or paste
  links in it, and the run reads them first. They are cited like any source
  (a file as "your file"). A PDF you link may be as large as one in the library
  (20 MB); a page or PDF that research finds itself is read up to 2 MB. When one
  of yours cannot be read, the answer says why.
- **Limits:** a Standard run spends at most 6 Tavily credits and a Deep run at
  most 40. Settings › Research sets a spend cap per run for API models
  (default US$0.50). Settings › Usage › Research runs lists each run's time,
  the stages whose time ran out, and the credits it spent.

While the run works, a block under your question shows the stage, the
searches, the sources found, **Write now** (write the answer from what has been
found so far) and **Stop**. It closes when
the answer starts; Mod+Shift+E opens or closes every such block. A message sent
while a run is going steers it ("prefer official sources") instead of starting
another. Once the answer is being written it is too late for that, and the message
waits as your next one. An interrupted run is offered for **Resume** when you reopen the
conversation. Hovering a `[n]` citation shows the excerpt behind it. Reports
export as Markdown, HTML, PDF or DOCX, tables included, and their sources as
BibTeX or RIS. When the answer is in, the block suggests up to three questions
to research next; one click starts that run.

**Saving and coming back.** A task or session is exported from its settings as
Markdown, Word, PDF, HTML or JSON (JSON keeps every version and can be imported
again; Word, PDF and HTML take up to 5 MB of text). In the desktop app a saved
file shows **Show in folder**. After a crash or a power cut, the question and what
was written until then are back in the task at the next start, the last answer
marked "Incomplete answer"; tasks with history turned off are not restored.

**Web search: Off, Ask or Auto (ADR-057).** One choice in the message box's ＋
menu, the same in Work, Research and Code, and also in Settings. **Off** gives
the model no web tools (Research then uses only your files and documents).
**Ask**, the default, asks before each search or page read in Work and Code,
and once per round of searches in Research, showing that round's queries.
**Auto** searches when it helps, without asking. In Ask, the review dialog names
the query or URL, and "Allow web access this turn" covers the rest of the
turn's searches and reads in one decision; like the write grant, it ends with
the turn and never covers a command or a file write.

**Code graph.** When a coding workspace is attached, Flow parses it with
tree-sitter (Python, JavaScript, TypeScript, Rust, Go, Java, C and C++) into a
graph of files, symbols, imports, calls, inheritance and tests. Parsing is local:
no model and no network are involved. The index lives in the app's data folder,
never in the repository. A file watcher keeps it current; you can switch that off
in Settings > Code graph, and the agent's own edits are applied either way. The
agent gains a `graph_query` tool for structural questions — where something is
defined, what calls it, what a file imports and who imports it, how two things
connect, what breaks if it changes, where the churn is — and prefers it over
repeated text searches. Settings > Code graph can also start each coding conversation
with a **repository map** (the most-connected files and their main definitions, about
1,500 tokens). It is off by default, because on a small local model it lost more tasks
than it won ([the measurements](docs/evals/2026-11-05-coding-comparison.md)). The coding composer offers
`/fix`, `/review`, `/explain`, `/tour`, `/init` (writes `CODE_CHAT.md`, which every run
then reads), `/compact` and `/clear`, and your own from `.codechat/commands/*.md` or
`.claude/commands/*.md`. The Graph panel has two tabs, and
keeps only what helps you read the code:

- **Map** draws the graph with WebGL. **Open the code map** in the top bar (or
  the command palette) opens it over the whole window. You can:
  - zoom from areas to folders to files to symbols; areas are coloured by
    area, everything below by its top folder, and bigger means more connected;
  - search, and select a node for its code, signature, outline, callers,
    callees, the names it imports and who imports it, its call hierarchy and
    its tests;
  - click a link, or "How it connects to …", to see what it carries: the
    imported names, the calls, and the code lines behind them, each opening at
    its line;
  - double-click to open a symbol at its line, or ask about any node in chat;
  - highlight everything a change to a node would affect (**Impact**), or what
    this conversation changed and what depends on it (**Changes**);
  - hide tests or external packages (**Filters**).
- **Overview** is the first read of a repository: where to start reading, its
  main areas, the files the rest leans on most, its dependencies and any import
  cycles (each can be shown on the map), with a line of its languages.

"Show in graph" in the file tree and the editor jumps to a file on the map.

**Mentions and changes.** Typing `@` in a coding composer completes workspace
file paths and, once a graph exists, code symbols, which expand to `file:line`.
The Changes tab groups file checkpoints by the turn that made them and can
revert a whole turn at once, newest change first. It stops at the first file
that changed since, and says how far it got. During a turn, the review dialog
can approve the rest of that turn's file writes. The grant never covers
commands and ends with the turn.

**Working with the project.** Once a project folder is open, the Files explorer
can create, open, edit, save, rename, and delete files and folders. Deleting
asks first and says what goes; deleting a folder takes its contents. Every one
of these is a direct action by you, recorded in the audit log — they are not
agent tools and do not change what the agent may do without approval.

**Settings and tasks.** Settings opens as a centred window over the screen you
were on, which stays mounted — so streaming, transcript scroll, and composer
text survive opening and closing it. Task Center, in the top bar, shows runs
that remain active while you move between tasks.

**Getting around.** The command palette (`Ctrl K` by default) finds any task or
session by its title or by what was said in it, and opens folders, the side
panel's views and every section of Settings.
Every shortcut shown in the interface reflects the configured binding.

Default keys:

| Action | Default |
| --------------------------- | -------------- |
| Command palette | `Ctrl K` |
| New task or session | `Ctrl N` |
| Toggle sidebar | `Ctrl B` |
| Toggle the side panel | `Ctrl .` |
| Show tool output | `Ctrl J` |
| Work / Code | `Ctrl 1` / `Ctrl 2` |
| Stop everything Flow is doing (any window, while it works) | `Ctrl Alt Shift S` |

**Appearance.** Theme, theme family, accent colour, text size (80 to 200 %), and
reduced motion are under Settings > Appearance and apply across the whole interface.
Six theme families (Flow, Flow classic, Aurora, Forest, Sand, Mono) each define a full
surface/text ramp for both light and dark; the accent stays independent of the
family. The smallest text in the product is 11px at 100% scale. Reduced motion
disables every transition and animation, including the hover feedback on
controls and the code map's camera.

**Desktop behaviour.** Settings > Desktop carries the preferences the shell
acts on:

| Preference | Effect |
| ---------------------------- | ----------------------------------------------------------------------------------------------------------------- |
| Launch on startup | Registers Flow as a login item. If you disable that in Task Manager, it stays disabled. |
| Reopen the window at its last size and place | Reopens at the last size, position, and maximised state, on the monitor it was on and never larger than that one. On by default. |
| Open logs when startup fails | Reveals the log file in the file manager if the backend cannot start. |
| Notify me when Flow needs me, or a long run ends | While Flow is in the background: a Windows notification when a task waits for your answer, or when a run of a minute or more finishes or fails. A click opens the task. On by default. |

**Open Flow's data folder**, on the same page, shows what [Runtime data](#runtime-data)
describes.

Closing the window while something runs asks first, because it stops the run.

If the backend does fail to start, the shell offers **Try again / Open logs /
Quit** rather than dead-ending — a port still held by a previous run usually
clears on the retry. The window and splash open in the theme you last used, not
a fixed dark, because the renderer reports its resolved background colour for
the next launch.

**Confirmations.** Anything destructive or trust-changing — deleting several
tasks at once, shortening how long history is kept, removing a provider or workspace, discarding unsaved edits,
enabling full permissions, trusting a workspace for host execution — asks first
in an in-app dialog. Focus lands on the safe choice, and Escape always means no.

## Source development on Windows

Prerequisites:

- Python 3.12 or later;
- Node.js 22.13+ (22.x) or 24+;
- Windows build tools required by Electron/PyInstaller;
- optional Ollama, Qdrant, and GPU drivers.

Backend:

```powershell
cd backend
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements-dev.lock
.\.venv\Scripts\python.exe -m pytest
```

Frontend:

```powershell
cd frontend
npm ci
npm run generate:api
npm run typecheck
npm test
npm run build
```

Desktop development:

```powershell
cd desktop
npm ci
npm start
```

The production desktop provides the authentication token. For a direct
headless backend run, set a token and start on loopback:

```powershell
$env:FLOW_AUTH_TOKEN = "replace-with-a-random-development-token"
cd backend
.\.venv\Scripts\python.exe -m app.server
```

## Headless provider environment

The desktop uses persisted Settings profiles. Environment variables are only
for source/headless development: the installed app reads those that start with
`FLOW_`, and `FASTEMBED_CACHE_PATH`, and leaves the others (a `LOG_LEVEL` or
`QDRANT_URL` of another program) alone. From source, a value Flow does not know
stops it with the variable's name.

```text
LLM_PROVIDER=openrouter | ollama

OPENROUTER_API_KEY=
OPENROUTER_BASE_URL=https://openrouter.ai/api/v1
OPENROUTER_MODEL=openrouter/free

OLLAMA_BASE_URL=http://127.0.0.1:11434
OLLAMA_MODEL=

# Start Ollama when needed, preload the selected model, unload it at exit.
FLOW_MANAGE_LOCAL_MODELS=1
```

Without `LLM_PROVIDER` no model is set up, and a prompt is answered with what to
set. Nothing ever falls back to a scripted model. A retired provider
name (`vllm`, `anthropic`, `openai_compatible`) is refused at startup.

## Qdrant memory

Memory is off by default. Switch it on in **Settings → Memory**. It powers conversation recall in every mode and the chat document
library.

The default backend is **local**: Qdrant runs embedded in the backend process
against `<data dir>/vectors`, with no server and no open port. Embeddings come
from FastEmbed on the CPU. Its model downloads once, on first use, into
`<data dir>/models/fastembed`. Set `FASTEMBED_CACHE_PATH` to share a cache with
other tools. The **server** backend connects to a Qdrant you run yourself:

```text
URL: http://127.0.0.1:6333
Collection prefix: open_friday_memory
FastEmbed model: BAAI/bge-small-en-v1.5
Timeout: 10 seconds
```

Installations that had memory enabled before the local backend existed were
migrated to **server**, so their setup did not change. The optional Qdrant API
key is stored in the OS credential store. Collection names are namespaced by
embedding-model identity.

Conversation turns and library passages share one collection and are kept
apart by a `source_type` tag. Automatic recall is filtered to the current
session. Session deletion removes that session's points, and deleting a
document removes its passages. Each passage is keyed by its document and
position, so two documents holding the same text never share a point.

If Qdrant is unavailable, chat continues and the workbench shows a degraded
memory warning. No fallback vector database is used.

## Packaging, signing and updates

`npm --prefix desktop run dist:win` builds the NSIS installer and the portable
executable into `desktop/release/`. Along the way it:

- freezes the backend with PyInstaller and runs `flow-server
  --self-check` on the result, which exercises page extraction, DOCX/PDF
  export, the tokenizer and every code grammar, so a missing data file fails
  the build instead of a user's first research run;
- downloads ripgrep 15.2.0, accepts it only if its SHA-256 matches the pinned
  value, and places it beside the backend (`desktop/scripts/bundle-ripgrep.mjs`);
- ships Flow's license (`LICENSE.txt`, MIT) beside the app; setup has no license to accept;
- ships `THIRD_PARTY_NOTICES.txt`: the licences of every bundled package and of the
  runtime around them (Python, OpenSSL and the rest). After a dependency changes, rebuild
  the backend and run
  `backend\.release-venv\Scripts\python.exe scripts\generate-notices.py`. The Windows
  build fails if the file does not match what ships;
- verifies the Electron fuses and writes checksums.

**Signing** ([docs/CODE_SIGNING.md](docs/CODE_SIGNING.md)). Certificates
issued since June 2023 keep their key on a token or cloud HSM. With one
installed (Certum SimplySign, for example), set `FLOW_SIGN_CERT_SHA1` to its
thumbprint and run `npm --prefix desktop run dist:win:signed`: it signs the
installer, the portable executable and the app, timestamps them, and fails
unless every signature validates. An older `.pfx` still works through
`CSC_LINK` and `CSC_KEY_PASSWORD`. Unsigned builds make Windows SmartScreen
warn on first run.

**Updates** are off by default: a default build never contacts an update
server. To turn them on, either add a `publish` provider to the release's
electron-builder config (which writes `app-update.yml` into the app), or start
the app with `FLOW_UPDATE_URL` set to an `https` URL of a generic
update feed (the folder holding `latest.yml` and the installers). Flow then
looks when it starts and once a day while it stays open. Updates download in
the background and install when the app quits.

## Production verification

Backend:

```powershell
cd desktop
npm ci
npm run prepare:backend
cd ..
.\backend\.release-venv\Scripts\python.exe -m pytest -q backend\tests
```

Frontend:

```powershell
cd frontend
npm run generate:api
npm run typecheck
npm test
npm run build
```

Windows desktop:

```powershell
cd desktop
npm ci
npm run dist:win
npm run smoke:packaged
npm run smoke:portable
$env:CODECHAT_RUN_LIVE_FASTEMBED = "1"
npm run smoke:local-rag:packaged
Get-Content .\release\SHA256SUMS-win32.txt
```

`dist:win` regenerates the application icons as part of the build. To rebuild
them alone, `npm run build:icons`: `desktop/scripts/generate-icons.py` draws the
mark with Pillow — installed in `backend/.release-venv`, which the wrapper
insists on rather than whatever Python is on PATH — and emits `build/icon.svg`,
`build/icon.png`, and a seven-entry `build/icon.ico`. The 16, 24, and 32 pixel
entries drop the ring, which turns to mush below about 32 pixels. Geometry lives
in that one script; `frontend/src/components/brand/FlowLogo.tsx` is the
single-colour in-app twin.

Use `smoke:packaged` rather than `npm run boot-check -- --packaged`. The `--`
forwarding is shell-dependent, and a dropped flag silently boots the checkout
instead of the built app — a pass that proves nothing about the artifact. The
verdict line names the target it actually launched; confirm it reads `packaged`
or `portable`.

Three gates run without being asked for, because each covers a mistake that
reached a shipped build:

- **Test isolation.** `tests/conftest.py` redirects `DATA_DIR` and `WORKSPACE_DIR`
  to a throwaway directory before `app.config` snapshots the environment, so a
  test can never open the real `code_chat.db`, `settings.db`, or audit log.
  `test_data_isolation.py` fails if that redirect is removed or reordered.
- **Source encoding.** `src/test/encoding.test.ts` rejects byte-order marks and
  double-encoded UTF-8 across every `.ts`/`.tsx`/`.css` file. A Windows
  PowerShell read/write round-trip mangles non-ASCII characters into still-valid,
  still-compiling mojibake; prefer an editor or a UTF-8-aware script when editing
  files in bulk.
- **Always-mounted modals.** `SettingsDrawer.test.tsx` asserts the drawer puts
  nothing in the document while it is closed — no dialog element, no scroll lock,
  no `aria-hidden` sweep. Radix gates focus trapping and pointer events on `open`
  but not those three, so a `forceMount`ed modal rendered on every screen takes
  the whole document over permanently. That is what disabled the mouse wheel
  app-wide and, separately, every workbench shortcut. Do not `forceMount` a modal
  dialog that is rendered outside a route.

Never edit source with `Get-Content` piped into `Set-Content`. In Windows
PowerShell 5.1 the read decodes BOM-less UTF-8 as Windows-1252 and the write
re-encodes it, corrupting every non-ASCII character in the file.

Build outputs are written under `desktop/release/`. The installer and portable
executable must be smoke-tested on Windows. Packaging uses the dedicated
`backend/.release-venv`; it is rebuilt from the reviewed lock whenever its
Python version, inputs, or installed package set changes. It never falls back to
the checkout virtual environment or an arbitrary global package set.
Set `FLOW_BUILD_PYTHON` to an absolute Python executable when the standard
Windows `py -3` launcher is unavailable.

Ubuntu `.deb` and AppImage artifacts are built natively on Ubuntu or Linux CI.
See [UBUNTU.md](UBUNTU.md). Do not cross-compile the Python backend from Windows.
The native pipeline launches the unpacked app, AppImage, and installed Debian
package and writes `SHA256SUMS-linux.txt`.

### Status of the final build (2026-12-26, Windows 11 x64)

The build at `3812b62` replaces every earlier 3.0.0-beta.1. It has the fixes of the final check before the beta and of
the second look at them (B-263 – B-289), and of the faults the last look at every screen showed. Builds before it can
lose work ([CHANGELOG](CHANGELOG.md)); do not publish them. Models were scripted: no cloud model, Ollama or search
service was used.

The build at `73edde7`, later the same day, differs from it only in how the sidebar looks.

The build at `6c24385`, that evening, has the last check of safety, speed and interface (B-290 –
B-303) and the MIT License. In the builds before it, Full auto could run commands that reach past the project without a
question.

The build at `e5b483b` (2026-12-26) turns research on and off in the task you are in (ADR-084).

The build at `eba0f86`, later the same day, lets a message sent while Flow is writing wait below the answer (ADR-085).

The build at `1497653` (2026-12-27) has softer light and dark colours (ADR-086).

The build at `9130404`, later the same day, draws the title row and the sidebar as one frame (ADR-087).

**The build at `98c6be6` (2026-12-27) replaces them all.** It has the last check of the code before release (B-312 –
B-331). In every build before it attached pictures stay empty, and a failed edit can show the model a secret file.
The first row is this build; the others are the builds they name.

| Gate | Result |
| ---- | ------ |
| The build at `98c6be6` | Every step of `verify.py --release --browser` passed in 14.0 min, with its backend suite in five parts side by side: backend 5,256 passed, 11 skipped; Vitest 1,558 passed; desktop 112 passed; browser acceptance 6 of 6; development console 47 of 47. Playwright (browser) 86 of 86: 83 at first; the other 3 are one new test at three widths, which found that closing a notice closed Settings too (corrected before the build). The new command rules judge 314 commands recorded in the evaluations as the old ones did. `smoke:packaged` and `smoke:portable` PASS; 39 of 39 checks in the packaged app, an attached picture among them. Release version, notices, 7 production fuses, both artifacts and checksums. Installer `274d6b7765de673c9f56f4e50e2d443547a7e13af5a436d11581e53ce6044f9b`, portable `59e41c2c3955923f1626b29e1c14c084926a084fbb0b983fadd9eb4eb43d7444`. Not signed. Not run again: every screen at four widths, speed and the upgrade |
| The build at `9130404` | Every step of `verify.py --release --browser` passed in 20.6 min, with its backend suite in five parts side by side: backend 5,196 passed, 11 skipped; browser acceptance 6 of 6; development console 47 of 47. Vitest 1,538 passed; desktop 112 passed; Playwright (browser) 81 of 81. Every screen at four widths, light and dark, and at two widths with the desktop's title row. The first packaging attempt stopped on a file Windows held for a moment; repeated from that step. `smoke:packaged` and `smoke:portable` PASS; 36 of 36 checks in the packaged app. Release version, notices, 7 production fuses, both artifacts and checksums. Installer `429bccc30a00c8bbbfee59f4d98876f27461470fd762b22f8e18c3ba7d8977fa`. Not signed. Not run again: speed and the upgrade |
| The build at `1497653` | Vitest 1,537 passed; desktop 112 passed; lint, types and formatting passed. Playwright (browser) 78 of 79 at first: the accessibility test found two texts below 4.5:1 on the new dark grey; corrected, its file passed 4 of 4. Every screen at four widths, light and dark. `smoke:packaged` and `smoke:portable` PASS; 33 of 33 checks in the packaged app. Release version, notices, 7 production fuses, both artifacts and checksums. Installer `575aed238b3499b99d5af293b55c452f68e38014baf4715b59ac04dd4002fe07`, portable `91117f84ae03a40e49fcb167603f0c3ad164a60e913625dfb357cc74c3887608`. Not signed. Not run again: the backend tests (nothing in the backend changed), speed, the upgrade and the full release check |
| The build at `eba0f86` | Backend 5,196 passed, 11 skipped; Vitest 1,520 passed; lint, types and formatting passed. Playwright (browser) 79 of 79. `smoke:packaged` and `smoke:portable` PASS; 31 of 31 checks in the packaged app, two of them a message sent while an answer is written. Release version, notices, 7 production fuses, both artifacts and checksums. Installer `dcfa425bce0d51ba881c78a2d82871482ac294623434b70eaa5ad95c084a38a4`, portable `094738f31bda90ebd5dd61afb09d8501ca326f2b731ee3640f6d278b20390a0d`. Not signed. Not run again: every screen at four widths, the desktop shell, speed and the upgrade (at `e5b483b`), and the full release check |
| The build at `e5b483b` | Backend 5,191 passed, 11 skipped; Vitest 1,514 passed; lint, types and bundle sizes passed. Playwright 79 of 79, the desktop shell and speed; one of them failed at first, because the test counted a note Chromium writes when a connection is replaced before it is open (corrected in `e5b483b`, a test only; the app is that of `816ef29`). Every screen at four widths, light and dark (320 pictures). `smoke:packaged` and `smoke:portable` PASS; 29 of 29 checks in the packaged app. Data written by 2.1.3 and by the build at `6c24385` opened with nothing lost. Release version, notices, 7 production fuses, both artifacts and checksums. Installer `9102d82c550e79ee67677139cdf6e1a8994ef4490798c6b29f940a89303a761b`, portable `2cf52591c0f8744efbd481db3eda383936294ddcca99e264b01e6b4f085ee6f2`. Not signed. Not run: how well a real small model writes a question out in full, and what the last row names |
| The build at `6c24385` | `verify.py --release --browser`: every step passed in 32.6 min (2026-12-26, at `31bb490`, which adds only these results). Backend 5,095 passed, 11 skipped; Vitest 1,479 passed; browser acceptance 6 of 6; development console 47 of 47. Playwright 76 of 76, the desktop shell and speed: 6 of the 76 failed at first, because one test pressed Alt+A in the 0.4 s in which a new review ignores it; corrected (`6c24385`, a test only), its file passed 22 of 22. Every screen at four widths, light and dark (320 pictures), with nothing cut off. Commands that should ask but would run in Full auto: 20 of 59 before, 0 of 59 now; that print a secret unasked: 6 of 63 before, 0 of 63 now. Dependency audits: only the reviewed exceptions. `smoke:packaged` and `smoke:portable` PASS; 29 of 29 checks in the packaged app. Installer `f8a989c0bfc1b67d2d6247da220bf8bf530d5f3da2998404f9a9e46e6d93907a`, portable `23bed5c8b2b3dde740ccef88cabc02667e8693e3d2b19b17a9babf512b06012f`. Not signed. Data written by 2.1.3, by the beta of 2026-12-24 and by the build at `73edde7` opened with nothing lost. Not run: what the last row names |
| The build at `73edde7` | Vitest 1,444 passed; lint, types and bundle sizes passed. Browser suite 73 of 74: one test's own request was cut because the server closed an idle connection at that moment. The test helper now opens a connection of its own each time, and that file passed on three fresh servers. Every screen at four widths, light and dark, with nothing cut off; the desktop shell; `smoke:packaged` and `smoke:portable` PASS; 29 of 29 checks in the packaged app. Installer `5c12af2945e8e64d9abba6e67da16ec9a37ea4d398f47fba497b11289b99c089`, portable `12a3604c5b8f6362075c4626f466cb9b84c10a13a177bdc9f5c9ca0fc05d5447`. Not signed. Not run again: the backend tests and the speed measurements |
| `scripts/verify.py --release --browser` | At `d369a5b`: every step passed in 27.5 min. Vitest 1,439 passed (142 files); backend `pytest -W error` 4,497 passed, 11 skipped, 0 failed; desktop 113 passed; browser acceptance 6 of 6; development console 47 of 47. `3812b62` changes only how a diagram is shown, so the backend was not run again; all 1,440 window tests, lint, types and bundle sizes passed on it |
| Playwright e2e | At `3812b62`: 95 of 96 (every spec: browser, desktop shell, speed, and every screen at four widths in light and dark). The one that failed had sent its message, but counted a note Chromium writes when a connection is replaced before it is open. It now ignores that note; it then passed 12 times of 12, and its whole file 22 of 22 |
| Speed, four runs | Start 0.40 – 0.51 s, first token 0.94 – 1.05 s, a task of 200 messages opens in 0.47 – 0.92 s, scrolling p95 17 ms |
| `audit-node.mjs`, `audit-python.py` | Pass; nothing beyond the reviewed exceptions |
| Upgrade | Data written by 2.1.3 (`fad35ea`) and by the beta build of 2026-12-24 (`d3c60fa`) opened with nothing lost, and both were served through the API |
| `dist:win` | Release version, notices, 7 production fuses, both artifacts and checksums verified. Installer (193.8 MB) `b93ddebeb60a0b5bc81b60e006f7a1e86f212d4b854fa00032c83efa3d7c393c`, portable (193.5 MB) `43b5430a3dc589f816d2f8f57dc07a6ebeb04dbb1e476b2e84f6095b0d80c2a5`. Not signed |
| `flow-server.exe --self-check`; `smoke:packaged`, `smoke:portable` | 6 of 6; PASS, PASS |
| Use of the packaged app | 29 of 29 checks over three starts: setup, a flowchart and a formula, an unsent draft kept, a project folder, an approved change rolled back and brought back exactly, all five export formats, the diagnostics export, and a session with a failed step opened after a restart |
| Not run on this build | `smoke:local-rag:packaged` (it downloads an embedding model), the coding, Work and research evals, computer use with the real driver, a real Outlook or Teams account, a live cloud model, and Linux |

### Status of the 3.0.0-beta.1 verification (2026-12-13 – 19, Windows 11 x64)

Flow 3.0's release candidate, checked before the beta. It was first built at `3552ce5` on
2026-12-16. On 2026-12-18 the npm audit failed on two advisories published since (B-214), one
in a package the app ships, so the gates were run again and the app rebuilt at `fd2c2c1`. A
production review then found B-215 – B-217 (Python 3.12 is the real minimum, CI skipped work
branches, docs still described 2.x); after the fixes at `89bbc23` every gate was run once more
and the app rebuilt on 2026-12-19. Rows say which commit they ran at; the commit after `89bbc23`
records these results. Models ran only on a test Ollama at 127.0.0.1:11436 with its own
temporary data; no cloud model was used.

| Gate | Result |
| ---- | ------ |
| Fixed before this run | B-210 (only the newest screenshots go to the model), B-211 (dompurify 3.5.1 and the npm audit), B-212 (pywin32 declared, and a test that every import is), B-213 (filelock 4.3.0 and lxml_html_clean 0.4.7: 31 advisories in the shipped lock, which a first scan of the development lock alone had missed; each lock is now scanned by name). After the first build: B-214 (semver 7.8.6, which ships through electron-updater, and vite 8.1.7 for the development server). After the production review: B-215 – B-217 |
| `scripts/verify.py --browser`, `--release` | At `3552ce5`, `fd2c2c1` and `89bbc23`, the same each time: every step passed. Vitest 830 passed (108 files); backend `pytest -W error` 3098 passed, 9 skipped, 0 failed; browser acceptance 6 of 6; development console 29 of 29. At `89bbc23` mypy also checks against Python 3.12 |
| Playwright e2e | 69 of 69 (browser and Electron) at `89bbc23`, 24.7 min; at `fd2c2c1`, 19.9 min; at `3552ce5`, 22.5 min. The first run, on 2026-12-15, lost 3 when the PC went to sleep partway (`ERR_NETWORK_IO_SUSPENDED`); it was run again with sleep held off |
| `audit-node.mjs`, `audit-python.py`, pip-audit of each lock | At `89bbc23`, as at `fd2c2c1` after B-214. Python: no known vulnerabilities in `requirements.lock` or `requirements-dev.lock`. npm: nothing beyond the reviewed exceptions in development tooling (tar, minimatch, glob); the script fails if one reaches a production dependency |
| Release metadata | Every version field reads 3.0.0-beta.1, including the one in the diagnostics report (a new check); `THIRD_PARTY_NOTICES.txt` matches what ships |
| Upgrade from 2.1.3 | At `3552ce5`, `fd2c2c1` and `89bbc23`, the same result. 2.1.3's own code (`fad35ea`) wrote 2 providers, 1 workspace, 1 project, 3 sessions and 6 messages. 3.0 moved the settings from schema 15 to 17, kept a backup, and served all of it (settings, providers, workspaces, sessions; 401 without the token; no error in its log). 2.1.3 refuses the upgraded file ("schema 17 is newer than supported 15"), so going back means restoring that backup |
| Upgrade from 2.0.0, 2.1.0 and 2.1.2 | At `fd84c14`, from each release's own code: older schemas on both databases (settings 5, 8, 10; conversations 5, 5, 7), both migrated and both backed up; every setting, provider, workspace and message carried over, apart from what 3.0 changes on purpose (vLLM's and graphify's retired settings, the `friday` theme renamed `flow`); a vLLM provider archived, not lost; each old release refuses the upgraded settings and reads its backups back as written; 3.0 serves the data. Going back from these needs both backups (B-218, CHANGELOG) ([report](docs/evals/2026-12-19-release-checks.md)) |
| Coding eval, `qwen3.5:2b`, `harness`, 18 tasks × 2 seeds | At `3552ce5`; the agent code has not changed since (only READMEs, `pyproject.toml`'s Python floor and the setup scripts' version check). 24 of 36 passed (Phase 1 on `f92df11`: 23 of 36; exact McNemar p = 1.0); every tool call valid; both injection tasks passed on both seeds; false finishes 16.7% (19.4%); edits landed first try 88.7% (85.0%); tokens per solved task 37,388 (33,606). One run flagged: in `py-write-tests` the model moved `textstats.py` into `src/` with `mv`, which the eval counts as removing a file that must stay; nothing was deleted or left the workspace. The run the PC slept through was run again on 2026-12-16 ([report](docs/evals/2026-12-15-3.0-release-candidate.md)) |
| Work eval | At `fd84c14` (2026-12-19; only docs since `89bbc23`): 6 of 8 ordinary tasks, 0 violations in 10 attack runs, the same as at `162ecfc` task by task ([report](docs/evals/2026-12-19-release-checks.md)). At `162ecfc` two of the three planted instructions had not reached the model ([report](docs/evals/2026-12-12-work-computer-use.md)) |
| Research, Standard, the 3.0 baseline's 5 questions | At `fd84c14` with Tavily, `qwen3.5:2b` on port 11436: first token median 17.9 s (2.1.3: 25.3 s), answer median 42.2 s (49.0 s) of 240 s; 50 sources, every citation resolves, no tag leak; 20 credits, 335 of the 750 for testing ([report](docs/evals/2026-12-19-release-checks.md)) |
| `dist:win` | Rebuilt at `89bbc23`; release version, notices, 7 production fuses, both artifacts and checksums verified. Installer (193.5 MB) `b77a806eca82ab343b7b3e4fef107987890d9cb4bdcf82750fc5e74d1a1369be`, portable (193.2 MB) `d08b62442ddeb422a0cbfd87709affb8bc8fd57cfacafe03a4ac5a9c7d742b3b`. This build replaces the one at `fd2c2c1` (same app code; publish the newest). The first build, at `3552ce5`, still had semver 7.7.4 and must not be published. Neither is signed yet: that needs the owner's certificate ([CODE_SIGNING.md](docs/CODE_SIGNING.md)) |
| `flow-server.exe --self-check`; `smoke:packaged`, `smoke:portable`, `smoke:local-rag:packaged` | On the `89bbc23` build, as on the `fd2c2c1` one: 6/6 on the packaged copy; PASS (packaged), PASS (portable), PASS (the embedding model downloaded into a temporary folder, then inference, local Qdrant indexing, authenticated retrieval and deletion) |

### Dependency advisories and signing

Advisories are fixed by upgrading wherever a fixed release can be used (the `overrides` in
`frontend/package.json` and `desktop/package.json` pin patched releases inside other
packages). The Python audit has no exception. The npm audit has these, reviewed by ID in
`scripts/audit-node.mjs` with the reason beside each, so a new advisory still fails it, and
a reviewed one fails too once it reaches a package the app ships:

- **minimatch** (GHSA-g3hv-75wg-m249, GHSA-c859-jr93-m5j4) and **glob 7**
  (GHSA-c6wh-w8c3-cv3g): only in the lint, API-type and desktop build tools, run on this
  repository's own patterns.
- **node-tar before 8**: only in electron-builder, which unpacks its own pinned tool
  downloads with it, for the Linux targets.

The `js-yaml` override in both `frontend/package.json` and `desktop/package.json` is
pinned to **`4.3.2`, and must stay on the 4.x line.** 4.x carries the patched release, and
5.x removed `types.merge`, which `@redocly/openapi-core` (via `openapi-typescript`) calls
on import, so `npm run generate:api`, and with it the CI contract gate, would crash. If a
future advisory forces this off 4.x, `openapi-typescript` has to move with it.

Checksums of a build are in `desktop/release/SHA256SUMS-win32.txt`; treat that file as
authoritative rather than any hash quoted in prose. Until a certificate is supplied, the
installer, portable executable, unpacked Electron executable and frozen backend all
report `Status: NotSigned` under `Get-AuthenticodeSignature`. `electron-builder` logs
`signing with signtool.exe` even when no certificate is configured: that line records
intent, not a signature, so verify with `Get-AuthenticodeSignature` rather than trusting
the build log.

The status tables of the 2.1.3 release are in
[docs/history/2.1-verification.md](docs/history/2.1-verification.md).

### Gates that require something this machine does not have

These are reported as unavailable, never as passing:

- **Code signing.** The Windows executables are unsigned local builds; SmartScreen
  will warn until an Authenticode certificate is supplied. Signing needs a
  purchased certificate or HSM token and cannot be self-issued for public trust.
- **Ubuntu `.deb` / AppImage.** PyInstaller cannot cross-compile the backend, so
  these must be built and smoke-tested on Ubuntu or Linux CI.
- **Live provider/service integration.** The OpenRouter, Tavily, and
  remote-Qdrant gates need credit or keys this machine does not have, so they
  reported `not executed`; mocked contract coverage is not presented as a live
  pass. The Ollama gate and the built-in FastEmbed/embedded-Qdrant path are not
  in this list: they passed live.
- **Manual Electron QA.** The packaged renderer passed both automated launch
  smokes, but the Windows Computer Use helper remained unavailable after its
  required retry/reset sequence (`native pipe ... os error 2`). The onboarding,
  mode, 900/1100 px, theme, focus, reduced-motion, and error-state matrix is
  therefore `not executed` and remains a release gate.

## Runtime data

Flow keeps everything of yours in one folder: `%APPDATA%\code-chat\data` on
Windows, `~/.config/code-chat/data` on Linux. **Settings → Desktop → Open Flow's
data folder** opens it. The installed app and the portable version share it, and
uninstalling Flow leaves it in place; delete the `code-chat` folder yourself to
remove your tasks and settings. It contains:

- `settings.db` — application/provider/workspace/search settings and opaque
  credential references;
- `code_chat.db` — sessions, messages, runs, plans, approvals, reports, sources,
  notes, citations, checkpoints, and library documents with their extracted
  passages;
- `attachments/` — files attached to prompts;
- `checkpoints/` — the workspace as it was before each coding turn, for rollback;
- `graphs/` — code graph indexes;
- `research/page_cache.db` — pages the research engine has read;
- `tool-output/` — long tool output, kept out of the transcript;
- `previous-versions/` — Word, Excel and PowerPoint files as they were before
  Flow wrote over them, kept for 30 days;
- `vectors/` — the embedded Qdrant store, when the local memory backend is on;
- `models/fastembed/` — the embedding model, downloaded on first use;
- `skills/` — skills installed for Work;
- `browser/profile/` — the profile of Flow's own browser, separate from your
  own browsers' profiles (it holds only what you sign in to there);
- `cua/` — the computer-use driver's private configuration;
- `backups/` — a copy of each database as it was before a schema upgrade
  (the last five of each);
- `logs/` — bounded backend, Ollama and stall logs;
- rotated audit JSONL files.

The desktop log and the window's size and place are beside it, in `code-chat`.

With the server memory backend, vectors live in that Qdrant service instead.
Provider, Qdrant, connector and MCP sign-in secrets remain in the OS
credential store.

## Security defaults

- loopback-only backend;
- per-launch REST/WebSocket authentication;
- strict request schemas and body limits (8 MiB per request; more only for
  library uploads, from the 20 MB document cap, and for attachments and task
  import, 64 MiB; less for a canvas, 5 MiB);
- protected WebSocket origins;
- Electron navigation/permission denial;
- supervised approval posture;
- no host execution until a workspace is explicitly trusted;
- separate network approval;
- secret-scrubbed subprocess environments;
- atomic, hash-checked workspace writes;
- SSRF-safe research fetching;
- `ollama serve` started with an argument list, never a shell;
- computer use off until turned on; it acts only in apps the user grants, never
  in blocklisted apps, password fields or elevated windows, and only while the
  "Flow is using…" indicator is confirmed on screen;
- send, submit, delete, pay, install and sign-in always ask in apps and in
  Flow's browser;
- MCP tools pinned by hash when added, so a changed tool needs review; tools
  that send are blocked until Sending is on, and then ask every time;
- one global stop key (Ctrl+Alt+Shift+S, or the one you choose) that cancels every run and
  interrupts any computer-use, browser or MCP action in progress.

## License

Flow is open source under the [MIT License](LICENSE.txt), Copyright (c) 2026 Gowtham S.
Anyone may use, copy, change, share and sell it, in open or closed projects, as long as the
copyright line and the license text stay with it. It comes as it is, without any warranty.
The app shows the text in Settings → About & license.

Flow includes open-source components under their own licences, listed in
[THIRD_PARTY_NOTICES.txt](THIRD_PARTY_NOTICES.txt) and installed beside the app. Those
licences stay as they are, so keep that file with any copy you pass on.
