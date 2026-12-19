# Flow Production Workflow

This document describes Flow from the product-level user journey down to
process startup, API calls, WebSocket events, agent execution, approvals,
storage, recovery, and packaging. It is the operational reference for the
FastAPI, React, Electron, SQLite, Qdrant, Ollama, and OpenRouter code.

## 1. High-level workflow

Flow has three product layers:

1. Choose Work or Code (or Research a topic, which is a Work task).
2. Open that mode's home and choose a new or existing task.
3. Work in a focused agent workbench while Flow persists and supervises the
   run.

One agent loop (`backend/app/harness/core.py`) runs both modes; an
`AgentProfile` (`backend/app/agent/profiles/`) gives each its tools and prompt,
and the permission layer (`backend/app/access/`) sits under both.

```text
Electron desktop
  -> starts an authenticated loopback FastAPI service
  -> loads the React application from the same trusted origin
  -> opens the launch screen
       -> Work home
            -> new draft (optionally researching) or existing task
            -> Work workbench
       -> Code home
            -> new draft or existing coding session
            -> Code workbench

Workbench prompt
  -> lazy session creation on first send
  -> immutable provider/workspace/permission snapshot
  -> versioned WebSocket run
  -> planning and iterative model/tool loop
  -> verification or evidence evaluation
  -> persisted response, artifacts, usage, trace, and terminal status
```

The application can open with no provider, workspace, search service, Ollama,
or Qdrant. Configuration is optional during onboarding and remains available
later in the Settings drawer.

Ollama (on this computer) and OpenRouter (in the cloud) are the only model
providers (ADR-035). Tavily, Exa, Brave and SearXNG are optional research
search integrations; the built-in DuckDuckGo adapter needs no key. Qdrant is the
only vector-memory backend; SQLite remains the authoritative relational store.

## 2. Desktop startup and trust boundary

### 2.1 Electron startup

1. Electron acquires the single-instance lock.
2. A loading/recovery window is shown immediately.
3. Safe window bounds and panel state are restored.
4. Electron creates a cryptographically random token for this launch.
5. It locates the packaged backend:
   - Windows: `flow-server.exe`;
   - Ubuntu: `flow-server`;
   - development: the project's Python environment.
6. It starts the backend on `127.0.0.1` with the token, application data path,
   and built renderer path.
7. It polls the readiness endpoint with a bounded timeout.
8. It loads the renderer only from the expected backend origin.
9. A renderer-ready and authenticated API check completes the boot sequence.

The renderer has no unrestricted Node.js access. The preload bridge exposes
only narrow operations: obtain the launch token, select folders/files, open
approved external locations, request diagnostics/restart actions, and show a
sanitized desktop notification.

Electron denies unexpected permissions, top-level navigation, arbitrary new
windows, and untrusted IPC senders.

### 2.2 Backend startup

The FastAPI process:

1. resolves application-data and packaged-asset paths;
2. opens settings and agent SQLite databases in WAL mode;
3. sets the busy timeout and applies forward-only migrations;
4. initializes the OS credential abstraction;
5. initializes audit, provider, and operation services, and the Ollama
   runtime;
6. registers authenticated `/api/v1` REST and WebSocket routes;
7. mounts the built SPA after API routes;
8. reports readiness;
9. in the background, loads the selected Ollama model (starting `ollama serve`
   if nothing answers at its loopback address), so the first message does not
   wait for the weights.

The backend never binds production traffic to a non-loopback interface.
Provider keys and the launch token are not supplied to any subprocess,
`ollama serve` included.

## 3. Application routing and navigation

Stable routes are:

```text
/                         launch screen
/work                     Work home
/work/new                 a new Work task (`?research=1`: one that researches)
/work/:sessionId          Work workbench
/coding                   Code home
/coding/new               a new Code session
/coding/:sessionId        Code workbench
/audit                    deep link that opens the Audit section of the drawer
?settings=<section>       Settings drawer over the current route
?in=<projectId>           the new task joins that project
```

In-app entry points to Audit — the sidebar, the launch screen, and the command
palette — all use `?settings=audit`, so the screen you were on stays mounted.
`/audit` matches no screen of its own, so navigating to it replaces the current
screen with the launch screen; it exists only for external links.

The 2.x routes redirect, keeping their query string: `/chat/*` and
`/research/*` go to `/work/*`, and `/research/new` to `/work/new?research=1`.
Legacy `/settings/:section` addresses open the drawer on that section.

