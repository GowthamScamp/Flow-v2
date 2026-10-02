# open Friday Production Workflow

This document describes open Friday from the product-level user journey down to
process startup, API calls, WebSocket events, agent execution, approvals,
storage, recovery, and packaging. It is the operational reference for the
FastAPI, React, Electron, SQLite, Qdrant, OpenRouter, Ollama, and vLLM code.

## 1. High-level workflow

open Friday has three product layers:

1. Choose Chat, Coding, or Research.
2. Open that mode's home and choose a new or existing task.
3. Work in a focused agent workbench while open Friday persists and supervises the
   run.

```text
Electron desktop
  -> starts an authenticated loopback FastAPI service
  -> loads the React application from the same trusted origin
  -> opens the workflow chooser
       -> Coding home
            -> new draft or existing coding session
            -> coding workbench
       -> Research home
            -> new draft or existing research session
            -> research workbench

Workbench prompt
  -> lazy session creation on first send
  -> immutable provider/workspace/permission snapshot
  -> versioned WebSocket run
  -> planning and iterative model/tool loop
  -> verification or evidence evaluation
  -> persisted response, artifacts, usage, trace, and terminal status
```

The application can open with no provider, workspace, search service, Ollama,
vLLM, or Qdrant. Configuration is optional during onboarding and remains
available later in the Settings drawer.

Only OpenRouter, Ollama, and vLLM are active model providers. Tavily and SearXNG
are optional research search integrations. Qdrant is the only vector-memory
backend; SQLite remains the authoritative relational store.

## 2. Desktop startup and trust boundary

### 2.1 Electron startup

1. Electron acquires the single-instance lock.
2. A loading/recovery window is shown immediately.
3. Safe window bounds and panel state are restored.
4. Electron creates a cryptographically random token for this launch.
5. It locates the packaged backend:
   - Windows: `open-friday-server.exe`;
   - Ubuntu: `open-friday-server`;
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
5. initializes audit, provider, operation, and managed-vLLM supervisors;
6. registers authenticated `/api/v1` REST and WebSocket routes;
7. mounts the built SPA after API routes;
8. reports readiness.

The backend never binds production traffic to a non-loopback interface.
Provider keys are not supplied to command subprocesses.

## 3. Application routing and navigation

Stable routes are:

```text
/                         workflow chooser
/coding                   coding mode home
/coding/:sessionId        coding workbench
/research                 research mode home
/research/:sessionId      research workbench
/audit                    deep link that opens the Audit section of the drawer
?settings=<section>       Settings drawer over the current route
```

In-app entry points to Audit — the sidebar, the launch screen, and the command
palette — all use `?settings=audit`, so the screen you were on stays mounted.
`/audit` matches no screen of its own, so navigating to it replaces the current
screen with the workflow chooser; it exists only for external links.

Legacy `/settings/:section` addresses redirect to the equivalent screen with
the drawer open.

Every application launch begins at `/`. Selecting a workflow opens its mode
home, not an empty persisted conversation. Browser/Electron Back and Forward
use normal route history. Returning to the chooser does not cancel backend-owned
runs.

Chat, Coding, and Research modes are immutable for a persisted session. Starting the
other mode creates a new draft. Recent lists are filtered by mode and may show
active-run indicators.

## 4. Bootstrap, onboarding, and disconnected operation

### 4.1 Bootstrap

The renderer calls `GET /api/v1/bootstrap`. The response contains public
settings, active providers, workspaces, recent sessions, research-search
profiles, Qdrant health, capability flags, and credential-store diagnostics.
Secret values and secret references are excluded.

`onboarding_required` depends only on `onboarding_completed`. It does not depend
on provider or workspace availability.

### 4.2 Onboarding

The provider page has exactly three choices:

- OpenRouter;
- Ollama;
- vLLM.

Saving a provider and testing a provider are separate. Every page offers
Continue, Configure later, and Back. A connection failure never blocks
progress. Workspace selection can also be skipped. The permission page defaults
to Supervised. Completing or skipping the flow stores
`onboarding_completed=true`.

### 4.3 Disconnected workbench

With no healthy provider open Friday still exposes:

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

The Coding home provides New coding task, Open project folder, recent
workspaces, recent coding sessions, background tasks, and suggested actions.
A general programming question does not require a project.

The Research home provides New research task, recent research sessions,
reports, source collections, and the current verification capability:

