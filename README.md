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
- **A research report says "Limited sources"** — no web search profile is
  selected, so only arXiv, OpenAlex, Semantic Scholar and Wikipedia were
  searched. Add one in Settings > Search & research.
- **Code search is slow when running from source** — the packaged app ships
  ripgrep; from source, install it (`winget install BurntSushi.ripgrep.MSVC`)
  or point `FLOW_RG` at an `rg.exe`. Without it a slower built-in
  search is used.
- **Anything else** — Settings > Diagnostics > Export diagnostics writes a
  zip of redacted logs, versions and health checks (no keys, no transcripts)
  that you can attach to a report.

## Using Flow

Every launch opens the workflow chooser. Chat, Coding Assistant, and Research
Assistant each open a mode home with New Task, recent conversations,
background tasks, and the current provider/search capability. Opening a mode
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

**Modes.** A conversation is **Chat**, **Coding**, or **Research**. Its mode is
immutable after creation, so the sidebar's mode switcher starts a new
conversation in that workspace rather than converting the current one. Each mode
home and sidebar lists only its own sessions. Chat has no workspace and never
touches files or runs commands. Its only tools are read-only retrieval over the
document library and past conversations, and they exist only while semantic
memory is on.

**Context and runtime.** One contextual panel shows what applies to the
conversation: Plan, Files, Changes, Graph, and Trace in coding; Plan, Sources,
Report, and Trace in research; Library (and Trace, once retrieval runs) in chat.
Approved commands, tests, and Problems use the resizable runtime panel, which
chat does not have. Both become drawers on narrow windows.

**Document library (chat).** Turn on semantic memory in Settings > Vector
memory, then add text, Markdown, source code, or PDF files of up to 20 MB from
the Library tab. Each file is split into passages and indexed once, so any
later chat conversation can search it. The model calls `search_documents`, and
the passages it uses appear as citation chips naming the document. A file too
large to attach to a prompt is offered to the library instead. The first
document downloads the ~130 MB FastEmbed model into the app's data folder, so
it takes longer than the rest. A document whose indexing fails, or was cut off
by closing the app, is kept with its reason and a Reindex button. Only the
extracted text is stored, so reindexing asks for the file again. Chat can also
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

**How a research run works.** A research question goes through a pipeline
rather than a single chat loop:

1. **Route.** Greetings and rewording answer directly. A follow-up that earlier
   evidence already covers is answered from that evidence. Everything else is
   researched.
2. **Clarify** (optional). At most three questions, only when the answer
   depends on them. Reply "skip" to start with stated defaults.
3. **Plan.** A short brief and a list of sub-questions appear in the run dock
   above the composer. With the Standard and Deep presets you can edit, add or
   remove sub-questions and the **pages to read first**, then press **Start
   research**. Starting is your consent for that run's searches and page reads;
   a permission set to *deny* still wins.
4. **Investigate.** One worker per sub-question searches, reads pages
   (main content only, via trafilatura) and records evidence notes. Each note
   holds a claim, the URL, a verbatim excerpt that is checked against the page,
   and publisher, author and date where known. Workers have read-only tools;
   text in a page can never make them write files, run commands or send data.
5. **Reflect.** The run looks for gaps and contradictions and does another
   round until the evidence is enough or a budget runs out.
6. **Write and verify.** The report is written only from the notes. Every
   cited claim is then checked against its excerpts; unsupported claims are
   marked *(unverified)*. Every report ends with **Limitations and confidence**
   and a numbered source list.

The dock shows the plan, each worker's progress, the sources read (with their
icons), and meters for sources, time and cost. Pick **Quick**, **Standard** or
**Deep** next to the composer and lower any budget; the estimate updates as you
do. A message sent while a run is going steers it ("prefer official sources")
instead of starting another. An interrupted run — app closed, connection lost —
is offered for **Resume** when you reopen the conversation. Hovering a `[n]`
citation shows the excerpt behind it. Reports export as Markdown, HTML, PDF or
DOCX, tables included, and their sources as BibTeX or RIS for a reference
manager. URLs and DOCX files can also be added to the document library.

Next to the depth, choose how the run reports and where it may look:

- **Report:** a detailed report, a brief, a comparison (a table of options
  against criteria), a literature review, or a fact-check (a verdict with the
  evidence for and against). Every style ends with Limitations and confidence.
- **Sources:** only these sites, sites to prefer, sites never to use, and how
  recent the material must be. Each search engine receives the rules as its own
  filters, and every result, page and paper is checked against them again; the
  report states which rules applied. A site name that is not one is refused as
  you type it.
- **Your own sources:** attach text or PDF files to the question, or paste
  links in it, and the run reads them first. They are cited like any source
  (a file as "your file") and are always read, whatever the site rules say. A
  long document is read on, or searched for the passage that answers, rather
  than cut at its first page.

When the report is in, the dock and the end of the Report tab suggest up to
three questions to research next, taken from the report's open questions; one
click starts that run.

**Web access outside research.** In coding and chat, every permission preset
asks before external network access. The review dialog names the query or URL,
and "Allow web access this turn" covers the rest of the turn's searches and
reads in one decision; like the write grant, it ends with the turn and never
covers a command or a file write.