Every application launch begins at `/`. Selecting a workflow opens its mode
home, not an empty persisted conversation. Browser/Electron Back and Forward
use normal route history. Returning to the launch screen does not cancel
backend-owned runs.

Work and Code are immutable for a persisted session. Starting the other mode
creates a new draft. Recent lists are filtered by mode and may show active-run
indicators.

## 4. Bootstrap, onboarding, and disconnected operation

### 4.1 Bootstrap

The renderer calls `GET /api/v1/bootstrap`. The response contains public
settings, active providers, workspaces, recent sessions, research-search
profiles, Qdrant health, capability flags, and credential-store diagnostics.
Secret values and secret references are excluded.

`onboarding_required` depends only on `onboarding_completed`. It does not depend
on provider or workspace availability.

### 4.2 Onboarding

The provider page has exactly two choices:

- Ollama, on this computer;
- OpenRouter, with one API key.

Saving a provider and testing a provider are separate. Every page offers
Continue, Configure later, and Back. A connection failure never blocks
progress. Workspace selection can also be skipped. The permission page defaults
to Supervised. Completing or skipping the flow stores
`onboarding_completed=true`.

### 4.3 Disconnected workbench

With no healthy provider Flow still exposes:

- workflow and mode homes;
- historical conversations;
- project and report browsing;
- sources, audit, diagnostics, and Settings;
- provider, search, and Qdrant tests.

No invalid agent WebSocket is created. The composer draft is kept locally and
Send explains why it is unavailable. After a healthy provider is selected,
bootstrap refresh enables transport without reloading the page or discarding
the draft.

## 5. Mode homes and lazy session creation

Both homes show the connected model and offer recent conversations (searchable,
with batch delete) and suggestions.

The Code home provides New session and Open project folder. A general
programming question does not require a project.

The Work home provides New task and Research a topic. A Work task has no
workspace; it reaches the folders, apps and connectors you grant (section 11).
With semantic memory on, its runs get the read-only `search_documents` and
`recall_memory` tools, and its artifact panel gets the Library tab (section
13.1). A task that researches runs the pipeline of section 10 and shows its
Sources and Report.

Every list that shows a conversation — the mode homes, the launch screen's
recent work, and the workbench sidebar — can open, rename, and delete it, using
the same inline rename and the same confirmation. Managing your history does not
require first opening a conversation you did not want. Deleting the conversation
currently open also leaves its route, so the address bar never names a session
the backend no longer has.

Choosing New Task creates a client-side draft route. It does not insert a
session row. The composer stores text by draft/session identity. On first Send:

1. validate that a provider is usable;
2. POST the session with mode and current selections;
3. receive the immutable session snapshot;
4. replace `/mode/new` with `/mode/<session-id>`;
5. open the WebSocket;
6. send the preserved prompt.

Leaving an unsent draft creates no empty conversation.

## 6. Workbench and Settings workflow

### 6.1 Shared workbench shell

Desktop layout:

```text
conversation sidebar | transcript | contextual artifact panel
                     | terminal/problems runtime panel below
```

The header shows Back, workspace, Git branch, mode, the model chip, permission
posture, and connection state. The model chip says whether a local model is
starting, loading, in memory, not loaded or offline, with its memory, CPU or
GPU, and context, and offers Load and Unload; an OpenRouter model shows as
cloud. Token usage is in the task's (or session's) settings, not the header.
The artifact panel is collapsed by default and exposes Plan, Files, Changes,
Sources, Report, and Trace when relevant. The runtime panel opens for command,
test, or problem output and is resizable.

At medium widths, the artifact panel is a drawer. At narrow widths, sidebar,
artifact, runtime, and Settings surfaces use accessible drawers while the
composer, Stop, approval, and provider state remain reachable.

### 6.2 Transcript and composer

The transcript:

- virtualizes variable-height rows;
- batches streaming deltas once per animation frame;
- renders sanitized GFM Markdown;
- lazy-loads syntax highlighting;
- makes file links and validated citations actionable;
- displays compact tool, retry, error, and approval cards;
- shows a reasoning model's thinking in a collapsed card, separate from the
  answer, and never replays it to the model;
- shows a waiting row from sending until the reply's first output, saying what
  the wait is for ("Starting Ollama…", "Loading <model> into memory…",
  "Thinking…");