- Web verification available;
- Model knowledge only;
- Search service degraded.

The Chat home provides New chat task, recent chat sessions, and suggestions. A
chat has no workspace. With semantic memory on, its runs get the read-only
`search_documents` and `recall_memory` tools, and its artifact panel gets the
Library tab (section 13.1).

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

The header shows Back to Workspaces, workspace, Git branch, mode,
provider/model health, context usage, permission posture, and connection state.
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
- never exposes hidden model chain-of-thought.

The composer preserves a draft per session/draft task, supports multiline and
IME input, file references, attachments, slash commands, and Stop during a run.
Failed sends leave the text intact.

### 6.3 Settings drawer

Settings is a resizable right-side drawer over the mounted current screen.
Opening or closing it does not recreate the workbench, alter transcript scroll,
or stop streaming. `Esc` and Close restore focus. Closing discards an unsaved
draft and reverts the live appearance preview to what is persisted, so closing
without saving means what it says.

Sections cover Providers, Workspaces, Permissions, Research, Vector memory,
Agent limits, Appearance, Keyboard shortcuts, Privacy/retention, Desktop,
Diagnostics, and Audit.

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

When graphify is available, a workspace's code graph is built in the background
on session start, and the parse runs off the event loop. The agent answers
structural questions from `code_graph` before text search. The user can browse
the same graph in the Graph panel's Map, Overview, and Query tabs, and can `@`
mention files or graph symbols in the composer.

During a turn, the review dialog can approve that turn's remaining file writes.
The grant covers writes only, never commands, and ends with the turn, on replay
of its end, or when the conversation changes.

Git read, Git write, and Git remote operations are separate capabilities.
open Friday never commits or pushes automatically. Only read-only independent tools
may run in parallel.

## 10. Research workflow and provenance

Research is always enterable.

### 10.1 Model-knowledge research

When no Tavily/SearXNG profile is selected:

1. build the normal planning/synthesis loop without network tools;
2. answer from model knowledge;
3. mark the basis `model_knowledge`;
4. do not create citations, URLs, or claims of external verification.

### 10.2 Externally verified research

With a healthy search profile:

1. decompose the research question;
2. search for candidate URLs, optionally narrowed to some of the Perplexica
   profile's enabled corpora (a corpus it does not enable is refused);
3. validate URL, DNS, port, and every redirect;
4. reject loopback/private/link-local/metadata/credential-bearing targets
   except the explicitly configured local SearXNG service;
5. enforce timeout and byte limits while streaming;
6. extract HTML, PDF, or text and compute a content hash;
7. persist Source and Document records;
8. create Notes that reference a fetched source and excerpt;
9. identify conflicts or insufficient evidence;
10. synthesize a Markdown report in the analyst outline (Question, Key
    findings, Evidence, Confidence, Gaps and next steps);
11. validate every citation against fetched run sources;
12. export Markdown, HTML, or PDF.

External text is labelled untrusted evidence and is kept separate from agent
instructions.

### 10.3 Degraded search

If search fails mid-run, open Friday emits one degraded warning, bounds repeated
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
- local-model runtime.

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

## 12. Provider workflows

### 12.1 OpenRouter

- Fixed base URL: `https://openrouter.ai/api/v1`.
- The API key is stored in the OS credential store.
- Authenticated model discovery populates a searchable model list.
- Streaming Chat Completions and native tool calls map to the neutral protocol.
- Authentication, quota, routing, model, and rate-limit errors remain
  actionable and redacted.

### 12.2 Ollama

- Default URL: `http://127.0.0.1:11434`.
- `/api/tags` discovers installed models.
- `/api/show` provides model/capability details.
- `/api/chat` streams text, usage, and native tool calls.
- Pull operations report progress and support cancellation.
- Missing daemon, model, or tool capability is explicit; there is no fallback.

### 12.3 vLLM

External mode connects to an allowed OpenAI-compatible `/v1` endpoint and
served model. A local safetensors path is not required.

Managed mode validates:

- absolute canonical model directory;
- `.safetensors` files or index;
- `config.json` and tokenizer/chat artifacts;
- optional chat template and tool parser;
- vLLM executable and GPU/runtime prerequisites.

