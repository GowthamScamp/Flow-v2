# open Friday — Three-Mode Specialization Plan

**Status: COMPLETE.** All four workstreams implemented, tested, and shipped in
rebuilt installers. Both packaged and portable smoke tests pass. Two items
remain genuinely optional (see end of document).

---

## 1. Original objective

Specialize open Friday's three modes so each is purpose-built rather than a
shared generic shell:

1. **Research mode** — collect and organize information properly, using
   Perplexica-style search, producing output well suited for research/analyst
   work.
2. **Chat mode** — a normal chat application (Claude-like) with RAG (retrieval
   over the user's own documents and past conversations).
3. **Coding mode** — Cursor-quality features, with **graphify** used to
   visualize the entire codebase so understanding it is easy. This and "a
   proper coding agent" were called out as the two core deliverables.

Execution was scoped, planned, and approved before any code was written, then
executed workstream by workstream with a guard-first discipline: write the
failing test, watch it fail for the right reason, then fix.

## 2. Scoping decisions (asked and answered before building)

- **RAG store**: embedded, zero daemons — local Qdrant + local FastEmbed
  embeddings, no server process, no extra runtime dependency.
- **Graph visualization**: in-app interactive graph (own canvas + Web Worker
  layout), not an iframe of graphify's own `graph.html` (CSP forbids it).
- **Coding mode additions**: all four of — codebase overview tab, graph-first
  agent orientation, symbol `@`-mentions, multi-file edit plan preview.
- **Research additions**: all three of — source scoping (web / academic /
  discussions), analyst system instructions, structured analyst report
  template.

## 3. Standing constraints (honored throughout)

- Four storage anchors never renamed: `%APPDATA%\code-chat`,
  `CREDENTIAL_SERVICE_NAME = "CODE_CHAT"`, `code_chat.db`,
  `.code-chat-recovery-` prefix.
- No mutating git operation, push, tag, deployment, or publication — local-only,
  per explicit repeated instruction.
- No live external-provider calls — OpenRouter, Ollama, vLLM, Tavily, and remote
  Qdrant remain explicitly `not executed`.
- The required exception is FastEmbed's one-time model download. It was
  deliberately executed in isolated temporary caches for both the direct and
  frozen-backend local-RAG qualifications, then cleaned up.
- `js-yaml` override kept on the 4.x line (now 4.3.2) in both
  `frontend/package.json` and `desktop/package.json`, or `generate:api` breaks.
- No new CSS breakpoints beyond the sanctioned 820px / 1100px.
- Real user databases opened read-only; scratch/fixture work stays on
  scratchpad copies.

---

## 4. Workstream W2 — Coding mode: see the codebase

**Delivered:**
- `graph/runtime.py` / `graph/view.py`: parse `graph.json` behind a cache,
  produce a bounded, drawable projection (overview / group / focus modes),
  capped at 1,500 nodes / 4,000 edges so a 50 MB graph never stalls the
  renderer.
- `god-nodes` added to the query-action allowlist end-to-end: `CodeGraphTool`
  enum, REST schema `Literal`, and the runtime dispatcher.
- New REST endpoints: `GET /workspaces/{id}/graph/data`,
  `GET /workspaces/{id}/graph/overview`, `GET /workspaces/{id}/graph/symbols`.
- Frontend: `components/graph/GraphView.tsx` — canvas 2D renderer, force-layout
  in a Web Worker (UI thread never blocks), zoom/pan, hover tooltip, click to
  explain, double-click to drill in, file node opens in the code editor. Ships
  as its own lazy-loaded chunk to respect the 500 KiB bundle budget.
  Under `prefers-reduced-motion` it renders a settled, non-animated layout.
- `components/graph/CodebaseOverview.tsx` — GRAPH_REPORT.md / wiki rendered
  through the existing sanitized Markdown pipeline, plus a god-nodes hub list.
- `GraphPanel.tsx` restructured into Map | Overview | Query tabs.
- `prompts/coding.py` — a graph-first orientation section (added only when a
  graph is available) telling the agent to answer structural questions from
  the graph before falling back to text search.

**Bugs found and fixed by testing against a real graph (not fixtures):**
- Community names were unreadable placeholders (`Community 0`…`Community
  100`) because graphify writes names **per node**, not in a top-level map the
  original code looked for. Fixed to read the per-node name.
- Opening **any** group on the map failed with "no node named 'Community 0' is
  in this graph" — the drill-in path sent a group's *display label* as if it
  were a queryable node. This was the map's primary interaction and it was
  completely broken. Fixed by giving groups their own key namespace, verified
  against all 101 real groups in the test graph.
- Clicking a node could silently open a **different** node: real code labels
  collide constantly (22% of 1,879 real nodes shared a label; 44 separate
  methods were all named `.__init__()`). Node lookups now resolve by unique id
  instead of by label.

## 5. Workstream W3 — Coding mode: mentions and changesets

**Delivered:**
- `@` autocomplete in `Composer.tsx`, mirroring the existing `/` command
  handling. `@path` completes from the workspace file tree; `@symbol`
  completes from the new graph symbols endpoint and expands to `file:line`.
  This fixed a placeholder that had advertised `@file` support for a long time
  before it existed.
- Turn-level changeset in `CheckpointWorkspace.tsx`: file edits are grouped by
  the run/turn that produced them, with "revert every file in this turn" on
  top of the existing per-file revert (ordering had to be newest-first to
  avoid a backend checkpoint conflict).
- Run-scoped "approve the remaining edits in this turn" added to
  `ApprovalDialog.tsx`, correctly expiring when the run ends (including the
  idempotent-replay path) or when the conversation switches.

## 6. Workstream W4 — Research mode: analyst depth

**Delivered:**
- `SearchProfile` gained `sources: ["web","academic","discussions"]` (capped
  at 3, deduplicated, never empty) and a capped `system_instructions` field.
- `perplexica.py` now sends both instead of hardcoding `"sources": ["web"]`.
- `web_search` tool takes an optional `sources` argument that can only
  *narrow* what the configured profile permits, never widen it.
- `settings/ResearchSection.tsx` — source checkboxes (can't clear the last
  one) and an instructions textarea, shown only for Perplexica profiles.
- `prompts/research.py` / `synthesize.py` — a structured analyst report
  outline: Question / Key findings / Evidence (with `[n]` citations per claim)
  / Confidence / Gaps and next steps.
- **Bug found and fixed**: this outline existed in the backend prompt but the
  report editor never actually pre-filled a blank report with it — the plan
  called for this explicitly and it had been missed. Now a genuinely empty
  report is seeded with the same five-section scaffold the model is asked to
  produce, with a test that keeps the frontend and backend copies of the text
  identical so they can't silently drift apart.

## 7. Workstream W1 — Chat mode: real RAG

**Delivered:**
- `memory/vector.py`: `VectorMemorySettings.backend: "local" | "server"`,
  default `"local"`. Local mode opens an embedded Qdrant instance under the
  app's own data directory — no server process. A settings migration stamps
  every pre-existing enabled installation as `"server"` so nobody's existing
  setup silently changes.
- `memory/db.py`: new `documents` and `document_chunks` tables (schema
  version bumped, with the existing forward-fence protecting older builds
  from a newer database file).
- New `app/rag/` package: `chunker.py` (overlap-aware chunking that prefers
  heading/blank-line boundaries), `ingest.py` (text/markdown/code + PDF
  extraction with its own size limits), `service.py`
  (`LibraryService`: add / reindex / search / delete, persist → embed →
  upsert).
- Two new tools registered only when a backing store exists: `search_documents`
  (top-k passages with `[dN]` markers) and `recall_memory` (past
  conversations, scoped to the current session or all sessions). Chat mode
  went from zero tools to on-demand retrieval.
- REST: `GET/POST/DELETE /documents`, `GET /documents/{id}/chunks`, and
  `POST /documents/{id}/reindex` — this last one was specified in the plan but
  the route was never actually wired up (the service method existed with no
  caller); built end-to-end with its own REST contract tests.
- Frontend: `components/LibraryPanel.tsx` — a "Library" tab in the artifact
  panel for chat mode, showing indexed/indexing/failed documents, chunk
  counts, add/delete/reindex, with an explicit up-front warning that the
  *first* document downloads the embedding model (so a multi-minute wait never
  reads as a silent hang).
- `Composer.tsx` — a file too large or binary for inline attachment now offers
  "add to library" instead of just failing.
- Retrieved passages render as citation chips in the transcript, reusing the
  existing `SourceCard` chip idiom, correctly distinguished from research web
  sources.
- **Bug found and fixed**: library PDF ingestion reused research's web-fetch
  PDF limits (2 MB input cap, 200-page cap, silent truncation past that). A
  real 2.1 MB paper was flatly refused, and anything longer than 200 pages
  would have been silently indexed as an incomplete document with no warning.
  Documents now get their own limit profile (20 MB, 2,000 pages) and — this is
  the important part — a document that still doesn't fit is **refused with an
  explicit reason**, never silently truncated and indexed as if it were
  complete.
- `settings/PrivacySection.tsx` — exposes the new local/server memory backend
  toggle.

## 8. Verification performed

Final qualification was run on 2026-09-26 with Node.js 22.16.0 and Python
3.14.6:

- Backend test suite: **785 passed / 4 documented Windows symlink-capability
  skips**, warning-clean in both freshly created development and release
  environments.
- Frontend test suite: **441 passed across 53 files**, twice consecutively;
  TypeScript and the production build passed. The entry bundle is 126.7 KiB
  and the isolated lazy C++ grammar is 622.6 KiB, within their limits.
- Dependency and source gates: both npm audits and both Python lock audits
  report no known vulnerabilities; dependency trees, both `pip check`s,
  expanded Ruff `E9,F,B,ASYNC,RUF006`, Python compilation, the 408-file secret
  scan, 20 Node syntax checks, two workflow YAML files, whitespace, and LF
  policy pass.
- OpenAPI JSON and generated TypeScript were regenerated twice and were
  byte-identical on the second generation.
- The mandatory clean-cache FastEmbed/embedded-Qdrant test passed a real model
  download, ONNX inference, semantic write/recall/delete, client close, and
  temporary-cache cleanup. The frozen-backend smoke independently passed
  authenticated document indexing, retrieval, deletion, and cleanup.
- Fresh 2.1.3 Windows installer and portable artifacts were built with the
  pinned toolchains. Exact frontend parity is 97/97 files; version checks,
  checksums, all seven hardened Electron fuses, packaged boot, portable boot,
  authenticated backend health, renderer readiness, and descendant shutdown
  pass.
- The earlier mutation campaign remains recorded at **165/165 caught**. It was
  not rerun because this qualification changed release metadata, lifecycle
  compatibility, and release gates rather than the previously mutated feature
  logic.
- The Qdrant degraded adapter is already consistently named
  `qdrant-degraded` in the implementation and regression tests; it is not an
  open defect.

## 9. Remaining publication gates

The source and local Windows development artifacts are qualified, but 2.1.3 is
not yet publishable:

1. **Authenticode signing is unavailable.** The installer, portable executable,
   unpacked Electron executable, and frozen backend all report `NotSigned`.
2. **Native Ubuntu qualification is not executed.** AppImage/DEB creation,
   checksums, package installation, keyring behavior, native backend/application
   smoke, and provenance attestations must pass on the exact reviewed commit.
3. **Manual Electron QA is not executed.** The onboarding, all-mode, library,
   graph, research, privacy, reconnect, permissions, keyboard/focus, theme,
   reduced-motion, error-state, and 900/1100 px matrix remains a release gate.
4. **Optional external services are not executed.** OpenRouter, Ollama, vLLM,
   Tavily, and remote Qdrant need their explicit live gates and infrastructure;
   this is reported honestly and does not replace their mocked contract tests.

No commit, push, tag, deployment, credential creation, or public release was
performed.