- follows a streaming answer only while the reader is at the end: scrolling up
  (wheel, keys, touch or the scrollbar) stays put, and "Jump to latest" or
  scrolling back to the end follows again.

The composer preserves a draft per session/draft task, supports multiline and
IME input, file references, attachments, slash commands, and Stop during a run.
For a local model that can think, a Think toggle turns thinking on for the
conversation; it is off by default, because on a CPU the thinking is most of
the wait. The globe menu sets web search to Off, Ask or Auto in every mode. In
research, the mode (Standard or Deep), the format (Answer or Report), source
rules and budgets sit on one row under the box. Failed sends leave the text intact.

### 6.3 Settings drawer

Settings is a resizable right-side drawer over the mounted current screen.
Opening or closing it does not recreate the workbench, alter transcript scroll,
or stop streaming. `Esc` and Close restore focus. Closing discards an unsaved
draft and reverts the live appearance preview to what is persisted, so closing
without saving means what it says.

Sections cover Providers & models (with Local model for Ollama), Workspaces,
Permissions & sandbox, Apps (computer use), Browser, Apps & connectors (MCP),
Search & research, Code graph, Vector memory, Agent, Instructions & presets
(custom instructions, presets, titles and import), Usage, Appearance, Keyboard shortcuts,
Privacy & retention, Desktop, Diagnostics, Audit log, and About & license.

Provider/workspace/permission changes affect future runs. They never silently
retarget an active session. A historical session with an archived provider or
missing workspace stays readable and requires explicit rebinding before tools
run again.

## 7. Session snapshot and transport

### 7.1 Session snapshot

Session creation snapshots:

- provider ID, kind, endpoint, model, and detected capabilities;
- workspace ID and canonical path when present;
- resolved capability permission policy;
- permission preset and execution profile;
- relevant model, context, research, and retry limits.

Secrets are never included. Global selection changes do not mutate existing
snapshots. Rebinding is explicit and produces a new future-run snapshot while
retaining conversation history.

### 7.2 WebSocket connection

The renderer connects to:

```text
/api/v2/ws?session_id=<id>&after_sequence=<last-seen-sequence>
```

Authentication uses the approved token mechanism. The backend validates token,
origin, session ID, snapshot, and message size. One active run per session is
enforced; another prompt receives a visible busy error rather than an unbounded
queue.

The client classifies failures:

- transient transport/provider failures use bounded retry;
- configuration/capability failures stop automatic retry;
- duplicate failures are collapsed into one transcript item.

### 7.3 Event envelope and replay

Each persisted live event carries:

```text
version, type, session_id, run_id, turn_id, sequence, timestamp, payload
```

Events include:

```text
ready, prompt_ack, run_snapshot, run_state, task_progress,
message_delta, message_completed, tool_started, tool_output_delta,
tool_completed, plan_updated, artifact_upserted, approval_required,
research_basis_changed, capabilities_updated, usage, notification,
error, run_completed
```

Every tool event includes `tool_call_id`. Run events are persisted by sequence.
Reconnect requests events after the last received sequence. Exactly one
terminal `run_completed` is stored and emitted for each accepted retained run.
For `retain_history=false`, active-run events remain available only for
detach/reconnect recovery. At any terminal outcome, the backend atomically
removes those events and the run snapshot before notifying the client, retaining
only status, timestamps, outcome/error code, and aggregate usage.

## 8. Backend-owned run lifecycle

Persisted states are:

```text
queued -> planning -> executing -> verifying -> awaiting_approval
       -> completed | failed | cancelled
```

The backend owns the task, not the mounted React component. Navigating to
another screen detaches the transport but does not cancel execution. The Task
Center polls active runs, shows approval/completion/failure state, opens the
associated session, and can explicitly cancel. Desktop notifications are
sanitized and emitted for completion, failure, or required approval.

Prompt execution:

1. validate provider, mode, workspace, and capabilities;
2. allocate run/turn IDs and persist queued state;
3. acknowledge the prompt;
4. recall same-session Qdrant memory when enabled;
5. build compacted context from history, current plan, guidance, memory, file
   references, and artifacts;
