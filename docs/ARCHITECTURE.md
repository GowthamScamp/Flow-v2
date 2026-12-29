# Flow Architecture

## System boundary

Flow is a single-user local desktop application:

```text
Electron shell (desktop/electron)        main.cjs: backend supervisor, window,
  │                                       fuses, CSP, opt-in updates (updates.cjs)
  └─ React renderer (frontend/src)
       ├─ authenticated REST  /api/v1/*   settings, sessions, files, graph, reports
       └─ authenticated WebSocket /api/v2/ws   one socket per open conversation
            └─ FastAPI backend (backend/app)
                 ├─ ws.py ── agent/loop.py ── tools/  (coding, chat)
                 │      └─ research/pipeline.py ── engine.py, timed stages (research)
                 ├─ llm/        Ollama (+ ollama_runtime: start, load, keep,
                 │              unload) and OpenRouter
                 ├─ memory/     SQLite: sessions, message tree, runs, evidence
                 ├─ rag/ + memory/vector.py   Qdrant + FastEmbed library
                 ├─ codegraph/  tree-sitter index + networkx services
                 ├─ search/     Tavily, Exa, Brave, SearXNG,
                 │              DuckDuckGo fallback
                 └─ reports.py  Markdown → HTML / PDF / DOCX
```

Data flow for a turn, end to end:

```text
composer ──prompt──▶ WebSocket ──▶ ws.py ──▶ agent loop or research pipeline
                                              │ model stream (llm/)
                                              │ tool calls ─▶ registry ─▶ approval?
                                              │                 └─▶ tool ─▶ jail / sandbox
                                              ▼
renderer ◀──text_delta / tool / research_update / run events── ws.py
                                              │
                                              └─▶ SQLite (messages, runs, usage, evidence)
```

The backend and renderer share a loopback origin in production. The desktop
generates a new authentication token for every launch, and asks for the same
port each time (`port.cjs`, ADR-078), because the origin is what the window's
stored state belongs to.

## Flow 3.0: one loop, two modes

3.0 keeps everything below and puts one agent loop under two modes, **Work** and **Code**
(ADR-062 – ADR-080, [v3/PLAN.md](v3/PLAN.md); the security analysis is in
[v3/THREAT_MODEL.md](v3/THREAT_MODEL.md)):

```text
ws.py ── agent/factory.py ── build_profile_loop(profile, env)     agent/profiles/
           ├─ Code: files, commands, git, plan, web; CodingRun's checks as a follow-up
           └─ Work: retrieval, Office, Skills, web, apps (MCP), browser, computer
                └─ agent/loop.py ── harness/core.py      rounds, hook points, steering, follow-ups
                                      └─ harness/extensions.py   one switch per safeguard
every app, browser and computer action ──▶ access/policy.decide()  allow · ask · deny
                                            risk · grants · taint · blocklist · apps · limits
stop key · overlay Stop · Esc ──▶ POST /api/v1/runtime/stop-all ──▶ stop_all.py
```

