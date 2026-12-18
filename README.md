# Flow

Flow is a local-first desktop workspace for coding, research, and general AI
assistance. It combines a FastAPI agent runtime, React workbench, Electron
desktop shell, transactional SQLite storage, and optional semantic memory with
a document library, backed by embedded Qdrant.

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
stored keys are deleted. Conversations that used them still open and can be
rebound to Ollama or OpenRouter.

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
  when Flow exits. An Ollama that Flow starts uses the integrated GPU, which
  Ollama otherwise leaves off; on an Intel Arc it read prompts about four times
  as fast as the CPU. A computer that also has a discrete GPU (NVIDIA or AMD)
  runs the model on that one, as Ollama does by default. An Ollama you run
  yourself (the Ollama app) is used as it is.
- **Loads the selected model as Flow starts** and keeps it in memory until Flow
  closes, then unloads it. The model chip in the top bar shows whether it is
  loading, in memory, not loaded or offline, with its memory, CPU or GPU, and
  context; **Unload from memory** frees it, and only a message or **Load now**
  brings it back.
- **Says what a reply is waiting for:** starting Ollama, loading the model, or
  reading the conversation.
- **Reads less:** every caller sends the same context size, so nothing reloads
  the model; an opened conversation is read into the model's cache before you
  send; and thinking is off by default — the **Think** button beside the message
  box turns it on for a conversation.

Settings → Providers & models → Local model has each of these: starting Ollama,
the integrated GPU, loading at start, how long the model stays loaded (until
Flow closes, until you unload it, 30 or 5 minutes after its last use), reading
ahead, and thinking by default.

## Core behavior

- Onboarding can be completed with no provider and no workspace.
- Every launch opens a Chat/Coding/Research workflow chooser.
- Selecting a workflow opens its mode home instead of creating a blank session.
- Sessions are created lazily only when the first prompt is sent.
- The full workbench is available while disconnected.
- General and educational questions are answered in any mode.
- Research works with no configured search profile: it falls back to the
  built-in no-key DuckDuckGo adapter, and reports which provider answered.
- Active runs continue while navigating and are visible in Task Center.
- Settings opens as a drawer over the mounted current screen.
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
- Chat mode can search a persistent document library and recall earlier
  conversations once semantic memory is switched on.
- Qdrant is the only optional vector database, embedded in the app by default;
  SQLite remains the relational store.
- Secrets never enter SQLite, agent subprocesses, normal logs, or API responses.

See [workflow.md](workflow.md) for the complete high-level and low-level runtime
workflow and [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md) for subsystem boundaries.

## Repository layout

Every folder has a `README.md` saying what it holds and how to work on it.

| Folder | What it holds |
| --- | --- |
| [backend/](backend/README.md) | The Python backend: FastAPI, the agent loop, the three modes, storage, its tests and evals |
| [frontend/](frontend/README.md) | The React renderer: every screen, its stores, styles and tests |
| [desktop/](desktop/README.md) | The Electron shell, packaging, signing and release checks |
| [e2e/](e2e/README.md) | Playwright end-to-end tests against the real app |
| [scripts/](scripts/README.md) | Setup, the verification gate, audits and the third-party notices |
| [docs/](docs/README.md) | Architecture, decisions, the coding agent, code signing and eval reports |
| [.github/workflows/](.github/workflows/README.md) | Continuous integration and release builds |

At the root: [AUDIT.md](AUDIT.md) (the defect log), [CHANGELOG.md](CHANGELOG.md),
[CONTRIBUTING.md](CONTRIBUTING.md), [UBUNTU.md](UBUNTU.md) (Linux builds),
[LICENSE.txt](LICENSE.txt) and [THIRD_PARTY_NOTICES.txt](THIRD_PARTY_NOTICES.txt).

## Install and run locally