6. stream the provider response;
7. persist text and tool deltas with sequence numbers;
8. resolve every tool through permission and hard-security policy;
9. await approval when required;
10. execute permitted tools and return results to the model;
11. allow bounded self-correction after failures;
12. verify code changes or assess research evidence;
13. persist response, plan, artifacts, usage, audit, and outcome;
14. write semantic memory when enabled;
15. atomically purge completed run content when history retention is disabled;
16. emit exactly one terminal event to the connected client.

Cancellation interrupts provider streaming, tool batches, command process
trees, managed containers/runtimes, and pending approvals.

## 9. Coding workflow

Without a workspace, Coding answers general programming and educational
questions with no file/Git/terminal tools.

With a workspace:

1. canonicalize the project path;
2. load bounded `AGENTS.md`, `CLAUDE.md`, and relevant README guidance;
3. inspect files and repository state with read-only tools;
4. publish a visible plan for non-trivial work;
5. prepare hash-checked patch hunks or bounded full-file writes;
6. present a diff when policy requires review;
7. reject stale approval if the file changed since proposal;
8. apply writes atomically;
9. record checkpoints and changed-file state;
10. classify every command by capabilities;
11. stream stdout/stderr into the runtime panel;
12. run tests/diagnostics through the same execution policy;
13. verify the result and summarize changes;
14. allow per-file/checkpoint revert, or revert a whole turn newest-first,
    stopping at the first file that changed since.

A workspace's code graph is Flow's own tree-sitter index (ADR-029), kept in
app data, built in the background on session start and kept current by a file
watcher; the parse runs off the event loop. Once it is ready, the first turn
starts with a short repository map, and the agent answers structural questions
with `graph_query` before text search. The user can browse the same graph in
the Graph panel's Map and Overview tabs, and can `@` mention files or graph
symbols in the composer.

The agent's file tools follow Claude Code's rule (ADR-039): an existing file is
overwritten only after the agent read it in this conversation and only if it
has not changed since, and an edit is never made from a stale view. The loop
continues an answer the output limit cut off, asks once more after an empty
reply, refuses a third identical tool call, and undoes a code fence or a
trailing comma around tool arguments.

During a turn, the review dialog can approve that turn's remaining file writes.
The grant covers writes only, never commands, and ends with the turn, on replay
of its end, or when the conversation changes.

Git read, Git write, and Git remote operations are separate capabilities.
Flow never commits or pushes automatically. Only read-only independent tools
may run in parallel.

## 10. Research workflow and provenance

Research is always enterable.

### 10.1 The pipeline

A research question runs through `research/pipeline.py`, which routes it
(greetings and follow-ups that earlier evidence covers are answered directly)
and hands the rest to the stage engine in `research/engine.py` (ADR-040). Depth
is set by the work each mode does (ADR-058):

- **Standard**: up to three searches, up to 10 sources ranked, the best four
  pages read in full, evidence picked sentence by sentence, a cited answer
  written and checked.
- **Deep**: a model-written plan of four to six sub-questions, a search for
  each, up to 25 sources kept and 12 pages read in full, up to three rounds of
  finding gaps and searching again, then an outlined report written section by
  section, checked, and closed with its methodology.

Each stage ends as soon as its work is done. The clock is only a ceiling for a
slow local model (Standard 240 s, Deep 600 s, `research/presets.py`), and no
time is shown to the user. **Write now** moves the run straight to writing
from what it has found. The answer ends with a report card linking the report
and its downloads. On a local model, model calls take turns, because Ollama
keeps one prompt cache (ADR-036).

### 10.2 Where the evidence comes from

The web search setting (ADR-057) decides first: **Off** reads only the user's
files and library, labelled **Limited sources**; **Ask** shows each round of
searches and asks before it runs; **Auto** searches without asking.

- With a search profile (Tavily, Exa, Brave or SearXNG), the engine searches it, and
  the built-in DuckDuckGo adapter stands behind it as a fallback unless that is
  switched off.
- With no profile, the built-in DuckDuckGo adapter and the key-free scholarly
  sources (arXiv, OpenAlex, Semantic Scholar, Wikipedia) are searched, and the
  run and its report are labelled **Limited sources**.
- With no web access at all, the answer comes from model knowledge: the basis
  is `model_knowledge`, and no citations, URLs or claims of external
  verification are created.

For every page read:

1. search for candidate URLs, within the run's site and date rules;
2. validate URL, DNS, port, and every redirect;
3. reject loopback/private/link-local/metadata/credential-bearing targets
   except the explicitly configured local SearXNG service;