**Code graph.** When a coding workspace is attached, Flow parses it with
tree-sitter (Python, JavaScript, TypeScript, Rust, Go, Java, C and C++) into a
graph of files, symbols, imports, calls, inheritance and tests. Parsing is local:
no model and no network are involved. The index lives in the app's data folder,
never in the repository. A file watcher keeps it current; you can switch that off
in Settings > Code graph, and the agent's own edits are applied either way. The
agent gains a `graph_query` tool for structural questions — where something is
defined, what calls it, what a file imports and who imports it, how two things
connect, what breaks if it changes, where the churn is — and prefers it over
repeated text searches. Once the graph is ready, each coding conversation also
starts with a short **repository map** (the most-connected files and their main
definitions, about 1,500 tokens), so the agent knows the layout before it reads
anything; Settings > Code graph switches it off. The coding composer offers
`/fix`, `/review`, `/explain` and `/tour`. The Graph panel has two tabs, and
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
- ships `THIRD_PARTY_NOTICES.txt`, the licences of every bundled package.
  Regenerate it after dependency changes with
  `backend\.release-venv\Scripts\python.exe scripts\generate-notices.py`;
- verifies the Electron fuses and writes checksums.

**Signing.** Set `CSC_LINK` (path or base64 of a `.pfx`) and
`CSC_KEY_PASSWORD` before `dist:win` and electron-builder signs the
installer, the portable executable and the app. Without them the build is
unsigned, and Windows SmartScreen will warn on first run.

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

### Status of the last full run (2026-10-25 – 26, Windows 11 x64, v2.1.3)

Everything below ran on the final code, commit `766dd48`.

| Gate | Result |
| ----------------------------------------------------------- | ---------------------------------------------------------------------------------------------- |
| Release toolchains | Node.js 24.18.1 and Python 3.14.6 (Windows); Python 3.12 (Linux) |
| `scripts/verify.py` (the CI gate) | passed: Ruff and format (313 files), strict mypy (173 files), compileall, `pip check`, secret scan (656 files), LF, ESLint and Prettier, the desktop `node --test` suite (23), `tsc`, Vitest, the production build, bundle sizes, API freshness, backend pytest |
| Backend `pytest -W error` (`.venv`) | 1437 passed, 4 platform-capability skips |
| Backend `pytest -W error` (`.release-venv`) | 1437 passed, 4 platform-capability skips; `pip check` clean |
| Frontend Vitest | 611 passed (78 files) |
| Frontend `vite build` | 69.9 KiB entry; largest lazy chunk 622.6 KiB (budgets 500 / 700 KiB) |
| Playwright e2e, production build (`npm --prefix e2e test`) | 51/51; axe clean; the screen audit's 35 screens clean at 360, 768, 1280 and 1920 px in both themes; no backend errors in its log |
| Playwright e2e, development build (`test:dev`) | 22/22 |
| `npm audit` (frontend, desktop, e2e) | 0 vulnerabilities each |
| `scripts/audit-python.py` (pip-audit, Windows lock) | no known vulnerabilities; Pillow 12.3.0's 37 advisories are a reviewed exception, listed by ID (B-114) |
| `dist:win` (NSIS + portable) | built `Flow Setup 2.1.3.exe` and `Flow-2.1.3-portable.exe` (Electron 43.8.3); 7 production fuses verified; both artifacts and checksums verified |
| `smoke:packaged` | PASS — frozen backend, authenticated transport, renderer |
| `smoke:portable` | PASS — the same from the portable executable |
| `flow-server.exe --self-check` | 6/6: page extraction and metadata, DOCX and PDF export, tokenizer, 9 code grammars |
| `verify:release-version` | Flow 2.1.3; all metadata agrees |
| `smoke:local-rag:packaged` | PASS — clean-cache frozen-backend document index, authenticated retrieval, delete, cleanup |
| Local model through Flow's runtime (`scripts/bench-local-inference.py`) | PASS on port 11436 with a temporary data folder: `qwen3.5:2b` fully on the Intel Arc (2.75 GB, 32k context); first chat reply 3.1 s; a new coding conversation's 3,061-token prefix 8.8 s cold, 1.9 s cached; stopped with nothing left running |
| Direct FastEmbed + embedded-Qdrant live gate | PASS — clean-cache model download, inference, recall, delete, cleanup |
| Live Ollama gate (`CODECHAT_RUN_LIVE_OLLAMA=1`) | PASS against a separate `ollama serve` 0.40.6 on port 11436: model discovery and a streamed answer from `qwen3.5:2b` (on the CPU, where a plain `ollama serve` puts it here without Flow's integrated-GPU setting); stopped with nothing left running |

The four backend skips are explicit Windows symlink-capability checks covering
API, graph, workspace guidance, and workspace entry handling. Their fail-closed
branches remain covered without relying on that host capability. Live
integrations are not counted as backend skips because they live under
`backend/live_tests`, outside the normal offline suite. The FastEmbed and
Ollama gates passed; OpenRouter, Tavily and remote Qdrant were skipped because
their prerequisites (credit or keys) were unavailable.

Checksums for the current artifacts are in
`desktop/release/SHA256SUMS-win32.txt`; treat that file as authoritative rather
than any hash quoted in prose. For this exact 2026-10-26 build they are:

- installer: `27f2b48c4ba406f0142fcc13d7792a09210c4c53d5ee3f69d74c15ea6f80c04e`;
- portable: `eb340b98dcdeb750bedfaf64799da0d8e425a981f5d0df86e1ce50b00fcb7e24`.

`npm audit` reached zero by upgrading rather than suppressing. The 2.1.3 locks
retain the patched Browserslist release in the frontend toolchain and
`@xmldom/xmldom` in the desktop build tree. The Python lock uses `pypdf` 6.21.2,
also its security floor. Pillow is the one reviewed exception: every advisory
is fixed only in 13.0, which fastembed does not allow yet, and no user's image
reaches Pillow (B-114). Remove its IDs from `scripts/audit-python.py` when
fastembed allows Pillow 13.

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