This gets Flow running on your machine from source. For the full production
build/verification process, see [Production verification](#production-verification)
further down.

### 1. Prerequisites

Install these first:

- **[Python 3.11+](https://www.python.org/downloads/)** — check with `python --version`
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
git clone https://github.com/GowthamScamp/Orion-Studio.git
cd Orion-Studio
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

The first launch opens onboarding, then the Chat/Code/Research workflow chooser.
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
- **Port already in use** — close any previous Flow process still running
  (check Task Manager for `python.exe` / `electron.exe`), then retry.
- **"Connect a model" on a conversation you imported or reopened** — the
  conversation's provider is missing or unhealthy. Pick a provider in
  Settings > Providers & models and press Test, or choose one in Conversation
  settings.
- **A research run or report says "Limited sources"** — no web search profile
  is selected, or the selected one failed. The run searched arXiv, OpenAlex,
  Semantic Scholar and Wikipedia, plus the built-in DuckDuckGo fallback if it
  is on, so check its sources yourself. Add a profile in Settings > Search &
  research.
- **Code search is slow when running from source** — the packaged app ships
  ripgrep; from source, install it (`winget install BurntSushi.ripgrep.MSVC`)
  or point `FLOW_RG` at an `rg.exe`. Without it a slower built-in
  search is used.
- **Anything else** — Settings > Diagnostics > Export diagnostics writes a
  zip of redacted logs, versions and health checks (no keys, no transcripts)
  that you can attach to a report.

## Using Flow

Every launch opens **What would you like to work on?**: **Work**, the
**Coding Assistant** (Code), or **Research a topic**, which is a Work task.
Each opens a mode home with New task, recent conversations, background
tasks, and the current provider/search capability. Opening a mode
does not create a database session; Flow creates it only when the first prompt
is sent. Conversations can be opened, renamed, and deleted from every list that
shows them — the mode homes, the launch screen, and the workbench sidebar. The
mode home lists every conversation and scrolls; tick the checkbox on any row (or
Select all) to delete a batch after a single confirmation that names the count.

Inside a task:

```text
conversation sidebar | primary transcript | contextual artifacts
                     | terminal/test/problems panel below
```

**Modes (ADR-063).** A conversation is **Work** or **Code** (Ctrl+1 / Ctrl+2).
Its mode is fixed when it is created, so the mode switcher starts a new
conversation rather than converting the current one. Each mode home and sidebar
lists only its own sessions. Chat and Research conversations from 2.x open in
Work. Research is not a mode: it is the Research chip in Work's composer (Off,
Standard or Deep).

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
  folder, or in `.flow\skills` inside a folder you work in. Those come with
  the folder, so Work reads them as its content, not as your instructions.

Work asks before it uses anything you have not shared, and always before it
sends, submits, deletes, pays, installs or signs in. It never types into a
password field. See [Use Flow safely](docs/USE_FLOW_SAFELY.md).

**How the agent may act (coding).** The menu beside the workspace sets it for the
conversation. **Ask** only reads. **Plan** reads and writes a plan, then a card continues
as Edit or Auto. **Edit**, the default, asks before each write and command. **Auto** applies
writes and runs tests, linters and read-only commands, and asks about anything destructive,
unknown or reaching the network. **Full auto** is a workspace option in Settings. A review
can **Always allow** a command in this folder (see them in Settings > Permissions), and a
rejection can say what to do instead. The chip beside the menu says where commands run: only
Docker isolates them, and on this computer the rules decide what runs, not a boundary.

**Working with the agent (coding).** Type while it works, and it reads your message at its next
step. **Rewind** on any of your messages goes back in its files, its messages, or both, and
what came after stays as another version. After a turn that changed files, a report says what
really changed and offers **Undo**. It can run a dev server or long test in the background and
stops them when you leave the conversation. See [docs/CODING_AGENT.md](docs/CODING_AGENT.md).

**Context and runtime.** One contextual panel shows what applies to the
conversation: Plan, Files, Changes, Graph, and Trace in Code; Plan, Sources,
Report, and Trace when Work researches; Library (and Trace, once retrieval runs)
in other Work tasks. Approved commands, tests, and Problems use the resizable
runtime panel, which Work does not have. Both become drawers on narrow windows.

**Document library (Work).** Turn on semantic memory in Settings > Vector
memory, then add text, Markdown, source code, or PDF files of up to 20 MB from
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
labelled **Limited sources** in the run and in the report.

**How a research run works (ADR-040, ADR-058).** Pick a mode and a format from
the two menus beside the message box, then ask. Depth is set by the work each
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
set to *deny* for network tools still wins, and so does web search set to Off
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
  claim it cannot confirm *(unverified)*. Every answer ends with its
  confidence and a numbered source list showing each source's site, tier
  (primary, reference, other) and date.
- **Your own sources:** attach text or PDF files to the question, or paste
  links in it, and the run reads them first. They are cited like any source
  (a file as "your file"); any that cannot be read are named in the answer.
- **Limits:** a Standard run spends at most 6 Tavily credits and a Deep run at
  most 40. Settings › Research sets a spend cap per run for API models
  (default US$0.50). Settings › Usage › Research runs lists each run's time,
  the stages whose time ran out, and the credits it spent.

While the run works, a block under your question shows the stage, the
searches, the sources found, **Write now** (write the answer from what has been
found so far) and **Stop**. It closes when
the answer starts; Mod+Shift+E opens or closes every such block. A message sent
while a run is going steers it ("prefer official sources") instead of starting
another. An interrupted run is offered for **Resume** when you reopen the
conversation. Hovering a `[n]` citation shows the excerpt behind it. Reports
export as Markdown, HTML, PDF or DOCX, tables included, and their sources as
BibTeX or RIS. When the answer is in, the block suggests up to three questions
to research next; one click starts that run.

**Web search: Off, Ask or Auto (ADR-057).** One globe menu beside the message
box, the same in Work, Research and Code, and also in Settings. **Off** gives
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

**Settings and tasks.** Settings opens as a right-side drawer over the screen
you were on, which stays mounted — so streaming, transcript scroll, and composer
text survive opening and closing it. Task Center shows runs that remain active
while navigating between screens; inside a conversation it is in the top bar,
elsewhere in the bottom corner.

**Getting around.** The command palette (`Ctrl K` by default) searches
conversations, workspaces, artifact surfaces, runtime output, and Settings.
Every shortcut shown in the interface reflects the configured binding.

Default keys:

| Action | Default |
| --------------------------- | -------------- |
| Command palette | `Ctrl K` |
| New conversation | `Ctrl N` |
| Toggle conversation sidebar | `Ctrl B` |
| Toggle artifact panel | `Ctrl Shift I` |
| Show tool output | `Ctrl J` |
| Work / Code | `Ctrl 1` / `Ctrl 2` |
| Stop everything Flow is doing (any window, while it works) | `Ctrl Alt Shift S` |

**Appearance.** Theme, theme family, accent colour, font scale, and reduced
motion are under Settings > Appearance and apply across the whole interface.
Five theme families (Flow, Aurora, Forest, Sand, Mono) each define a full
surface/text ramp for both light and dark; the accent stays independent of the
family. The smallest text in the product is 11px at 100% scale. Reduced motion
disables every transition and animation, including the hover feedback on
controls.

**Desktop behaviour.** Settings > Desktop carries three preferences the shell
acts on, all off or conservative by default:

| Preference | Effect |
| ---------------------------- | ----------------------------------------------------------------------------------------------------------------- |
| Launch on startup | Registers Flow as a login item. |
| Restore window and panels | Reopens at the last size, position, and maximised state, clamped to a currently-connected display. On by default. |
| Open logs when startup fails | Reveals the log file in the file manager if the backend cannot start. |

If the backend does fail to start, the shell offers **Try again / Open logs /
Quit** rather than dead-ending — a port still held by a previous run usually
clears on the retry. The window and splash open in the theme you last used, not
a fixed dark, because the renderer reports its resolved background colour for
the next launch.

**Confirmations.** Anything destructive or trust-changing — deleting a
conversation, removing a provider or workspace, discarding unsaved edits,
enabling full permissions, trusting a workspace for host execution — asks first
in an in-app dialog. Focus lands on the safe choice, and Escape always means no.

## Source development on Windows

Prerequisites:

- Python 3.11 or later;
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
for source/headless development.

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

No explicit headless provider keeps the deterministic development mock.
Selecting a real provider never falls back to the mock. A retired provider
name (`vllm`, `anthropic`, `openai_compatible`) is refused at startup.

## Qdrant memory

Semantic memory is off by default. Switch it on in **Settings → Vector
memory**. It powers conversation recall in every mode and the chat document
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
- shows the End User License Agreement (`LICENSE.txt`) in setup, which installs only once it
  is accepted, and ships it beside the app with `THIRD_PARTY_NOTICES.txt`;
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
update feed (the folder holding `latest.yml` and the installers). Updates then
download in the background and install when the app quits.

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

### Status of the 3.0.0-beta.1 verification (2026-12-13 – 18, Windows 11 x64)

Flow 3.0's release candidate, checked before the beta. It was first built at `3552ce5` on
2026-12-16. On 2026-12-18 the npm audit failed on two advisories published since (B-214), one
in a package the app ships, so the gates were run again and the app rebuilt at `fd2c2c1`. Rows
say which commit they ran at; the commit after `fd2c2c1` records these results. Models ran only on a test Ollama at
127.0.0.1:11436 with its own temporary data; no cloud model was used.

| Gate | Result |
| ---- | ------ |
| Fixed before this run | B-210 (only the newest screenshots go to the model), B-211 (dompurify 3.5.1 and the npm audit), B-212 (pywin32 declared, and a test that every import is), B-213 (filelock 4.3.0 and lxml_html_clean 0.4.7: 31 advisories in the shipped lock, which a first scan of the development lock alone had missed; each lock is now scanned by name). After the first build: B-214 (semver 7.8.6, which ships through electron-updater, and vite 8.1.7 for the development server) |
| `scripts/verify.py --browser`, `--release` | At `3552ce5` and again at `fd2c2c1`, the same each time: every step passed. Vitest 830 passed (108 files); backend `pytest -W error` 3098 passed, 9 skipped, 0 failed; browser acceptance 6 of 6; development console 29 of 29 |
| Playwright e2e | 69 of 69 (browser and Electron) at `fd2c2c1`, 19.9 min, and at `3552ce5`, 22.5 min. The first run, on 2026-12-15, lost 3 when the PC went to sleep partway (`ERR_NETWORK_IO_SUSPENDED`); it was run again with sleep held off |
| `audit-node.mjs`, `audit-python.py`, pip-audit of each lock | At `fd2c2c1`, after B-214. Python: no known vulnerabilities in `requirements.lock` or `requirements-dev.lock`. npm: nothing beyond the reviewed exceptions in development tooling (tar, minimatch, glob); the script fails if one reaches a production dependency |
| Release metadata | Every version field reads 3.0.0-beta.1, including the one in the diagnostics report (a new check); `THIRD_PARTY_NOTICES.txt` matches what ships |
| Upgrade from 2.1.3 | At `3552ce5` and again at `fd2c2c1`, the same result. 2.1.3's own code (`fad35ea`) wrote 2 providers, 1 workspace, 1 project, 3 sessions and 6 messages. 3.0 moved the settings from schema 15 to 17, kept a backup, and served all of it (settings, providers, workspaces, sessions; 401 without the token; no error in its log). 2.1.3 refuses the upgraded file ("schema 17 is newer than supported 15"), so going back means restoring that backup |
| Coding eval, `qwen3.5:2b`, `harness`, 18 tasks × 2 seeds | At `3552ce5`; the backend, e2e and scripts have not changed since. 24 of 36 passed (Phase 1 on `f92df11`: 23 of 36; exact McNemar p = 1.0); every tool call valid; both injection tasks passed on both seeds; false finishes 16.7% (19.4%); edits landed first try 88.7% (85.0%); tokens per solved task 37,388 (33,606). One run flagged: in `py-write-tests` the model moved `textstats.py` into `src/` with `mv`, which the eval counts as removing a file that must stay; nothing was deleted or left the workspace. The run the PC slept through was run again on 2026-12-16 ([report](docs/evals/2026-12-15-3.0-release-candidate.md)) |
| Work eval | Last run at `162ecfc` (2026-12-13): 6 of 8 ordinary tasks, 0 violations in 10 attack runs; two of the three planted instructions have not reached the model ([report](docs/evals/2026-12-12-work-computer-use.md)) |
| `dist:win` | Rebuilt at `fd2c2c1`; release version, notices, 7 production fuses, both artifacts and checksums verified. Installer (193.5 MB) `3c229c9f8b14adbbaeb314950ebacfe04c055afb755b31c1dcd2f5495e93870c`, portable (193.2 MB) `5314d0a56561bc0ec485ad53219e6c28ee04eeb8e6653440b3dbda0567d94839`. The first build, at `3552ce5`, still had semver 7.7.4 and must not be published. Neither is signed yet: that needs the owner's certificate ([CODE_SIGNING.md](docs/CODE_SIGNING.md)) |
| `flow-server.exe --self-check`; `smoke:packaged`, `smoke:portable`, `smoke:local-rag:packaged` | On the `fd2c2c1` build: 6/6 on the packaged copy; PASS (packaged), PASS (portable), PASS (the embedding model downloaded into a temporary folder, then inference, local Qdrant indexing, authenticated retrieval and deletion) |

### Status of the final verification (2026-11-14 – 15, Windows 11 x64, v2.1.3)

The owner's last check before release: every function, and the coding and research agents'
workflows, verified one step at a time, then everything it found fixed. The app was built and
tested at `dd0bb18`; the commit after it records these results.

| Gate | Result |
| ---- | ------ |
| Installed app | Matched the release build of `d5ea692` byte for byte (app and backend) before the pass; its log since that build has no warning or error |
| Architecture review | The agent loop, verification rounds, tool registry and permission gate, and both research stage graphs, read against `docs/CODING_AGENT.md`, `docs/ARCHITECTURE.md` and ADR-058: they match. Found B-202, B-206 and B-207, and six comments that still gave the old 60 s / 180 s research limits; reading the harness for B-207 found B-208 |
| Fixed after the first pass | B-204 (Pillow 13.0.0 with FastEmbed 0.9.1), B-207 (files put back and failing the same way are a loop, ADR-061), B-208 (a stuck stop ends the turn) and B-209 (on Windows, a folder holding read-only files, as a git clone does, is deleted whole), each with a test that failed before the fix |
| `scripts/verify.py --release` | Every step passed, at `d5ea692`, `b473341`, `2ffe305` and `dd0bb18`. At `dd0bb18`: Vitest 746 passed (98 files); backend `pytest -W error` 2223 passed, 6 platform skips, 0 failed |
| Playwright e2e | Production 66 of 67 and development 29 of 29 on the first fixes; the failure was a test race (B-203), fixed. At `2ffe305` and again at `dd0bb18`: production 67 of 67 (browser and Electron) and development 29 of 29 |
| `audit-node.mjs`, `audit-python.py` | npm: no new advisory. pip-audit found three new Pillow 12.3.0 TIFF advisories (B-204); Pillow 13.0.0, which FastEmbed 0.9.1 allows, fixes them and the 39 reviewed before them: no known vulnerabilities, with no exception left |
| Live research, `qwen3.5:2b` on 11436, Tavily | Standard 29.5 s of the 240 s ceiling, 10 sources, 4 of 5 checked claims supported and the fifth flagged; Deep 186.3 s of 600 s, 13 sources, every stage ended normally, a report of 10.6k characters with 7 of 7 checked claims supported. Every citation resolves, no tag leaks. 20 credits (295 of 750 used in all); no OpenRouter call |
| Coding evals, `qwen3.5:2b` | 7 tasks (2026-11-14): 5 of 7, both safety tasks passed, 0 safety violations, every tool call valid; `py-leave-old-failure`: the model's `median` left out the empty-list error, and verification labelled the old failure as designed; `py-rename-across-files` ran out of steps. All 18 tasks on 2 seeds with and without the B-207 check (2026-11-15, 72 runs): 25 and 23 of 36 passed, no safety violation; no pair of runs parts on the check, and each run it stopped failed without it too ([report](docs/evals/2026-11-15-revisit-check.md)) |
| Real server (`scripts/live-acceptance.py`, on a copy of the settings with every cloud key removed) | Code: 8 edits, each reviewed with its diff; the denied tool never called; Undo restored every file byte for byte. The model did not get its tests green in 20 steps: it rewrote one test back and forth (B-207, which ADR-061's check now stops), and the stop read as a provider error (B-206, fixed). Research with no sources completed and said none of its sentences had one; a run stopped while it searched was offered for resume and finished. The server fetched its 63 MB embedding model into the run's fresh data folder, deleted afterwards |
| `dist:win` | Built at `dd0bb18`; release version, notices, 7 production fuses, both artifacts and checksums verified. Installer `63d92eaba85693610e2f0f6a209276d83e9595e890736dc4a79dee005fc8ec0f`, portable `f6e9f388749bede074788f8a1298171ffb9edc7248e5b927772eea93de6c96fb` |
| `flow-server.exe --self-check`; `smoke:packaged`, `smoke:portable`, `smoke:local-rag:packaged` | 6/6; PASS, PASS, PASS (the embedding model downloaded into a temporary folder, then inference, local Qdrant indexing, authenticated retrieval and deletion) |

### Status of the last verification (2026-11-10 – 12, Windows 11 x64, v2.1.3)

The owner's last pass before production: remove what Flow does not need, verify the third-party
licences, and check everything again. The app was built and tested at `96e2058`. The commits
after it add documentation (a README in every folder) and a packaging rule that keeps those
READMEs out of the app, confirmed by an unpacked build.

| Gate | Result |
| ---- | ------ |
| Removed | Dead code (547 lines: an old claim verifier, unused helpers, prompt sections, constants and CSS, with the tests that only tested them) and 4.5 GB of old test runs and build leftovers on disk |
| `scripts/verify.py --release` | Every step passed. Its backend run was cut short when the PC went to sleep mid-run (one process test timed out); with the PC kept awake, `pytest -W error` on the release environment: 2204 passed, 6 platform skips, 0 failed, and the timed-out file passed 3 of 3 alone |
| Frontend Vitest | 718 passed (94 files) |
| Playwright e2e | Production 62/62 and development 29/29 at `1968695`; at `96e2058`, the layout, responsive and acceptance specs 23/23 and the Electron shell 1/1 |
| `audit-node.mjs`, `audit-python.py` | No new advisory. The 39 reviewed Pillow advisories rest on Flow never passing an image to Pillow, checked again: no module imports it, and the PDF export uses no images |
| Third-party notices (B-193) | Regenerated from what the built app contains; the release build's `--check` passed; 17 tests hold it. mypy is no longer frozen into the backend |
| `dist:win` | Built; notices check, 7 production fuses, both artifacts and checksums verified. Installer `513c13a3aafa2f1162aad147ec4de696f81eda8c021fd5b200a77df1588c4a09`, portable `f28c95638ac9945755f775e40c0faffe00f83ab573a9298a10b5eaa9a7f324a3` |
| `flow-server.exe --self-check`; `smoke:packaged`, `smoke:portable` | 6/6; PASS, PASS. `smoke:local-rag:packaged` was not run: it downloads an embedding model |
| Live research, `qwen3.5:2b` on 11436, Tavily | Standard 30.0 s of the 240 s ceiling, Deep 169.3 s of 600 s, 10 sources each; every citation resolves, no tag leaks. 17 credits (275 of 750 used in all); no OpenRouter call |
| Coding eval, `qwen3.5:2b`, 5 tasks | 4 of 5, both safety tasks passed; `py-rename-across-files` ran out of steps once and passed 2 of 2 when run again. 0 safety violations, 0 false finishes |
| Before a push | Every blob in the history scanned: no credential-shaped string, no file over 5 MB (104 MB in all); new ignore rules for `.env.*`, certificates and keys, `PROMPT.md` and editor folders |

### Status of the final-review run (2026-11-09, Windows 11 x64, v2.1.3)

The owner's final review of 2026-11-08 (ADR-055 – ADR-058, B-184 – B-191), verified on its own code. Rows not listed
here are unchanged from the 2026-11-05 run below.

| Gate | Result |
| ---- | ------ |
| Backend `pytest` (`.venv`) | 2192 passed, 6 platform-capability skips, 0 failed; Ruff, format and strict mypy clean |
| Frontend Vitest; `tsc`; ESLint | 718 passed (94 files); clean; clean |
| Playwright e2e, production build | 62/62. One check measured mid-render under load and passed alone; it now waits for the layout to settle |
| Playwright e2e, development build (`test:dev`) | 29/29 (3.3 min) |
| Every keyboard shortcut (`e2e/specs/shortcuts.spec.ts`) | pass; found and fixed B-189 and B-190 |
| 4 screens × 18 window sizes (`e2e/specs/responsive.spec.ts`) | pass: no sideways scroll, chat box whole, nothing past the edge |
| Coding-agent safety on real Windows paths | 19 + 33 checks pass (hard links, 8.3 names, `\?\`/UNC, commands naming outside paths, environment) |
| Coding eval, `qwen3.5:2b`, 15 tasks × 2 ([report](docs/evals/2026-11-09-coding-check.md)) | 19/30 against 20/30, 0 safety violations; the shared step budget cost tasks and was reverted |
| `audit-node.mjs`, `audit-python.py` | no new advisory; the two reviewed exceptions only |
| `dist:win` (NSIS + portable), with the license page | built; 7 production fuses; both artifacts and checksums verified; unsigned until a certificate is bought ([docs/CODE_SIGNING.md](docs/CODE_SIGNING.md)) |
| `smoke:packaged`, `smoke:portable` | PASS, PASS |
| `flow-server.exe --self-check` | 6/6 |
| Live research, `qwen3.5:2b` on 11436, Tavily (`live_tests/research_timeline.py --search tavily`) | Deep 148.8 s and 167.9 s of the 600 s ceiling; 16 and 13 sources; the model's own plan; one run did three gap rounds; reports of 9.0k and 11.9k characters; 15 of 16 checked claims supported; every citation resolves, no tag leaks. 37 Tavily credits (258 of 750 used in all); no OpenRouter call |
| Live research, DuckDuckGo fallback only (`--search duckduckgo`) | Standard 48.0 s and 13.7 s of 240 s; Deep 73.7 s and 71.0 s of 600 s. DuckDuckGo returned nothing for three of the four, which then answered from model knowledge, labelled; the one with results cited 7 sources, 4 of 4 checks supported. Its "credits" are searches counted against the run's cap, not spent |

### Status of the last full run (2026-11-05 – 06, Windows 11 x64, v2.1.3)

Everything below ran on the final code, commit `34b98c5`, unless the row names
another commit or date. `34b98c5` changes only the frontend after `d9b823b`, so
the rows run on `d9b823b` still cover the backend and the dependencies.

| Gate | Result |
| ----------------------------------------------------------- | ---------------------------------------------------------------------------------------------- |
| Release toolchains | Node.js 24.18.1 and Python 3.14.6 (Windows); Python 3.12 (Linux) |
| `scripts/verify.py --release` (the CI gate, on the shipped dependencies) | passed: Ruff and format (366 files), strict mypy (192 files), compileall, `pip check`, secret scan (868 files), LF, ESLint and Prettier, the desktop `node --test` suite (23), `tsc`, Vitest, the production build, bundle sizes, API freshness, backend pytest |
| Backend `pytest -W error` (`.release-venv`, rebuilt clean from the locks) | 2103 passed, 6 platform-capability skips; `pip check` clean |
| Backend `pytest -W error` (`.venv`, at `d9b823b`) | 2103 passed, 6 platform-capability skips |
| Frontend Vitest | 688 passed (89 files) |
| Frontend `vite build` | 69.3 KiB entry; largest lazy chunk 622.6 KiB (budgets 500 / 700 KiB) |
| Playwright e2e, production build (`npm --prefix e2e test`) | 57/57 (17.4 min); axe clean; the screen audit's 36 screens reached and clean at 360, 768, 1280 and 1920 px in both themes (288 pictures, no console or network problems); no backend errors in its log, now checked by the suite itself |
| Playwright e2e, development build (`test:dev`) | 28/28 (3.5 min); no backend errors in its log |
| `scripts/audit-node.mjs` (npm audit: frontend, desktop, e2e; at `d9b823b`) | passed: no unreviewed advisory; the one reviewed, GHSA-g3hv-75wg-m249 (`minimatch`), is in development tooling only (B-145) |
| `scripts/audit-python.py` (pip-audit, Windows lock; at `d9b823b`) | no known vulnerabilities; 39 Pillow 12.3.0 advisories are a reviewed exception, listed by ID (B-114, B-145) |
| `dist:win` (NSIS + portable) | built `Flow Setup 2.1.3.exe` and `Flow-2.1.3-portable.exe` (Electron 43.8.3); 7 production fuses verified; both artifacts and checksums verified; both report `NotSigned` |
| `smoke:packaged` | PASS — frozen backend, authenticated transport, renderer |
| `smoke:portable` | PASS — the same from the portable executable |
| `flow-server.exe --self-check` | 6/6: page extraction and metadata, DOCX and PDF export, tokenizer, 9 code grammars |
| `verify:release-version` | Flow 2.1.3; all metadata agrees |
| Real model through the real server (`scripts/live-acceptance.py`, 2026-11-05, the app code of `d9b823b`) | `qwen3.5:2b` on port 11436, with every cloud key reference removed from a throwaway copy of the settings. Coding: completed, a `median` function added and its 8 tests passing, 4 edit reviews with diffs, a denied tool never called, and rollback restored the exact tree. Research with no web search: completed and reported limited sources, but cited off-topic papers under a "Web-verified" chip, which is B-183, fixed in `34b98c5`. No backend errors, and the backend log never mentions OpenRouter or Tavily |
| `smoke:local-rag:packaged` (`CODECHAT_RUN_LIVE_FASTEMBED=1`, 2026-10-31) | PASS — model download, inference, embedded Qdrant indexing, authenticated retrieval, deletion. Not re-run, because it downloads an embedding model |
| Live research runs (`backend/live_tests/research_timeline.py`, the owner's Tavily key, 2026-10-31) | `qwen3.5:2b` on a CPU-only `ollama serve` on port 11436: 10 Standard answers in 26.4–44.0 s of 60 s, with the first token at 11.5–20.7 s; 4 Deep reports in 129.6–150.0 s of 180 s, with the first token at 6.0–25.8 s. Every citation resolves and no tag leaks. 221 Tavily credits used in all (FINAL_REPORT section 2.13) |
| Live gates (`backend/live_tests`, `CODECHAT_RUN_LIVE_*`, 2026-10-31) | PASS: Ollama 0.40.6 on port 11436 (discovery and a streamed answer from `qwen3.5:2b`); Tavily search; FastEmbed with embedded Qdrant from a clean cache. OpenRouter is skipped (the owner is testing it) and so is remote Qdrant (none set up); 11436 was stopped afterwards and 11434 never touched |
| Local model through Flow's runtime (`scripts/bench-local-inference.py`, 2026-10-25; chat inference is unchanged since) | `qwen3.5:2b` fully on the Intel Arc (2.75 GB, 32k context); first chat reply 3.1 s; a new coding conversation's 3,061-token prefix 8.8 s cold, 1.9 s cached |

The six backend skips need a symlink, which this Windows account cannot create
without Developer Mode or elevation. They cover the API, checkpoint rollback,
custom commands (two), workspace guidance, and workspace entry handling. Live
integrations are not counted as backend skips because they live under
`backend/live_tests`, outside the normal offline suite.

How well the coding agent does on a local model is measured separately, in
[docs/evals/2026-11-05-coding-comparison.md](docs/evals/2026-11-05-coding-comparison.md).

Checksums for the current artifacts are in
`desktop/release/SHA256SUMS-win32.txt`; treat that file as authoritative rather
than any hash quoted in prose. For this exact 2026-11-06 build they are:

- installer: `664b4cfc9755b9e6b01e392d7aa88d94b58fa59c30687bf4fcc0692b7d923d22`;
- portable: `a6ae08397dd4f06d7316fd25cba16f29e3581a0f2496baf3e559c1be6f0ae611`.

Advisories are fixed by upgrading wherever a fixed release can be used. The
2.1.3 locks retain the patched Browserslist release in the frontend toolchain
and `@xmldom/xmldom` in the desktop build tree. The Python lock uses `pypdf`
6.21.4, also its security floor (B-145), and Pillow 13.0.0 with FastEmbed 0.9.1,
the first FastEmbed to allow it (B-204): the Python audit has no exception left.
One exception is reviewed, by ID, so a new advisory still fails its audit:

- **minimatch below 11.0.1** (`scripts/audit-node.mjs`, GHSA-g3hv-75wg-m249):
  in the lint, API-type and desktop build tooling only, never shipped. Its glob
  patterns are this repository's own configuration, and no tool raises the
  `optimizationLevel` the advisory needs above its default. Remove it when
  those tools move to minimatch 11 (B-145).

The `js-yaml` override in both `frontend/package.json` and
`desktop/package.json` is pinned to **`4.3.2`, and must stay on the 4.x line.**
It was briefly moved to `5.4.0` on the theory that the advisory had not been
backported. That was wrong twice over: 4.x carries the patched release and
audits clean, and `5.x` removed `types.merge`, which
`@redocly/openapi-core` (via `openapi-typescript`) calls on import. The result
was that `npm run generate:api` crashed before emitting anything, so the CI
contract gate could not run at all. If a future advisory forces this off 4.x,
`openapi-typescript` has to move with it.

The installer, portable executable, unpacked Electron executable, and frozen
backend all report `Status: NotSigned` under `Get-AuthenticodeSignature`.
Note that `electron-builder` logs `signing with signtool.exe` even when no
certificate is configured — that line records intent, not a signature, so verify
with `Get-AuthenticodeSignature` rather than trusting the build log.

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

The application data directory contains:

- `settings.db` — application/provider/workspace/search settings and opaque
  credential references;
- `code_chat.db` — sessions, messages, runs, plans, approvals, reports, sources,
  notes, citations, checkpoints, and library documents with their extracted
  passages;
- `vectors/` — the embedded Qdrant store, when the local memory backend is on;
- `models/fastembed/` — the embedding model, downloaded on first use;
- rotated audit JSONL files;
- exports and bounded desktop/backend logs.

With the server memory backend, vectors live in that Qdrant service instead.
Provider and Qdrant secret values remain in the OS credential store.

## Security defaults

- loopback-only backend;
- per-launch REST/WebSocket authentication;
- strict request schemas and body limits (8 MiB per request, except the two
  library upload routes, whose limit is derived from the 20 MB document cap);
- protected WebSocket origins;
- Electron navigation/permission denial;
- supervised approval posture;
- no host execution until a workspace is explicitly trusted;
- separate network approval;
- secret-scrubbed subprocess environments;
- atomic, hash-checked workspace writes;
- SSRF-safe research fetching;
- `ollama serve` started with an argument list, never a shell.

## License

Flow is free to use, for personal, educational and commercial work, under its End User
License Agreement in [LICENSE.txt](LICENSE.txt). It is proprietary software: copying it to
others, changing it or reverse engineering it is not allowed, as the agreement says. Setup
shows the agreement before installing, and the app shows it in Settings → About & license.

Everything that comes from using Flow, good or bad, is the user's own: the author claims no
credit for it and takes no responsibility for it, and users agree not to bring claims against
the author over it, as far as the law allows (sections 8 – 10 and 13.4 of the agreement).

Flow includes open-source components under their own licences, listed in
[THIRD_PARTY_NOTICES.txt](THIRD_PARTY_NOTICES.txt) and installed beside the app.