4. honour robots.txt and per-host pacing, and enforce timeout and byte limits
   while streaming;
5. extract HTML, PDF, or text (main content only) and compute a content hash;
6. persist Source and Document records;
7. split the text into numbered sentences, so every quote is the source's own
   words, and pick the evidence for each claim;
8. identify gaps and contradictions;
9. write the answer or report from the evidence only, ending with
   "Limitations and confidence" and the source list;
10. check that each cited sentence's numbers and dates appear in its evidence;
    in Deep, the model judges the riskiest claims, and any it cannot confirm
    are marked *(unverified)*;
11. export Markdown, HTML, PDF or DOCX, and the sources as BibTeX or RIS.

External text is labelled untrusted evidence and is kept separate from agent
instructions.

### 10.3 Degraded search

If search fails mid-run, Flow emits one degraded warning, bounds repeated
attempts, and continues with useful model knowledge when possible. The basis
becomes `mixed` or `verification_unavailable`, and the answer states what could
not be verified. Synthetic sources are prohibited.

## 11. Granular permission workflow

Each capability resolves to `allow`, `ask`, or `deny`:

- filesystem read;
- filesystem write/create;
- file delete/move;
- terminal access;
- shell commands;
- code execution;
- package installation;
- Git read;
- Git write;
- Git remote/push;
- browser automation;
- MCP invocation;
- external network/API;
- local-model runtime;
- computer use (the user's own apps), which no preset sets to `allow`.

Resolution order:

```text
hard security rule
  -> temporary action decision
  -> workspace override
  -> global capability default
  -> supervised fallback
```

Strict, Supervised, and Full are shortcuts that populate capability decisions.
Hard rules still block system-destructive, out-of-workspace, credential
exposure, command-injection, and unsafe-network behavior even in Full.

Approval choices are Allow once, Always allow for this workspace, Deny, and
Edit proposed content where supported. The resolved policy is snapshotted for
the run and every decision is audited.

Work's folders, apps and browser go through the permission layer
(`backend/app/access/`, ADR-064 and ADR-065): folder grants (read, edit, or
edit and run commands) and app grants (look, or look and act), each for this
task, this chat or always.
`policy.decide` puts every computer-use and browser action in one of five risk
classes (look, act, type, consequential, never): blocklisted apps, password
fields and system key chords are refused; send, submit, delete, pay, install
and sign-in always ask; typing text the user did not write asks once the chat
has read a screen, page or MCP result. Ctrl+Alt+Shift+S, from any window, and
the "Flow is using…" bar's Stop reach `POST /api/v1/runtime/stop-all`, which
stops every run (ADR-070); Esc stops the task on screen. See
[docs/USE_FLOW_SAFELY.md](docs/USE_FLOW_SAFELY.md).

## 12. Provider workflows

### 12.1 OpenRouter

- Fixed base URL: `https://openrouter.ai/api/v1`.
- The API key is stored in the OS credential store.
- Authenticated model discovery populates a searchable model list.
- Streaming Chat Completions and native tool calls map to the neutral protocol.
- Authentication, quota, routing, model, and rate-limit errors remain
  actionable and redacted.

### 12.2 Ollama

- Default URL: `http://127.0.0.1:11434`; only loopback addresses are accepted.
- `/api/tags` discovers installed models.
- `/api/show` provides model/capability details.
- `/api/chat` streams text, thinking, usage, and native tool calls.
- Pull operations report progress and support cancellation.
- Missing daemon, model, or tool capability is explicit; there is no fallback.

On a CPU or an integrated GPU the wait for a local answer is reading, not
writing: loading the weights, then the prompt. `llm/ollama_runtime.py` keeps
that reading short (ADR-036):

- **Start.** When nothing answers at the profile's loopback address, Flow starts
  `ollama serve` itself (argv only, the credential-scrubbed environment, output
  to `logs/ollama-serve.log`), with the integrated GPU on. When Ollama's device
  list shows a discrete GPU as well, Flow starts it again without that flag, so
  the model runs on the discrete GPU, and every caller waits for that start.
  A server it started is waited for, never started twice, and stopped with its
  process tree when Flow exits. An Ollama run separately (the Ollama app, a
  service) is used as it is.
- **Load once, keep it.** The selected model loads as Flow starts and before a
  turn that finds it unloaded; concurrent callers share one load. Every request
  carries the same `num_ctx` and `keep_alive` (`client_options`), so nothing
  reloads it. By default it stays in memory until Flow closes, then unloads;
  Settings › Providers & models › Local model can keep it until you unload it,
  or 30 or 5 minutes after its last use.
- **Keep the prompt cache.** Recollections and the plan ride on the newest
  message, so the conversation before it is a prefix the cache holds; an opened
  Work or Code conversation is read into the cache ahead of the next message;
  a local model writes no conversation title, and research workers take turns.
- **Think only when asked.** Thinking is off by default for models that can
  turn it off; the composer's Think toggle turns it on per conversation.
- **Say what the wait is.** `model_status` events drive the waiting row and the
  model chip: starting Ollama, loading the model, ready.

## 13. Qdrant vector memory

Qdrant is opt-in and disabled by default. The default backend is embedded
(`local`, under `DATA_DIR/vectors`, no server). A user-run server (`server`)
is configured with endpoint, optional credential-store key, collection prefix,
and timeout. Both use a local FastEmbed model cached under
`DATA_DIR/models/fastembed`.

When enabled:

1. test endpoint and embedding readiness;
2. namespace the collection by embedding-model identity;
3. embed text locally, in batches when indexing a document;
4. use deterministic point IDs (session and text for a turn, document and
   position for a library passage);
5. store session/run/time/source/hash/text metadata, tagged by `source_type`;
6. apply session filters to recall;
7. delete matching points when a session expires or is deleted.

If Qdrant is unavailable, the primary answer continues. Recall/write is skipped,
a visible degraded warning and audit record are produced, and no other vector
database is used.

### 13.1 Document library

1. The user adds a text, Markdown, code, or PDF file of up to 20 MB from the
   Library tab. The request body limit for this route is derived from that cap.
2. The backend extracts the text; an unreadable file is refused and leaves no
   row behind.
3. The document row is created, the passages are stored in SQLite, and the
   vectors are written in batches of 64.
4. On success the document is `ready`. On failure it is `failed`, with the
   reason, and any vectors already written are removed.
5. At startup, a document still `pending` or `indexing` is marked failed with a
   Reindex instruction, because no process remains to finish it.
6. Search returns passages only from `ready` documents. In Work,
   `search_documents` announces each cited document once as a citation chip.
7. Reindex replaces a document's passages and vectors in place, and delete
   removes both. Changes to one document are serialized.

## 14. Persistence and migration

SQLite stores settings, provider/workspace metadata, sessions, messages, runs,
event replay, plans, approvals, artifacts, checkpoints, research records, and
audit metadata. WAL, uniqueness constraints, busy timeout, and session
concurrency protection are enabled.

Migrations:

- preserve existing sessions and reports;
- archive profiles of providers Flow no longer offers (vLLM, Anthropic, generic
  OpenAI-compatible: settings v12) so their conversations still open and ask to
  be rebound, and delete their stored keys;
- remove Perplexica search profiles and the columns only they used (v13);
- clear unusable active selections;
- add permission overrides and replay tables with safe defaults;
- migrate the session database from schema v5 to v6 with retained history as
  the compatibility default;
- purge terminal non-retained run events/snapshots, including interrupted runs
  reconciled during startup;
- reject databases stamped with a newer session schema before modifying them;
- never silently rebind legacy sessions.

Context compaction preserves system instructions, plan, recent complete turns,
unresolved tool rounds, and referenced artifacts. Older context is summarized;
if summarization fails, only oldest complete rounds are dropped.

## 15. Frontend state ownership

- `app/navigation.tsx`, a minimal router (browser and in-memory providers),
  owns destinations and browser history.
- `api/client.ts` owns server requests; bootstrap data is refreshed after
  changes rather than cached by a query library.
- `store/app.ts` owns sidebar, artifact, runtime, and bootstrap UI state.
- `store/modelRuntime.ts` owns the selected model's runtime state for the
  model chip.
- `store/composer.ts` owns draft text by draft/session identity.
- `store/session.ts` normalizes timeline, plan, artifacts, approval, usage,
  research basis, and active transport state.
- The root Task Center owns cross-screen run visibility.
- SQLite is authoritative after persistence; local stores optimize interaction.

Large lists are virtualized, stream updates are frame-batched, editor and
syntax tooling are lazy, and live terminal buffers are bounded.

## 16. Public interfaces

Important REST endpoints:

```text
GET/PUT  /api/v1/settings
GET/PUT  /api/v1/settings/permissions
GET/POST/PUT/DELETE /api/v1/providers...
GET/POST/PUT/DELETE /api/v1/workspaces...
GET/PUT  /api/v1/workspaces/{id}/permissions
GET/POST/PATCH/DELETE /api/v1/sessions...
GET       /api/v1/runs?status=active
GET       /api/v1/runs/{run_id}
GET       /api/v1/runs/{run_id}/events?after_sequence=<n>
POST      /api/v1/runs/{run_id}/cancel
POST      /api/v1/memory/test
POST      /api/v1/reports/{id}/export
```

All mutating bodies use strict, bounded schemas. Authentication, validation,
redaction, and stable error codes apply before business logic.

## 17. Shutdown, failure, and recovery

Normal shutdown stops accepting prompts, cancels live runs/approvals, unloads
the local model when it is kept until Flow closes, stops an Ollama server Flow
started and any command trees, closes storage, and persists safe window/panel
state. Unloading the model and stopping Flow's Ollama are bounded (3 seconds
each, then a forced stop) so they fit in the desktop's 15-second grace period.