| Where | What it does |
| ----- | ------------ |
| `backend/app/harness/core.py` | The Pi-style loop: one user turn, round by round, with hook points, steering and follow-up queues, and a tool result's `details` and `terminate` |
| `backend/app/harness/extensions.py` | Flow's safeguards as extensions on those hook points, each with its own switch in `HarnessFlags`, so the evals can turn them off one at a time |
| `backend/app/harness/images.py` | `ImageWindow`: only the newest screenshots go to the model (one below a 32k-token window, three otherwise); the history keeps them all |
| `backend/app/agent/profiles/` | `AgentProfile` and `ToolGroup`. `build_profile_loop` offers the groups that apply, trims them to the tool limit, and composes the prompt in a stable order for the prompt cache. `work.py` and `code.py` are the two modes |
| `backend/app/access/` | The permission layer. `policy.decide` is its one decision; `risk.py` puts an action in one of five classes; `grants.py` holds folder (Read, Read and edit) and app (Look, Look and act) grants for a task, a chat or always; `taint.py` marks a chat that has read a screen, a page, mail or an MCP result; `blocklist.py` is the built-in never and always-ask list; `apps.py` says which app owns a window; `limits.py` caps a task at 150 actions, 2 a second, and stops it when the screen stops changing. Task grants and the taint are kept per task while Flow is open (`ws.py`), so _Allow for this task_ holds after leaving a task and coming back; a restart asks again |
| `backend/app/computer/` | The `Desktop` interface and `CuaDesktop`, over the bundled, pinned Cua Driver, which reads each window's UI Automation tree and acts without taking focus |
| `backend/app/browser/` | Edge with Flow's own profile (`launcher.py`), a minimal DevTools Protocol client (`cdp.py`), and the `BrowserSession` interface the tools use |
| `backend/app/mcp/` | Flow's own MCP client: stdio and Streamable HTTP, OAuth, servers started on first use and stopped when idle (`manager.py`), and each tool's name, pin and permission (`catalog.py`) |
| `backend/app/connectors/` | Outlook and Teams (Slack and Gmail are planned), written as MCP servers that run inside Flow (`mcp/inprocess.py`), so they are pinned and permitted like any server |
| `backend/app/tools/apps.py` | `find_tools` and `use_tool`, the model's only view of MCP tools; their schemas never change, so the prompt cache holds whatever servers are added |
| `backend/app/tools/office/`, `backend/app/skills/` | Office files (read Word, PDF, Excel and PowerPoint; write Word, Excel and PowerPoint) and Skills (`SKILL.md` folders). `previous.py` copies a document before it is written over (ADR-080) |
| `backend/app/tools/computer/`, `backend/app/tools/browser/` | `computer_apps`, `computer_look`, `computer_act`; `browser_open`, `browser_look`, `browser_act` |
| `backend/app/stop_all.py` | Cancels every run, then whatever else acts on the machine: the desktop driver, the browser and MCP calls |
| `backend/app/api_apps.py` | `/api/v1/apps`: kept grants, the blocklist, MCP servers |
| `desktop/electron/activity.cjs` | Follows `GET /api/v1/runtime/activity`, registers the global stop key only while something runs, and says whether closing should ask first |
| `desktop/electron/notifications.cjs` | System notifications whose click opens their task, and the taskbar flash |
| `desktop/electron/overlay.cjs` | The "Flow is using…" indicator: never focused, no script in its page; the backend refuses computer actions until it is on screen |

Work's apps, the browser and computer use are imported on first use, never by starting the
server (`tests/test_light_startup.py`). On the wire the general mode is still called `chat`:
the WebSocket accepts `mode=work` and runs it as `chat`, stored sessions keep `chat` and
`research`, and `GET /api/v1/sessions?mode=work` lists both.

## Backend modules

### Settings

`backend/app/settings/`

- strict Pydantic request/persistence/public schemas;
- schema-versioned SQLite migrations;
- provider/workspace/search/application settings;
- OS credential-store abstraction;
- active-provider filtering and hidden legacy rows;
- one save at a time, which keeps permission changes newer than the copy being
  saved (`service.py`, ADR-075);
- a stored field that is no longer valid falls back to its default, with a copy
  of the original in `backups/`, instead of making every setting unreadable.

Internal provider records can deserialize historical kinds (archived by
settings migration v12, ADR-035). New/public provider contracts allow only
Ollama and OpenRouter.

### Provider runtime

`backend/app/llm/`

- provider-neutral streaming protocol;
- OpenRouter SSE adapter and error mapping, on the OpenAI-protocol base class
  (`openai_compatible_client.py`). Streamed `reasoning_details` fragments of one
  thought are joined into one entry, its signature kept, before they go back in
  the next tool round (`reasoning.py`); limits and token counts look at their
  text, not at the JSON around it. Claude's thinking is tied to everything before
  it: a request refused after Flow shortened the conversation is sent once more
  without it, and from 80% of the window only the newest round's is kept;
- Ollama NDJSON adapter and model management, with `prefill()` to read a
  conversation into the model's cache ahead of the next message;
- provider registry with exactly two active registrations;
- `ollama_runtime.py` (ADR-036): starts `ollama serve` when nothing answers at
  a loopback address (argv only, the credential-scrubbed environment, output
  to `logs/ollama-serve.log`), with the integrated GPU unless Ollama's device
  list shows a discrete GPU too, loads the selected model once with the options
  every request shares (`client_options`), keeps it loaded, unloads it on
  request or at exit, and stops a server it started;
- `locality.py` (ADR-076): whether a model runs on this device, the one answer
  for what may be sent to it. Loopback Ollama that is not one of its cloud
  models; anything uncertain counts as the cloud;
- `provider_service.py`: discovery, connection tests, the startup preload and
  the runtime REST routes (`/providers/{id}/runtime`, `/load`, `/unload`,
  `/logs`).

The agent loop depends on the neutral protocol rather than a provider SDK.