Ubuntu runs vLLM natively. Windows launches it in the selected/default WSL
distribution because native Windows vLLM is unsupported. Arguments are passed
as arrays, not shell-composed strings. The supervisor provides start, stop,
restart, bounded logs, readiness polling, crash state, ephemeral loopback port,
and process-tree termination.

Three properties of the supervisor are load-bearing rather than incidental:

- **Log capture cannot die.** The stdout/stderr readers split fixed-size chunks
  themselves instead of calling `StreamReader.readline`, which raises once a
  line passes the pipe limit. An uncaught raise there would end log capture and
  then let the full pipe block vLLM's next write indefinitely — a hang with no
  diagnostic. Newline-free output (a progress bar redrawing with carriage
  returns) is flushed in bounded segments into a fixed-length ring.
- **The readiness probe is bounded.** Nothing guarantees vLLM owns the loopback
  port being polled, so `/models` is streamed under a 1 MB ceiling with
  `Accept-Encoding: identity` rather than read whole.
- **Termination targets the process group.** vLLM forks workers for tensor
  parallelism, so both the graceful and forced stages signal the group; killing
  only the leader would orphan workers still holding the GPU. WSL helpers run
  under one wall-clock deadline with bounded output capture and are reaped even
  when `taskkill` itself times out.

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
6. Search returns passages only from `ready` documents. In chat,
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
- archive unsupported provider records without deleting secrets/history;
- convert identifiable historical vLLM profiles;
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

- React Router owns destinations and browser history.
- TanStack Query/API helpers own server resources.
- `store/app.ts` owns sidebar, artifact, runtime, and bootstrap UI state.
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

Normal shutdown stops accepting prompts, cancels live runs/approvals, terminates
managed vLLM and command trees, closes storage, and persists safe window/panel
state.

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

The 2026-09-26 v2.1.3 Windows run used Node.js 22.16.0 and Python 3.14.6. It
passed 785 backend tests with 4 explicit Windows symlink-capability skips in
both clean Python environments and 441 frontend tests across 53 files, stable
over two frontend runs. It produced `open Friday Setup 2.1.3.exe` and
`open Friday-2.1.3-portable.exe`; both passed backend/auth/renderer smoke checks,
seven hardened Electron-fuse checks, exact 97-file frontend parity, and checksum
verification. The mandatory clean-cache FastEmbed/embedded-Qdrant gate passed
directly and through the frozen document API. All four Windows binaries are
unsigned development artifacts and are not a production release. Frontend and
desktop npm audits both reported zero vulnerabilities.

### 18.2 Ubuntu

Ubuntu artifacts are built natively on Ubuntu or Linux CI:

```text
locked dependency install
-> backend/frontend verification
-> Linux PyInstaller backend
-> electron-builder AppImage and .deb
-> native packaged smoke tests
```

The Linux Python backend is not cross-compiled on Windows. Ollama, vLLM,
Qdrant, GPU drivers, and models are detected but never installed automatically.

## 19. Production acceptance checklist

- Launch succeeds with no external services.
- Every launch shows the workflow chooser.
- Mode homes do not create empty sessions.
- Settings opens over the active screen without interrupting a run.
- Research answers use model knowledge when search is absent.
- Search failures do not create infinite reconnect/error loops.
- Model-only answers contain no fabricated citations.
- Active tasks continue across navigation and replay without duplication.
- Capability decisions are deterministic and auditable.
- Coding writes are atomic, workspace-bounded, and stale-diff protected.
- Explorer create/rename/delete are workspace-bounded, refuse the workspace root
  and symlinks, never overwrite an existing path, confirm before deleting, and
  are audited. They are direct user actions and do not widen what the agent may
  do without approval.
- OpenRouter, Ollama, and eligible vLLM complete streaming/tool rounds when
  their external prerequisites exist.
- Qdrant recall/write/delete works when enabled and degrades safely when down.
- A library document up to 20 MB can be added, searched, cited, reindexed, and
  deleted. The same file added twice stays two independent documents, and a
  failed or interrupted index never answers a search.
- Perplexica source scoping narrows within the enabled corpora, and still does
  so through the DuckDuckGo fallback chain.
- Opening a coding or chat session never blocks other sessions on disk work.
- Backend, frontend, generated-contract, security, and packaging checks pass.
- Windows installer/portable artifacts pass Windows smoke tests.
- AppImage and `.deb` are produced and tested natively on Ubuntu/Linux CI.