If the renderer navigates away, active runs continue. If transport drops, the
client reconnects only for transient failures and requests missed sequences. If
the backend crashes, Electron exposes Restart backend, Diagnostics, and Open
logs. Already committed history remains readable.

## 18. Build and release workflow

### 18.1 Windows

```text
backend tests
-> Ruff, Python compilation, dependency, audit, and secret gates
-> deterministic OpenAPI TypeScript contract generation
-> frontend typecheck and two test passes
-> frontend production build
-> manifest bundle-size gate
-> PyInstaller backend build
-> packaged backend boot check
-> electron-builder NSIS installer and portable executable
-> Windows launch/authentication/smoke check
-> opt-in clean-cache FastEmbed/embedded-Qdrant frozen-backend smoke
```

Outputs are written under `desktop/release/`.

The results of the latest full run (suites, browser, audits, packaging, the
frozen backend's self-check and the clean-cache FastEmbed gate) are in README's
"Production verification" section.
The Windows binaries are unsigned development artifacts, not a production
release, until a code-signing certificate is supplied.

### 18.2 Ubuntu

Ubuntu artifacts are built natively on Ubuntu or Linux CI:

```text
locked dependency install
-> backend/frontend verification
-> Linux PyInstaller backend
-> electron-builder AppImage and .deb
-> native packaged smoke tests
```

The Linux Python backend is not cross-compiled on Windows. Ollama, Qdrant, GPU
drivers, and models are detected but never installed automatically.

## 19. Production acceptance checklist

- Launch succeeds with no external services.
- Every launch shows the launch screen.
- Mode homes do not create empty sessions.
- Settings opens over the active screen without interrupting a run.
- Research works with no search profile (built-in DuckDuckGo and scholarly
  sources, labelled "Limited sources"), and with no web access answers from
  model knowledge without citations.
- Search failures do not create infinite reconnect/error loops.
- Model-only answers contain no fabricated citations.
- Active tasks continue across navigation and replay without duplication.
- Capability decisions are deterministic and auditable.
- Coding writes are atomic, workspace-bounded, and stale-diff protected.
- Explorer create/rename/delete are workspace-bounded, refuse the workspace root
  and symlinks, never overwrite an existing path, confirm before deleting, and
  are audited. They are direct user actions and do not widen what the agent may
  do without approval.
- Ollama and OpenRouter complete streaming/tool rounds when their external
  prerequisites exist; a local model is loaded once, kept, and unloaded at exit
  or on request.
- Qdrant recall/write/delete works when enabled and degrades safely when down.
- A library document up to 20 MB can be added, searched, cited, reindexed, and
  deleted. The same file added twice stays two independent documents, and a
  failed or interrupted index never answers a search.
- Research site and date rules reach every search engine as its own filters
  and are enforced again on every result, page and paper, including through
  the DuckDuckGo fallback chain.
- Opening a Code or Work session never blocks other sessions on disk work.
- Backend, frontend, generated-contract, security, and packaging checks pass.
- Windows installer/portable artifacts pass Windows smoke tests.
- AppImage and `.deb` are produced and tested natively on Ubuntu/Linux CI.