A provider endpoint is configuration-controlled, but its response is still
untrusted. `http_limits.py` enforces the ceilings while bytes arrive rather than
after a body is assembled: per line (1 MB), per SSE event (2 MB), per stream
(16 MB cumulative, 100k events), per JSON body (5 MB), and per error body (1 MB).

Every outbound request declines content-codings (`Accept-Encoding: identity`).
`aiter_bytes` yields _decoded_ data, so HTTPX would otherwise expand a whole
transport chunk through the gzip/br/zstd decoder before any accounting could
run — a few compressed kilobytes can become gigabytes inside that decoder, which
no downstream limit can bound. For the same reason `Content-Length` is ignored
when a content-coding is present, because it then measures the compressed body
and cannot be compared against a decoded budget. The same rule applies to the
research fetcher and the search providers, where the remote is genuinely
attacker-controlled.

### Agent and tools

`backend/app/agent/`, `backend/app/tools/`, `backend/app/sandbox/`

- bounded agent loop;
- context compaction and memory injection;
- tool registry;
- cancellation token;
- plans and usage;
- coding/research/general prompt composition;
- workspace and execution policies;
- approvals and streamed command output.

Subject matter is unrestricted, while side effects remain constrained.
[CODING_AGENT.md](CODING_AGENT.md) covers how one coding turn runs, what stops a command, and
how to measure a change.

### Persistence

`backend/app/memory/db.py`

SQLite stores:

- sessions/messages;
- run and provider/workspace/permission snapshots;
- plans and approvals;
- artifacts and checkpoints;
- research sources/documents/notes/citations/reports;
- library documents and their extracted passages (`documents`,
  `document_chunks`);
- background operation state.

SQLite uses WAL, busy timeout, transactions, constraints, and session-level
coordination. At startup, runs and library documents left mid-flight by a
previous process are marked failed with a reason, so nothing reports progress
that no process owns.

`GET /sessions` pages by `(updated_at, id)` in SQL, so a list can be read to its
end however long it is, and `GET /sessions/{id}?history=false` leaves the
messages out. Retention deletes tasks not used for the time the user set, except
pinned ones (ADR-079); what was kept on disk for a deleted task (attached files,
full tool output) goes with it. `/bootstrap` answers before the rest of that
clean-up: old tasks (100 per transaction), the audit log and tool output are
pruned in a task of their own, which is stopped when Flow closes.

A run cut off by a crash is put back at the next start: `recovery.py` rebuilds its
question and what was written from `run_events`, once. A run that has any message
with its `run_id` was saved, and is left alone.

### Memory

`backend/app/memory/vector.py`

- explicit disabled state;
- Qdrant-only enabled state, embedded (`local`, the default, under
  `DATA_DIR/vectors`) or a user-run server (`server`);
- explicit degraded Qdrant state;
- local FastEmbed inference, with the model cached under
  `DATA_DIR/models/fastembed` and constructed once behind a lock;
- batched embedding and upsert (64 texts per round trip);
- embedding-model-namespaced collections;
- deterministic point IDs: a conversation turn by session and text, a library
  passage by document and position;
- `source_type` separates conversation turns from library passages, and
  conversation recall excludes documents rather than requiring a tag that
  pre-2.1.2 turns lack;
- session-filtered recall and deletion, and per-document deletion.

No relational data is moved to Qdrant, and no alternate vector database exists.

### Document library

`backend/app/rag/`, `backend/app/tools/chat/`

- `ingest.py` reads text, Markdown, source code, PDF and Word (`.docx`) files, refusing
  anything else; `POST /documents/url` adds a public web page. PDFs use the isolated research extractor with the library's own limits:
  20 MB, 2,000 pages, 5 million characters, refused rather than truncated.
- `chunker.py` splits at headings, then paragraphs, then sentences, with
  overlap.
- `service.py` (`LibraryService`) persists passages, embeds them, and marks the
  document ready or failed with a reason. A failure removes any vectors already
  written, and search answers only from documents that are ready. Changes to
  one document are serialized, so concurrent reindexes cannot mix versions.
- `limits.py` holds the size limit once. The request schema and the HTTP body
  limit derive from it, and a contract test ties it to the renderer's copy.
- `search_documents` and `recall_memory` are registered for Work runs only when
  a vector store exists, and both are read-only.

### Code graph

`backend/app/codegraph/` (ADR-029)

- `extract.py` outlines one file with tree-sitter (Python, JavaScript,
  TypeScript/TSX, Rust, Go, Java, C, C++): symbols with line ranges,
  signatures and docstrings, plus import, call and inheritance references.
- `index.py` keeps those outlines in `<DATA_DIR>/graphs/<key>/index.db`, keyed by
  content hash, so a rebuild re-parses only changed files (`INDEX_VERSION`
  invalidates old caches).
- `services.py` builds a networkx graph and answers the queries: fuzzy search,
  callers and callees, path, impact, cycles, hubs, entry points, communities,
  module summaries, and bounded projections for the map. Communities (the map's
  areas) are found in sorted order, so a saved file does not renumber them.
- An import of a Python standard module stays external, even where the project has
  a file of that name further in (`app/utils/logging.py`). A name the library does
  not have (`email.sender`) is the project's.
- `runtime.py` owns one index per workspace, a debounced file watcher, and the
  `graph_progress` / `graph_status` / `graph_updated` events. Entries are
  bound to the event loop that created them.

Parsing is local and never sees a model or the network. The renderer draws the
map with Sigma (WebGL) and graphology in a lazy chunk; layouts run in a worker.

### Research

`backend/app/research/`, `backend/app/search/`, `backend/app/tools/research/`
(ADR-040, which replaced ADR-030's worker loops; depth by work, ADR-058)

```text
Standard (ceiling 240 s)  route ∥ library ─▶ search ×≤3 (+papers) ─▶ gate+rerank
                          (keep 10) ─▶ read the best 4 in full ─▶ evidence ─▶ write
                          ─▶ check ─▶ deliver
Deep (ceiling 600 s)      route ∥ library ─▶ model plan (4–6 sub-questions)
                          ─▶ wave 1 (+papers) ─▶ gate (keep 25), triage ─▶ extract
                          lanes (≤12 in full), primary-source chase ─▶ read per
                          sub-question ─▶ interim brief ─▶ up to 3 rounds of
                          reflect ─▶ search the gaps ─▶ outline, sections, summary
                          ─▶ check (+entailment) ─▶ deliver + methodology
```

- `presets.py`: what each mode does (sources kept, pages read in full, gap
  rounds, Tavily credits) and the second each stage must end by. The clock is
  a ceiling for a slow local model, not a schedule, and no time is shown to
  the user.
- `clock.py`: the run clock; every stage runs in `run_stage` with its end
  second and a deterministic fallback, so a late or failed stage thins the
  answer instead of ending the run, and a stage ends as soon as its work is
  done. Stop cancels every lane; Write now (`hurry`) moves the clock to the
  writing stage.
- `router.py` (route and Deep's plan, each with a heuristic fallback),
  `gate.py` (dedupe, tiers, freshness, two per domain, cross-encoder rerank),
  `evidence.py` (numbered sentences, so quotes are verbatim; a deterministic
  floor), `writer.py` (`[E#]` tags mapped live to `[n]`; the check of tags,
  numbers and dates) and `engine.py` (the two stage graphs, credit and spend
  caps, the library lookup over migration 15's FTS5 index).
- `pipeline.py` routes chat replies and evidence follow-ups, reads the user's
  files and links first, saves state to `research_runs` (resume, and each
  delivered run's record for Settings › Usage) and emits `research_update`
  events for the run's block in the transcript. No research model call has
  tools; pages the engine reads itself go through `fetch_page`, so its SSRF,
  robots and permission rules hold.
- `web.py` is the fetch policy: an honest user agent, robots.txt, per-host
  pacing and a 24-hour page cache, behind the existing SSRF guard
  (redirect, DNS, port, size and time limits). Pages are reduced to main
  content with trafilatura.
- `quality.py` normalises URLs and ranks sources by relevance, authority and
  recency. Evidence notes carry claim, verbatim excerpt, URL, publisher,
  author, date and locator. Sources are deduplicated by normalised URL and by
  content hash.
- Checking claims: `writer.check` confirms that each cited sentence's tags,
  numbers and dates appear in its evidence. In Deep, `engine._entail` has the
  model judge the riskiest sentences against their evidence, and those it cannot
  confirm are marked _(unverified)_. The engine appends "Limitations and
  confidence", the source list and the methodology. `verify.py` splits a report
  into cited claims for the citation index and the research eval.
- `reports.py` parses Markdown once and renders HTML, PDF and DOCX, so tables
  survive every format.

### API and protocol

`backend/app/api_v1.py`, `backend/app/ws.py`, `backend/app/protocol.py`

- authenticated REST under `/api/v1`;
- strict body limits and redacted validation errors (8 MiB per mutation, with
  a per-route override for library uploads, attachments, task import and a
  canvas);
- user-initiated workspace entry create/rename/delete, jailed to the workspace
  root, refusing the root itself and any symlink, never overwriting an existing
  path, and audited per change;
- versioned WebSocket envelopes;
- one active run per session, which carries on when its window leaves; a client
  that comes back is replayed what it missed;
- `approval_resolved` for every answered, expired or stopped approval, so a
  replay never asks again what was answered;
- deterministic event ordering;
- exactly one terminal run event;
- disconnect/cancellation persistence: a run's messages are saved before the
  snapshot after the turn, and runs get 8 seconds to end when Flow closes
  (`run_registry.SHUTDOWN_GRACE_S`; the desktop waits 15);
- text that can always be stored and sent (`text_safety.py`): half a character
  pair becomes the replacement mark;
- one sample of every event in `frontend/src/ws/contract.json`, written by the
  server's own code and a scripted run (`backend/tests/contract_run.py`) and read
  by the renderer's decoder. After a change to an event, write it again with
  `FLOW_UPDATE_GOLDEN=1 python -m pytest tests/test_event_contract.py`, then
  Prettier and `vitest run src/ws/contract.test.ts`;
- schema-v6 per-run retention, with active reconnect replay and atomic
  terminal-state content purging when history retention is disabled.

### Audit

`backend/app/audit.py`

- append-only JSONL;
- secret-aware recursive redaction;
- run/turn/tool/approval identifiers;
- bounded records;
- rotation, pruning, filtering, and export.

## Frontend modules

`frontend/src/`

- `api/`: authenticated client and generated OpenAPI contracts;
- `app/navigation.tsx`: the minimal router — a browser provider and an in-memory
  one for tests — with navigation restricted to the application origin;
- `App.tsx`: lazy-loads the workbench, onboarding, settings and shortcut help;
  there is no opening page (ADR-074), so `/`, `/work` and `/coding` open a new
  task, and audit, 2.x and legacy `/settings/:section` links are redirected
  from the current path;
- `store/app.ts`: bootstrap plus sidebar, artifact, and runtime-panel state, and
  `changeSettings`, the one way to save a setting from outside Settings;
- `lib/mergeSettings.ts`: `rebase`, which replays only what was edited onto the
  newest settings (ADR-075);
- `store/session.ts`: conversation transport and timeline; reads a saved task
  without a connection when its model is not ready;
- `store/composer.ts`: the prompt draft and the files waiting to be sent, per
  task;
- `store/runs.ts` + `hooks/useRunNotifications.ts`: the one `/runs` poller, and
  the one place that tells the user another task needs them or is done;
- `store/unsavedDrafts.ts` + `store/workspaceFiles.ts`: open files and every
  edit not saved yet, kept outside the panels that show them (ADR-077);
- `store/shells.ts` + `components/shellSessions.ts`: the user's own shells, one
  per workspace, which the runtime panel only displays;
- `store/theme.ts`: theme selection;
- `store/modelRuntime.ts` + `components/ModelStatus.tsx`: the top bar's model
  chip (loading, in memory, not loaded, offline) with Load and Unload;
- `components/ThinkToggle.tsx`: the composer's per-conversation Think toggle;
  the choice rides on each prompt (`PromptMessage.thinking`), so changing it
  never reconnects the conversation;
- `components/settings/LocalModelSection.tsx`: Settings › Providers & models ›
  Local model (Ollama);
- `components/Onboarding.tsx`: skippable two-provider setup (Ollama,
  OpenRouter);
- `components/TaskListPage.tsx`: All tasks (`?view=tasks`), every task in a
  mode, however many, with search and bulk delete;
- `components/RuntimeRow.tsx`: the sidebar's foot, the model new tasks use,
  where it runs and its last check;
- `components/ComposerMenu.tsx`: the composer's ＋, attach files and the
  choices for the next message (research, format, web search, thinking);
- `components/ProviderSettings.tsx`: provider configuration/runtime controls;
- `components/Workbench.tsx`: the shell;
- `components/SessionSidebar.tsx` + `SessionList.tsx`: conversation history;
- `components/TopBar.tsx`: the task's name and run context, the workspace
  picker, and `PermissionPicker` (shown in Code's composer);
- `components/ArtifactPanel.tsx`: the right rail, Steps, Outputs and In use,
  plus Code's Changes, Files and Graph;
- `components/RuntimePanel.tsx`: streamed command/test output, the user's own
  shell, and problems;
- `components/tabKeyboard.ts`: shared roving-tab-stop, arrow, Home, and End
  keyboard behavior for artifact, workspace, and runtime tabs;
- `components/Conversation.tsx`: transcript and reconnect states;
- `components/Composer.tsx`: persistent draft, attachments, slash commands,
  `@` mentions, and the offer to add an oversized file to the library;
- `components/mentions.ts`: mention parsing, replacement, and path ranking;
- `components/LibraryPanel.tsx`: the document library Work searches;
- `components/GraphPanel.tsx` + `components/graph/`: the code graph's Map
  (WebGL renderer with a Web Worker layout, its own lazy chunk) and Overview
  tabs;
- `components/settings/UsageSection.tsx`: Settings → Usage, tokens by mode for
  Ollama and the API apart (`GET /usage/summary`), with custom pricing for API
  models (`PricingOverrides.tsx`);
- `components/CheckpointWorkspace.tsx`: file checkpoints grouped by turn, with
  per-file and whole-turn revert;
- `components/ApprovalDialog.tsx`: write and command review, including the
  turn-scoped grant for the remaining file writes;
- `components/CommandPalette.tsx`: any task by title or text, Code folders,
  settings sections and commands;
- `components/SettingsDrawer.tsx`: the focus-managed settings window, mounted
  only while open; `SettingsView.tsx` saves each change as it is made;
- `components/TaskCenter.tsx`: cross-screen run status and cancellation.

### Navigation and shell layout

There is no launch screen and no mode home (ADR-074). Every launch opens a new
Work task: `/`, `/work` and `/audit` redirect to `/work/new` (the last with
`?settings=audit`), and `/coding` to `/coding/new` (`homeRedirect` in
`lib/modeMemory.ts`). A new task is the home: a greeting, the composer in the
middle of the page and ideas under it. A persisted session is created lazily by
the first prompt, and the route becomes `/<mode>/<id>`. The 2.x routes
`/chat/*` and `/research/*` redirect to `/work`. Settings (`?settings=`), a
project's page (`?project=`) and All tasks (`?view=tasks`) are query
parameters and open over the mounted current task.

The workbench keeps the sidebar on the left (the Work | Code switch, New task,
search, All tasks, Extensions, projects and recents, the model at the foot),
the transcript in the middle, the right rail (Steps, Outputs, In use) on the
right, and, in Code, a resizable runtime panel below.

```text
┌──────────────┬────────────────────────────┬──────────────────┐
│ sidebar      │ top bar                    │ side panel       │
│ Work | Code  ├────────────────────────────┤ Steps · Outputs  │
│ new · search │ transcript                 │ · In use         │
│ projects ·   ├────────────────────────────┤ (Code: Changes,  │
│ recents      │ composer                   │ Files, Graph)    │
│ model · audit├────────────────────────────┤                  │
│ · settings   │ runtime panel (Code)       │                  │
└──────────────┴────────────────────────────┴──────────────────┘
```

The side panel (`ArtifactPanel`, labelled "Task details") has the same three
tabs in every task: **Steps** (the plan as a checklist, then the tool trace),
**Outputs** (the canvas, or a research task's report and sources) and **In
use** (the folder, the model and tools, and in Work the document library). A
Code session adds **Files** and **Graph** once it has a folder and **Changes**
once it changed a file. `GROUP_OF` maps the older tab ids the rest of the app
asks for (`plan`, `report`, `library`, …) onto these tabs. The panel opens by
itself once per task, the first time a run makes a plan or an output; it is
otherwise opened with Ctrl+. or the top bar. The bottom runtime panel carries
terminal and test output and Problems, in Code only.

Settings is a centred window, and Audit is one of its sections, so opening
either leaves the task behind it mounted. `/audit` remains routable as a deep
link and redirects to a new task with Audit open. The command palette is the
fast path to tasks, workspaces, the side panel's tabs, runtime output, and
settings.

### Conversation mode

Work or Code belongs to the _conversation_ (a research task is a Work task that
researches). It is chosen with the sidebar's Work | Code switch (Ctrl+1 /
Ctrl+2) before the first message, and is fixed afterwards. There are no mode
badges: the switch says which mode is on screen, and the sidebar and All tasks
list only that mode's tasks. Chat and Research conversations from 2.x open in
Work.

The two modes differ on the server, not only in the UI. Work (`mode=work`, run
as `chat`) gets the general profile: memory and the document library, Office
files in folders granted through the approval card, skills, web, MCP apps, the
browser and computer use. Code gets the coding profile in the session's folder:
files, commands, git, the plan and web, with the folder held against other Code
runs (`_folder_held_by_run`) and checkpoints for rollback. A Code session with
no folder runs the general loop without tools, which the new-session screen
says before the first message.
`session.startConversation()` is the only action that clears a transcript;
choosing a mode never discards one.

### Styling

Colour, type, and spacing resolve through CSS custom properties defined in
`styles/tokens.css` and themed in `styles/themes.css`, so the Appearance settings
for theme, accent, font scale, and reduced motion reach every component.
Tailwind is used for layout utilities only; its `accent` palette is mapped onto
the same custom properties so the two systems cannot drift.

The type scale is defined in `rem` (`--text-xs` … `--text-3xl`, `--text-code`)
against a root font size the appearance setting controls. `--text-xs` (11px) is
the floor; nothing in the product renders smaller.

Stylesheets are split by area: `tokens`, `themes`, `globals`, `shell`, `chat`,
`hub`, `artifacts`, `settings`, `onboarding`. `main.tsx` imports them in order: `tokens` and `themes`, then `styles.css` with the Tailwind
directives and the semantic colour layer, then the rest.

## Desktop modules

`desktop/electron/`

- single-instance lifecycle;
- backend process launch and recovery, including a restart offer when the
  backend or the window's page stops by itself;
- the same loopback port on every launch (`port.cjs`, ADR-078);
- a question before closing while something runs;
- notifications that open their task (`notifications.cjs`) and the right-click
  menu (`context-menu.cjs`);
- safe BrowserWindow settings;
- preload bridge;
- the workspace folder picker, and two fixed folders Settings can open (Flow's
  data and its skills);
- "Show in folder" after a download (`downloads.cjs`): the main process keeps the
  path and gives the page a random id, forgotten after an hour;
- the stop key chosen in Settings, held only while something runs, and said when
  another app has it (`activity.cjs`);
- the mark that tells the backend it is installed (`FLOW_INSTALLED`), so other
  programs' variables are left alone (`config.py`);
- token delivery;
- navigation, window-open, and permission denial (clipboard writing from Flow's
  own page is the one permission granted);
- window/panel persistence;
- diagnostics and logs. `httpx` and `httpcore` only log warnings
  (`logging_setup.py`): their request lines held every search word and address.
  uvicorn's own lines keep the path and leave out what was asked for.

The renderer has no unrestricted Node.js access.

## Data flow for one prompt

```text
Composer
  → session store validates connected transport
  → WebSocket prompt
  → backend busy/size/schema validation
  → run + turn IDs
  → same-session Qdrant recall (optional)
  → context build/compaction
  → local model started and loaded if needed (Ollama; `model_status` events)
  → provider stream
  → text/tool events
  → policy + optional approval
  → tool output back to provider
  → terminal response
  → SQLite outcome persistence and privacy purge when required
  → Qdrant turn upsert (optional)
  → run_completed
```

If Qdrant fails, the provider stream continues. If a side-effect approval is
rejected, the rejection is returned to the model as a tool result. If the model
fails, the run still emits one terminal event and persists its outcome.

## Provider data model

Common public fields:

```text
id, name, kind, base_url, model,
context_window, max_output_tokens, temperature,
capabilities, enabled, health, masked credential state
```

`kind` is `ollama` or `openrouter`. An Ollama `base_url` must be a loopback
address; OpenRouter's is fixed. The vLLM runtime fields went with vLLM
(settings migration v12, ADR-035).

## Security defaults

What a new installation starts with:

- the backend listens on loopback only, and every REST and WebSocket request needs the token of this
  launch;
- request schemas are strict and bodies limited (8 MiB; more only for library uploads, attachments and
  task import, less for a canvas: see invariant 16);
- WebSocket origins are checked, and Electron refuses navigation and permissions;
- Code starts in Edit, where every write and command asks;
- no command runs on the host until the workspace is trusted, and network access is approved separately;
- subprocesses get an environment without secrets;
- workspace writes are atomic and hash-checked, and research fetching is guarded against SSRF;
- `ollama serve` is started with an argument list, never a shell;
- computer use is off until it is turned on. It acts only in apps the user granted, never in blocklisted
  apps, password fields or elevated windows, and only while the "Flow is using…" bar is confirmed on
  screen;
- sending, submitting, deleting, paying, installing and signing in always ask, in apps and in Flow's
  browser;
- MCP tools are pinned by hash when added, so a changed tool needs a review. Tools that send are blocked
  until Sending is on, and then ask every time;
- one stop key (Ctrl+Alt+Shift+S, or the one the user chose) cancels every run and interrupts any
  computer-use, browser or MCP action in progress.

## Security invariants

1. The production server listens only on loopback, and on Windows holds its port
   alone.
2. REST and WebSocket require the launch token.
3. Secrets are stored outside SQLite.
4. Public schemas never expose secret references.
5. Provider and Qdrant URLs reject credential-bearing/unsafe targets.
6. Every subprocess the backend starts (commands, git, ripgrep, the terminal,
   `ollama serve`) gets a credential-scrubbed environment: secret-shaped names
   (keys, tokens, passwords, the launch token), credentialed proxy URLs and what
   the desktop app sets for Flow alone (`DATA_DIR`, `FRONTEND_DIR`, its log's
   place, `FLOW_INSTALLED`) are removed (`sandbox/process.py`,
   `scrubbed_environment`).
7. Every command passes one execution policy.
8. Workspace writes are bounded, atomic, and hash-checked.
9. `ollama serve` is started with an argument list, never a shell, and only for
   a loopback address.
10. Research fetching revalidates DNS and redirects.
11. Every outbound HTTP response is bounded while it arrives, and no surface
    accepts a content-coding that could amplify inside the decoder.
12. Helpers have a wall-clock deadline, a bounded output capture, and
    process-group termination, and an Ollama server Flow started is stopped
    with its process tree at exit within the desktop's grace period, so no
    child outlives the backend. On Windows that server is also tied to Flow by a
    Job Object without a memory limit (`process_tree.end_with_flow`), so it ends
    even if Flow crashes or Setup closes it.
13. Unsupported provider profiles cannot start new runs.
14. Vector failure cannot replace or corrupt relational persistence.
15. The app shell is served under a Content Security Policy whose
    `default-src`/`connect-src` are `'self'`, so the renderer has no egress
    route to a remote host.
16. Every mutation body is capped at 8 MiB before dispatch. Larger caps, each on
    its own routes: library uploads (from the 20 MB document limit), attachments
    and task import (64 MiB). A canvas save has a smaller one (5 MiB).
17. A picture Flow took of the screen, a page or a connected app goes only to a
    model on this device, unless the user agreed to the cloud; that is decided
    for each request (`llm/locality.py`, ADR-076).
18. Blocking disk work never runs on the event loop: graph parsing, vector-store
    construction, and workspace path resolution happen in worker threads, so
    one session cannot stall another's stream.

### Renderer hardening

The transcript renders model-authored Markdown, so the renderer is treated as
handling untrusted content:

- no `dangerouslySetInnerHTML`, `innerHTML`, `eval`, or `new Function` anywhere
  in the frontend — React escaping is the only rendering path;
- `MarkdownMessage` linkifies only `https?://` URLs, so a `javascript:` target
  renders as text and never becomes an anchor; a remote picture is shown as a
  link and never fetched;
- `backend/app/main.py` serves the shell with `Content-Security-Policy`,
  `X-Content-Type-Options: nosniff`, and `Referrer-Policy: no-referrer`.
  `script-src` stays free of `'unsafe-inline'`: the one inline script (the
  pre-paint theme setter) is admitted by a sha256 hash computed from
  `index.html` at startup, so editing the shell cannot leave a stale hash
  behind. The page itself is sent with `Cache-Control: no-cache`, so an upgrade
  never shows the old one. The policy is a response header rather than a `<meta>` tag so the
  Vite dev server, which needs inline scripts and eval for HMR, is unaffected;
- Electron denies in-shell navigation, routes external links to the system
  browser, and refuses every permission request except writing to the clipboard
  from Flow's own page.

`backend/tests/test_static_frontend.py` locks the policy, the hash mechanism,
and the SPA catch-all ordering.

## Build architecture

The React build is copied into the desktop resources. PyInstaller creates an
onedir backend containing FastAPI, provider HTTP adapters, report tooling,
Qdrant client, FastEmbed, ONNX runtime, and credential backends. Electron Builder
packages the backend and frontend.

Windows artifacts are built on Windows. AppImage and `.deb` artifacts are built
on Ubuntu/Linux CI. External inference runtimes and model files are never
bundled.

The production frontend is route-split and manifest-checked: the entry chunk
must remain below 500 KiB and any isolated lazy chunk below 700 KiB. The code
map and the C++ grammar stay in their own lazy chunks. The results of the
latest full verification are in [VERIFICATION.md](VERIFICATION.md);
2.1.3's are in [history/2.1-verification.md](history/2.1-verification.md).
The local Windows binaries remain unsigned development artifacts pending
signing and native Ubuntu qualification.
